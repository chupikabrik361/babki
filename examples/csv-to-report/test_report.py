import tempfile
import unittest
from pathlib import Path
from openpyxl import load_workbook
from report import build, load_orders

class ReportTest(unittest.TestCase):
    def test_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.xlsx"
            self.assertEqual(build(Path(__file__).with_name("sample.csv"), out), (8, 3))
            with out.open("rb") as fp:
                wb = load_workbook(fp)
                self.assertEqual(wb.sheetnames, ["Отчёт", "Чистые данные", "Отклонённые"])
                self.assertEqual(wb["Отчёт"]["C5"].value, 14051)
                self.assertEqual(wb["Чистые данные"]["A2"].value, "0001")
                self.assertEqual(wb["Отклонённые"]["F2"].value, "Дубликат номера заказа")
                self.assertEqual(len(wb["Отчёт"]._charts), 1)
                wb.close()

    def test_comma_csv_and_untrusted_cell_as_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "source.csv", Path(tmp) / "report.xlsx"
            src.write_text('order_id,date,channel,amount\n001,2026-12-16,=1+1,"25,50"\n', encoding="utf-8-sig")
            self.assertEqual(build(src, dst), (1, 0))
            with dst.open("rb") as fp:
                wb = load_workbook(fp)
                self.assertEqual(wb["Чистые данные"]["C2"].value, "=1+1")
                self.assertEqual(wb["Чистые данные"]["C2"].data_type, "s")
                self.assertEqual(wb["Отчёт"]["C3"].value, 25.5)
                wb.close()

    def test_missing_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.csv"
            src.write_text("order_id,date\n1,2026-12-16\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Нужны столбцы"):
                load_orders(src)
