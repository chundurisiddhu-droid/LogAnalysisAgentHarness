import { cleanup, render, screen, waitFor, act, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { api, type Attachment, type Ticket, type Upload } from "./api";
import { TicketDialog } from "./components/TicketDialog";
import { toUpload } from "./splitZip";
import { useUploads } from "./useUploads";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const files = (...names: string[]) => names.map((n) => new File([`<${n}>`], n));
const shape = (names: string[]) =>
  toUpload(files(...names)).map((u) => (u.parts ? [u.file.name, u.parts.map((p) => p.name)] : u.file.name));

it.each([
  [["a.001", "a.002", "a.zip"], [["a.zip", ["a.001", "a.002", "a.zip"]]]],
  [["a.zip", "x.log", "a.z02", "a.z01"], [["a.zip", ["a.z01", "a.z02", "a.zip"]], "x.log"]],
  [["A.ZIP", "a.Z01"], [["A.ZIP", ["a.Z01", "A.ZIP"]]]],
  [["a.zip.002", "a.zip.001"], [["a.zip", ["a.zip.001", "a.zip.002"]]]],
  [["a.zip.001", "a.zip"], [["a.zip", ["a.zip.001", "a.zip"]]]],
  [["a.7z.001", "a.7z.002"], [["a.7z", ["a.7z.001", "a.7z.002"]]]],
  [["a.001", "b.z01", "a.zip", "b.zip"], [["a.zip", ["a.001", "a.zip"]], ["b.zip", ["b.z01", "b.zip"]]]],
  // Not parts: old logs with numbers, a zip alone, RAR.
  [["main.001", "other.zip", "main.log.001"], ["main.001", "other.zip", "main.log.001"]],
  [["a.rar.001"], ["a.rar.001"]],
])("sends %j as %j", (names, expected) => {
  expect(shape(names)).toEqual(expected);
});

it("puts the bytes of the parts one after the other", () => {
  const [{ file, parts }] = toUpload(files("a.zip", "a.002", "a.001"));
  expect(file.size).toBe(3 * 7);
  expect(parts).toEqual(["a.001", "a.002", "a.zip"].map((name) => ({ name, size: 7 })));
});

it("uploads the parts as one file, and says why they are no zip", async () => {
  const up = { id: "u1", received: 0, chunk_size: 100, status: "receiving" } as Upload;
  const create = vi.spyOn(api, "createUpload").mockResolvedValue(up);
  vi.spyOn(api, "putChunk").mockResolvedValue({ ...up, received: 14 });
  vi.spyOn(api, "completeUpload").mockResolvedValue({ ...up, status: "processing" });
  vi.spyOn(api, "upload").mockResolvedValue({ ...up, status: "failed", error: "a.002 is missing." });
  const { result } = renderHook(() => useUploads("BRK"));
  act(() => result.current.add(files("a.001", "a.zip")));
  expect(result.current.items).toMatchObject([{ name: "a.zip", parts: 2, size: 12 + 2 }]);
  await waitFor(() => expect(result.current.items[0]).toMatchObject({ state: "failed", error: "a.002 is missing." }), {
    timeout: 3000,
  });
  expect(create).toHaveBeenCalledWith("BRK", "a.zip", 14, [
    { name: "a.001", size: 7 },
    { name: "a.zip", size: 7 },
  ]);
});

it("shows a split zip on a ticket as one attachment with its parts", () => {
  const attachment = {
    id: "a1", filename: "logs.zip", parts: ["logs.001", "logs.002", "logs.zip"], size: 50_000_000, mime_type: "",
    author: "", created: null, present: true, tag: "Archive", tag_why: "archive", suggested: true, locked: false,
    download_status: "none", bytes_done: 0, download_error: "", inventory_status: null, inventory_error: "",
    kind: null, entry_count: 0, unpacked_size: 0,
  } satisfies Attachment;
  render(
    <MemoryRouter>
      <TicketDialog
        ticket={{ id: "t1", key: "BRK-1", url: "", comments: [], investigations: [], attachments: [attachment] } as unknown as Ticket}
        projectName="Brakes"
        trackerLabel="Jira"
        ownBytes={0}
        limits={{ max_file_bytes: 1, max_investigation_bytes: 1, max_upload_bytes: 1, archive_max_depth: 5, upload_chunk_bytes: 1 }}
        initial={null}
        startStep={1}
        onClose={() => undefined}
        onComplete={() => undefined}
      />
    </MemoryRouter>,
  );
  expect(screen.getByText("Attachments (1)")).toBeTruthy();
  const note = screen.getByText("Split zip, all 3 parts are downloaded together");
  expect(note.title).toBe("logs.001, logs.002, logs.zip");
});
