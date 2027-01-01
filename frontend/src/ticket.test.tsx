import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, type Attachment, type Ticket } from "./api";
import { TicketDialog } from "./components/TicketDialog";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const attachment = (id: string, over: Partial<Attachment> = {}): Attachment => ({
  id, filename: `${id}.zip`, parts: [], size: 10, mime_type: "", author: "", created: null, present: true,
  tag: "Archive", tag_why: "archive", suggested: true, locked: false, download_status: "ready",
  bytes_done: 10, download_error: "", inventory_status: "ready", inventory_error: "", kind: "archive",
  entry_count: 1, unpacked_size: 20, ...over,
});
const failed = (id: string) =>
  attachment(id, {
    download_status: "failed", inventory_status: null, download_error: `RTC answered 400 for ${id}.zip.`,
  });

function step2(attachments: Attachment[]) {
  vi.spyOn(api, "attachmentTree").mockImplementation(async (id) => ({
    source: "attachment", id, name: `${id}.zip`, state: "ready", error: "", tree: null,
  }));
  const ticket: Ticket = {
    id: "t1", project_key: "BRK", key: "12", url: "", summary: "Pedal feels soft", description: "",
    status: "", priority: "", component: "", reporter: "", created: null,
    fetched_at: "2026-12-22T10:00:00Z", comments: [], attachments, investigations: [],
  };
  render(
    <MemoryRouter>
      <TicketDialog
        ticket={ticket}
        projectName="Brakes"
        trackerLabel="RTC"
        ownBytes={0}
        limits={{
          max_file_bytes: 1000, max_investigation_bytes: 1000, max_upload_bytes: 1000,
          archive_max_depth: 5, upload_chunk_bytes: 100,
        }}
        initial={null}
        startStep={2}
        onClose={() => undefined}
        onComplete={() => undefined}
      />
    </MemoryRouter>,
  );
}

describe("ticket attachments after the download", () => {
  it("doesn't say downloaded when every download failed", () => {
    step2([failed("a"), failed("b")]);
    expect(screen.getByText("None of the 2 attachments could be downloaded and unpacked")).toBeTruthy();
    expect(screen.getByText("a.zip: RTC answered 400 for a.zip.")).toBeTruthy();
    expect(screen.queryByText(/^Downloaded and unpacked/)).toBeNull();
    // Nothing to tick, so nothing about ticks.
    expect(screen.queryByText(/are ticked for you/)).toBeNull();
  });

  it("says how many worked", () => {
    step2([attachment("a"), failed("b"), attachment("c", { inventory_status: "failed", inventory_error: "broken" })]);
    expect(screen.getByText("Downloaded and unpacked only 1 of 3 attachments")).toBeTruthy();
    expect(screen.getByText("c.zip: broken")).toBeTruthy();
    expect(screen.getByText(/are ticked for you/)).toBeTruthy();
  });

  it("names one failed attachment, and says so when all is well", () => {
    step2([failed("a")]);
    expect(screen.getByText("The attachment could not be downloaded and unpacked")).toBeTruthy();
    cleanup();
    step2([attachment("a"), attachment("b")]);
    expect(screen.getByText("Downloaded and unpacked 2 attachments")).toBeTruthy();
  });
});
