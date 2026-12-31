// Only for the tests.
import { vi } from "vitest";
import type { Login } from "./identity";

/** Someone who signed in with an ID and a password: a LUMINA Admin, unless ``over`` says otherwise. */
export const aLogin = (over: Partial<Login> = {}): Login => ({
  token: "t",
  name: "Bench tester",
  login_id: "bench",
  shared: false,
  admin: true,
  roles: [],
  expires_at: "",
  ...over,
});

/** What the browser was asked to save. jsdom has no addresses for files and saves nothing. */
export function savedFile() {
  const names: string[] = [];
  let blob: Blob | null = null;
  URL.createObjectURL = (b: Blob | MediaSource) => {
    blob = b as Blob;
    return "blob:report";
  };
  URL.revokeObjectURL = () => undefined;
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    names.push(this.download);
  });
  const text = () =>
    new Promise<string>((done) => {
      const reader = new FileReader();
      reader.onload = () => done(String(reader.result));
      reader.readAsText(blob!);
    });
  return { names, text };
}
