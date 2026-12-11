from contextlib import redirect_stdout
from datetime import date, datetime
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import pandas as pd

from cargar_teleinterconsultas import (
    ATENCION_COLUMNS,
    build_teleinterconsultas_frames,
    extract_export_datetime,
    main,
    parse_age_text,
    parse_boolean_si_no,
    parse_diagnostics,
    parse_residence,
    subtract_age,
)
from enriquecedor_teleinterconsultas import (
    JsonTeleinterconsultasEnricher,
    extract_document_number,
    map_paciente_sexo,
    parse_json_birth_date,
    parse_renipress_ipress,
    resolve_json_files,
)


def _sample_raw_sheet() -> pd.DataFrame:
    headers = [
        "N°",
        "TIPO DOC.",
        "PACIENTE (NRO. DOCUMENTO)",
        "PACIENTE (APELLIDOS Y NOMBRES)",
        "PACIENTE (EDAD)",
        "FECHA Y HORA DE SOLICITUD",
        "DIAGNÓSTICO",
        "ESPECIALIDAD",
        "RELATO MÉDICO",
        "FECHA Y HORA DE ATENCION",
        "TIPO DE SERVICIO",
        "RESIDENCIA",
        "TIPO DE ATENCIÓN",
        "IPRESS CONSULTORA",
        "NUMERO FUA",
        "EQUIPO BIOMÉDICO",
        "DETALLE DEL EQUIPO",
    ]
    rows = [
        ["MINISTERIO DE SALUD"] + [None] * 16,
        ["SOLICITUDES DE TELEINTERCONSULTA ATENDIDAS - EXPORTADO 10/12/2026 10:25"] + [None] * 16,
        ["FECHA INICIO: 01/01/2026 FECHA FINAL: 10/12/2026"] + [None] * 16,
        headers,
        [
            1,
            "DNI",
            "00220494",
            "ESPINOSA COLLAZOS, ANABELA",
            "62 años 1 mes 11 días",
            "25/03/2026 07:00:54",
            "I10.X - Hipertension esencial [repetido]",
            "CARDIOLOGÍA",
            "PACIENTE CON HIPERTENSION",
            "26/03/2026 10:18:43",
            "Teleinterconsulta",
            "Lima - Lima - Ate",
            "Asíncrona (Tiempo Diferido)",
            "HOSPITAL DE HUAYCAN",
            "00005883-26-10000033",
            "SÍ",
            "EKG",
        ],
        [
            2,
            "DNI",
            "19677025",
            "GARCIA LAVADO, MARCELA",
            "59 años 24 días",
            "01/12/2026 16:07:06",
            "R10.1 - Dolor abdominal localizado en parte superior [presuntivo]\n"
            "A97.1 - Dengue con seniales de alarma [presuntivo]",
            "INFECTOLOGIA",
            "DENGUE EN OBSERVACION",
            "02/12/2026 15:52:56",
            "Teleinterconsulta",
            "Áncash - Santa - Chimbote",
            "Síncrona (Tiempo Real)",
            "HOSPITAL DE HUAYCAN",
            None,
            "NO",
            None,
        ],
    ]
    return pd.DataFrame(rows)


class TeleinterconsultasParsingTests(unittest.TestCase):
    def test_parses_age_string_variants(self):
        self.assertEqual(parse_age_text("53 años 1 mes 12 días"), (53, 1, 12))
        self.assertEqual(parse_age_text("42 años 7 días"), (42, 0, 7))
        self.assertEqual(parse_age_text("56 años 2 meses"), (56, 2, 0))
        self.assertEqual(parse_age_text("21 años"), (21, 0, 0))
        self.assertEqual(parse_age_text("11 meses 1 día"), (0, 11, 1))
        self.assertEqual(parse_age_text(None), (None, None, None))
        self.assertEqual(parse_age_text("sin dato"), (None, None, None))

    def test_subtracts_age_from_reference_date(self):
        self.assertEqual(subtract_age(date(2026, 12, 10), 53, 1, 12), date(1973, 10, 29))
        self.assertEqual(subtract_age(date(2026, 12, 10), 21, 0, 0), date(2005, 12, 10))
        # Clamp end-of-month safely (31 marzo - 1 mes = 28 febrero)
        self.assertEqual(subtract_age(date(2026, 3, 31), 0, 1, 0), date(2026, 2, 28))

    def test_parses_single_and_multiple_diagnostics(self):
        raw = (
            "I10.X - Hipertension esencial [repetido] \n"
            "E1191 - DIABETES TIPO MODY [definitivo]\n"
            "A97.1 - Dengue con seniales de alarma [presuntivo]"
        )
        self.assertEqual(
            parse_diagnostics(raw),
            [
                (1, "I10.X", "Hipertension esencial", "repetido"),
                (2, "E1191", "DIABETES TIPO MODY", "definitivo"),
                (3, "A97.1", "Dengue con seniales de alarma", "presuntivo"),
            ],
        )
        self.assertEqual(parse_diagnostics(None), [])

    def test_parses_residence_and_boolean(self):
        self.assertEqual(
            parse_residence("La Libertad - Santiago de Chuco - Santa Cruz de Chuca"),
            ("La Libertad", "Santiago de Chuco", "Santa Cruz de Chuca"),
        )
        self.assertEqual(parse_residence(None), (None, None, None))
        self.assertIs(parse_boolean_si_no("SÍ"), True)
        self.assertIs(parse_boolean_si_no("NO"), False)
        self.assertIsNone(parse_boolean_si_no(None))

    def test_extracts_export_datetime_from_metadata_rows(self):
        dt = extract_export_datetime(_sample_raw_sheet())
        self.assertEqual(dt, datetime(2026, 12, 10, 10, 25))


class TeleinterconsultasBuildFramesTests(unittest.TestCase):
    def test_builds_header_and_detail_frames(self):
        atenciones_df, diagnosticos_df = build_teleinterconsultas_frames(_sample_raw_sheet())

        self.assertEqual(len(atenciones_df), 2)
        self.assertEqual(len(diagnosticos_df), 3)

        first = atenciones_df.iloc[0]
        self.assertEqual(first["id_atencion"], 1)
        self.assertEqual(first["nro_documento"], "00220494")
        self.assertEqual(first["edad_anios"], 62)
        self.assertEqual(first["edad_meses"], 1)
        self.assertEqual(first["edad_dias"], 11)
        self.assertEqual(first["fecha_nacimiento"], date(1964, 10, 30))
        self.assertEqual(first["departamento"], "Lima")
        self.assertEqual(first["provincia"], "Lima")
        self.assertEqual(first["distrito"], "Ate")
        self.assertIs(first["usa_equipo_biomedico"], True)
        self.assertEqual(first["anio"], 2026)
        self.assertEqual(first["mes"], 3)
        self.assertIsNone(first["sexo"])

        second = atenciones_df.iloc[1]
        self.assertEqual(second["id_atencion"], 2)
        self.assertEqual(second["edad_anios"], 59)
        self.assertEqual(second["edad_meses"], 0)
        self.assertEqual(second["edad_dias"], 24)
        self.assertIs(second["usa_equipo_biomedico"], False)
        self.assertIsNone(second["numero_fua"])

        dengue_diag = diagnosticos_df.iloc[2]
        self.assertEqual(dengue_diag["id_atencion"], 2)
        self.assertEqual(dengue_diag["orden"], 2)
        self.assertEqual(dengue_diag["cod_cie10"], "A97.1")
        self.assertEqual(dengue_diag["tipo_diagnostico"], "presuntivo")

    def test_supports_optional_future_patient_enricher_hook(self):
        class FakeEnricher:
            def enrich(self, df: pd.DataFrame) -> pd.DataFrame:
                df = df.copy()
                df["sexo"] = "FEMENINO"
                return df

        atenciones_df, _ = build_teleinterconsultas_frames(
            _sample_raw_sheet(),
            patient_enricher=FakeEnricher(),
        )
        self.assertEqual(atenciones_df["sexo"].tolist(), ["FEMENINO", "FEMENINO"])


class TeleinterconsultasMainTests(unittest.TestCase):
    def test_truncates_both_tables_and_inserts_in_transaction(self):
        excel = types.SimpleNamespace(sheet_names=["Sheet"])
        connection = unittest.mock.Mock()
        cursor = connection.cursor.return_value
        output = StringIO()

        with (
            patch("cargar_teleinterconsultas.pd.ExcelFile", return_value=excel),
            patch("cargar_teleinterconsultas.pd.read_excel", return_value=_sample_raw_sheet()),
            patch("cargar_teleinterconsultas.get_connection", return_value=connection),
            redirect_stdout(output),
        ):
            exit_code = main(["--no-json"])

        self.assertEqual(exit_code, 0)
        executed_sql = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertEqual(
            executed_sql,
            [
                "TRUNCATE TABLE dbo.teleinterconsultas_diagnosticos",
                "TRUNCATE TABLE dbo.teleinterconsultas",
            ],
        )
        self.assertEqual(cursor.executemany.call_count, 2)
        atenciones_batch = cursor.executemany.call_args_list[0].args[1]
        diagnosticos_batch = cursor.executemany.call_args_list[1].args[1]
        self.assertEqual(len(atenciones_batch), 2)
        self.assertEqual(len(diagnosticos_batch), 3)
        connection.commit.assert_called_once()
        connection.close.assert_called_once()

    @patch("cargar_teleinterconsultas.test_connection")
    def test_cli_test_connection(self, test_connection_mock):
        output = StringIO()
        with redirect_stdout(output):
            exit_code = main(["--test-connection"])

        self.assertEqual(exit_code, 0)
        test_connection_mock.assert_called_once()

    def test_cli_enriches_from_explicit_json_file(self):
        excel = types.SimpleNamespace(sheet_names=["Sheet"])
        connection = unittest.mock.Mock()
        cursor = connection.cursor.return_value
        output = StringIO()

        payload = {
            "draw": 1,
            "recordsTotal": 1,
            "data": [
                {
                    "id": 145453,
                    "paciente_numero_documento": "DNI 19677025",
                    "paciente_sexo": "2",
                    "paciente_fecha_nacimiento": "1967-11-16",
                    "fecha_solicitud": "2026-12-01T16:07:06.032",
                    "renipress_ipress_consultante": "00001659 CENTRO DE SALUD PROGRESO",
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp_dir:
            json_file = Path(tmp_dir) / "teleinterconsultas.json"
            json_file.write_text(json.dumps(payload), encoding="utf-8")

            with (
                patch("cargar_teleinterconsultas.pd.ExcelFile", return_value=excel),
                patch("cargar_teleinterconsultas.pd.read_excel", return_value=_sample_raw_sheet()),
                patch("cargar_teleinterconsultas.get_connection", return_value=connection),
                redirect_stdout(output),
            ):
                exit_code = main(["--json", str(json_file)])

        self.assertEqual(exit_code, 0)
        atenciones_batch = cursor.executemany.call_args_list[0].args[1]
        col_idx = {col: idx for idx, col in enumerate(ATENCION_COLUMNS)}
        second_record = atenciones_batch[1]
        self.assertEqual(second_record[col_idx["nro_documento"]], "19677025")
        self.assertEqual(second_record[col_idx["sexo"]], "F")
        self.assertEqual(second_record[col_idx["fecha_nacimiento"]], date(1967, 11, 16))
        self.assertEqual(
            second_record[col_idx["cod_renipress_consultante"]],
            "00001659",
        )
        self.assertEqual(
            second_record[col_idx["ipress_consultante"]],
            "CENTRO DE SALUD PROGRESO",
        )
        self.assertIn("Atenciones enriquecidas  : 1 / 2", output.getvalue())

    def test_cli_returns_error_when_explicit_json_missing(self):
        excel = types.SimpleNamespace(sheet_names=["Sheet"])
        output = StringIO()

        with (
            patch("cargar_teleinterconsultas.pd.ExcelFile", return_value=excel),
            redirect_stdout(output),
        ):
            exit_code = main(["--json", "/tmp/no_existe_teleinterconsultas_xyz.json"])

        self.assertEqual(exit_code, 1)
        self.assertIn("No se encontró el archivo o directorio JSON", output.getvalue())

    def test_cli_enriches_from_multiple_json_files_and_glob(self):
        excel = types.SimpleNamespace(sheet_names=["Sheet"])
        connection = unittest.mock.Mock()
        cursor = connection.cursor.return_value
        output = StringIO()

        payload_1 = {
            "data": [
                {
                    "id": 100,
                    "paciente_numero_documento": "DNI 00220494",
                    "paciente_sexo": "2",
                    "paciente_fecha_nacimiento": "1964-10-30",
                    "fecha_solicitud": "2026-03-25T07:00:54.000",
                    "renipress_ipress_consultante": "00001111 IPRESS UNO",
                }
            ]
        }
        payload_2 = {
            "data": [
                {
                    "id": 200,
                    "paciente_numero_documento": "DNI 19677025",
                    "paciente_sexo": "2",
                    "paciente_fecha_nacimiento": "1967-11-16",
                    "fecha_solicitud": "2026-12-01T16:07:06.032",
                    "renipress_ipress_consultante": "00002222 IPRESS DOS",
                }
            ]
        }

        with tempfile.TemporaryDirectory() as tmp_dir:
            dir_path = Path(tmp_dir)
            file_1 = dir_path / "Teleatiendo_1.json"
            file_2 = dir_path / "Teleatiendo_2.json"
            file_1.write_text(json.dumps(payload_1), encoding="utf-8")
            file_2.write_text(json.dumps(payload_2), encoding="utf-8")

            with (
                patch("cargar_teleinterconsultas.pd.ExcelFile", return_value=excel),
                patch("cargar_teleinterconsultas.pd.read_excel", return_value=_sample_raw_sheet()),
                patch("cargar_teleinterconsultas.get_connection", return_value=connection),
                redirect_stdout(output),
            ):
                exit_code = main(["--json", str(file_1), str(file_2)])

        self.assertEqual(exit_code, 0)
        atenciones_batch = cursor.executemany.call_args_list[0].args[1]
        col_idx = {col: idx for idx, col in enumerate(ATENCION_COLUMNS)}
        self.assertEqual(
            atenciones_batch[0][col_idx["cod_renipress_consultante"]],
            "00001111",
        )
        self.assertEqual(
            atenciones_batch[0][col_idx["ipress_consultante"]],
            "IPRESS UNO",
        )
        self.assertEqual(
            atenciones_batch[1][col_idx["cod_renipress_consultante"]],
            "00002222",
        )
        self.assertEqual(
            atenciones_batch[1][col_idx["ipress_consultante"]],
            "IPRESS DOS",
        )
        self.assertIn("Archivos JSON leídos     : 2 (Teleatiendo_1.json, Teleatiendo_2.json)", output.getvalue())
        self.assertIn("Atenciones enriquecidas  : 2 / 2", output.getvalue())

    def test_cli_enriches_from_comma_separated_env_var(self):
        excel = types.SimpleNamespace(sheet_names=["Sheet"])
        connection = unittest.mock.Mock()
        output = StringIO()

        with tempfile.TemporaryDirectory() as tmp_dir:
            dir_path = Path(tmp_dir)
            file_1 = dir_path / "Teleatiendo_1.json"
            file_2 = dir_path / "Teleatiendo_2.json"
            file_1.write_text(
                json.dumps(
                    {
                        "data": [
                            {
                                "id": 100,
                                "paciente_numero_documento": "DNI 00220494",
                                "paciente_sexo": "2",
                                "paciente_fecha_nacimiento": "1964-10-30",
                                "renipress_ipress_consultante": "00001111 IPRESS UNO",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            file_2.write_text(
                json.dumps(
                    {
                        "data": [
                            {
                                "id": 200,
                                "paciente_numero_documento": "DNI 19677025",
                                "paciente_sexo": "2",
                                "paciente_fecha_nacimiento": "1967-11-16",
                                "renipress_ipress_consultante": "00002222 IPRESS DOS",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            with (
                patch.dict(os.environ, {"JSON_PATH_TELEINTERCONSULTAS": f"{file_1}, {file_2}"}),
                patch("cargar_teleinterconsultas.pd.ExcelFile", return_value=excel),
                patch("cargar_teleinterconsultas.pd.read_excel", return_value=_sample_raw_sheet()),
                patch("cargar_teleinterconsultas.get_connection", return_value=connection),
                redirect_stdout(output),
            ):
                exit_code = main([])

        self.assertEqual(exit_code, 0)
        self.assertIn("Atenciones enriquecidas  : 2 / 2", output.getvalue())

    def test_cli_returns_error_when_explicit_glob_has_no_matches(self):
        excel = types.SimpleNamespace(sheet_names=["Sheet"])
        output = StringIO()

        with tempfile.TemporaryDirectory() as tmp_dir:
            pattern = str(Path(tmp_dir) / "Teleatiendo_*.json")
            with (
                patch("cargar_teleinterconsultas.pd.ExcelFile", return_value=excel),
                redirect_stdout(output),
            ):
                exit_code = main(["--json", pattern])

        self.assertEqual(exit_code, 1)
        self.assertIn("No se encontraron archivos JSON para el patrón", output.getvalue())


class TeleinterconsultasJsonEnricherTests(unittest.TestCase):
    def test_extracts_document_number_after_first_space(self):
        self.assertEqual(extract_document_number("DNI 19677025"), "19677025")
        self.assertEqual(extract_document_number("DNI 00220494"), "00220494")
        self.assertEqual(extract_document_number("CE   00123456 "), "00123456")
        self.assertIsNone(extract_document_number("19677025"))
        self.assertIsNone(extract_document_number("DNI   "))
        self.assertIsNone(extract_document_number(None))

    def test_maps_paciente_sexo(self):
        self.assertEqual(map_paciente_sexo("1"), ("M", None))
        self.assertEqual(map_paciente_sexo(1), ("M", None))
        self.assertEqual(map_paciente_sexo("2"), ("F", None))
        self.assertEqual(map_paciente_sexo(2), ("F", None))
        self.assertEqual(map_paciente_sexo(None), (None, None))
        self.assertEqual(map_paciente_sexo(""), (None, None))
        self.assertEqual(map_paciente_sexo("9"), (None, "9"))

    def test_parses_renipress_and_ipress_name(self):
        self.assertEqual(
            parse_renipress_ipress("00001659 CENTRO DE SALUD PROGRESO"),
            ("00001659", "CENTRO DE SALUD PROGRESO"),
        )
        self.assertEqual(
            parse_renipress_ipress("00005220 ALTO  TRUJILLO"),
            ("00005220", "ALTO TRUJILLO"),
        )
        self.assertEqual(
            parse_renipress_ipress("00000755 PERU-COREA"),
            ("00000755", "PERU-COREA"),
        )
        self.assertEqual(
            parse_renipress_ipress("00000318 - VILLA PERENE"),
            ("00000318", "VILLA PERENE"),
        )
        self.assertEqual(parse_renipress_ipress("00000318"), ("00000318", None))
        self.assertEqual(
            parse_renipress_ipress("CENTRO DE SALUD SIN CODIGO"),
            (None, "CENTRO DE SALUD SIN CODIGO"),
        )
        self.assertEqual(parse_renipress_ipress(None), (None, None))
        self.assertEqual(parse_renipress_ipress("   "), (None, None))

    def test_parses_json_birth_date(self):
        self.assertEqual(parse_json_birth_date("1967-11-16"), date(1967, 11, 16))
        self.assertEqual(parse_json_birth_date("1967-11-16T00:00:00"), date(1967, 11, 16))
        self.assertIsNone(parse_json_birth_date(None))
        self.assertIsNone(parse_json_birth_date("invalida"))

    def test_enriches_patient_fields_and_disambiguates_repeated_patients_by_fecha_solicitud(self):
        enricher = JsonTeleinterconsultasEnricher(
            records=[
                {
                    "id": 100,
                    "paciente_numero_documento": "DNI 00220494",
                    "paciente_sexo": "1",
                    "paciente_fecha_nacimiento": "1964-10-29",
                    "fecha_solicitud": "2026-03-25T07:00:54.123",
                    "renipress_ipress_consultante": "00001001 C.S. PRIMERO",
                },
                {
                    "id": 200,
                    "paciente_numero_documento": "DNI 00220494",
                    "paciente_sexo": "1",
                    "paciente_fecha_nacimiento": "1964-10-29",
                    "fecha_solicitud": "2026-04-10T09:15:00.456",
                    "renipress_ipress_consultante": "00002002 C.S. SEGUNDO",
                },
            ]
        )

        df = pd.DataFrame(
            [
                {
                    "nro_documento": "00220494",
                    "sexo": None,
                    "fecha_nacimiento": date(1964, 10, 30),
                    "fecha_solicitud": datetime(2026, 3, 25, 7, 0, 54),
                    "cod_renipress_consultante": None,
                    "ipress_consultante": None,
                },
                {
                    "nro_documento": "00220494",
                    "sexo": None,
                    "fecha_nacimiento": date(1964, 10, 30),
                    "fecha_solicitud": datetime(2026, 4, 10, 9, 15, 0),
                    "cod_renipress_consultante": None,
                    "ipress_consultante": None,
                },
                {
                    "nro_documento": "00220494",
                    "sexo": None,
                    "fecha_nacimiento": date(1964, 10, 30),
                    "fecha_solicitud": datetime(2026, 5, 1, 12, 0, 0),
                    "cod_renipress_consultante": None,
                    "ipress_consultante": None,
                },
                {
                    "nro_documento": "99999999",
                    "sexo": None,
                    "fecha_nacimiento": date(1990, 1, 1),
                    "fecha_solicitud": datetime(2026, 5, 2, 12, 0, 0),
                    "cod_renipress_consultante": None,
                    "ipress_consultante": None,
                },
            ],
            dtype=object,
        )

        enriched = enricher.enrich(df)

        self.assertEqual(enriched.loc[0, "sexo"], "M")
        self.assertEqual(enriched.loc[0, "fecha_nacimiento"], date(1964, 10, 29))
        self.assertEqual(enriched.loc[0, "cod_renipress_consultante"], "00001001")
        self.assertEqual(enriched.loc[0, "ipress_consultante"], "C.S. PRIMERO")

        self.assertEqual(enriched.loc[1, "cod_renipress_consultante"], "00002002")
        self.assertEqual(enriched.loc[1, "ipress_consultante"], "C.S. SEGUNDO")
        # Fallback por nro_documento toma el registro más reciente
        self.assertEqual(enriched.loc[2, "cod_renipress_consultante"], "00002002")
        self.assertEqual(enriched.loc[2, "ipress_consultante"], "C.S. SEGUNDO")

        # Sin coincidencia mantiene valores originales
        self.assertIsNone(enriched.loc[3, "sexo"])
        self.assertEqual(enriched.loc[3, "fecha_nacimiento"], date(1990, 1, 1))
        self.assertIsNone(enriched.loc[3, "cod_renipress_consultante"])
        self.assertIsNone(enriched.loc[3, "ipress_consultante"])

        self.assertEqual(enricher.last_stats.matched_rows, 3)
        self.assertEqual(enricher.last_stats.unmatched_rows, 1)
        self.assertEqual(enricher.last_stats.renipress_exact_matches, 2)
        self.assertEqual(enricher.last_stats.renipress_fallback_matches, 1)

    def test_loads_multiple_json_files_from_directory(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            dir_path = Path(tmp_dir)
            (dir_path / "page1.json").write_text(
                json.dumps(
                    {
                        "data": [
                            {
                                "paciente_numero_documento": "DNI 00220494",
                                "paciente_sexo": "2",
                                "paciente_fecha_nacimiento": "1964-10-30",
                                "renipress_ipress_consultante": "00001111 IPRESS UNO",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (dir_path / "page2.json").write_text(
                json.dumps(
                    [
                        {
                            "paciente_numero_documento": "DNI 19677025",
                            "paciente_sexo": "2",
                            "paciente_fecha_nacimiento": "1967-11-16",
                            "renipress_ipress_consultante": "00002222 IPRESS DOS",
                        }
                    ]
                ),
                encoding="utf-8",
            )

            enricher = JsonTeleinterconsultasEnricher(dir_path)
            atenciones_df, _ = build_teleinterconsultas_frames(
                _sample_raw_sheet(),
                patient_enricher=enricher,
            )

        self.assertEqual(atenciones_df["sexo"].tolist(), ["F", "F"])
        self.assertEqual(
            atenciones_df["cod_renipress_consultante"].tolist(),
            ["00001111", "00002222"],
        )
        self.assertEqual(
            atenciones_df["ipress_consultante"].tolist(),
            ["IPRESS UNO", "IPRESS DOS"],
        )

    def test_resolves_glob_pattern_in_natural_order_ignoring_other_json_files(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            dir_path = Path(tmp_dir)
            for name in ("Teleatiendo_10.json", "Teleatiendo_2.json", "Teleatiendo_1.json", "otro.json"):
                (dir_path / name).write_text('{"data": []}', encoding="utf-8")

            resolved = resolve_json_files("Teleatiendo_*.json", base_dir=dir_path)

        self.assertEqual(
            [path.name for path in resolved],
            ["Teleatiendo_1.json", "Teleatiendo_2.json", "Teleatiendo_10.json"],
        )


if __name__ == "__main__":
    unittest.main()
