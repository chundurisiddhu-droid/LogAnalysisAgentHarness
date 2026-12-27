import { useState } from "react";
import { skillsApi, type SkillChat, type SkillDocument } from "../../api";
import { count, fmtBytes, fmtDay, inText } from "../../format";
import { useIsAdmin } from "../../identity";
import { Icon } from "../Icon";

/** What LUMINA reads for the skills of a project. */
export function Sources({ chat, onAdd, onChanged }: { chat: SkillChat; onAdd?: () => void; onChanged: () => void }) {
  const admin = useIsAdmin();
  const { graph, documents } = chat;
  return (
    <div className="kb-srcs">
      <p className="muted">
        What LUMINA reads for the skills of {chat.project_name}. The agent in an investigation gets the skill, not these
        files.
      </p>
      <ul>
        <li>
          <Icon name="file" size={20} />
          <div>
            <b>Code graph</b>
            <span>
              {graph
                ? `Version ${graph.number}, code of ${fmtDay(graph.code_date)}. It has names, files, calls and log messages, but not the code itself.`
                : "This project has none yet. An admin uploads it. Without it, skills name no code."}
            </span>
          </div>
        </li>
        {documents.map((d) => (
          <Document key={d.id} chat={chat} doc={d} mayRemove={d.mine || admin} onChanged={onChanged} />
        ))}
        <li>
          <Icon name="file" size={20} />
          <div>
            <b>{documents.length ? "Another document" : "The SWAD of this project"}</b>
            <span>Word (.docx), PDF, HTML, Markdown, text, or a picture. It stays on your LUMINA server.</span>
          </div>
          <button type="button" className="ebtn sm" disabled={!onAdd} onClick={onAdd}>
            <Icon name="up" size={16} />
            Add
          </button>
        </li>
      </ul>
    </div>
  );
}

function facts(d: SkillDocument): string {
  const f = d.facts;
  if (!f) return "";
  return [
    f.pages ? count(f.pages, "page") : "",
    count(f.chapters, "chapter"),
    f.pictures ? `${count(f.pictures, "picture")} that LUMINA can look at` : "",
  ]
    .filter(Boolean)
    .join(", ");
}

/** What of it LUMINA doesn't have. */
function missing(d: SkillDocument): string {
  const f = d.facts;
  if (d.status === "failed") return d.error;
  return [
    f?.unread ? `${count(f.unread, "page")} from a scanner ${f.unread === 1 ? "was" : "were"} not read.` : "",
    f?.lost ? `${count(f.lost, "picture")} can't be opened here (an old Windows format).` : "",
  ]
    .filter(Boolean)
    .join(" ");
}

function Document({
  chat,
  doc: d,
  mayRemove,
  onChanged,
}: {
  chat: SkillChat;
  doc: SkillDocument;
  mayRemove: boolean;
  onChanged: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  async function remove() {
    setError("");
    try {
      await skillsApi.removeDocument(chat.project_key, d.id);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const warning = missing(d);
  return (
    <li>
      <Icon name="file" size={20} />
      <div>
        <b>
          {d.label === "SWAD" ? `SWAD: ${d.filename}` : d.filename}
        </b>
        <span>
          {d.status === "reading" ? "LUMINA reads it…" : facts(d)}
          {d.status === "ready" && ". "}
          {fmtBytes(d.size)}, added by {d.added_by}, {inText(d.created_at)}
        </span>
        {d.facts?.from_pictures ? (
          <span>{count(d.facts.from_pictures, "page")} from a scanner, read by the model from the picture.</span>
        ) : null}
        {warning && <span className="kb-warn">{warning}</span>}
        {confirm && <span>Its files are deleted. Skills keep the sentences that they cite.</span>}
        {error && <span className="error">{error}</span>}
      </div>
      {mayRemove &&
        d.status !== "reading" &&
        (confirm ? (
          <>
            <button type="button" className="ebtn sm" onClick={() => setConfirm(false)}>
              Keep it
            </button>
            <button type="button" className="ebtn red sm" onClick={() => void remove()}>
              Remove
            </button>
          </>
        ) : (
          <button type="button" className="ebtn sm" aria-label={`Remove ${d.filename}`} onClick={() => setConfirm(true)}>
            Remove
          </button>
        ))}
    </li>
  );
}
