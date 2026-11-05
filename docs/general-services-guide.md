# Thermostat inventory: guide for General Services

You keep one spreadsheet, `thermostats.xlsx`. It lives on the lab computer in
`thermostat-capstone/databases & schema/live_data/inventory/`. That sheet is the
list of thermostats the system watches. Save it, and within about 30 seconds the
system follows it. Nothing needs restarting.

## The sheet

Only the **yellow columns** matter. The grey columns are IT's export, kept for reference (MAC address, access point, and so on).

| Column | What to put | Example |
| --- | --- | --- |
| `thermostat_id` | A permanent name: building-room. Letters, numbers, `-` only; no spaces | `TARA-1308` |
| `building` | Building name | `Tara` |
| `room` | Room or apartment number | `1308` |
| `status` | `active`, `pending`, or `retired` (pick from the dropdown) | `active` |
| `ip_address` | The thermostat's IP from IT | `10.44.0.11` |
| `notes` | Anything useful | `New unit, installed 11/3` |

What each status means:

- **active**: read every minute and shown on the dashboards (row turns green).
- **pending**: known, but not read yet. Use this while you wait for IT or to test (yellow).
- **retired**: removed from service. Its history stays (grey).
- **blank**: not a thermostat we track (for example, IT's other devices). It is ignored.

## Common jobs

**Add a thermostat**

1. Find its row by MAC address, or add a new row.
2. Fill in `thermostat_id`, `building`, `room`, and `ip_address`. Set `status` to `pending`. Save.
3. Test it. On the lab computer, run the menu (`manage-live-collector.ps1`) → **3. Test a thermostat by IP**.
   - **OK** shows the room temperature and model.
   - **Connection failed** means it isn't reachable. Check that it has power and Wi-Fi, that the IP is current, and that IT opened the firewall for it.
4. When the test says OK, change `status` to `active`. Save. Readings appear on the dashboard within a minute or two.

**IT gave a thermostat a new IP.** Change `ip_address` on the **same row**. Keep the same `thermostat_id`, so its history stays in one line on the charts.

**A thermostat was replaced.**

1. Set the old row's `status` to `retired`.
2. Add the new device as a **new row** with a new ID (for example `TARA-1308-B`).

**A thermostat is gone for good.** Set `status` to `retired`. Don't delete the row; the row is the record of it.

**Write it down.** Add a line to the **Change log** tab: date, who, ID, what changed.

## Check your work

- **Before or after saving:** menu → **4. Check the inventory sheet**. It lists every active, pending, and retired thermostat, plus any row it had to skip and why (for example, "IP 10.44.0.11 is already used by TARA-1308").
- **In Grafana** (http://localhost:3000 on the lab computer, Home dashboard):
  - **Fleet right now**: how many are reporting, how many are active but silent, and how many are pending.
  - **Inventory** (click the row to open it): every thermostat with its status, IP, model, last reading, and failures in a row.
  - **Recent inventory changes**: every add, IP change, status change, and removal, with the time it happened.

## If something goes wrong

| You see | It means | Do this |
| --- | --- | --- |
| A row is listed as skipped | That row has a mistake; all other rows still work | Fix what the message says, save |
| "Inventory could NOT be read" | The file is half-saved or a column header was renamed | Save again; keep the header row unchanged |
| Active, but "Active, not reporting" goes up | The thermostat stopped answering | Test it by IP (menu 3); check power, Wi-Fi, IP |
| You saved but nothing changed | The file is open and Excel hasn't finished saving, or it is saved somewhere else | Save, close Excel, wait 30 seconds; the file must be at `live_data/inventory/thermostats.xlsx` |

Rules that protect the network: the system only ever contacts IPs that are in this sheet as active or pending. Never type an address IT hasn't approved.
