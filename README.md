# Bluetti Monitor

Local, read-only web monitor that reads BLUETTI power stations over Bluetooth LE
and shows live battery data in the browser on the same PC.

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
./bluetti-monitor.sh               # start the monitor
./bluetti-monitor.sh scan          # list nearby stations
./bluetti-monitor.sh serve --demo  # simulated data
```

The same commands through the installed entry point:

```bash
bluetti-monitor scan                 # list nearby BLUETTI stations
bluetti-monitor serve                # find the station and open http://127.0.0.1:8765/
bluetti-monitor serve --address AA:BB:CC:DD:EE:FF --interval 20
bluetti-monitor serve --demo         # simulated data, no Bluetooth needed
```

The dashboard keeps values in memory only. Nothing is written to disk and no
command is ever sent to the station.

## Several stations

If there is more than one BLUETTI station nearby, open the panel and pick the one to read
in the **Estación** card (press «Buscar estaciones» first). Only one Bluetooth
connection is open at a time, so switching closes the previous one. Statistics
are stored separately for each station.

`--address AA:BB:CC:DD:EE:FF` starts with a given station without scanning.

## Tests

```bash
pytest
```

## Layout

- `bluetti_monitor/state.py`: snapshot model and JSON contract.
- `bluetti_monitor/reading.py`: decodes bluetti-bt-lib output.
- `bluetti_monitor/ble.py`: scan, and encrypted register reads.
- `bluetti_monitor/poller.py`: poll loop, state hub and reconnect backoff.
- `bluetti_monitor/manager.py`: station scan and selection (switches the active poller).
- `bluetti_monitor/server.py`: HTTP routes, `/api/state` and SSE `/api/events`.
- `bluetti_monitor/web/`: Spanish UI (HTML, CSS and vanilla JavaScript).
- `bluetti_monitor/cli.py`: command line entry point.
