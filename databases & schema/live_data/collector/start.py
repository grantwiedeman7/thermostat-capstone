"""Require explicit approval of a real inventory before the collector runs."""

import ipaddress
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from inventory import InventoryError, find_inventory, read_inventory, summary_line
from reliability import load_config


DOCUMENTATION_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in (
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32"
))
APPROVAL_VALUE = "YES_I_APPROVE_THE_LIST"


def validate_live_inventory(path, environment=os.environ):
    if environment.get("ENABLE_REAL_POLLING") != APPROVAL_VALUE:
        raise ValueError("Real polling is disabled; set ENABLE_REAL_POLLING only after approving the inventory")
    if not Path(path).is_file():
        raise ValueError(f"Approved inventory file is missing: {path}")
    if Path(path).suffix.lower() == ".xlsx":
        config = validate_excel_inventory(path)
    else:
        config = validate_json_inventory(path)
    for key in ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD"):
        value = environment.get(key, "")
        if not value or value.startswith("replace_with_"):
            raise ValueError(f"Set {key} to an approved database value")
    return config


def validate_excel_inventory(path):
    """General Services' sheet. Each row's status is its approval: only 'active'
    rows are polled, and bad rows are skipped (reported in config['problems'])."""
    try:
        config, problems = read_inventory(path)
    except InventoryError as exc:
        raise ValueError(str(exc)) from exc
    config["problems"] = problems
    return config


def validate_json_inventory(path):
    """Ted's original devices.json gate, unchanged."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Inventory root must be a JSON object")
    if raw.get("approved_for_polling") is not True:
        raise ValueError("Inventory approved_for_polling must be true")
    config = load_config(path)
    active = [device for device in config["devices"] if device.get("active", True)]
    if not active:
        raise ValueError("Inventory has no active thermostats")
    for device in config["devices"]:
        identity = device["thermostat_id"]
        if identity.upper().startswith("EXAMPLE"):
            raise ValueError(f"Example device ID is not approved: {identity}")
        address = device.get("ip_address")
        if not isinstance(address, str):
            raise ValueError(f"ip_address is required for {identity}")
        ip = ipaddress.ip_address(address)
        host = urlsplit(device["url"]).hostname
        try:
            endpoint_ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError(f"Use an approved IP address in the URL for {identity}") from exc
        if endpoint_ip != ip:
            raise ValueError(f"URL and ip_address disagree for {identity}")
        if (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local
                or any(ip in network for network in DOCUMENTATION_NETWORKS)):
            raise ValueError(f"Non-device address is not approved for {identity}")
    config["problems"] = []
    for device in config["devices"]:
        device.setdefault("status", "active" if device.get("active", True) else "pending")
    config["source"] = str(path)
    config["counts"] = {"active": len(active), "pending": len(config["devices"]) - len(active),
                        "retired": 0, "untracked": 0, "skipped": 0}
    return config


def inventory_report(path, environment=os.environ):
    """Plain-language check of the sheet for General Services. Never contacts a thermostat."""
    try:
        config, problems = read_inventory(path)
    except InventoryError as exc:
        return f"Inventory could NOT be read: {exc}\nThe running collector keeps using its last good list."
    lines = [f"File: {Path(path).name}", summary_line(config).replace("inventory ", "", 1), ""]
    for status in ("active", "pending", "retired"):
        rows = [d for d in config["devices"] if d.get("status") == status]
        if rows:
            lines.append(f"{status.upper()} ({len(rows)})")
            lines += [f"  {d['thermostat_id']:<14} {d['building']:<12} room {d.get('unit') or '-':<8} "
                      f"{d.get('ip_address') or '-'}" for d in rows]
    lines.append("")
    lines += (["Rows skipped (fix these in the sheet):"] + [f"  {p}" for p in problems]) if problems \
        else ["No problems found."]
    if environment.get("ENABLE_REAL_POLLING") != APPROVAL_VALUE:
        lines.append("Note: ENABLE_REAL_POLLING is off in .env, so nothing is polled yet.")
    return "\n".join(lines)


def approved_active_devices(path, environment=os.environ):
    """Return display information only after the normal startup checks pass."""
    config = validate_live_inventory(path, environment)
    return [
        {
            "thermostat_id": device["thermostat_id"],
            "inventory_name": device.get("inventory_name", ""),
            "building": device["building"],
            "unit": device.get("unit"),
            "ip_address": device["ip_address"],
            "status": device.get("status", "active"),
        }
        for device in config["devices"] if device.get("active", True)
    ]


def testable_devices(path, environment=os.environ):
    """Active and pending devices with an IP: the only addresses the test command may contact."""
    config = validate_live_inventory(path, environment)
    return config, [d for d in config["devices"]
                    if d.get("status", "active") in ("active", "pending") and d.get("url")]


def select_device(devices, selection):
    """Accept an exact device ID or a one-based menu number."""
    for device in devices:
        if device["thermostat_id"] == selection:
            return device
    if selection.isdecimal():
        index = int(selection) - 1
        if 0 <= index < len(devices):
            return devices[index]
    raise ValueError("Choose a listed number or thermostat ID")


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    path = str(find_inventory())
    try:
        if args == ["--check"]:
            print(inventory_report(path))
            return 0
        if args == ["--list"]:
            print(json.dumps({"devices": approved_active_devices(path)}))
            return 0
        if len(args) == 2 and args[0] == "--select":
            selected = select_device(approved_active_devices(path), args[1])
            print(selected["thermostat_id"])
            return 0
        if args:
            raise ValueError("Use --check, --list, --select VALUE, or no arguments to start collection")
        config = validate_live_inventory(path)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"Collector approval check failed: {exc}", file=sys.stderr, flush=True)
        return 78
    for problem in config.get("problems", []):
        print(f"Skipped inventory row: {problem}", flush=True)
    print(f"Approved inventory loaded from {Path(path).name}: {len(config['devices'])} devices, "
          f"{sum(1 for d in config['devices'] if d.get('active', True) and d.get('url'))} active", flush=True)
    os.execv(sys.executable, [sys.executable, "-u", "/app/reliability.py", "--config", path,
                              "--spool", "/state/collector-spool.sqlite3", "--watch"])


if __name__ == "__main__":
    raise SystemExit(main())

