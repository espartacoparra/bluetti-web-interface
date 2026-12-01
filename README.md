# AC50B dashboard

Local, read-only web dashboard that reads a BLUETTI AC50B over Bluetooth LE and
shows live battery data in the browser on the same PC.

## Requirements

- Python 3.11 or newer (developed with 3.14).
- A Bluetooth adapter with BlueZ running (Linux). Your user must be allowed to use it.
- Close the official BLUETTI phone app while the dashboard is running: the station
  accepts only one BLE connection at a time.

## Install

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

## Usage

From the project folder, the launcher works from any directory:

```bash
./ac50b.sh               # start the dashboard
./ac50b.sh scan          # list nearby stations
./ac50b.sh serve --demo  # simulated data
```

The same commands through the installed entry point:

```bash
ac50b scan                 # list nearby AC50B stations
ac50b serve                # find the station and open http://127.0.0.1:8765/
ac50b serve --address AA:BB:CC:DD:EE:FF --interval 20
ac50b serve --demo         # simulated data, no Bluetooth needed
```

The dashboard keeps values in memory only. Nothing is written to disk and no
command is ever sent to the station.

## Several stations

If there is more than one AC50B nearby, open the panel and pick the one to read
in the **Estación** card (press «Buscar estaciones» first). Only one Bluetooth
connection is open at a time, so switching closes the previous one. Statistics
are stored separately for each station.

`--address AA:BB:CC:DD:EE:FF` starts with a given station without scanning.

## Tests

```bash
pytest
```

## Layout

- `ac50b/state.py`: snapshot model and JSON contract.
- `ac50b/reading.py`: decodes bluetti-bt-lib output.
- `ac50b/ble.py`: scan, and encrypted register reads.
- `ac50b/poller.py`: poll loop, state hub and reconnect backoff.
- `ac50b/manager.py`: station scan and selection (switches the active poller).
- `ac50b/server.py`: HTTP routes, `/api/state` and SSE `/api/events`.
- `ac50b/web/`: Spanish UI (HTML, CSS and vanilla JavaScript).
- `ac50b/cli.py`: command line entry point.
