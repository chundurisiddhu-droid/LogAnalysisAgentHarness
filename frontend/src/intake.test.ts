import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, type FileTree, type Upload } from "./api";
import { defaultTicks, parsePickKey, pickKey } from "./components/FileTree";
import { fmtBytes, fmtWhen } from "./format";
import { uploadFile } from "./uploader";

describe("format", () => {
  it("shows sizes the way the mockup does", () => {
    expect(fmtBytes(5 * 1024 ** 3)).toBe("5.00 GB");
    expect(fmtBytes(940 * 1024 ** 2)).toBe("940 MB");
    expect(fmtBytes(2.1 * 1024 ** 2)).toBe("2.1 MB");
    expect(fmtBytes(null)).toBe("size unknown");
  });
  it("says today and yesterday", () => {
    const now = new Date("2026-12-18T18:30:00");
    expect(fmtWhen("2026-12-18T18:02:00", now)).toMatch(/^Today 18:02$/);
    expect(fmtWhen("2026-12-17T09:30:00", now)).toMatch(/^Yesterday 09:30$/);
  });
});

describe("file picks", () => {
  it("round-trips member paths with nested archives", () => {
    const key = pickKey("attachment", "a1", "x.zip!/logs/main.log");
    expect(parsePickKey(key)).toEqual({ source: "attachment", id: "a1", member: "x.zip!/logs/main.log" });
  });
  it("ticks what LUMINA suggests, never locked files", () => {
    const leaf = (id: string, ticked: boolean, locked = false) => ({
      id, name: id, type: "file" as const, size: 1, why: "name" as const, why_text: "",
      ticked, locked, error: "", files: 1, children: [],
    });
    const tree: FileTree = {
      source: "attachment", id: "a1", name: "bug.zip", state: "ready", error: "",
      tree: { ...leaf("arc:", false), type: "archive", children: [leaf("a.log", true), leaf("b.png", true, true), leaf("c.bin", false)] },
    };
    expect(defaultTicks(tree)).toEqual([pickKey("attachment", "a1", "a.log")]);
  });
});

describe("resumable upload", () => {
  afterEach(() => vi.restoreAllMocks());

  it("asks where to continue after a network error", async () => {
    const base: Upload = {
      id: "u1", filename: "big.log", size: 10, received: 0, status: "receiving", uploaded_by: "x",
      inventory_status: null, error: "", inventory_error: "", kind: null, unpacked_size: 0, chunk_size: 4,
    };
    vi.spyOn(api, "createUpload").mockResolvedValue(base);
    let calls = 0;
    const put = vi.spyOn(api, "putChunk").mockImplementation(async (_id, offset, data) => {
      calls += 1;
      if (calls === 2) throw new TypeError("network down"); // the chunk at 4 got lost
      return { ...base, received: offset + data.size };
    });
    vi.spyOn(api, "upload").mockResolvedValue({ ...base, received: 4 });
    vi.spyOn(api, "completeUpload").mockResolvedValue({ ...base, received: 10, status: "processing" });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const done = await uploadFile("SUZ", new File(["0123456789"], "big.log"), () => undefined);
    vi.useRealTimers();
    expect(done.status).toBe("processing");
    expect(put.mock.calls.map((c) => c[1])).toEqual([0, 4, 4, 8]);
  });

  it("gives up on errors that a retry won't fix", async () => {
    vi.spyOn(api, "createUpload").mockRejectedValue(new ApiError(422, "Files up to 20 GB"));
    await expect(uploadFile("SUZ", new File(["x"], "x.log"), () => undefined)).rejects.toThrow("20 GB");
  });
});
