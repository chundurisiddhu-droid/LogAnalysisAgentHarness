import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mcpKeysApi, type McpKey } from "./api";
import { AdminMcpKeys } from "./pages/admin/AdminMcpKeys";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const key = (over: Partial<McpKey> = {}): McpKey => ({
  id: "k1",
  user_name: "Asha Rao",
  note: "laptop",
  prefix: "lmn_AbCdEfGh",
  created_by: "Admin",
  created_at: "2026-12-21T10:00:00Z",
  last_used_at: null,
  revoked_at: null,
  revoked_by: "",
  ...over,
});

describe("MCP keys (LUMINA Admin)", () => {
  it("makes a key, shows it once with the client setup, and revokes after a second click", async () => {
    const list = vi.spyOn(mcpKeysApi, "list").mockResolvedValue([key()]);
    const create = vi
      .spyOn(mcpKeysApi, "create")
      .mockResolvedValue({ ...key({ id: "k2", user_name: "Ravi K", note: "" }), key: "lmn_SECRET123" });
    const revoke = vi.spyOn(mcpKeysApi, "revoke").mockResolvedValue(key({ revoked_at: "2026-12-21T11:00:00Z" }));
    render(<AdminMcpKeys />);

    expect(await screen.findByText("Asha Rao")).toBeTruthy();
    expect(screen.getByText("lmn_AbCdEfGh…")).toBeTruthy();
    expect(screen.getByText("Never")).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText(/Their name/), { target: { value: "Ravi K" } });
    fireEvent.click(screen.getByRole("button", { name: "Make a key" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith("Ravi K", ""));
    expect(await screen.findByText("lmn_SECRET123")).toBeTruthy();
    expect(screen.getByText(/claude mcp add --transport http lumina .*\/mcp/)).toBeTruthy();
    expect(screen.getByText(/only this once/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText("lmn_SECRET123")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    expect(revoke).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Revoke for good" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith("k1"));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(3));
  });
});
