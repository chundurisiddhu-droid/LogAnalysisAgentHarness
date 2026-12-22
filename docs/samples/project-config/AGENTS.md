# Project: Suzuki – Telematics Control Unit (TCU) — SAMPLE

## System overview
- The TCU collects trip data from the vehicle CAN bus and uploads it to the backend.
- Main components (log tag → code package):
  - `UPLINK`   → `com.example.tcu.uplink`   (upload scheduler, HTTP client, auth tokens)
  - `CANIF`    → `com.example.tcu.can`      (CAN interface, wake-up / sleep handling)
  - `PWRMGR`   → `com.example.tcu.power`    (ignition state machine)
  - `STORE`    → `com.example.tcu.storage`  (trip buffer on flash)

## Logs you will see
- `tcu_main_*.log`: main application log. Format:
  `YYYY-MM-DD HH:MM:SS.mmm LEVEL [TAG] [thread] message`
- `uplink_debug.zip`: verbose HTTP logs of the uplink client.
- `can_trace.txt`: decoded CAN frames. Timestamps are **seconds since boot**, not wall clock.
  Map them using the `BOOT time=` line in `tcu_main_*.log`.

## Known noise (ignore unless directly related)
- `WARN [CANIF] Frame 0x3E1 timeout` appears every boot; harmless.
- `ERROR [STORE] fsync slow (>200ms)` occurs under load; not a failure by itself.

## Expected behaviour reference
- After ignition ON, the uplink must resume within 30 s and upload buffered trips.
- Auth tokens expire after 60 min and must be refreshed before any upload.

## Reporting rules for this project
- Always name the ignition cycle (ON/OFF times) the failure belongs to.
- Mention the firmware version from the `BOOT` line.
