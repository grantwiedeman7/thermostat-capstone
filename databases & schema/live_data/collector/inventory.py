"""Read the thermostat inventory: the Excel sheet General Services edits, or Ted's devices.json.

Rules for the Excel sheet (sheet "Thermostats", one row per device):
  - status  active   -> polled every minute (needs thermostat_id, building, room, IP)
            pending  -> saved in the database, NOT polled (can be tested by IP)
            retired  -> marked inactive, NOT polled
            (blank)  -> a row from IT's list we are not tracking; ignored quietly
  - A bad row is skipped and reported; every other row still loads.
  - If the whole file can't be read (open in Excel mid-save, missing columns),
    read_inventory raises InventoryError and the collector keeps its last good list.
"""
import ipaddress
import json
from pathlib import Path
import re

from reliability import load_config, validate_config

INVENTORY_DIR = Path("/inventory")
EXCEL_NAME = "thermostats.xlsx"
JSON_NAME = "devices.json"
SHEET_NAME = "Thermostats"
STATUSES = ("active", "pending", "retired")
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
DOCUMENTATION_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in (
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32"))

# Header text in the sheet -> internal name. IT's export names are included,
# so a copy of IT's sheet with our columns added works as-is.
HEADER_ALIASES = {
    "thermostat_id": "thermostat_id", "thermostat id": "thermostat_id", "id": "thermostat_id",
    "building": "building",
    "room": "room", "unit": "room", "apartment": "room",
    "status": "status",
    "ip_address": "ip_address", "ip address": "ip_address", "ipv4 address": "ip_address", "ip": "ip_address",
    "client mac address": "mac_address", "mac address": "mac_address", "mac_address": "mac_address",
    "notes": "notes",
}
REQUIRED_HEADERS = ("thermostat_id", "building", "room", "status", "ip_address")


class InventoryError(ValueError):
    """The whole inventory file is unusable (as opposed to one bad row)."""


def find_inventory(directory=INVENTORY_DIR):
    """Excel wins when present; otherwise fall back to Ted's devices.json."""
    excel = Path(directory) / EXCEL_NAME
    if excel.is_file():
        return excel
    return Path(directory) / JSON_NAME


def address_problem(text):
    """Return why an IP can't be polled, or None when it is fine."""
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return f"IP '{text}' is not a valid address"
    if (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local
            or any(ip in network for network in DOCUMENTATION_NETWORKS)):
        return f"IP '{text}' is not a thermostat address"
    return None


def _cell_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # Excel turns room 1308 into 1308.0
    return str(value).strip()


def _read_rows(path):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise InventoryError("openpyxl is not installed in the collector image") from exc
    try:
        book = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # zip/xml errors while Excel is mid-save, locked file, etc.
        raise InventoryError(f"could not open {Path(path).name}: {type(exc).__name__}") from exc
    try:
        sheet = book[SHEET_NAME] if SHEET_NAME in book.sheetnames else book.worksheets[0]
        return [tuple(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        book.close()


def read_excel(path, allow_local=False):
    """Return (config, problems). Raises InventoryError when the file is unusable."""
    rows = _read_rows(path)
    header_index, columns = None, {}
    for index, row in enumerate(rows[:15]):
        found = {}
        for position, value in enumerate(row):
            key = HEADER_ALIASES.get(_cell_text(value).lower())
            if key and key not in found:
                found[key] = position
        if "thermostat_id" in found and "status" in found:
            header_index, columns = index, found
            break
    if header_index is None:
        raise InventoryError("no header row with 'thermostat_id' and 'status' columns")
    missing = [name for name in REQUIRED_HEADERS if name not in columns]
    if missing:
        raise InventoryError(f"missing column(s): {', '.join(missing)}")

    devices, problems, seen_ids, seen_ips = [], [], {}, {}
    counts = {"active": 0, "pending": 0, "retired": 0, "untracked": 0, "skipped": 0}
    for offset, row in enumerate(rows[header_index + 1:], start=header_index + 2):
        get = lambda name: _cell_text(row[columns[name]]) if name in columns and columns[name] < len(row) else ""
        identity, status = get("thermostat_id"), get("status").lower()
        building, room, ip_text = get("building"), get("room"), get("ip_address")
        if not identity and not status:
            if any(v not in (None, "") for v in row):
                counts["untracked"] += 1  # IT's row for a device we aren't tracking
            continue

        def skip(reason):
            counts["skipped"] += 1
            problems.append(f"row {offset} ({identity or 'no ID'}): {reason}")

        if status not in STATUSES:
            skip(f"status '{get('status')}' must be active, pending, or retired")
            continue
        if not identity:
            skip("thermostat_id is blank")
            continue
        if not ID_PATTERN.match(identity):
            skip("thermostat_id may use letters, numbers, - _ . only (no spaces)")
            continue
        if identity.upper().startswith("EXAMPLE"):
            counts["untracked"] += 1  # the sheet's sample row: never polled, never saved
            continue
        if identity in seen_ids:
            skip(f"duplicate thermostat_id (first used on row {seen_ids[identity]})")
            continue
        if status != "retired" and (not building or not room):
            skip("building and room are required")
            continue
        address_issue = None
        if ip_text:
            address_issue = address_problem(ip_text)
            if address_issue and allow_local and ip_text.startswith("127."):
                address_issue = None
        if status == "active" and not ip_text:
            skip("active thermostats need an IP address")
            continue
        if address_issue and status != "retired":
            skip(address_issue)
            continue
        if ip_text and status != "retired":
            if ip_text in seen_ips:
                skip(f"IP {ip_text} is already used by {seen_ips[ip_text]}")
                continue
            seen_ips[ip_text] = identity
        seen_ids[identity] = offset
        counts[status] += 1
        # Retired rows give up their IP so a replacement thermostat can reuse it.
        usable_ip = ip_text if ip_text and not address_issue and status != "retired" else None
        devices.append({
            "thermostat_id": identity,
            "inventory_name": f"{building} {room}".strip() or identity,
            "building": building or "Unknown",
            "unit": room or None,
            "ip_address": usable_ip,
            "url": f"http://{usable_ip}/query/info" if usable_ip else None,
            "active": status == "active",
            "status": status,
            "mac_address": get("mac_address") or None,
        })
    config = validate_config({"devices": devices}, allow_empty=True, require_url=False)
    config["source"] = str(path)
    config["counts"] = counts
    return config, problems


def read_inventory(path, allow_local=False):
    """Return (config, problems) for either file type."""
    path = Path(path)
    if not path.is_file():
        raise InventoryError(f"inventory file is missing: {path}")
    if path.suffix.lower() == ".xlsx":
        return read_excel(path, allow_local)
    try:
        config = load_config(path)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        raise InventoryError(f"{path.name}: {exc}") from exc
    for device in config["devices"]:
        device.setdefault("status", "active" if device.get("active", True) else "pending")
    config["source"] = str(path)
    config["counts"] = {
        "active": sum(d["status"] == "active" for d in config["devices"]),
        "pending": sum(d["status"] == "pending" for d in config["devices"]),
        "retired": 0, "untracked": 0, "skipped": 0,
    }
    return config, []


def polled(config):
    """Devices the collector polls every interval."""
    return [d for d in config["devices"] if d.get("active", True) and d.get("url")]


def summary_line(config):
    c = config["counts"]
    return (f"inventory {Path(config['source']).name}: {c['active']} active, {c['pending']} pending, "
            f"{c['retired']} retired, {c['skipped']} skipped rows")
