---
name: log-reading
description: Practical rules for reading device and service logs as evidence - time windows, clocks, noise, retries, stack traces and comparing with a good run. Read it before checking a branch against the logs or when the logs come from several files or devices.
---
# Reading logs as evidence

## Find the window first
- Start from the symptom the ticket describes and its time, if given. Find the first line
  that shows the symptom, then look back: the cause is usually before the loudest error.
- Use `log_inventory` to see which file covers which time span, and `log_slice` to read
  several files merged by time around one moment.

## Clocks
- Files from different devices or processes may use different clocks (local time, UTC,
  uptime since boot, a monotonic counter). Before you compare times across files, find one
  event that both files show (a connection, a request and its answer) and work out the
  offset. Write the offset into your notes and say in the report when it matters.
- A reboot resets uptime clocks: look for a boot banner before you trust an order.

## Noise and signal
- An error that also appears in the hours before the failure, at the same rate, is
  probably noise. Check with `error_groups` across the whole file before you build on it.
- Repeated retries show a loop, not many separate failures: count them once and find what
  started the loop.
- "Started", "sending" or "calling" shows an attempt. Look for the line that shows the
  result (connected, sent, OK, the answer) before you call the step healthy.

## Stack traces and exceptions
- Use `stacktraces` to group them. The first frame in the product's own code is usually
  the place to look; with a code graph, `graph_locate` maps a frame to its function.
- An exception that is caught and logged at a low level may still change what happens
  next: check the lines right after it.

## Comparing with a good run
- A file marked "good run" in `log_inventory` is a log of the same steps from a run that
  worked. Searches leave it out unless you name it.
- Line both logs up at the last step that surely went well in both: the user's action, the
  end of a call, a connection. Search both files for it, and mind that the step can come
  more than once: take the one right before the symptom. Then call `compare_runs`.
- Start with the first difference and work forward. Another order of the same steps and a step
  that is missing between two that are there say more than a line that only one log has.
- Ask of each difference: is it on the path to the symptom (in the code, or by the component
  and the ids in the line)? Does it also happen in healthy periods of the log with the problem?
  If not on the path, or also in healthy periods, set it aside and say why.
- The good run can be a different day, device, load or software version. Then many differences
  are expected; keep to the components of the failure (`only`).
- The first difference that leads to the symptom is strong evidence: cite the line of each log
  (in a fault tree: source `good_run_diff`). A line that is missing in one log is a pointer, not
  a proof.

## Citing
- Cite the exact lines (`/inputs/<file>:<line>` or `:<first>-<last>`) that show what you
  claim, not the nearest error. Keep ranges short; at most 200 lines.
- When a search finds nothing, say what you searched (pattern, files, window, levels):
  "found nothing" and "didn't look" must look different.
