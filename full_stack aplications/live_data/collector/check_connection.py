"""Check one approved thermostat from inside the collector container."""

import asyncio
import sys

import httpx

from reliability import PollError, fetch_info
from start import validate_live_inventory


async def check(device_id):
    config = validate_live_inventory("/inventory/devices.json")
    device = next((item for item in config["devices"] if item["thermostat_id"] == device_id), None)
    if device is None or not device.get("active", True):
        raise ValueError("Device ID is absent or inactive in the approved inventory")
    from addresses import resolve_for_check
    device = resolve_for_check(device, config)
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        name, values, details = await fetch_info(
            client, device["url"], config["request_timeout_seconds"],
            config["connect_timeout_seconds"])
    if device.get('expected_api_name'):
        from addresses import name_key
        if name_key(name) != name_key(device['expected_api_name']):
            raise ValueError('API name does not match expected_api_name')
    print(f"GET /query/info succeeded for {device_id}: API name={name!r}, "
          f"spacetemp={values['spacetemp']}, absent_optional_fields={len(details['absent_fields'])}")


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
    if len(args) != 1:
        print("Usage: python /app/check_connection.py THERMOSTAT_ID", file=sys.stderr)
        return 2
    try:
        asyncio.run(check(args[0]))
        return 0
    except PollError as exc:
        print(f"Connection test failed for {args[0]}: {describe_failure(exc.outcome)}.",
              file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(f"Connection test blocked: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

