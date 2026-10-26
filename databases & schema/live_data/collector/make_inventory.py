"""Build the General Services thermostat sheet (inventory/thermostats.xlsx).

  python make_inventory.py OUT.xlsx                      blank sheet with one example row
  python make_inventory.py OUT.xlsx --from IT_EXPORT.xlsx copy every row of IT's client export

It never overwrites an existing file (that is General Services' working copy).
From the collector container, with the inventory folder mounted writable:
  docker compose run --rm --no-deps -v "${PWD}/inventory:/work" --entrypoint python \
      collector /app/make_inventory.py /work/thermostats.xlsx --from /work/<IT file>.xlsx
"""
import argparse
from datetime import date
from pathlib import Path
import sys

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

OUR_COLUMNS = [  # (header, width, note shown in the header comment)
    ("thermostat_id", 16, "Our permanent name for this thermostat, e.g. TARA-1308 (building-room). "
                          "Never reuse an ID for a different device."),
    ("building", 14, "Building name, e.g. Tara."),
    ("room", 10, "Room or apartment number, e.g. 1308."),
    ("status", 11, "active = collect every minute; pending = saved, not collected yet; "
                   "retired = removed from service. Blank = not a tracked thermostat."),
    ("ip_address", 16, "The thermostat's IPv4 address from IT."),
    ("notes", 36, "Anything useful: who changed it, when, why."),
]
# IT export headers we keep, in IT's order. IPv4 Address is copied into ip_address instead.
IT_SKIP = {"ipv4 address"}
FONT = "Arial"
OURS_FILL = PatternFill("solid", fgColor="1F4E78")
IT_FILL = PatternFill("solid", fgColor="7F7F7F")
EDIT_FILL = PatternFill("solid", fgColor="FFF2CC")
STATUS_FILLS = {"active": "C6EFCE", "pending": "FFEB9C", "retired": "D9D9D9"}


def read_it_export(path):
    sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    for index, row in enumerate(rows[:15]):
        names = [str(v).strip() if v is not None else "" for v in row]
        if any(n.lower() == "client mac address" for n in names):
            body = [r for r in rows[index + 1:] if any(v not in (None, "") for v in r)]
            return names, body
    raise SystemExit("Could not find IT's header row (looked for 'Client MAC Address').")


def build(out, it_path=None):
    book = Workbook()
    ws = book.active
    ws.title = "Thermostats"
    it_headers, it_rows = (read_it_export(it_path) if it_path else ([], []))
    keep = [(i, h) for i, h in enumerate(it_headers) if h and h.lower() not in IT_SKIP]
    ipv4 = next((i for i, h in enumerate(it_headers) if h.lower() == "ipv4 address"), None)

    headers = [c[0] for c in OUR_COLUMNS] + [h for _, h in keep]
    ws.append(headers)
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF")
        cell.fill = OURS_FILL if col <= len(OUR_COLUMNS) else IT_FILL
        cell.alignment = Alignment(vertical="center")
        if col <= len(OUR_COLUMNS):
            cell.comment = Comment(OUR_COLUMNS[col - 1][2], "Thermostat capstone")
        width = OUR_COLUMNS[col - 1][1] if col <= len(OUR_COLUMNS) else max(12, min(28, len(header) + 4))
        ws.column_dimensions[get_column_letter(col)].width = width

    if it_rows:
        for row in it_rows:
            ip = row[ipv4] if ipv4 is not None and ipv4 < len(row) else None
            ws.append(["", "", "", "", ip or "", ""] + [row[i] if i < len(row) else None for i, _ in keep])
    else:
        ws.append(["EXAMPLE-1308", "Tara", "1308", "pending", "192.0.2.10",
                   "Example row: IDs starting with EXAMPLE are ignored. Copy this format."])
    last_row = max(ws.max_row, 2)
    for row in ws.iter_rows(min_row=2, max_row=last_row + 200):
        for cell in row:
            cell.font = Font(name=FONT)
        for cell in row[:len(OUR_COLUMNS)]:
            cell.fill = EDIT_FILL
            cell.number_format = "@"  # keep IDs, rooms and IPs as typed (no 1308.0, no dates)

    status_col = get_column_letter(4)
    span = f"{status_col}2:{status_col}{last_row + 200}"
    rule = DataValidation(type="list", formula1='"active,pending,retired"', allow_blank=True,
                          showErrorMessage=True, errorTitle="Status",
                          error="Choose active, pending, or retired (or leave blank).")
    ws.add_data_validation(rule)
    rule.add(span)
    whole = f"A2:{get_column_letter(len(headers))}{last_row + 200}"
    for status, color in STATUS_FILLS.items():
        ws.conditional_formatting.add(whole, FormulaRule(
            formula=[f'LOWER(${status_col}2)="{status}"'], fill=PatternFill("solid", fgColor=color)))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"

    guide = book.create_sheet("How to use")
    lines = [
        ("How this sheet works", True),
        ("The collector re-reads this file about every 30 seconds. Save the file and the change is live; no restart.", False),
        ("Only the yellow columns (thermostat_id to notes) are read. Grey columns are IT's export, kept for reference.", False),
        ("", False),
        ("Add a thermostat", True),
        ("1. Find its row (by MAC address) or add a new row.", False),
        ("2. Fill thermostat_id (building-room, e.g. TARA-1308), building, room, ip_address.", False),
        ("3. Set status to pending and save. Test it: menu option 3 (or check_connection --ip).", False),
        ("4. When the test says OK, change status to active and save. Readings start within a minute.", False),
        ("", False),
        ("Thermostat got a new IP", True),
        ("Change ip_address on the same row and save. Keep the same thermostat_id so its history continues.", False),
        ("", False),
        ("Thermostat replaced or removed", True),
        ("Set the old row to retired (keep it; history stays linked to it). Add the new device as a new row with a new ID.", False),
        ("", False),
        ("Rules the collector enforces", True),
        ("A row with a problem (duplicate ID or IP, bad IP, missing room) is skipped; all other rows keep working.", False),
        ("If the file can't be read at all, the collector keeps using the last good version.", False),
        ("Never put an ID with spaces; use letters, numbers, - _ . only.", False),
        ("Log every change on the 'Change log' tab.", False),
    ]
    for text, bold in lines:
        guide.append([text])
        guide.cell(row=guide.max_row, column=1).font = Font(name=FONT, bold=bold, size=12 if bold else 11)
    guide.column_dimensions["A"].width = 110

    log = book.create_sheet("Change log")
    log.append(["date", "who", "thermostat_id", "what changed"])
    log.append([date.today().isoformat(), "", "", "Sheet created" + (f" from {Path(it_path).name}" if it_path else "")])
    for col, width in zip("ABCD", (12, 18, 16, 70)):
        log.column_dimensions[col].width = width
        log[f"{col}1"].font = Font(name=FONT, bold=True, color="FFFFFF")
        log[f"{col}1"].fill = OURS_FILL
        log[f"{col}2"].font = Font(name=FONT)
    log.freeze_panes = "A2"
    book.save(out)
    return len(it_rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--from", dest="it_path", type=Path)
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"{args.out} already exists; not overwriting General Services' working copy.", file=sys.stderr)
        return 1
    count = build(args.out, args.it_path)
    print(f"Wrote {args.out}" + (f" with {count} rows from IT's export." if args.it_path else "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
