# AC50B live dashboard

Local, read-only web dashboard that reads a BLUETTI AC50B over Bluetooth LE and shows live
battery data in the browser on the same PC.

## Specs

- **S1** — User request: "tengo una estacion de carga de bluetti ac50b y lo que pasa es que solo
  puedo conectarme y ver los datos de la bateria desde el telefono, yo podria haccer una
  applicaccion para pc que pueda mostrarme los datos".
- **S2** — Project location: "este proyecto armemoslo en este directorio"
  (`/home/dev/Desktop/personal/bluetti`).
- **S3** — Form factor: local web dashboard (Python backend + browser UI), the option labelled
  "Dashboard web local (recomendado)".
- **S4** — Scope: "Solo lectura (recomendado)" — read-only; no write/control commands to the station.
- **S5** — Persistence: "No, solo en vivo" — no database, no history file, live values only.
- **S6** — Language: "Código en inglés, UI en español" — code, comments, commits and repository
  docs in English; user-visible UI copy in Spanish.

## Tasks

| ID | Spec | Route | Work unit |
|----|------|-------|-----------|
| T1 | S2, S3 | inline | Project skeleton: `pyproject.toml`, `.gitignore`, package layout, venv setup notes |
| T2 | S2, S4 | inline | Snapshot model + JSON contract + field decoding from `bluetti-bt-lib` (tests first) |
| T3 | S4, S5 | inline | BLE layer: scan, device recognition, encrypted read of AC50B registers, error mapping |
| T4 | S3, S5 | inline | Poller + state hub (in-memory only, no persistence) + reconnect/backoff |
| T5 | S3 | inline | HTTP server: static UI, `/api/state`, `/api/events` (SSE), traversal guard |
| T6 | S6 | inline | Spanish live UI: SOC ring, AC in/out, DC out, remaining time, status pill, sparkline |
| T7 | S1, S3 | inline | CLI (`scan`, `serve`), `--demo` mode, README + docs, end-to-end smoke check |

Verification: `pytest` suite per task plus a real end-to-end run of `--demo` (server + HTTP checks).

## Log

- **L1** — "tengo una estacion de carga de bluetti ac50b y lo que pasa es que solo puedo
  conectarme y ver los datos de la bateria desde el telefono, yo podria haccer una applicaccion
  para pc que pueda mostrarme los datos"
- **L2** — "este proyecto armemoslo en este directorio"
- **L3** — Decisions from the questionnaire: local web dashboard; read-only; no history/graphs
  server-side; code in English with Spanish UI.
- **L4** — Evidence gathered before implementation: `Patrick762/bluetti-bt-lib` 0.1.8 ships an
  AC50B driver (V2 IoT protocol, ECDH + AES-CBC handshake, GATT `ff01` notify / `ff02` write).
  Verified offline decode with the library mock client: SOC 78 %, time remaining 63 h,
  DC output 22 W. Environment: CachyOS, Python 3.14, bleak 3.1.0, `hci0` present, bluetooth active.
- **L5** — Hardware-free scope note: the station accepts one BLE connection at a time, so the
  official phone app must be closed while the dashboard polls. DC input (solar) is not validated
  upstream for AC50B and is therefore not shown.
