from contextlib import redirect_stdout
from io import StringIO
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import pandas as pd

from carga import (
    clean_dataframe,
    get_month_from_sheet,
    main,
    resolve_year,
    select_sheets,
    test_connection,
)
from configuraciones import EMERGENCIAS, HOSPITALIZACIONES


class SheetMonthTests(unittest.TestCase):
    def test_extracts_month_from_workbook_sheet_names(self):
        self.assertEqual(get_month_from_sheet("ENERO - 4285"), 1)
        self.assertEqual(get_month_from_sheet("SETIEMBRE-4419"), 9)
        self.assertEqual(get_month_from_sheet("Septiembre - 20"), 9)
        self.assertEqual(get_month_from_sheet("DICIEMBRE"), 12)

    def test_rejects_sheet_without_spanish_month_prefix(self):
        with self.assertRaisesRegex(ValueError, "determinar el mes"):
            get_month_from_sheet("Resumen")


class YearConfigurationTests(unittest.TestCase):
    def test_cli_year_overrides_environment(self):
        self.assertEqual(resolve_year(2027, "2026"), 2027)

    def test_uses_environment_or_prompts_when_missing(self):
        self.assertEqual(resolve_year(None, "2026"), 2026)
        self.assertEqual(resolve_year(None, None, lambda _: "2028"), 2028)

    def test_rejects_invalid_year(self):
        with self.assertRaisesRegex(ValueError, "año entero"):
            resolve_year(None, "dos mil veintiséis")


class DataFrameMetadataTests(unittest.TestCase):
    def test_sheet_period_overrides_excel_values(self):
        df = pd.DataFrame(
            {
                "nombre": ["Paciente"],
                "anio": [2025],
                "mes": [12],
            }
        )

        cleaned = clean_dataframe(df, "ENERO - 4285", 2026, 1)

        self.assertEqual(cleaned.loc[0, "anio"], 2026)
        self.assertEqual(cleaned.loc[0, "mes"], 1)

    def test_missing_values_are_python_none_for_sql(self):
        df = pd.DataFrame(
            {
                "eess": ["Centro", "Centro"],
                "nro_hc": [None, 42],
                "cod_medico": [None, 1.5],
                "f_aten": [None, "12/09/2026"],
                "obs_cama": [None, "CAMA"],
            }
        )

        cleaned = clean_dataframe(df, "ENERO - 4285", 2026, 1)

        for column in ("nro_hc", "cod_medico", "f_aten", "obs_cama"):
            self.assertIsNone(cleaned.loc[0, column], column)
        self.assertEqual(cleaned.loc[1, "nro_hc"], "42")
        self.assertEqual(cleaned.loc[1, "cod_medico"], "1.5")

    def test_emergency_text_codes_preserve_leading_zeroes(self):
        text_columns = {
            "cod_eess": 123.0,
            "nro_hc": "00042",
            "documento": "00123456789",
            "acomp_doc": "000987",
            "cod_financia": 1.0,
            "cod_sexo": "01",
            "cod_t_edad": "02",
            "pac_resha": 12345678901,
            "pac_proce": "0015",
            "cod_mot_aten": 2.0,
            "ocurren": "01",
            "cod_ups": 456.0,
            "cod_cond_egre": "03",
            "destino": 1.0,
            "cod_prio": "02",
            "cod_f_ing": 1.0,
            "cod_medico": 12345.0,
        }
        df = pd.DataFrame(
            {
                **{column: [value] for column, value in text_columns.items()},
                "edad": [35],
                "estancia": [2],
            }
        )

        cleaned = clean_dataframe(df, "ENERO - 4285", 2026, 1)

        expected = {
            "cod_eess": "123",
            "nro_hc": "00042",
            "documento": "00123456789",
            "acomp_doc": "000987",
            "cod_financia": "1",
            "cod_sexo": "01",
            "cod_t_edad": "02",
            "pac_resha": "12345678901",
            "pac_proce": "0015",
            "cod_mot_aten": "2",
            "ocurren": "01",
            "cod_ups": "456",
            "cod_cond_egre": "03",
            "destino": "1",
            "cod_prio": "02",
            "cod_f_ing": "1",
            "cod_medico": "12345",
        }
        for column, value in expected.items():
            with self.subTest(column=column):
                self.assertEqual(cleaned.loc[0, column], value)
                self.assertIsInstance(cleaned.loc[0, column], str)
                self.assertNotIn(column, EMERGENCIAS.int_columns)
                self.assertNotIn(column, EMERGENCIAS.float_columns)

        self.assertIsInstance(cleaned.loc[0, "edad"], int)
        self.assertIsInstance(cleaned.loc[0, "estancia"], int)
        self.assertIn("edad", EMERGENCIAS.int_columns)
        self.assertIn("estancia", EMERGENCIAS.int_columns)

    def test_hospitalization_schema_uses_its_own_types_and_columns(self):
        df = pd.DataFrame(
            {
                "pac_ubigeo": ["150101"],
                "f_ingreso": ["01/02/2026"],
                "f_parto": ["02/02/2026"],
                "anio": [2025],
                "mes": [12],
            }
        )

        cleaned = clean_dataframe(
            df,
            "ENERO - 250",
            2026,
            1,
            HOSPITALIZACIONES,
        )

        self.assertEqual(cleaned.loc[0, "pac_ubigeo"], 150101)
        self.assertEqual(cleaned.loc[0, "anio"], 2026)
        self.assertEqual(cleaned.loc[0, "mes"], 1)
        self.assertEqual(cleaned.loc[0, "f_ingreso"].strftime("%Y-%m-%d"), "2026-02-01")
        self.assertEqual(cleaned.loc[0, "f_parto"], "02/02/2026")
        self.assertNotIn("direccion", cleaned.columns)


class SheetSelectionTests(unittest.TestCase):
    def test_selects_requested_sheets_and_preserves_order(self):
        available = ["ENERO - 4285", "FEBRERO - 4006", "MARZO-4389"]

        self.assertEqual(
            select_sheets(available, ["MARZO-4389", "ENERO - 4285"]),
            ["MARZO-4389", "ENERO - 4285"],
        )

    def test_defaults_to_all_sheets_and_rejects_unknown_names(self):
        available = ["ENERO - 4285", "FEBRERO - 4006"]

        self.assertEqual(select_sheets(available, None), available)
        with self.assertRaisesRegex(ValueError, "Hojas disponibles"):
            select_sheets(available, ["MARZO-4389"])


class ConnectionCheckTests(unittest.TestCase):
    @patch("carga.get_connection")
    def test_executes_select_one_and_closes_resources(self, get_connection_mock):
        connection = get_connection_mock.return_value
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = (1,)

        test_connection()

        cursor.execute.assert_called_once_with("SELECT 1")
        cursor.close.assert_called_once()
        connection.close.assert_called_once()

    @patch("carga.get_connection")
    def test_rejects_unexpected_query_result(self, get_connection_mock):
        connection = get_connection_mock.return_value
        connection.cursor.return_value.fetchone.return_value = (0,)

        with self.assertRaisesRegex(RuntimeError, "resultado esperado"):
            test_connection()
        connection.close.assert_called_once()

    @patch("carga.resolve_year")
    @patch("carga.test_connection")
    def test_cli_connection_check_does_not_require_year(
        self,
        test_connection_mock,
        resolve_year_mock,
    ):
        self.assertEqual(main(["--test-connection"]), 0)
        test_connection_mock.assert_called_once()
        resolve_year_mock.assert_not_called()

    @patch("carga.test_connection", side_effect=RuntimeError("sin conexión"))
    def test_cli_returns_failure_when_connection_check_fails(self, _):
        output = StringIO()
        with redirect_stdout(output):
            exit_code = main(["--test-connection"])

        self.assertEqual(exit_code, 1)
        self.assertIn("sin conexión", output.getvalue())


class MainFailureLoggingTests(unittest.TestCase):
    def test_excludes_sql_int_overflow_rows_and_reports_them(self):
        pyodbc_module = types.ModuleType("pyodbc")
        pyodbc_module.Error = Exception
        excel = types.SimpleNamespace(sheet_names=["ENERO - 4285"])
        connection = unittest.mock.Mock()
        cursor = connection.cursor.return_value
        output = StringIO()
        frame = pd.DataFrame(
            {
                "edad": [
                    2_147_483_648,
                    2_147_483_647,
                    -2_147_483_648,
                    -2_147_483_649,
                ],
                "nombre": [
                    "Sobre máximo",
                    "Máximo válido",
                    "Mínimo válido",
                    "Bajo mínimo",
                ],
            }
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            error_file = os.path.join(temp_dir, "errors.csv")
            with (
                patch.dict(sys.modules, {"pyodbc": pyodbc_module}),
                patch("carga.pd.ExcelFile", return_value=excel),
                patch("carga.pd.read_excel", return_value=frame),
                patch("carga.get_connection", return_value=connection),
                patch.dict(os.environ, {"ERROR_FILE": error_file}),
                redirect_stdout(output),
            ):
                exit_code = main(["--year", "2026"])

            with open(error_file, encoding="utf-8-sig") as errors:
                csv_output = errors.read()

        self.assertEqual(exit_code, 1)
        cursor.executemany.assert_called_once()
        inserted_batch = cursor.executemany.call_args.args[1]
        age_index = EMERGENCIAS.columns.index("edad")
        self.assertEqual(
            [row[age_index] for row in inserted_batch],
            [2_147_483_647, -2_147_483_648],
        )
        self.assertIn("edad", csv_output)
        self.assertIn("fuera del rango", csv_output)
        self.assertIn("Fallidos         : 2", output.getvalue())

    def test_reports_batch_error_if_rollback_also_fails(self):
        class FakeOdbcError(Exception):
            pass

        pyodbc_module = types.ModuleType("pyodbc")
        pyodbc_module.Error = FakeOdbcError
        excel = types.SimpleNamespace(sheet_names=["ENERO - 4285"])
        connection = unittest.mock.Mock()
        connection.cursor.return_value.executemany.side_effect = FakeOdbcError(
            "numeric out of range"
        )
        connection.rollback.side_effect = FakeOdbcError(
            "transaction could not resume"
        )
        output = StringIO()

        with (
            patch.dict(sys.modules, {"pyodbc": pyodbc_module}),
            patch("carga.pd.ExcelFile", return_value=excel),
            patch("carga.pd.read_excel", return_value=pd.DataFrame({"nombre": ["Paciente"]})),
            patch("carga.get_connection", return_value=connection),
            redirect_stdout(output),
        ):
            exit_code = main(["--year", "2026"])

        self.assertEqual(exit_code, 1)
        self.assertIn("numeric out of range", output.getvalue())
        self.assertIn("transaction could not resume", output.getvalue())
        connection.cursor.return_value.close.assert_called_once()
        connection.close.assert_called_once()

    def test_prints_reason_for_each_failed_record(self):
        class FakeOdbcError(Exception):
            pass

        pyodbc_module = types.ModuleType("pyodbc")
        pyodbc_module.Error = FakeOdbcError
        excel = types.SimpleNamespace(sheet_names=["ENERO - 4285"])
        connection = unittest.mock.Mock()
        cursor = connection.cursor.return_value
        cursor.executemany.side_effect = FakeOdbcError("batch failed")
        cursor.execute.side_effect = FakeOdbcError("invalid patient code")
        output = StringIO()

        with tempfile.TemporaryDirectory() as temp_dir:
            error_file = os.path.join(temp_dir, "errors.csv")
            with (
                patch.dict(sys.modules, {"pyodbc": pyodbc_module}),
                patch("carga.pd.ExcelFile", return_value=excel),
                patch("carga.pd.read_excel", return_value=pd.DataFrame({"nombre": ["Paciente"]})),
                patch("carga.get_connection", return_value=connection),
                patch.dict(os.environ, {"ERROR_FILE": error_file}),
                redirect_stdout(output),
            ):
                exit_code = main(["--year", "2026"])

            with open(error_file, encoding="utf-8-sig") as errors:
                csv_output = errors.read()

        self.assertEqual(exit_code, 1)
        self.assertIn("invalid patient code", csv_output)
        self.assertIn(
            "Hoja 'ENERO - 4285', fila Excel 2: invalid patient code",
            output.getvalue(),
        )
        self.assertIn("_fila_excel", csv_output)


if __name__ == "__main__":
    unittest.main()
