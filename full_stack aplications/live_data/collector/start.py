"""Require explicit approval of a real inventory before the collector runs."""

import ipaddress
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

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
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Inventory root must be a JSON object")
    if raw.get("approved_for_polling") is not True:
        raise ValueError("Inventory approved_for_polling must be true")
    config = load_config(path)
    if any(device.get('require_dynamic_address') and device.get('active', True)
           for device in raw.get('devices', []) if isinstance(device, dict)):
        if (environment.get('ENABLE_ADDRESS_UPDATES') != 'YES'
                or (config.get('address_updates') or {}).get('enabled') is not True):
            raise ValueError('Roster approvals require dynamic address updates')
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
    for key in ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD"):
        value = environment.get(key, "")
        if not value or value.startswith("replace_with_"):
            raise ValueError(f"Set {key} to an approved database value")
    return config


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
        }
        for device in config["devices"] if device.get("active", True)
    ]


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
    path = "/inventory/devices.json"
    try:
        if args == ["--list"]:
            print(json.dumps({"devices": approved_active_devices(path)}))
            return 0
        if len(args) == 2 and args[0] == "--select":
            selected = select_device(approved_active_devices(path), args[1])
            print(selected["thermostat_id"])
            return 0
        if args:
            raise ValueError("Use --list, --select VALUE, or no arguments to start collection")
        config = validate_live_inventory(path)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"Collector approval check failed: {exc}", file=sys.stderr, flush=True)
        return 78
    print(f"Approved inventory loaded: {len(config['devices'])} devices, "
          f"{sum(device.get('active', True) for device in config['devices'])} active", flush=True)
    os.execv(sys.executable, [sys.executable, "-u", "/app/reliability.py",
                              "--config", path, "--spool", "/state/collector-spool.sqlite3"])


if __name__ == "__main__":
    raise SystemExit(main())

