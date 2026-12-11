from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
import glob
import json
from pathlib import Path
import re

import pandas as pd

from carga import _normalize_text_value

SEXO_MAP: dict[str, str] = {
    "1": "M",
    "2": "F",
}
RENIPRESS_IPRESS_RE = re.compile(r"^(\d+)(?:\s+-\s+|\s+)(.+)$")


@dataclass(frozen=True)
class EnrichmentStats:
    json_records: int
    indexed_documents: int
    total_rows: int
    matched_rows: int
    sexo_updated: int
    fecha_nacimiento_updated: int
    renipress_updated: int
    renipress_exact_matches: int
    renipress_fallback_matches: int
    unmatched_rows: int
    unknown_sexo_values: tuple[str, ...] = ()
    source_files: tuple[str, ...] = ()


def extract_document_number(raw_value: object) -> str | None:
    """Extrae el número de documento después del primer espacio (ej. 'DNI 19677025' -> '19677025')."""
    text = _normalize_text_value(raw_value)
    if not text or " " not in text:
        return None
    _, number_part = text.split(" ", maxsplit=1)
    number = number_part.strip()
    return number or None


def map_paciente_sexo(raw_value: object) -> tuple[str | None, str | None]:
    """Mapea paciente_sexo ('1' -> 'M', '2' -> 'F').

    Devuelve (sexo_mapeado, valor_desconocido_o_None).
    """
    text = _normalize_text_value(raw_value)
    if not text:
        return None, None
    mapped = SEXO_MAP.get(text)
    if mapped is not None:
        return mapped, None
    return None, text


def parse_renipress_ipress(raw_value: object) -> tuple[str | None, str | None]:
    """Separa '00001659 CENTRO DE SALUD PROGRESO' en ('00001659', 'CENTRO DE SALUD PROGRESO').

    Normaliza espacios repetidos en el nombre y conserva ceros a la izquierda en el código.
    Si el texto no inicia con código numérico, devuelve (None, nombre_normalizado).
    """
    text = _normalize_text_value(raw_value)
    if not text:
        return None, None
    if text.isdigit():
        return text, None
    match = RENIPRESS_IPRESS_RE.match(text)
    if match:
        code = match.group(1)
        name = re.sub(r"\s+", " ", match.group(2).strip())
        return code, name or None
    return None, re.sub(r"\s+", " ", text)


def parse_json_birth_date(raw_value: object) -> date | None:
    """Parsea paciente_fecha_nacimiento ('YYYY-MM-DD') a datetime.date."""
    text = _normalize_text_value(raw_value)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        parsed = pd.to_datetime(text, errors="coerce")
        if pd.notnull(parsed):
            return parsed.date()
        return None


def _to_second_precision(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    if value is None or pd.isna(value):
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.notnull(parsed):
        return parsed.to_pydatetime().replace(microsecond=0)
    return None


def parse_json_solicitud_datetime(record: dict[str, object]) -> datetime | None:
    """Obtiene la fecha/hora de solicitud truncada al segundo para emparejar atenciones."""
    iso_value = _normalize_text_value(record.get("fecha_solicitud"))
    if iso_value:
        try:
            return datetime.fromisoformat(iso_value).replace(microsecond=0)
        except ValueError:
            pass

    formatted_value = _normalize_text_value(record.get("fecha_solicitud_formato"))
    if formatted_value:
        parsed = pd.to_datetime(formatted_value, errors="coerce", dayfirst=True)
        if pd.notnull(parsed):
            return parsed.to_pydatetime().replace(microsecond=0)

    return None


def _extract_records_from_payload(payload: object, source: Path) -> list[dict[str, object]]:
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        raw_list = payload["data"]
    elif isinstance(payload, list):
        raw_list = payload
    else:
        raise ValueError(
            f"El archivo JSON '{source}' debe contener una lista o un objeto con clave 'data'."
        )

    records: list[dict[str, object]] = []
    for item in raw_list:
        if isinstance(item, dict):
            records.append(item)
    return records


def _natural_sort_key(path: Path) -> tuple[tuple[int, int | str], ...]:
    parts = re.split(r"(\d+)", str(path).lower())
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
        if part
    )


def _split_source_specs(source: str | Path | Sequence[str | Path]) -> list[str]:
    raw_items: list[str | Path]
    if isinstance(source, (str, Path)):
        raw_items = [source]
    else:
        raw_items = list(source)

    specs: list[str] = []
    for item in raw_items:
        if isinstance(item, Path):
            text = str(item).strip()
            if text:
                specs.append(text)
            continue
        for token in str(item).split(","):
            cleaned = token.strip()
            if cleaned:
                specs.append(cleaned)
    return specs


def resolve_json_files(
    source: str | Path | Sequence[str | Path],
    base_dir: Path | None = None,
) -> list[Path]:
    """Resuelve uno o varios archivos JSON desde archivo, carpeta, glob o lista separada por comas."""
    specs = _split_source_specs(source)
    if not specs:
        raise ValueError("Debe especificar al menos una ruta o patrón JSON.")

    resolved_files: list[Path] = []
    seen_paths: set[Path] = set()

    def _append_unique(file_path: Path) -> None:
        key = file_path.resolve()
        if key not in seen_paths:
            seen_paths.add(key)
            resolved_files.append(file_path)

    for spec in specs:
        spec_path = Path(spec)
        if base_dir is not None and not spec_path.is_absolute():
            target_pattern = str(base_dir / spec)
            candidate = base_dir / spec_path
        else:
            target_pattern = spec
            candidate = spec_path

        if glob.has_magic(spec):
            matched = [
                Path(match)
                for match in glob.glob(target_pattern, recursive=True)
                if Path(match).is_file()
            ]
            if not matched:
                raise FileNotFoundError(
                    f"No se encontraron archivos JSON para el patrón: {target_pattern}"
                )
            for file_path in sorted(matched, key=_natural_sort_key):
                _append_unique(file_path)
            continue

        if not candidate.exists():
            raise FileNotFoundError(f"No se encontró el archivo o directorio JSON: {candidate}")

        if candidate.is_dir():
            json_files = sorted(
                (p for p in candidate.glob("*.json") if p.is_file()),
                key=_natural_sort_key,
            )
            if not json_files:
                raise ValueError(f"No se encontraron archivos .json en el directorio: {candidate}")
            for file_path in json_files:
                _append_unique(file_path)
            continue

        _append_unique(candidate)

    return resolved_files


def load_json_records(
    source: str | Path | Sequence[str | Path],
    base_dir: Path | None = None,
) -> list[dict[str, object]]:
    """Carga registros desde archivo(s) JSON, carpeta o patrón glob."""
    json_files = resolve_json_files(source, base_dir=base_dir)
    records: list[dict[str, object]] = []
    for file_path in json_files:
        with file_path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        records.extend(_extract_records_from_payload(payload, file_path))
    return records


class JsonTeleinterconsultasEnricher:
    """Enriquece atenciones de teleinterconsultas con campos provenientes del JSON.

    Cumple el protocolo ``PatientEnricher`` de ``cargar_teleinterconsultas``.
    """

    def __init__(
        self,
        json_path: str | Path | Sequence[str | Path] | None = None,
        records: list[dict[str, object]] | None = None,
        base_dir: Path | None = None,
    ) -> None:
        if records is None:
            if json_path is None:
                raise ValueError("Debe proporcionar 'json_path' o 'records'.")
            self.json_path: Path | None = (
                Path(json_path) if isinstance(json_path, (str, Path)) else None
            )
            resolved_files = resolve_json_files(json_path, base_dir=base_dir)
            self.source_files: tuple[Path, ...] = tuple(resolved_files)
            raw_records = load_json_records(resolved_files)
        else:
            self.json_path = Path(json_path) if isinstance(json_path, (str, Path)) else None
            self.source_files = ()
            raw_records = list(records)

        self._json_records_count = len(raw_records)
        self._patient_by_doc: dict[str, dict[str, object]] = {}
        self._ipress_by_attention: dict[tuple[str, datetime], tuple[str | None, str | None]] = {}
        self._unknown_sexo_values: set[str] = set()
        self.last_stats: EnrichmentStats | None = None

        self._build_indexes(raw_records)

    def _build_indexes(self, records: list[dict[str, object]]) -> None:
        def _sort_key(item: tuple[int, dict[str, object]]) -> tuple[datetime, int, int]:
            idx, rec = item
            sol_dt = parse_json_solicitud_datetime(rec) or datetime.min
            raw_id = rec.get("id")
            try:
                rec_id = int(raw_id) if raw_id is not None else 0
            except (TypeError, ValueError):
                rec_id = 0
            return sol_dt, rec_id, idx

        for _, record in sorted(enumerate(records), key=_sort_key):
            nro_doc = extract_document_number(record.get("paciente_numero_documento"))
            if not nro_doc:
                continue

            sexo, unknown_sexo = map_paciente_sexo(record.get("paciente_sexo"))
            if unknown_sexo is not None:
                self._unknown_sexo_values.add(unknown_sexo)

            fecha_nac = parse_json_birth_date(record.get("paciente_fecha_nacimiento"))
            cod_renipress, ipress_consultante = parse_renipress_ipress(
                record.get("renipress_ipress_consultante")
            )

            patient = self._patient_by_doc.setdefault(
                nro_doc,
                {
                    "sexo": None,
                    "fecha_nacimiento": None,
                    "cod_renipress_consultante": None,
                    "ipress_consultante": None,
                },
            )
            if sexo is not None:
                patient["sexo"] = sexo
            if fecha_nac is not None:
                patient["fecha_nacimiento"] = fecha_nac
            if cod_renipress is not None or ipress_consultante is not None:
                patient["cod_renipress_consultante"] = cod_renipress
                patient["ipress_consultante"] = ipress_consultante

            sol_dt = parse_json_solicitud_datetime(record)
            if sol_dt is not None and (cod_renipress is not None or ipress_consultante is not None):
                self._ipress_by_attention[(nro_doc, sol_dt)] = (cod_renipress, ipress_consultante)

    def enrich(self, df: pd.DataFrame) -> pd.DataFrame:
        result = df.copy()
        if "cod_renipress_consultante" not in result.columns:
            result["cod_renipress_consultante"] = None
        if "ipress_consultante" not in result.columns:
            result["ipress_consultante"] = None

        matched_rows = 0
        sexo_updated = 0
        fecha_nacimiento_updated = 0
        renipress_updated = 0
        renipress_exact_matches = 0
        renipress_fallback_matches = 0
        unmatched_rows = 0

        for row_idx in result.index:
            nro_doc = _normalize_text_value(result.at[row_idx, "nro_documento"])
            patient = self._patient_by_doc.get(nro_doc) if nro_doc else None
            if patient is None:
                unmatched_rows += 1
                continue

            matched_rows += 1

            if patient["sexo"] is not None:
                result.at[row_idx, "sexo"] = patient["sexo"]
                sexo_updated += 1

            if patient["fecha_nacimiento"] is not None:
                result.at[row_idx, "fecha_nacimiento"] = patient["fecha_nacimiento"]
                fecha_nacimiento_updated += 1

            sol_dt = (
                _to_second_precision(result.at[row_idx, "fecha_solicitud"])
                if "fecha_solicitud" in result.columns
                else None
            )
            exact_ipress = (
                self._ipress_by_attention.get((nro_doc, sol_dt))
                if sol_dt is not None
                else None
            )
            if exact_ipress is not None:
                cod_renipress, ipress_consultante = exact_ipress
                result.at[row_idx, "cod_renipress_consultante"] = cod_renipress
                result.at[row_idx, "ipress_consultante"] = ipress_consultante
                renipress_updated += 1
                renipress_exact_matches += 1
            elif (
                patient["cod_renipress_consultante"] is not None
                or patient["ipress_consultante"] is not None
            ):
                result.at[row_idx, "cod_renipress_consultante"] = patient[
                    "cod_renipress_consultante"
                ]
                result.at[row_idx, "ipress_consultante"] = patient["ipress_consultante"]
                renipress_updated += 1
                renipress_fallback_matches += 1

        self.last_stats = EnrichmentStats(
            json_records=self._json_records_count,
            indexed_documents=len(self._patient_by_doc),
            total_rows=len(result),
            matched_rows=matched_rows,
            sexo_updated=sexo_updated,
            fecha_nacimiento_updated=fecha_nacimiento_updated,
            renipress_updated=renipress_updated,
            renipress_exact_matches=renipress_exact_matches,
            renipress_fallback_matches=renipress_fallback_matches,
            unmatched_rows=unmatched_rows,
            unknown_sexo_values=tuple(sorted(self._unknown_sexo_values)),
            source_files=tuple(path.name for path in self.source_files),
        )
        return result
