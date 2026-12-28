import { useState } from "react";
import { skillsApi, type SkillDocument, type SkillGraph } from "../../api";
import { fmtBytes, fmtDay, inText } from "../../format";
import { useIsAdmin } from "../../identity";
import { useAsync } from "../../useAsync";
import { Drawer } from "../Dialog";
import { Icon } from "../Icon";
import { useChoose, useDrop, useReading } from "./files";
import { cantRead, factsOf, kindOf, missingOf } from "./words";

/** What LUMINA reads for all skills of a project: its code graph and the documents. */
export function FilesDrawer({
  projectKey,
  projectName,
  graph,
  mayAdd,
  onClose,
}: {
  projectKey: string;
  projectName: string;
  graph: SkillGraph | null;
  mayAdd: boolean;
  onClose: () => void;
}) {
  const loaded = useAsync(() => skillsApi.documents(projectKey), [projectKey]);
  const [now, setNow] = useState<SkillDocument[] | null>(null);
  const [sending, setSending] = useState<string[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const docs = now ?? loaded.data ?? [];
  useReading(projectKey, docs, setNow);

  async function add(files: File[]) {
    const bad = files.filter((f) => cantRead(f.name));
    const good = files.filter((f) => !cantRead(f.name));
    setProblems(bad.map((f) => `${f.name}: ${cantRead(f.name)}`));
    setSending(good.map((f) => f.name));
    for (const f of good) {
      try {
        await skillsApi.addDocument(projectKey, f);
        setNow(await skillsApi.documents(projectKey));
      } catch (e) {
        setProblems((p) => [...p, `${f.name}: ${(e as Error).message}`]);
      }
      setSending((s) => s.slice(1));
    }
  }
  const { input, choose } = useChoose((files) => void add(files));
  const over = useDrop(mayAdd ? (files) => void add(files) : null);

  return (
    <Drawer title={`Files of ${projectName}`} onClose={onClose}>
      <p className="muted">
        Add a file once. LUMINA reads it for every skill of this project. The files stay on your LUMINA server.
      </p>
      {mayAdd && (
        <button type="button" className={over ? "kb-drop over" : "kb-drop"} onClick={choose}>
          <Icon name="up" size={20} />
          <b>Choose files, or drop them here</b>
          <span>Several at once: Word, PDF, HTML, Markdown, text or pictures</span>
        </button>
      )}
      {input}
      {(loaded.error || problems.length > 0) && (
        <div className="error" role="alert">
          {loaded.error || problems.map((p) => <p key={p}>{p}</p>)}
        </div>
      )}
      <ul className="kb-lib">
        <li>
          <i>CODE</i>
          <div>
            <b>Code graph</b>
            <small>
              {graph
                ? `Version ${graph.number}, code of ${fmtDay(graph.code_date)}. It has names, files, calls and log messages, but not the code itself.`
                : "None yet. An admin adds it. Without it, a skill names no code and no log messages."}
            </small>
          </div>
        </li>
        {docs.map((d) => (
          <Document
            key={d.id}
            doc={d}
            projectKey={projectKey}
            onGone={() => setNow(docs.filter((x) => x.id !== d.id))}
          />
        ))}
        {sending.map((name) => (
          <li key={name}>
            <i>{kindOf(name)}</i>
            <div>
              <b>{name}</b>
              <small>Uploading…</small>
            </div>
          </li>
        ))}
      </ul>
    </Drawer>
  );
}

function Document({ doc: d, projectKey, onGone }: { doc: SkillDocument; projectKey: string; onGone: () => void }) {
  const admin = useIsAdmin();
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  const warning = missingOf(d);
  const says =
    d.status === "reading"
      ? "LUMINA reads it…"
      : d.status === "scanned"
        ? "Pages from a scanner. The model reads them with the next message."
        : factsOf(d);

  async function remove() {
    try {
      await skillsApi.removeDocument(projectKey, d.id);
      onGone();
    } catch (e) {
      setError((e as Error).message);
      setConfirm(false);
    }
  }

  return (
    <li>
      <i>{kindOf(d.filename)}</i>
      <div>
        <b>{d.filename}</b>
        {says && <small>{says}</small>}
        <small>
          {fmtBytes(d.size)}, added by {d.added_by}, {inText(d.created_at)}
        </small>
        {d.status === "ready" && d.label !== d.filename.replace(/\.[^.]+$/, "") && (
          <small>
            In a skill it is called <strong>{d.label}</strong>
          </small>
        )}
        {warning && <small className="kb-warn">{warning}</small>}
        {error && <small className="kb-warn">{error}</small>}
        {confirm && (
          <div className="kb-sure">
            <small>Its files are deleted. Skills keep the sentences that they cite.</small>
            <button type="button" className="ebtn sm" onClick={() => setConfirm(false)}>
              Keep it
            </button>
            <button type="button" className="ebtn red sm" onClick={() => void remove()}>
              Remove it
            </button>
          </div>
        )}
      </div>
      {(d.mine || admin) && !confirm && (
        <button type="button" className="kb-lk" aria-label={`Remove ${d.filename}`} onClick={() => setConfirm(true)}>
          Remove
        </button>
      )}
    </li>
  );
}
