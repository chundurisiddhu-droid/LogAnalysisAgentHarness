import { afterEach, describe, expect, it, vi } from "vitest";
import { graphApi, graphSignIn, type GraphBrief, type GraphVersion } from "./api";
import { graphText } from "./components/GraphLine";
import { fmtDay } from "./format";
import { getGraphToken, setAdminToken, setGraphToken } from "./identity";
import { uploadGraph } from "./uploader";

const brief: GraphBrief = {
  id: "g1", number: 2, status: "live", code_date: "2026-12-12", software_version: "24.12.1",
  built_at_commit: "49e4eb8", graphify_version: "0.9.111", live_at: null, deleted_at: null,
  label: "v2 · code date 2026-12-12 · software 24.12.1 · commit 49e4eb8",
};

describe("code graph labels", () => {
  it("shows the code date without a time-zone shift", () => {
    expect(fmtDay("2026-12-01")).toBe("01 Dec 2026");
  });
  it("names the live graph, or says there is none", () => {
    expect(graphText(brief)).toBe("Code graph v2 · code date 12 Dec 2026 · software 24.12.1");
    expect(graphText(null)).toBe("No code graph yet");
  });
});

describe("graph sign-in", () => {
  afterEach(() => {
    setAdminToken(null);
    setGraphToken("SUZ", null);
    vi.restoreAllMocks();
  });

  it("uses the LUMINA Admin's sign-in first, else the project's Graph Manager's", () => {
    setGraphToken("SUZ", "gm-token");
    expect(graphSignIn("SUZ")).toMatchObject({ token: "gm-token", admin: false });
    expect(graphSignIn("CLU").token).toBeNull();
    setAdminToken("admin-token");
    expect(graphSignIn("SUZ")).toMatchObject({ token: "admin-token", admin: true });
  });

  it("forgets a Graph Manager token the server no longer accepts", async () => {
    setGraphToken("SUZ", "old");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Sign in" }), { status: 401 }),
    );
    await expect(graphApi.version("SUZ", "v1")).rejects.toThrow("Sign in");
    expect(getGraphToken("SUZ")).toBeNull();
  });
});

describe("graph upload", () => {
  afterEach(() => vi.restoreAllMocks());

  it("continues from what the server already has", async () => {
    const v = { ...brief, id: "v3", status: "receiving", received: 4, upload_size: 10 } as GraphVersion;
    const put = vi
      .spyOn(graphApi, "putChunk")
      .mockImplementation(async (_k, _id, offset, data) => ({ ...v, received: offset + data.size }));
    vi.spyOn(graphApi, "complete").mockResolvedValue({ ...v, status: "checking", received: 10 });
    const done = await uploadGraph("SUZ", v, new File(["0123456789"], "graph.json"), 4, () => undefined);
    expect(done.status).toBe("checking");
    expect(put.mock.calls.map((c) => c[2])).toEqual([4, 8]);
  });
});
