---
name: tcu-uplink-sessions
description: How TCU uplink sessions, auth tokens and wake-up handling work, and how to diagnose "upload stops" bugs. Use when logs show UPLINK errors, HTTP 401/403, or uploads not resuming after ignition or CAN wake-up.
---

# Diagnosing TCU uplink session problems (SAMPLE)

## Lifecycle
1. `PWRMGR` reports ignition ON → `UplinkScheduler.onWake()`.
2. Scheduler checks `TokenManager.isValid()`; if expired → `TokenManager.refresh()`.
3. Upload loop runs every 10 s while ignition is ON.

## Checklist
1. Find each ignition cycle: `grep "IGN state"` in `tcu_main_*.log`.
2. For the failing cycle, look for `onWake` and the first `UPLINK` line after it.
3. Look for `401`, `TokenExpired`, `refresh skipped`, `refresh failed`.
4. Check whether `refresh()` ran **after** wake-up (it is sometimes skipped when
   the wake-up source is CAN instead of ignition).
5. Use `graph_locate` on stack frames to confirm the code path, then
   `graph_path` from `UplinkScheduler.onWake` to `TokenManager.refresh`.

## Typical root causes
| Symptom | Likely cause |
|---------|-------------|
| 401 loop after wake-up | Token not refreshed on CAN wake-up path |
| No UPLINK lines at all | Scheduler not started; check `PWRMGR` state machine |
| Uploads resume after ~60 min | Token refreshed only by periodic timer |
