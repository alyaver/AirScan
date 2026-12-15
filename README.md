# AirScan

AirScan is an ESP32-based Wi-Fi scanner intended to detect nearby wireless networks and transmit signal data to a local PC application for analysis.

## Current status

The repository contains ESP32 firmware that scans nearby Wi-Fi networks and
writes version-1 newline-delimited JSON messages to USB serial.

For the confirmed firmware baseline, current serial-output limitations, and
planned development boundary, see
[docs/current-development-baseline.md](docs/current-development-baseline.md).

The version-1 firmware-to-backend serial contract is defined in
[docs/serial-protocol.md](docs/serial-protocol.md).

The version-1 backend recording schemas are defined in
[docs/storage-schema.md](docs/storage-schema.md). These schemas do not enable
recording or persistent storage by themselves.

## Local application

The repository includes a FastAPI backend and React dashboard for local live
monitoring. The backend receives version-1 NDJSON scan messages from one ESP32
USB serial port, keeps the current connection and latest-scan state in memory,
and publishes it through REST and WebSocket endpoints. The dashboard receives
live updates through the Vite WebSocket proxy and displays serial/device state,
recording state, and nearby Wi-Fi networks.

The dashboard provides an explicit Start Recording action with an approved
session label and optional notes. The backend persists that metadata in a new
recoverable temporary session with a UUID4 identity. The recording coordinator
can also stop at a serialized scan boundary and atomically finalize a session
without closing the serial device. Accepted live scan results are recorded only
during an active session, while live monitoring itself never starts recording.
The dashboard provides Start/Stop controls and reports backend-authoritative
session duration, scan count, and unique BSSID count. A serial disconnect or
backend shutdown preserves the current temporary session, records an
interruption without fabricating scans, and resumes the same session after a
serial reconnection. On startup, the backend also discovers crash-left temporary
sessions. The dashboard exposes explicit Recover, Keep for inspection, and
Abandon actions; it never silently removes recovery artifacts.

## Run the local application

After completing the frontend and backend setup steps, start both development
servers from the repository root:

```powershell
cd C:\Users\alyav\AirScan
npm install
npm run dev
```

This starts the FastAPI backend at `http://127.0.0.1:8000` and the Vite
frontend at `http://127.0.0.1:5173`. Press `Ctrl+C` once to stop both servers.

The frontend server uses port `5173` with strict port binding. If startup
reports that the port is already in use, stop the existing Vite process before
running `npm run dev` again. The dashboard WebSocket connects to `/api/live`,
which Vite proxies to the backend at `127.0.0.1:8000`.

## Serial-port configuration

The backend lists locally detected serial devices at `GET /api/serial/ports`.
Set `AIRSCAN_SERIAL_PORT` to a Windows port such as `COM7` before running
`npm run dev`; the backend then opens that explicitly configured port
automatically at startup. For the current PowerShell session:

```powershell
$env:AIRSCAN_SERIAL_PORT = "COM7"
npm run dev
```

If no port is configured, the backend remains available without claiming a
device; choose and open one through `PUT /api/serial/connection` with
`{"port":"COM7"}`. If a configured port is unavailable or currently held by
another program, the backend remains running and reports the connection error.
The selected port uses `AIRSCAN_SERIAL_BAUD_RATE`, which defaults to `115200`.
The backend opens and owns one port only. Close PlatformIO Serial Monitor before
starting AirScan because it cannot share the same COM port. Its serial reader
validates and normalizes accepted version-1 protocol messages before publishing
live state.

The current device state is available from `GET /api/serial/state`. It reports
USB serial/device activity such as `CONNECTED_IDLE` or `CONNECTED_SCANNING`; it
does not claim that the ESP32 is associated with a Wi-Fi network. After an
unexpected serial error, the selected port is retained and can be retried with
`POST /api/serial/reconnect`.

## Recording recovery

`GET /api/recovery/sessions` lists valid crash-left `.json.tmp` session files
and retained files that cannot be safely validated. `POST /api/recovery/sessions/{session_id}`
requires a JSON action of `recover`, `keep`, or `abandon`. Recover atomically
publishes a finalized session with status `recovered` and preserves all valid
observations. Keep and Abandon leave the temporary artifact intact while storing
the explicit user decision under `data/recovery/`.

`GET /api/device/status` adds parser and reader diagnostics to this state, and
`GET /api/scans/latest` returns the latest accepted terminal scan (normalized
network observations or its terminal scan error). These are process-memory
snapshots; completed recording artifacts are stored separately in `master.jsonl`
and finalized session files.

`GET /api/sessions` provides a read-only, newest-first index of finalized
session metadata and crash-left temporary sessions. It does not load observations
for analysis, marks temporary artifacts with `is_temporary`, and reports invalid
session files separately without hiding or changing them.

`GET /api/sessions/{session_id}` loads one finalized session for analysis and
strictly validates its versioned metadata, observations, declared counters, and
scan IDs. Temporary sessions must first be handled through recovery. The loader
rejects malformed, duplicate, and oversized artifacts with controlled errors.

`GET /api/analysis/bssids` accepts one or more repeated `session_id` query
parameters and returns BSSIDs observed in at least two scans across those
selected finalized sessions. Each result separates scan and session counts and
includes per-session timestamps, labels, observed channels, and RSSI summaries.

`GET /api/analysis/ssids` provides complementary SSID recurrence metrics while
retaining every distinct BSSID behind a name. SSID matches are explicitly weaker
evidence than BSSID matches and do not identify a unique device. Hidden SSIDs
are isolated by BSSID rather than merged into one anonymous network.

For the live dashboard, `GET /api/live` returns an immediate snapshot of the
connection state, latest network observations, most recent scan time, accepted
terminal scan count since the current serial connection, and any current error.
It never waits for a new scan and does not create data files.

`WS /api/live` sends the same current snapshot immediately, then broadcasts
`connection_state`, `scan_update`, and `recording_status` events. Each browser
has a bounded event queue, so a slow or disconnected browser cannot block serial
ingestion or other connected clients; it receives the newest available snapshot
after it catches up.

The dashboard connection component consumes `WS /api/live` and displays the
ESP32 USB serial/device state, selected port, and last message/scan times. It
explicitly does not represent Wi-Fi access-point association.

The dashboard also shows the networks from the latest completed scan, with
SSID, BSSID, RSSI, channel, encryption, and last-observed time. It keeps
different BSSIDs separate even when they advertise the same SSID, labels empty
SSIDs as hidden networks, and can sort the latest scan by RSSI or SSID.

Live monitoring and recording are separate. Receiving or viewing live scans does
not create the configured data directory, master dataset, or session files until
the user explicitly starts a recording session.

## Live-monitoring end-to-end checklist

For the physical Windows/ESP32 validation procedure, including connection-loss,
browser WebSocket, scan-table, error-state, and no-persistence checks, see
[docs/live-monitoring-checklist.md](docs/live-monitoring-checklist.md).

For the recording vertical-slice validation procedure, including master/session
consistency and disconnect/reconnect behavior, see
[docs/recording-checklist.md](docs/recording-checklist.md).
