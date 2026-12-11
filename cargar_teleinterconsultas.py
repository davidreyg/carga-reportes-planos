import argparse
import calendar
import os
import re
import unicodedata
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol

import pandas as pd
from tqdm import tqdm

from carga import (
    BATCH_SIZE,
    PROJECT_DIR,
    _normalize_text_value,
    get_connection,
    test_connection,
)
from enriquecedor_teleinterconsultas import (
    JsonTeleinterconsultasEnricher,
    resolve_json_files,
)

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

DEFAULT_EXCEL_PATH = "input/teleinterconsultas.xlsx"
DEFAULT_JSON_PATH = "input/Teleatiendo_*.json"
DEFAULT_TABLE = "dbo.teleinterconsultas"
DEFAULT_DIAG_TABLE = "dbo.teleinterconsultas_diagnosticos"

ATENCION_COLUMNS = (
    "id_atencion",
    "fecha_exportacion",
    "tipo_doc",
    "nro_documento",
    "apellidos_nombres",
    "sexo",
    "edad_texto",
    "edad_anios",
    "edad_meses",
    "edad_dias",
    "fecha_nacimiento",
    "residencia_raw",
    "departamento",
    "provincia",
    "distrito",
    "fecha_solicitud",
    "fecha_atencion",
    "tiempo_respuesta_horas",
    "especialidad",
    "tipo_servicio",
    "tipo_atencion",
    "ipress_consultora",
    "cod_renipress_consultante",
    "ipress_consultante",
    "numero_fua",
    "usa_equipo_biomedico",
    "detalle_equipo",
    "relato_medico",
    "diagnosticos_raw",
    "anio",
    "mes",
)

DIAGNOSTICO_COLUMNS = (
    "id_atencion",
    "orden",
    "cod_cie10",
    "descripcion",
    "tipo_diagnostico",
)

EXPORT_DATETIME_RE = re.compile(
    r"EXPORTADO\s+(\d{1,2}/\d{1,2}/\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)",
    re.IGNORECASE,
)
AGE_YEARS_RE = re.compile(r"(\d+)\s*a[ñn]os?", re.IGNORECASE)
AGE_MONTHS_RE = re.compile(r"(\d+)\s*mes(?:es)?", re.IGNORECASE)
AGE_DAYS_RE = re.compile(r"(\d+)\s*d[ií]as?", re.IGNORECASE)
DIAGNOSTIC_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9.]{1,14})\s*-\s*(.+?)(?:\s*\[([^\]]+)\])?\s*$"
)


class PatientEnricher(Protocol):
    """Punto de extensión futuro para enriquecer pacientes (ej. API RENIEC + caché).

    Recibe el DataFrame de atenciones ya parseado y devuelve el DataFrame con
    campos como ``sexo`` o ``fecha_nacimiento`` completados/actualizados.
    """

    def enrich(self, df: pd.DataFrame) -> pd.DataFrame: ...


def _normalize_header(value: object) -> str:
    text = str(value).strip()
    normalized = unicodedata.normalize("NFKD", text)
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", normalized).upper()


def extract_export_datetime(raw_sheet: pd.DataFrame, max_rows: int = 6) -> datetime | None:
    """Extrae la fecha/hora de exportación desde los metadatos superiores del Excel."""
    limit = min(max_rows, len(raw_sheet))
    for row_idx in range(limit):
        for cell in raw_sheet.iloc[row_idx].tolist():
            if not pd.notnull(cell):
                continue
            match = EXPORT_DATETIME_RE.search(str(cell))
            if match:
                parsed = pd.to_datetime(match.group(1), errors="coerce", dayfirst=True)
                if pd.notnull(parsed):
                    return parsed.to_pydatetime()
    return None


def find_header_row_index(raw_sheet: pd.DataFrame, max_rows: int = 15) -> int:
    """Ubica el índice de fila donde comienzan los encabezados del reporte."""
    limit = min(max_rows, len(raw_sheet))
    for row_idx in range(limit):
        headers = {
            _normalize_header(cell)
            for cell in raw_sheet.iloc[row_idx].tolist()
            if pd.notnull(cell)
        }
        if "PACIENTE (NRO. DOCUMENTO)" in headers or (
            "DIAGNOSTICO" in headers and "ESPECIALIDAD" in headers
        ):
            return row_idx
    raise ValueError(
        "No se encontró la fila de encabezados del reporte de teleinterconsultas "
        "(se esperaba 'PACIENTE (NRO. DOCUMENTO)' o 'DIAGNÓSTICO' + 'ESPECIALIDAD')."
    )


def parse_age_text(age_text: object) -> tuple[int | None, int | None, int | None]:
    """Parsea textos como '53 años 1 mes 12 días' en (años, meses, días)."""
    text = _normalize_text_value(age_text)
    if not text:
        return None, None, None

    years_match = AGE_YEARS_RE.search(text)
    months_match = AGE_MONTHS_RE.search(text)
    days_match = AGE_DAYS_RE.search(text)

    if not any((years_match, months_match, days_match)):
        return None, None, None

    years = int(years_match.group(1)) if years_match else 0
    months = int(months_match.group(1)) if months_match else 0
    days = int(days_match.group(1)) if days_match else 0
    return years, months, days


def subtract_age(ref_date: date, years: int, months: int, days: int) -> date:
    """Resta años, meses y días calendario a una fecha de referencia."""
    total_months = ref_date.year * 12 + (ref_date.month - 1) - (years * 12 + months)
    target_year, target_month_zero = divmod(total_months, 12)
    target_month = target_month_zero + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    target_day = min(ref_date.day, last_day)
    return date(target_year, target_month, target_day) - timedelta(days=days)


def parse_diagnostics(raw_text: object) -> list[tuple[int, str, str | None, str | None]]:
    """Separa los diagnósticos multilínea en tuplas (orden, cod_cie10, descripcion, tipo)."""
    text = _normalize_text_value(raw_text)
    if not text:
        return []

    results: list[tuple[int, str, str | None, str | None]] = []
    orden = 0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        orden += 1
        match = DIAGNOSTIC_LINE_RE.match(line)
        if match:
            cod_cie10 = match.group(1).strip().upper()
            descripcion = match.group(2).strip() or None
            tipo = match.group(3).strip().lower() if match.group(3) else None
            results.append((orden, cod_cie10, descripcion, tipo))
        else:
            results.append((orden, "SIN_COD", line[:500], None))
    return results


def parse_residence(raw_text: object) -> tuple[str | None, str | None, str | None]:
    """Separa 'Departamento - Provincia - Distrito' en sus 3 componentes."""
    text = _normalize_text_value(raw_text)
    if not text:
        return None, None, None
    parts = [part.strip() or None for part in text.split(" - ", maxsplit=2)]
    while len(parts) < 3:
        parts.append(None)
    return parts[0], parts[1], parts[2]


def parse_boolean_si_no(raw_value: object) -> bool | None:
    """Convierte 'SÍ'/'SI'/'NO' a booleano compatible con SQL Server BIT."""
    text = _normalize_text_value(raw_value)
    if not text:
        return None
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    upper = normalized.strip().upper()
    if upper in {"SI", "S", "1", "TRUE"}:
        return True
    if upper in {"NO", "N", "0", "FALSE"}:
        return False
    return None


def _parse_datetime(value: object) -> datetime | None:
    if not pd.notnull(value):
        return None
    parsed = pd.to_datetime(value, errors="coerce", dayfirst=True)
    if pd.notnull(parsed):
        return parsed.to_pydatetime()
    return None


def build_teleinterconsultas_frames(
    raw_sheet: pd.DataFrame,
    reference_date: date | None = None,
    patient_enricher: PatientEnricher | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Transforma la hoja cruda del Excel en DataFrames de atenciones y diagnósticos."""
    export_dt = extract_export_datetime(raw_sheet)
    header_idx = find_header_row_index(raw_sheet)

    raw_headers = raw_sheet.iloc[header_idx].tolist()
    normalized_headers = [_normalize_header(h) for h in raw_headers]

    data_df = raw_sheet.iloc[header_idx + 1 :].copy()
    data_df.columns = normalized_headers
    data_df = data_df.dropna(how="all")

    ref_date = reference_date or (export_dt.date() if export_dt else date.today())

    header_map = {
        "N": "n",
        "N°": "n",
        "NO": "n",
        "TIPO DOC.": "tipo_doc",
        "PACIENTE (NRO. DOCUMENTO)": "nro_documento",
        "PACIENTE (APELLIDOS Y NOMBRES)": "apellidos_nombres",
        "PACIENTE (EDAD)": "edad_texto",
        "FECHA Y HORA DE SOLICITUD": "fecha_solicitud",
        "DIAGNOSTICO": "diagnosticos_raw",
        "ESPECIALIDAD": "especialidad",
        "RELATO MEDICO": "relato_medico",
        "FECHA Y HORA DE ATENCION": "fecha_atencion",
        "TIPO DE SERVICIO": "tipo_servicio",
        "RESIDENCIA": "residencia_raw",
        "TIPO DE ATENCION": "tipo_atencion",
        "IPRESS CONSULTORA": "ipress_consultora",
        "NUMERO FUA": "numero_fua",
        "EQUIPO BIOMEDICO": "usa_equipo_biomedico",
        "DETALLE DEL EQUIPO": "detalle_equipo",
    }

    renamed_cols = {}
    for col in data_df.columns:
        clean_col = col.replace("°", "").strip()
        if col in header_map:
            renamed_cols[col] = header_map[col]
        elif clean_col in header_map:
            renamed_cols[col] = header_map[clean_col]
    data_df = data_df.rename(columns=renamed_cols)

    atenciones_rows: list[dict[str, object]] = []
    diagnosticos_rows: list[dict[str, object]] = []
    auto_id = 0

    for excel_row_idx, row in data_df.iterrows():
        raw_n = row.get("n")
        if pd.notnull(raw_n):
            try:
                id_atencion = int(float(raw_n))
            except (TypeError, ValueError):
                auto_id += 1
                id_atencion = auto_id
        else:
            auto_id += 1
            id_atencion = auto_id

        edad_texto = _normalize_text_value(row.get("edad_texto"))
        edad_anios, edad_meses, edad_dias = parse_age_text(edad_texto)
        fecha_nacimiento = (
            subtract_age(ref_date, edad_anios, edad_meses or 0, edad_dias or 0)
            if edad_anios is not None
            else None
        )

        residencia_raw = _normalize_text_value(row.get("residencia_raw"))
        departamento, provincia, distrito = parse_residence(residencia_raw)

        fecha_solicitud = _parse_datetime(row.get("fecha_solicitud"))
        fecha_atencion = _parse_datetime(row.get("fecha_atencion"))
        tiempo_respuesta_horas = None
        if fecha_solicitud and fecha_atencion:
            diff_hours = (fecha_atencion - fecha_solicitud).total_seconds() / 3600.0
            tiempo_respuesta_horas = round(diff_hours, 2)

        periodo_dt = fecha_atencion or fecha_solicitud
        anio = periodo_dt.year if periodo_dt else None
        mes = periodo_dt.month if periodo_dt else None

        diagnosticos_raw = _normalize_text_value(row.get("diagnosticos_raw"))
        for orden, cod_cie10, descripcion, tipo_diagnostico in parse_diagnostics(diagnosticos_raw):
            diagnosticos_rows.append(
                {
                    "id_atencion": id_atencion,
                    "orden": orden,
                    "cod_cie10": cod_cie10,
                    "descripcion": descripcion,
                    "tipo_diagnostico": tipo_diagnostico,
                }
            )

        atenciones_rows.append(
            {
                "id_atencion": id_atencion,
                "fecha_exportacion": export_dt,
                "tipo_doc": _normalize_text_value(row.get("tipo_doc")),
                "nro_documento": _normalize_text_value(row.get("nro_documento")),
                "apellidos_nombres": _normalize_text_value(row.get("apellidos_nombres")),
                "sexo": None,
                "edad_texto": edad_texto,
                "edad_anios": edad_anios,
                "edad_meses": edad_meses,
                "edad_dias": edad_dias,
                "fecha_nacimiento": fecha_nacimiento,
                "residencia_raw": residencia_raw,
                "departamento": departamento,
                "provincia": provincia,
                "distrito": distrito,
                "fecha_solicitud": fecha_solicitud,
                "fecha_atencion": fecha_atencion,
                "tiempo_respuesta_horas": tiempo_respuesta_horas,
                "especialidad": _normalize_text_value(row.get("especialidad")),
                "tipo_servicio": _normalize_text_value(row.get("tipo_servicio")),
                "tipo_atencion": _normalize_text_value(row.get("tipo_atencion")),
                "ipress_consultora": _normalize_text_value(row.get("ipress_consultora")),
                "cod_renipress_consultante": None,
                "ipress_consultante": None,
                "numero_fua": _normalize_text_value(row.get("numero_fua")),
                "usa_equipo_biomedico": parse_boolean_si_no(row.get("usa_equipo_biomedico")),
                "detalle_equipo": _normalize_text_value(row.get("detalle_equipo")),
                "relato_medico": _normalize_text_value(row.get("relato_medico")),
                "diagnosticos_raw": diagnosticos_raw,
                "anio": anio,
                "mes": mes,
                "_fila_excel": int(excel_row_idx) + 1,
            }
        )

    atenciones_df = pd.DataFrame(
        atenciones_rows,
        columns=[*ATENCION_COLUMNS, "_fila_excel"],
        dtype=object,
    )
    diagnosticos_df = pd.DataFrame(
        diagnosticos_rows,
        columns=list(DIAGNOSTICO_COLUMNS),
        dtype=object,
    )

    if patient_enricher is not None and not atenciones_df.empty:
        atenciones_df = patient_enricher.enrich(atenciones_df)

    return atenciones_df, diagnosticos_df


def _build_insert_sql(table_name: str, columns: tuple[str, ...]) -> str:
    cols_sql = ", ".join(f"[{c}]" for c in columns)
    placeholders = ", ".join(["?"] * len(columns))
    return f"INSERT INTO {table_name} ({cols_sql}) VALUES ({placeholders})"


def _df_to_records(df: pd.DataFrame, columns: tuple[str, ...]) -> list[tuple[object, ...]]:
    return [
        tuple(None if pd.isna(row[col]) else row[col] for col in columns)
        for _, row in df.iterrows()
    ]


def main(
    argv: list[str] | None = None,
    patient_enricher: PatientEnricher | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description="Carga el reporte de teleinterconsultas (atenciones + diagnósticos) en SQL Server."
    )
    parser.add_argument(
        "--test-connection",
        action="store_true",
        help="Prueba la conexión con SQL Server y termina sin cargar datos.",
    )
    parser.add_argument(
        "--excel",
        help="Ruta al archivo Excel (sobrescribe EXCEL_PATH_TELEINTERCONSULTAS en .env).",
    )
    parser.add_argument(
        "--json",
        nargs="+",
        help=(
            "Una o más rutas, carpetas o patrones glob de archivos JSON para enriquecer datos "
            "(sobrescribe JSON_PATH_TELEINTERCONSULTAS en .env)."
        ),
    )
    parser.add_argument(
        "--no-json",
        action="store_true",
        help="Omite el enriquecimiento desde JSON aunque exista el archivo configurado.",
    )
    parser.add_argument(
        "--sheet",
        help="Nombre exacto de la hoja a leer (por defecto usa la primera hoja).",
    )
    parser.add_argument(
        "--no-truncate",
        action="store_true",
        help="Evita truncar las tablas antes de insertar (por defecto recarga todo desde cero).",
    )
    args = parser.parse_args(argv)

    if args.test_connection:
        try:
            test_connection()
        except Exception as error:
            print(f"[ERROR DE CONEXIÓN] No se pudo comprobar SQL Server: {error}")
            return 1
        print("[OK] Conexión a SQL Server comprobada correctamente (SELECT 1).")
        return 0

    excel_path_value = (
        args.excel
        or os.getenv("EXCEL_PATH_TELEINTERCONSULTAS")
        or DEFAULT_EXCEL_PATH
    )
    excel_path = Path(excel_path_value)
    if not excel_path.is_absolute():
        excel_path = PROJECT_DIR / excel_path

    print(f"Abriendo archivo: {excel_path}...")
    try:
        excel = pd.ExcelFile(excel_path, engine="openpyxl")
    except Exception as error:
        print(f"[ERROR CRÍTICO] No se pudo leer el archivo Excel: {error}")
        return 1

    sheet_name = args.sheet or excel.sheet_names[0]
    if sheet_name not in excel.sheet_names:
        print(
            f"[ERROR CRÍTICO] No se encontró la hoja '{sheet_name}'. "
            f"Hojas disponibles: {excel.sheet_names}"
        )
        return 1

    if patient_enricher is None and not args.no_json:
        env_json_path = os.getenv("JSON_PATH_TELEINTERCONSULTAS")
        explicit_json = bool(args.json or env_json_path)
        json_source: str | list[str] = (
            args.json
            if args.json
            else (env_json_path or DEFAULT_JSON_PATH)
        )

        try:
            json_files = resolve_json_files(json_source, base_dir=PROJECT_DIR)
        except FileNotFoundError as error:
            if explicit_json:
                print(f"[ERROR CRÍTICO] {error}")
                return 1
            print(
                f"[AVISO] No se encontraron archivos JSON de enriquecimiento ({json_source}); "
                "se continuará solo con los datos del Excel."
            )
            json_files = []
        except ValueError as error:
            print(f"[ERROR CRÍTICO] {error}")
            return 1

        if json_files:
            file_names = ", ".join(path.name for path in json_files)
            print(
                f"Cargando JSON de enriquecimiento ({len(json_files)} archivo(s)): "
                f"{file_names}..."
            )
            try:
                patient_enricher = JsonTeleinterconsultasEnricher(json_files)
            except Exception as error:
                print(f"[ERROR CRÍTICO] No se pudo leer el JSON ({file_names}): {error}")
                return 1

    try:
        raw_sheet = pd.read_excel(excel, sheet_name=sheet_name, header=None, dtype=object)
        atenciones_df, diagnosticos_df = build_teleinterconsultas_frames(
            raw_sheet,
            patient_enricher=patient_enricher,
        )
    except Exception as error:
        print(f"[ERROR CRÍTICO] Error al procesar la hoja '{sheet_name}': {error}")
        return 1

    if atenciones_df.empty:
        print("No hay registros válidos para procesar.")
        return 1

    table_atenciones = os.getenv("DB_TABLE_TELEINTERCONSULTAS") or DEFAULT_TABLE
    table_diagnosticos = os.getenv("DB_TABLE_TELEINTERCONSULTAS_DIAGNOSTICOS") or DEFAULT_DIAG_TABLE

    atenciones_records = _df_to_records(atenciones_df, ATENCION_COLUMNS)
    diagnosticos_records = _df_to_records(diagnosticos_df, DIAGNOSTICO_COLUMNS)

    print(f"Hoja procesada           : {sheet_name}")
    print(f"Atenciones a cargar      : {len(atenciones_records):,}")
    print(f"Diagnósticos a cargar    : {len(diagnosticos_records):,}")

    insert_atenciones_sql = _build_insert_sql(table_atenciones, ATENCION_COLUMNS)
    insert_diagnosticos_sql = _build_insert_sql(table_diagnosticos, DIAGNOSTICO_COLUMNS)

    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.fast_executemany = True
    except Exception as error:
        print(f"[ERROR DE CONEXIÓN] No se pudo conectar a SQL Server: {error}")
        return 1

    try:
        if not args.no_truncate:
            cursor.execute(f"TRUNCATE TABLE {table_diagnosticos}")
            cursor.execute(f"TRUNCATE TABLE {table_atenciones}")

        with tqdm(total=len(atenciones_records), desc="Insertando atenciones", unit="reg") as pbar:
            for start in range(0, len(atenciones_records), BATCH_SIZE):
                batch = atenciones_records[start : start + BATCH_SIZE]
                cursor.executemany(insert_atenciones_sql, batch)
                pbar.update(len(batch))

        if diagnosticos_records:
            with tqdm(
                total=len(diagnosticos_records),
                desc="Insertando diagnósticos",
                unit="reg",
            ) as pbar:
                for start in range(0, len(diagnosticos_records), BATCH_SIZE):
                    batch = diagnosticos_records[start : start + BATCH_SIZE]
                    cursor.executemany(insert_diagnosticos_sql, batch)
                    pbar.update(len(batch))

        conn.commit()
    except KeyboardInterrupt:
        conn.rollback()
        print("\n[INTERRUMPIDO] Carga detenida por el usuario. Se revirtió la transacción.")
        return 1
    except Exception as error:
        try:
            conn.rollback()
        except Exception as rollback_error:
            print(
                f"[ERROR CRÍTICO] Falló la carga ({error}) y falló el rollback ({rollback_error})."
            )
            return 1
        print(f"[ERROR CRÍTICO] Falló la carga y se revirtió la transacción: {error}")
        return 1
    finally:
        cursor.close()
        conn.close()

    print("\n" + "=" * 50)
    print("RESUMEN DE CARGA - TELEINTERCONSULTAS")
    print("=" * 50)
    print(f"Atenciones insertadas    : {len(atenciones_records):,}")
    print(f"Diagnósticos insertados  : {len(diagnosticos_records):,}")
    stats = getattr(patient_enricher, "last_stats", None)
    if stats is not None:
        if stats.source_files:
            print(
                f"Archivos JSON leídos     : {len(stats.source_files):,} "
                f"({', '.join(stats.source_files)})"
            )
        print(f"Registros JSON leídos    : {stats.json_records:,} ({stats.indexed_documents:,} docs únicos)")
        print(f"Atenciones enriquecidas  : {stats.matched_rows:,} / {stats.total_rows:,}")
        print(f"  - sexo actualizado     : {stats.sexo_updated:,}")
        print(f"  - fecha_nac. exacta    : {stats.fecha_nacimiento_updated:,}")
        print(f"  - IPRESS consultante   : {stats.renipress_updated:,}")
        if stats.unmatched_rows:
            print(f"Atenciones sin match JSON: {stats.unmatched_rows:,}")
        if stats.unknown_sexo_values:
            print(
                "[AVISO] Códigos de paciente_sexo desconocidos ignorados: "
                + ", ".join(stats.unknown_sexo_values)
            )
    print("=" * 50)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
