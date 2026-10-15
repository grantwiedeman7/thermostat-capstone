import os
import requests
import psycopg2

URL = "https://api.weather.gov/stations/KCOU/observations/latest"
HEADERS = {"User-Agent": "thermostat-capstone (gwnh8@umsystem.edu)"}


def c_to_f(celsius):
    return round(celsius * 9 / 5 + 32, 1)


def fetch_latest():
    r = requests.get(URL, headers=HEADERS, timeout=10)
    r.raise_for_status()
    props = r.json()["properties"]
    return props["timestamp"], props["temperature"]["value"]


def save(observed_at, temp_c, temp_f):
    conn = psycopg2.connect(
        host="127.0.0.1",
        port=5433,
        dbname="thermostat_capstone_dummy",
        user="capstone_dummy",
        password=os.environ["DUMMY_DB_PASSWORD"],
    )
    with conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO outdoor_temps (observed_at, temp_c, temp_f)
               VALUES (%s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (observed_at, temp_c, temp_f),
        )
    conn.close()


if __name__ == "__main__":
    observed_at, temp_c = fetch_latest()
    if temp_c is None:
        print("No temperature in latest reading, skipping")
    else:
        temp_f = c_to_f(temp_c)
        save(observed_at, temp_c, temp_f)
        print(f"Saved {observed_at}: {temp_c}°C / {temp_f}°F")