import unittest

import pandas as pd

from carga import clean_dataframe, get_month_from_sheet, resolve_year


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


if __name__ == "__main__":
    unittest.main()
