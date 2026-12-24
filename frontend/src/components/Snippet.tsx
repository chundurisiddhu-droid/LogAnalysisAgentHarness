import { useRef, useState } from "react";

/** Text to copy: a command, a key or a configuration. A page opened over http:// may not use the
 * clipboard: then the button selects the text, and the person copies it with the keyboard. */
export function Snippet({ title, text }: { title: string; text: string }) {
  const [state, setState] = useState<"copied" | "selected" | null>(null);
  const box = useRef<HTMLPreElement>(null);

  function select() {
    if (box.current) window.getSelection()?.selectAllChildren(box.current);
    setState("selected");
  }

  function copy() {
    if (!navigator.clipboard?.writeText) return select();
    navigator.clipboard.writeText(text).then(() => setState("copied"), select);
  }

  return (
    <div className="snip">
      <div className="snip-h">
        <b>{title}</b>
        <button type="button" onClick={copy} aria-label={`Copy: ${title}`}>
          {state === "copied" ? "Copied" : state === "selected" ? "Selected, press Ctrl+C" : "Copy"}
        </button>
      </div>
      <pre className="mono" ref={box}>
        {text}
      </pre>
    </div>
  );
}
