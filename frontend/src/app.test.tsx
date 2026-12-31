import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { cleanName, getUserName } from "./identity";
import { Welcome } from "./pages/Welcome";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("name entry (no login)", () => {
  it("cleans up spaces", () => {
    expect(cleanName("  Siddhu   C ")).toBe("Siddhu C");
    expect(cleanName("   ")).toBe("");
  });

  it("remembers the typed name in this browser", () => {
    render(<Welcome />, { wrapper: MemoryRouter });
    const button = screen.getByRole("button", { name: "Continue to LUMINA" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "  Jürgen  Müller " } });
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    expect(getUserName()).toBe("Jürgen Müller");
    // Whoever has an ID types no name.
    expect(screen.getByRole("link", { name: "Admin login" }).getAttribute("href")).toBe("/login");
  });
});
