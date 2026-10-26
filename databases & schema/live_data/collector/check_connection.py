"""Test one thermostat from inside the collector container (read-only GET requests).

  python /app/check_connection.py TARA-1308        by thermostat_id (active or pending)
  python /app/check_connection.py --ip 10.1.2.3    by IP; the IP must be in the inventory

Only addresses listed in the inventory as active or pending are ever contacted,
so this never probes devices IT has not approved.
"""

import asyncio
import sys

import httpx

from inventory import find_inventory
from reliability import PollError, fetch_device_info, fetch_info
from start import testable_devices, validate_live_inventory

MODES = {0: "Off", 1: "Heat", 2: "Cool", 3: "Auto"}
STATES = {0: "Idle", 1: "Heating", 2: "Cooling", 3: "Lockout", 4: "Error"}


def pick_device(devices, device_id=None, ip=None):
    for device in devices:
        if (device_id and device["thermostat_id"] == device_id) or (ip and device.get("ip_address") == ip):
            return device
    if ip:
        raise ValueError(f"{ip} is not an active or pending row in the inventory, so it will not be contacted")
    raise ValueError("Device ID is absent, retired, or has no IP in the approved inventory")


async def check(device_id=None, ip=None, details=False):
    if ip is None and not details:
        # Ted's original path: one /query/info request for an active device.
        config = validate_live_inventory(str(find_inventory()))
        device = next((d for d in config["devices"] if d["thermostat_id"] == device_id), None)
        if device is None or not device.get("active", True) or not device.get("url"):
            raise ValueError("Device ID is absent or inactive in the approved inventory")
    else:
        config, devices = testable_devices(str(find_inventory()))
        device = pick_device(devices, device_id, ip)
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        name, values, fields = await fetch_info(
            client, device["url"], config["request_timeout_seconds"],
            config["connect_timeout_seconds"])
        info = None
        if details:
            try:
                info = await fetch_device_info(client, device, config)
            except Exception:
                info = None
    if not details:
        print(f"GET /query/info succeeded for {device['thermostat_id']}: API name={name!r}, "
              f"spacetemp={values['spacetemp']}, absent_optional_fields={len(fields['absent_fields'])}")
        return
    print(f"OK  {device['thermostat_id']} ({device.get('status', 'active')}) at {device['ip_address']}")
    print(f"    Name on thermostat: {name}")
    if info:
        print(f"    Model {info['model']}, firmware {info['firmware']}, API v{info['api_ver']}")
    print(f"    Room {values['spacetemp']} F | heat setpoint {values['heattemp']} | cool setpoint {values['cooltemp']}")
    print(f"    Mode {MODES.get(values['mode'], values['mode'])} | now {STATES.get(values['state'], values['state'])}")
    if device.get("status") == "pending":
        print("    It answers. Change its status to 'active' in the sheet to start collecting.")


def describe_failure(outcome):
    if outcome.startswith("http_"):
        return f"thermostat returned HTTP {outcome[5:]}"
    return {
        "network_error": "DNS lookup or network connection failed",
        "timeout": "request timed out",
        "parse_error": "response was invalid JSON or had invalid /query/info fields",
        "api_error": "thermostat returned an API error response",
        "response_too_large": "response exceeded the size limit",
        "redirect_error": "thermostat redirected the request",
        "http_error": "HTTP request failed",
    }.get(outcome, outcome)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 2 and args[0] == "--ip":
        kwargs, label = {"ip": args[1], "details": True}, args[1]
    elif len(args) == 1 and not args[0].startswith("-"):
        kwargs, label = {"device_id": args[0], "details": True}, args[0]
    else:
        print("Usage: python /app/check_connection.py THERMOSTAT_ID | --ip ADDRESS", file=sys.stderr)
        return 2
    try:
        asyncio.run(check(**kwargs))
        return 0
    except PollError as exc:
        print(f"Connection test failed for {label}: {describe_failure(exc.outcome)}.", file=sys.stderr)
        if exc.outcome in ("timeout", "network_error"):
            print("Check: is the thermostat powered and on Wi-Fi, is the IP current, and has IT opened "
                  "the firewall for this IP?", file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(f"Connection test blocked: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
