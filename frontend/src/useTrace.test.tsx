import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, type TraceEvent } from "./api";
import { useTrace } from "./useTrace";

/** The live connections this page has asked for. */
let streams: FakeSource[] = [];
class FakeSource {
  static CLOSED = 2;
  readyState = 1;
  onmessage: ((m: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {
    streams.push(this);
  }
  close() {
    this.readyState = FakeSource.CLOSED;
  }
  send(e: TraceEvent) {
    this.onmessage?.({ data: JSON.stringify(e) });
  }
}

const step = (id: number, kind = "status"): TraceEvent => ({ id, turn_id: 1, kind, data: {}, created_at: "" });
const open = () => streams.filter((s) => s.readyState !== FakeSource.CLOSED);
const answer = (...events: TraceEvent[]) => ({ events, last_id: events.at(-1)?.id ?? 0 });

let hidden = false;
async function look(away: boolean) {
  hidden = away;
  await act(async () => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

beforeEach(() => {
  streams = [];
  hidden = false;
  vi.stubGlobal("EventSource", FakeSource);
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Following an investigation", () => {
  it("loads its steps once, then follows from the last one", async () => {
    vi.spyOn(api, "events").mockResolvedValue(answer(step(1), step(2)));
    const heard: number[] = [];
    const { result, unmount } = renderHook(() => useTrace("i1", (e) => heard.push(e.id)));
    await waitFor(() => expect(result.current.events.map((e) => e.id)).toEqual([1, 2]));
    expect(open().map((s) => s.url)).toEqual(["/api/v1/investigations/i1/stream?after=2"]);
    act(() => open()[0].send(step(3)));
    act(() => open()[0].send(step(3)));
    expect(result.current.events.map((e) => e.id)).toEqual([1, 2, 3]);
    expect(heard).toEqual([3]);
    unmount();
    expect(open()).toHaveLength(0);
  });

  it("puts a step that comes late in its place, and takes none twice", async () => {
    vi.spyOn(api, "events").mockResolvedValue(answer(step(1), step(2)));
    const heard: number[] = [];
    const { result } = renderHook(() => useTrace("i1", (e) => heard.push(e.id)));
    await waitFor(() => expect(open()).toHaveLength(1));
    for (const id of [2, 4, 3, 4, 5]) act(() => open()[0].send(step(id)));
    expect(result.current.events.map((e) => e.id)).toEqual([1, 2, 3, 4, 5]);
    expect(heard).toEqual([4, 3, 5]);
  });

  it("loads a long conversation in pages, not step by step", async () => {
    const all = Array.from({ length: 5003 }, (_, n) => step(n + 1));
    const events = vi
      .spyOn(api, "events")
      .mockImplementation(async (_, after = 0) => answer(...all.filter((e) => e.id > after).slice(0, 5000)));
    const { result } = renderHook(() => useTrace("i1"));
    await waitFor(() => expect(result.current.events).toHaveLength(5003));
    expect(events.mock.calls.map((c) => c[1])).toEqual([0, 5000]);
    expect(open().map((s) => s.url)).toEqual(["/api/v1/investigations/i1/stream?after=5003"]);
  });

  it("holds no connection in a tab in the background, and catches up when it is looked at", async () => {
    const events = vi.spyOn(api, "events").mockResolvedValue(answer(step(1)));
    const heard: string[] = [];
    const { result } = renderHook(() => useTrace("i1", (e) => heard.push(e.kind)));
    await waitFor(() => expect(open()).toHaveLength(1));

    await look(true);
    expect(open()).toHaveLength(0);

    events.mockResolvedValue(answer(step(2), step(3, "turn_finished")));
    await look(false);
    expect(events).toHaveBeenLastCalledWith("i1", 1);
    expect(result.current.events.map((e) => e.id)).toEqual([1, 2, 3]);
    expect(heard).toEqual(["status", "turn_finished"]); // the page loads the new status
    expect(open().map((s) => s.url)).toEqual(["/api/v1/investigations/i1/stream?after=3"]);
  });

  it("opens in the background without a connection", async () => {
    hidden = true;
    vi.spyOn(api, "events").mockResolvedValue(answer(step(1)));
    const { result } = renderHook(() => useTrace("i1"));
    await waitFor(() => expect(result.current.events).toHaveLength(1));
    expect(streams).toHaveLength(0);
    await look(false);
    expect(open()).toHaveLength(1);
  });

  it("follows also when catching up fails, and keeps one connection however often someone looks", async () => {
    const events = vi.spyOn(api, "events").mockResolvedValue(answer(step(1)));
    renderHook(() => useTrace("i1"));
    await waitFor(() => expect(open()).toHaveLength(1));
    events.mockRejectedValue(new Error("offline"));
    for (const away of [true, false, true, false]) await look(away);
    expect(open().map((s) => s.url)).toEqual(["/api/v1/investigations/i1/stream?after=1"]);
  });

  it("connects again after an error answer, but not from the background", async () => {
    vi.spyOn(api, "events").mockResolvedValue(answer(step(1)));
    renderHook(() => useTrace("i1"));
    await waitFor(() => expect(open()).toHaveLength(1));
    vi.useFakeTimers();
    const refused = () => {
      const s = open()[0];
      s.close();
      act(() => s.onerror?.());
    };
    refused();
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(open()).toHaveLength(1);
    refused();
    await look(true);
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(open()).toHaveLength(0);
  });
});
