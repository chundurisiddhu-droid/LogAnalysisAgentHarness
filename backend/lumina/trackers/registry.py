"""Pick the adapter for a project's tracker settings."""

import httpx

from lumina.trackers.base import ConnectionConfig, TrackerAdapter, TrackerError
from lumina.trackers.demo import DemoAdapter
from lumina.trackers.jira import JiraAdapter
from lumina.trackers.rtc import RtcAdapter

# Tests replace this to talk to a fake Jira or RTC server.
transport: httpx.BaseTransport | None = None


def make_adapter(config: ConnectionConfig) -> TrackerAdapter:
    if config.mode == "demo":
        return DemoAdapter(config)
    if config.kind == "jira":
        return JiraAdapter(config, transport)
    if config.kind == "rtc":
        return RtcAdapter(config, transport)
    raise TrackerError(f"Unknown tracker type {config.kind}.")
