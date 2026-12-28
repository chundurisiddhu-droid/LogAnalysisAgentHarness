import { useState } from "react";
import type { SkillVersion } from "../../api";
import { Dialog } from "../Dialog";

/** The skill as text, to change by hand: in the chat, or by an admin before approving it. */
export function EditText({
  skill,
  admin = false,
  onSave,
  onClose,
}: {
  skill: SkillVersion;
  admin?: boolean;
  onSave: (use_when: string, text: string) => Promise<void>;
  onClose: () => void;
}) {
  const [useWhen, setUseWhen] = useState(skill.use_when);
  const [text, setText] = useState(skill.body);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const same = useWhen === skill.use_when && text === skill.body;
  const button = admin ? "btn" : "ebtn";

  async function save() {
    setBusy(true);
    setError("");
    try {
      await onSave(useWhen, text);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title="Edit the text" onClose={onClose} wide className={admin ? "" : "ra-dlg kb-u kb-edit"}>
      <label className="field">
        The agent uses it when
        <textarea rows={2} value={useWhen} onChange={(e) => setUseWhen(e.target.value)} />
      </label>
      <label className="field">
        What it says
        <textarea className="mono" rows={16} value={text} onChange={(e) => setText(e.target.value)} />
        <span className="hint">
          ## starts a section, - a line. Lines that you don't change keep their sources. What you change gets your
          name as its source.
        </span>
      </label>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <div className="dlg-actions">
        <button type="button" className={button} onClick={onClose}>
          Cancel
        </button>
        <button type="button" className={admin ? "btn pri" : "ebtn red"} disabled={busy || same} onClick={() => void save()}>
          Save
        </button>
      </div>
    </Dialog>
  );
}
