from contextlib import redirect_stdout
from datetime import date, datetime
from io import StringIO
import types
import unittest
from unittest.mock import patch

import pandas as pd

from cargar_teleinterconsultas import (
    build_teleinterconsultas_frames,
    extract_export_datetime,
    main,
    parse_age_text,
    parse_boolean_si_no,
    parse_diagnostics,
    parse_residence,
    subtract_age,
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
            exit_code = main([])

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


if __name__ == "__main__":
    unittest.main()
