/** Puts text on the clipboard. A page opened over http:// may not use the clipboard directly; there
 * the older way still works in most browsers. */
export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  const box = document.createElement("textarea");
  box.value = text;
  box.style.position = "fixed";
  box.style.opacity = "0";
  document.body.append(box);
  box.select();
  const done = document.execCommand?.("copy") ?? false;
  box.remove();
  if (!done) throw new Error("no clipboard");
}
