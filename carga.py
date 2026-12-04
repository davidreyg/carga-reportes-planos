import argparse
import os
import re
import unicodedata
import warnings
from math import isfinite
from numbers import Integral, Real
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from tqdm import tqdm

from configuraciones import DatasetConfig, EMERGENCIAS

# Ignorar advertencias menores de formato de openpyxl
warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

# ==========================================
# CONFIGURACIÓN DE CONEXIÓN Y ARCHIVO
# ==========================================
PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")

DB_CONFIG = {
    "driver": os.getenv("DB_DRIVER", "ODBC Driver 18 for SQL Server"),
    "server": os.getenv("DB_SERVER", ""),
    "database": os.getenv("DB_DATABASE", ""),
    "username": os.getenv("DB_USERNAME", ""),
    "password": os.getenv("DB_PASSWORD", ""),
    "table": os.getenv("DB_TABLE", "dbo.emergencias"),
}
BATCH_SIZE = 1000  # Tamaño de lote óptimo para SQL Server 2016
SQL_INT_MIN = -(2**31)
SQL_INT_MAX = 2**31 - 1
MONTHS = {
    "ENERO": 1,
    "FEBRERO": 2,
    "MARZO": 3,
    "ABRIL": 4,
    "MAYO": 5,
    "JUNIO": 6,
    "JULIO": 7,
    "AGOSTO": 8,
    "SETIEMBRE": 9,
    "SEPTIEMBRE": 9,
    "OCTUBRE": 10,
    "NOVIEMBRE": 11,
    "DICIEMBRE": 12,
}


def _normalize_text_value(value: object) -> str | None:
    """Convierte valores de Excel a texto sin añadir .0 a códigos enteros."""
    if not pd.notnull(value):
        return None
    if isinstance(value, Integral):
        return str(value)
    if isinstance(value, Real) and isfinite(value) and float(value).is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


def get_connection():
    """Crea conexión optimizada para SQL Server 2016."""
    import pyodbc

    required_config = ("server", "database", "username", "password")
    missing_config = [key for key in required_config if not DB_CONFIG[key]]
    if missing_config:
        missing = ", ".join(f"DB_{key.upper()}" for key in missing_config)
        raise ValueError(f"Falta configurar en .env: {missing}")

    conn_str = (
        f"DRIVER={{{DB_CONFIG['driver']}}};"
        f"SERVER={DB_CONFIG['server']};"
        f"DATABASE={DB_CONFIG['database']};"
        f"UID={DB_CONFIG['username']};"
        f"PWD={DB_CONFIG['password']};"
        "TrustServerCertificate=yes;"
        "MARS_Connection=no;"
    )
    conn = pyodbc.connect(conn_str, autocommit=False)
    return conn


def test_connection() -> None:
    """Comprueba la conexión y una consulta simple en SQL Server."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT 1")
            result = cursor.fetchone()
            if result is None or result[0] != 1:
                raise RuntimeError("SQL Server no devolvió el resultado esperado para SELECT 1.")
        finally:
            cursor.close()
    finally:
        conn.close()


def select_sheets(
    available_sheets: list[str],
    requested_sheets: list[str] | None,
) -> list[str]:
    """Valida las hojas solicitadas y devuelve todas si no se especifica selección."""
    if requested_sheets is None:
        return list(available_sheets)
    if not requested_sheets:
        raise ValueError("Debe seleccionar al menos una hoja.")

    missing_sheets = [sheet for sheet in requested_sheets if sheet not in available_sheets]
    if missing_sheets:
        raise ValueError(
            f"No se encontraron las hojas solicitadas: {missing_sheets}. "
            f"Hojas disponibles: {available_sheets}"
        )
    return list(dict.fromkeys(requested_sheets))


def get_month_from_sheet(sheet_name: str) -> int:
    """Obtiene el número de mes del prefijo en español del nombre de la hoja."""
    normalized_name = unicodedata.normalize("NFKD", sheet_name)
    normalized_name = normalized_name.encode("ascii", "ignore").decode("ascii").upper().strip()
    match = re.match(r"^([A-Z]+)(?:\s|[-_/]|$)", normalized_name)
    month_name = match.group(1) if match else ""
    if month_name not in MONTHS:
        raise ValueError(
            f"No se pudo determinar el mes de la hoja '{sheet_name}'. "
            "El nombre debe comenzar con un mes en español."
        )
    return MONTHS[month_name]


def resolve_year(
    year_arg: int | None,
    env_year: str | None,
    input_fn=input,
) -> int:
    """Resuelve el año priorizando argumento CLI, variable de entorno y prompt."""
    value = year_arg if year_arg is not None else env_year
    if value is None or value == "":
        value = input_fn("Ingrese el año de carga: ")

    try:
        year = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"El año '{value}' no es válido; indique un año entero.") from error
    if not 1 <= year <= 9999:
        raise ValueError("El año debe estar entre 1 y 9999.")
    return year


def clean_dataframe(
    df: pd.DataFrame,
    sheet_name: str,
    year: int,
    month: int,
    dataset: DatasetConfig = EMERGENCIAS,
) -> pd.DataFrame:
    """Normaliza encabezados, alinea columnas al DDL y limpia tipos de datos."""
    # Normalizar nombres de columna del Excel a minúsculas y sin espacios
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]

    # Asegurar que existan todas las columnas de la tabla en el orden exacto
    for col in dataset.columns:
        if col not in df.columns:
            df[col] = None
    df = df[list(dataset.columns)].copy()

    # Eliminar filas completamente vacías
    df = df.dropna(how="all")

    # Los metadatos de la hoja prevalecen sobre cualquier valor del Excel
    df["_fila_excel"] = df.index + 2
    df["anio"] = year
    df["mes"] = month

    # Limpieza de enteros (convierte errores/textos inválidos a None/NULL)
    for col in dataset.int_columns:
        values = pd.to_numeric(df[col], errors="coerce")
        df[col] = pd.Series(
            [int(value) if pd.notnull(value) else None for value in values],
            index=df.index,
            dtype=object,
        )

    # Limpieza de flotantes
    for col in dataset.float_columns:
        values = pd.to_numeric(df[col], errors="coerce")
        df[col] = pd.Series(
            [float(value) if pd.notnull(value) else None for value in values],
            index=df.index,
            dtype=object,
        )

    # Limpieza de fechas (compatible con datetime2)
    for col in dataset.date_columns:
        values = pd.to_datetime(df[col], errors="coerce", dayfirst=True)
        df[col] = pd.Series(
            [value.to_pydatetime() if pd.notnull(value) else None for value in values],
            index=df.index,
            dtype=object,
        )

    # Limpieza de textos (nvarchar): convertir NaN/NaT a None real para SQL
    typed_columns = (
        set(dataset.int_columns) | set(dataset.float_columns) | set(dataset.date_columns)
    )
    str_cols = [col for col in dataset.columns if col not in typed_columns]
    for col in str_cols:
        df[col] = pd.Series(
            [_normalize_text_value(value) for value in df[col]],
            index=df.index,
            dtype=object,
        )

    # Metadata auxiliar para auditoría de errores (no se inserta en SQL)
    df["_sheet_origen"] = sheet_name
    return df


def main(
    argv: list[str] | None = None,
    dataset: DatasetConfig = EMERGENCIAS,
) -> int:
    parser = argparse.ArgumentParser(
        description=f"Carga hojas de {dataset.name} desde Excel en SQL Server."
    )
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument(
        "--test-connection",
        action="store_true",
        help="Prueba la conexión con SQL Server y termina sin cargar datos.",
    )
    operation.add_argument(
        "--sheets",
        nargs="+",
        metavar="HOJA",
        help="Nombres exactos de las hojas a cargar; se pueden indicar varias.",
    )
    parser.add_argument(
        "--year",
        type=int,
        help="Año de carga (sobrescribe ANIO definido en .env).",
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

    try:
        year = resolve_year(args.year, os.getenv("ANIO"))
    except ValueError as error:
        parser.error(str(error))

    excel_path_value = os.getenv(dataset.excel_env_var)
    if not excel_path_value and dataset.legacy_excel_env_var:
        excel_path_value = os.getenv(dataset.legacy_excel_env_var)
    excel_path = Path(excel_path_value or dataset.default_excel_path)
    if not excel_path.is_absolute():
        excel_path = PROJECT_DIR / excel_path

    print(f"Año de carga: {year}")
    print(f"Abriendo archivo: {excel_path}...")
    try:
        excel = pd.ExcelFile(excel_path, engine="openpyxl")
    except Exception as e:
        print(f"[ERROR CRÍTICO] No se pudo leer el archivo Excel: {e}")
        return 1

    print(f"Hojas detectadas ({len(excel.sheet_names)}): {excel.sheet_names}")

    try:
        selected_sheets = select_sheets(excel.sheet_names, args.sheets)
        month_by_sheet = {
            sheet: get_month_from_sheet(sheet)
            for sheet in selected_sheets
        }
    except ValueError as error:
        print(f"[ERROR CRÍTICO] {error}")
        return 1

    print(f"Hojas a procesar ({len(selected_sheets)}): {selected_sheets}")

    # 1. Leer y consolidar hojas en memoria
    frames = []
    for sheet in selected_sheets:
        try:
            raw_df = pd.read_excel(excel, sheet_name=sheet, dtype=object)
            if raw_df.empty:
                print(f"  - Hoja '{sheet}' vacía, omitida.")
                continue
            cleaned = clean_dataframe(raw_df, sheet, year, month_by_sheet[sheet], dataset)
            frames.append(cleaned)
            print(f"  - Hoja '{sheet}' preparada: {len(cleaned)} filas.")
        except Exception as e:
            print(f"  [ADVERTENCIA] Error al leer hoja '{sheet}': {e}")

    if not frames:
        print("No hay registros válidos para procesar.")
        return 1

    full_df = pd.concat(frames, ignore_index=True)
    total_rows = len(full_df)
    print(f"\nTotal de registros a insertar: {total_rows:,}\n")

    # 2. Preparar sentencia SQL parametrizada
    cols_sql = ", ".join(f"[{c}]" for c in dataset.columns)
    placeholders = ", ".join(["?"] * len(dataset.columns))
    table = os.getenv(dataset.table_env_var) or (
        DB_CONFIG["table"] if dataset is EMERGENCIAS else dataset.default_table
    )
    insert_sql = f"INSERT INTO {table} ({cols_sql}) VALUES ({placeholders})"

    # Convertir registros a lista de tuplas (solo columnas del DDL)
    records = []
    source_indices = []
    registros_error = []
    for source_index, row in full_df.iterrows():
        out_of_range_column = next(
            (
                column
                for column in dataset.int_columns
                if row[column] is not None
                and not SQL_INT_MIN <= row[column] <= SQL_INT_MAX
            ),
            None,
        )
        if out_of_range_column is not None:
            row_error = row.to_dict()
            row_error["_motivo_error"] = (
                f"Columna '{out_of_range_column}' fuera del rango SQL Server int "
                f"({SQL_INT_MIN} a {SQL_INT_MAX})."
            )
            registros_error.append(row_error)
            continue

        records.append(tuple(row[column] for column in dataset.columns))
        source_indices.append(source_index)

    insertados = 0
    fallidos = len(registros_error)

    if records:
        try:
            import pyodbc

            conn = get_connection()
            cursor = conn.cursor()
            # OPTIMIZACIÓN CLAVE PARA SQL SERVER 2016:
            # Envía el lote en una sola llamada TDS en lugar de 1 roundtrip por fila
            cursor.fast_executemany = True
        except Exception as e:
            print(f"[ERROR DE CONEXIÓN] No se pudo conectar a SQL Server: {e}")
            return 1

        # 3. Inserción por lotes con barra de progreso y aislamiento de errores
        interrupted = False
        try:
            with tqdm(total=total_rows, desc="Insertando en SQL Server", unit="reg") as pbar:
                pbar.update(fallidos)
                for start in range(0, len(records), BATCH_SIZE):
                    end = min(start + BATCH_SIZE, len(records))
                    batch = records[start:end]

                    try:
                        # Intento rápido por lote completo
                        cursor.executemany(insert_sql, batch)
                        conn.commit()
                        insertados += len(batch)
                    except pyodbc.Error as batch_error:
                        # Si el lote falla, revertirlo antes de aislar filas defectuosas.
                        try:
                            conn.rollback()
                        except pyodbc.Error as rollback_error:
                            print(
                                "\n[ERROR CRÍTICO] Falló el lote y no se pudo revertir "
                                f"la transacción. Error del lote: {batch_error}; "
                                f"error de rollback: {rollback_error}"
                            )
                            return 1

                        cursor.fast_executemany = False
                        for idx_offset, row_tuple in enumerate(batch):
                            try:
                                cursor.execute(insert_sql, row_tuple)
                                conn.commit()
                                insertados += 1
                            except Exception as row_err:
                                try:
                                    conn.rollback()
                                except pyodbc.Error as rollback_error:
                                    print(
                                        "\n[ERROR CRÍTICO] Falló una fila y no se pudo "
                                        f"revertir la transacción. Error de fila: "
                                        f"{row_err}; error de rollback: {rollback_error}"
                                    )
                                    return 1
                                fallidos += 1
                                fila_orig = full_df.iloc[
                                    source_indices[start + idx_offset]
                                ].to_dict()
                                fila_orig["_motivo_error"] = str(row_err)
                                registros_error.append(fila_orig)
                        cursor.fast_executemany = True

                    pbar.update(len(batch))

        except KeyboardInterrupt:
            conn.rollback()
            interrupted = True
            print("\n[INTERRUMPIDO] Carga detenida por el usuario.")
        finally:
            cursor.close()
            conn.close()
    else:
        interrupted = False

    # 4. Reporte final y exportación de errores si existen
    print("\n" + "=" * 50)
    print("RESUMEN DE CARGA")
    print("=" * 50)
    print(f"Total procesados : {total_rows:,}")
    print(f"Insertados OK    : {insertados:,}")
    print(f"Fallidos         : {fallidos:,}")
    print("=" * 50)

    if registros_error:
        print("\nDETALLE DE REGISTROS FALLIDOS")
        for registro in registros_error:
            motivo = " ".join(str(registro["_motivo_error"]).split())
            print(
                f"[ERROR] Hoja '{registro['_sheet_origen']}', "
                f"fila Excel {registro['_fila_excel']}: {motivo}"
            )

        error_file = Path(os.getenv("ERROR_FILE", "errores_carga.csv"))
        error_file.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(registros_error).to_csv(error_file, index=False, encoding="utf-8-sig")
        print(f"Se exportó el detalle de las filas fallidas en: {error_file}")

    return 1 if interrupted or fallidos else 0


if __name__ == "__main__":
    raise SystemExit(main())