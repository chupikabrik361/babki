"""Turn a CSV of orders into a checked Excel report."""
import argparse
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill

FIELDS = ("order_id", "date", "channel", "amount")
MONEY = '#,##0.00 "₽"'

def load_orders(path):
    clean, rejected, seen = [], [], set()
    with Path(path).open(encoding="utf-8-sig", newline="") as src:
        sample = src.read(8192)
        src.seek(0)
        first = sample.splitlines()[0] if sample else ""
        reader = csv.DictReader(src, delimiter=";" if first.count(";") > first.count(",") else ",", strict=True)
        if not set(FIELDS).issubset(reader.fieldnames or ()):
            raise ValueError("Нужны столбцы: " + ", ".join(FIELDS))
        for row in reader:
            values = [(row.get(k) or "").strip() for k in FIELDS]
            key, raw_date, channel, raw_amount = values
            try:
                if None in row or not all(values):
                    raise ValueError("Не хватает полей или лишние столбцы")
                day = date.fromisoformat(raw_date)
                amount = Decimal(raw_amount.replace(" ", "").replace("\u00a0", "").replace(",", "."))
                if not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99") or amount != amount.quantize(Decimal("0.01")):
                    raise ValueError("Некорректная сумма")
                if key in seen:
                    raise ValueError("Дубликат номера заказа")
            except (ValueError, InvalidOperation) as exc:
                reason = "Некорректная сумма или дата"
                if isinstance(exc, ValueError) and str(exc) in {"Не хватает полей или лишние столбцы", "Некорректная сумма", "Дубликат номера заказа"}:
                    reason = str(exc)
                rejected.append((reader.line_num, *values, reason))
            else:
                seen.add(key)
                clean.append((key, day, channel, amount))
    return clean, rejected

def add_row(ws, row):
    ws.append(row)
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"

def prepare(ws, headers, widths):
    add_row(ws, headers)
    ws.freeze_panes = "A2"
    ws.sheet_view.showGridLines = False
    for cell, width in zip(ws[1], widths):
        cell.fill = PatternFill("solid", fgColor="173653")
        cell.font = Font(name="Calibri", bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[cell.column_letter].width = width
    ws.row_dimensions[1].height = 25

def build(source, destination):
    clean, rejected = load_orders(source)
    wb = Workbook()
    summary = wb.active
    summary.title = "Отчёт"
    prepare(summary, ("Канал", "Заказов", "Выручка, ₽"), (25, 16, 20))
    totals = defaultdict(lambda: [0, Decimal("0")])
    for _, _, channel, amount in clean:
        totals[channel][0] += 1
        totals[channel][1] += amount
    for label, (count, value) in sorted(totals.items()):
        add_row(summary, (label, count, value))
    if totals:
        chart = BarChart()
        chart.type = "bar"
        chart.title = "Выручка по каналам"
        chart.add_data(Reference(summary, min_col=3, min_row=1, max_row=1+len(totals)), titles_from_data=True)
        chart.set_categories(Reference(summary, min_col=1, min_row=2, max_row=1+len(totals)))
        chart.legend = None
        summary.add_chart(chart, "E2")
    add_row(summary, ("Итого", len(clean), sum((x[3] for x in clean), Decimal("0"))))
    summary.row_dimensions[summary.max_row].height = 21
    for cell in summary[summary.max_row]:
        cell.font = Font(name="Calibri", bold=True, color="173653")
    for cells in summary.iter_rows(min_row=2):
        cells[2].number_format = MONEY
    orders = wb.create_sheet("Чистые данные")
    prepare(orders, ("Номер заказа", "Дата", "Канал", "Сумма, ₽"), (19, 16, 25, 20))
    for row in clean:
        add_row(orders, row)
        orders.cell(orders.max_row, 2).number_format = "dd.mm.yyyy"
        orders.cell(orders.max_row, 4).number_format = MONEY
    orders.auto_filter.ref = orders.dimensions
    errors = wb.create_sheet("Отклонённые")
    prepare(errors, ("Строка CSV", "Номер заказа", "Дата", "Канал", "Сумма", "Причина"), (14, 20, 17, 25, 17, 38))
    for row in rejected:
        add_row(errors, row)
    errors.auto_filter.ref = errors.dimensions
    wb.save(destination)
    return len(clean), len(rejected)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.source.resolve() == args.destination.resolve() or args.destination.suffix.lower() != ".xlsx":
        parser.error("Укажи новый выходной файл с расширением .xlsx")
    try:
        ok, bad = build(args.source, args.destination)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Ошибка: {exc}\n")
    print(f"Записано: {ok}. Отклонено: {bad}.")

if __name__ == "__main__":
    main()
