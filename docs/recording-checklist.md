# AirScan Recording Vertical-Slice Checklist

Use this checklist to validate reliable user-controlled recording with a physical
ESP32 on Windows. Complete the live-monitoring setup in
[live-monitoring-checklist.md](live-monitoring-checklist.md) first.

## Preconditions

1. Start the local application and connect the ESP32 until the dashboard shows
   `CONNECTED_IDLE` or `CONNECTED_SCANNING` and the live table updates.
2. Confirm the recording status is **Inactive** before starting.
3. Identify the configured data directory. It defaults to:

   ```text
   C:\Users\alyav\AirScan\data
   ```

## Record a labeled session

1. In the dashboard, select `Baseline`, `Police Observed`, or `Unknown` and
   optionally add notes.
2. Select **Start recording**. Confirm the dashboard immediately shows the
   active label, session ID, duration, scan count, and unique BSSID count.
3. Let scanning run for a meaningful sample. The Phase 4 milestone target is a
   30-minute physical recording.
4. Confirm the live network table continues changing independently while the
   recording counters increase.
5. Select **Stop recording**. Confirm the serial connection remains active and
   live scans continue after recording becomes **Inactive**.

## Verify durable artifacts and consistency

1. Inspect the configured data directory:

   ```powershell
   Get-ChildItem -Force C:\Users\alyav\AirScan\data
   Get-ChildItem -Force C:\Users\alyav\AirScan\data\sessions
   ```

2. Confirm `master.jsonl` exists after at least one accepted recorded scan and
   one finalized `sessions\*.json` file exists. The normal Stop path must not
   leave a `sessions\*.json.tmp` file.
3. Run the read-only consistency report from the backend environment:

   ```powershell
   cd C:\Users\alyav\AirScan\backend
   .venv\Scripts\python.exe -c "from pathlib import Path; from app.storage.consistency import inspect_storage_consistency; print(inspect_storage_consistency(Path('../data')))"
   ```

4. Confirm the session scan count, unique-BSSID count, observations, and master
   records agree. Do not edit `master.jsonl` or session files during this check.

## Verify disconnect and recovery

1. Start another labeled recording and wait for at least one recorded scan.
2. Disconnect the ESP32 USB cable. Confirm recording changes to **INTERRUPTED**,
   the session ID remains visible, and no fabricated scan count appears during
   the gap.
3. Reconnect the ESP32 and use `POST /api/serial/reconnect` if needed. Confirm
   the same session ID resumes and subsequent scans increment its existing
   counters.
4. To test crash recovery, stop the backend while a session is recording, then
   restart it. The dashboard **Session recovery** panel should list the retained
   temporary session.
5. Test **Keep for inspection** and confirm the temporary file remains. Test
   **Recover session** and confirm the final session file has `status` equal to
   `recovered` with the original observations intact. **Abandon session** records
   an explicit decision but intentionally also preserves the temporary artifact.

## Automated regression checks

```powershell
cd C:\Users\alyav\AirScan\backend
.venv\Scripts\python.exe -m pytest

cd ..\frontend
npm test
npm run lint
npm run build
```