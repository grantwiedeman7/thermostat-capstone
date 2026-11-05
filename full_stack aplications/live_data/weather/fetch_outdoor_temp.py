import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests
import psycopg2

STATION = "KCOU"
URL = f"https://api.weather.gov/stations/{STATION}/observations"
HEADERS = {"User-Agent": "thermostat-capstone (gwnh8@umsystem.edu)"}
INTERVAL_MINUTES = int(os.environ.get("FETCH_INTERVAL_MINUTES", "15"))
LOOKBACK_HOURS = int(os.environ.get("LOOKBACK_HOURS", "24"))


def db_config():
    # All settings come from the environment (set by docker compose).
    return {
        "host": os.environ["DB_HOST"],
        "port": int(os.environ.get("DB_PORT", "5432")),
        "dbname": os.environ["DB_NAME"],
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
    }


def c_to_f(celsius):
    return round(celsius * 9 / 5 + 32, 1)


def fetch_recent():
    """Get every reading from the last LOOKBACK_HOURS hours."""
    start = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    params = {"start": start.strftime("%Y-%m-%dT%H:%M:%SZ")}
    r = requests.get(URL, headers=HEADERS, params=params, timeout=15)
    r.raise_for_status()

    readings = []
    for feature in r.json()["features"]:
        props = feature["properties"]
        temp_c = props["temperature"]["value"]
        if temp_c is not None:  # skip readings with no temperature
            readings.append((props["timestamp"], temp_c))
    return readings


def save_all(readings):
    """Insert each reading; duplicates are skipped. Returns how many were new."""
    new_count = 0
    conn = psycopg2.connect(**db_config())
    try:
        with conn, conn.cursor() as cur:
            for observed_at, temp_c in readings:
                cur.execute(
                    """INSERT INTO outdoor_temps (station_id, observed_at, temp_c, temp_f)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    (STATION, observed_at, temp_c, c_to_f(temp_c)),
                )
                new_count += cur.rowcount
    finally:
        conn.close()
    return new_count


def run_once():
    readings = fetch_recent()
    new_count = save_all(readings)
    print(f"Checked {len(readings)} readings, saved {new_count} new", flush=True)


if __name__ == "__main__":
    if "--once" in sys.argv:
        run_once()
    else:
        print(
            f"Fetching outdoor temperature every {INTERVAL_MINUTES} minutes "
            f"(looking back {LOOKBACK_HOURS} hours)",
            flush=True,
        )
        while True:
            try:
                run_once()
            except Exception as e:
                print(f"Error: {e}", flush=True)
            time.sleep(INTERVAL_MINUTES * 60)