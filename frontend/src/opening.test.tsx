import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { giveLetters, makeGraph, makeLetters } from "./opening/codeGraph";
import { frameOf, places } from "./opening/frame";
import { dayOf, whichOpening } from "./opening/when";

const KEY = "lumina.opening";
const today = () => dayOf(new Date());

describe("when an opening plays", () => {
  const base = { path: "/", last: null, today: "2026-12-24", lessMotion: false };

  it("plays the full one once, then the small one on the first visit of a later day", () => {
    expect(whichOpening(base)).toBe("full");
    expect(whichOpening({ ...base, last: "2026-12-24" })).toBeNull();
    expect(whichOpening({ ...base, last: "2026-12-23" })).toBe("small");
  });

  it("never plays on shared links, in LUMINA Admin or with less motion", () => {
    for (const path of ["/investigations/i1", "/investigations/i1/report/2", "/new", "/admin", "/graphs/BRK"]) {
      expect(whichOpening({ ...base, path })).toBeNull();
      expect(whichOpening({ ...base, path, last: "2026-12-01" })).toBeNull();
    }
    expect(whichOpening({ ...base, lessMotion: true })).toBeNull();
  });

  it("counts days in the reader's time zone", () => {
    expect(dayOf(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });
});

/** Letters are as wide as half their height; everything else a canvas does is ignored. */
function pen(): CanvasRenderingContext2D {
  const letter = { width: 50, actualBoundingBoxLeft: -5, actualBoundingBoxRight: 45 };
  const known: Record<string, unknown> = { measureText: () => letter, canvas: { width: 1, height: 1 } };
  return new Proxy(known, {
    get: (o, k: string) => (k in o ? o[k] : () => undefined),
    set: () => true,
  }) as unknown as CanvasRenderingContext2D;
}

describe("the code graph of the opening", () => {
  it.each([
    [1536, 730],
    [1280, 580],
    [2560, 1080],
    [1000, 1100],
  ])("leads from the error to the root cause and has a point for every letter, at %i x %i", (w, h) => {
    const f = frameOf(w, h);
    expect(f.w).toBeGreaterThanOrEqual(1536 - 0.01); // the sheet always covers the window
    expect(f.h).toBeGreaterThanOrEqual(800 - 0.01);
    const { error, root } = places(f);
    const g = makeGraph(f, error, root);
    const [first, last] = [g.nodes[g.path[0]], g.nodes[g.path[g.path.length - 1]]];
    expect([first.x, first.y, last.x, last.y]).toEqual([...error, ...root]);
    for (let i = 1; i < g.path.length; i++) expect(g.nodes[g.path[i - 1]].to).toContain(g.path[i]);

    const letters = makeLetters(pen(), 104, f.w / 2 - 200, f.h / 2);
    giveLetters(g, letters);
    for (const s of letters.strokes) expect(s.nodes).toHaveLength(s.points.length);
    const used = letters.strokes.flatMap((s) => s.nodes);
    expect(new Set(used).size).toBe(used.length);
  });
});

describe("opening LUMINA", () => {
  const overlay = () => document.querySelector(".op");
  let draws = true;

  beforeEach(() => {
    draws = true;
    localStorage.clear();
    window.history.replaceState(null, "", "/");
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => (draws ? pen() : null)) as never);
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    // jsdom has no animations: enough of one that everything can be put on the clock.
    Element.prototype.animate = () => ({ pause() {}, cancel() {}, currentTime: 0 }) as unknown as Animation;
    vi.stubGlobal("fetch", async (url: string) => Response.json(url.includes("/search") ? { items: [], total: 0 } : []));
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    Reflect.deleteProperty(Element.prototype, "animate");
  });

  it("lies over the name page, and typing ends it", async () => {
    render(<App />);
    await waitFor(() => expect(overlay()).toBeTruthy()); // once it is known that no company sign-in is needed
    expect(overlay()!.getAttribute("aria-hidden")).toBe("true");
    await waitFor(() => expect(document.documentElement.className).toBe("opening-on"));
    await waitFor(() => expect(localStorage.getItem(KEY)).toBe(today())); // a reload now doesn't show it again

    const box = screen.getByLabelText(/Your name/);
    expect(document.activeElement).toBe(box); // the key that ends it is typed here
    expect(fireEvent.keyDown(box, { key: "S" })).toBe(true); // and isn't swallowed
    expect(document.documentElement.className).toBe("");
    await waitFor(() => expect(overlay()).toBeNull());

    fireEvent.change(box, { target: { value: "Sam Example" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue to LUMINA" }));
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeTruthy();
    expect(overlay()).toBeNull();
  });

  it("is still to come when the browser only loaded the page ahead", async () => {
    // Such a page, or one in a tab in the background, runs but gets no frames.
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (f: FrameRequestCallback) => frames.push(f));
    localStorage.setItem("lumina.userName", "Sam Example");
    render(<App />);
    await waitFor(() => expect(document.documentElement.className).toBe("opening-on"));
    expect(localStorage.getItem(KEY)).toBeNull();

    act(() => frames.splice(0).forEach((f) => f(performance.now()))); // now someone looks at it
    expect(localStorage.getItem(KEY)).toBe(today());
  });

  it("goes on when Alt is pressed for another window, or Enter is still held down", async () => {
    render(<App />);
    await waitFor(() => expect(document.documentElement.className).toBe("opening-on"));
    fireEvent.keyDown(document.body, { key: "Alt" });
    fireEvent.keyDown(document.body, { key: "Enter", repeat: true });
    expect(document.documentElement.className).toBe("opening-on");
    fireEvent.keyDown(document.body, { key: "Enter" });
    expect(document.documentElement.className).toBe("");
  });

  it("ends with a click, which presses nothing below it", async () => {
    localStorage.setItem("lumina.userName", "Sam Example");
    render(<App />);
    await waitFor(() => expect(document.documentElement.className).toBe("opening-on"));
    expect(fireEvent.mouseDown(overlay()!)).toBe(false); // the cursor stays where it was
    await waitFor(() => expect(overlay()).toBeNull());
    expect(window.location.pathname).toBe("/");
  });

  it("leaves someone who follows a shared link alone, and keeps the opening for later", () => {
    localStorage.setItem("lumina.userName", "Sam Example");
    window.history.replaceState(null, "", "/investigations");
    render(<App />);
    expect(overlay()).toBeNull();
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("moves only the logo on a later day, or nothing when there is no logo to see", async () => {
    localStorage.setItem("lumina.userName", "Sam Example");
    localStorage.setItem(KEY, "2026-01-01");
    render(<App />); // jsdom has no layout: like a hidden sidebar
    await waitFor(() => expect(overlay()).toBeNull());
    expect(localStorage.getItem(KEY)).toBe(today());
    cleanup();

    localStorage.setItem(KEY, "2026-01-01");
    vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
    render(<App />);
    await waitFor(() => expect(document.documentElement.className).toBe("opening-on"));
    expect(overlay()!.className).toBe("op op-small");
    fireEvent.mouseDown(await screen.findByRole("link", { name: "Investigations" }));
    expect(overlay()).toBeNull();
    expect(document.documentElement.className).toBe("");
  });

  it("opens LUMINA also when it can't be drawn", async () => {
    draws = false;
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    render(<App />);
    await waitFor(() => expect(overlay()).toBeNull());
    expect(log).toHaveBeenCalled();
    expect(document.documentElement.className).toBe("");
    await act(async () => {});
    expect(screen.getByLabelText(/Your name/)).toBeTruthy();
  });
});
