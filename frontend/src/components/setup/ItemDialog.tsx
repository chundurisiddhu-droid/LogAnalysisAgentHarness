import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { setupApi, type SetupItem, type SetupPage, type SetupScope } from "../../api";
import { useAsync } from "../../useAsync";
import { Dialog } from "../Dialog";
import { LiveBox } from "./UploadDialog";
import { APPROVAL, argText, bodyOf, changeText, KIND, placeOf, stateTag, type ListKind } from "./words";

/** The file that a person reads and changes. (A script's inputs are in its manifest.yaml.) */
function mainFile(i: SetupItem, page: SetupPage): string {
  if (i.kind === "script")
    return page.contents?.scripts.find((s) => s.name === i.name)?.script ?? i.files.find((f) => f.endsWith(".py")) ?? i.files[0];
  return i.files.find((f) => f.endsWith("/SKILL.md")) ?? i.files[0];
}

/** One skill, document, sub-agent or script: read it, change it, delete it. */
export function ItemDialog({
  scope,
  page,
  item,
  shared,
  onReplace,
  onDone,
  onClose,
}: {
  scope: SetupScope;
  page: SetupPage;
  item: SetupItem;
  /** It belongs to all projects, so it can only be read on a project's page. */
  shared: boolean;
  onReplace: () => void;
  onDone: (page: SetupPage, said: string) => void;
  onClose: () => void;
}) {
  const words = KIND[item.kind as ListKind];
  const path = mainFile(item, page);
  const gone = item.state === "removed";
  const file = useAsync(() => setupApi.file(scope, path, shared ? "global" : gone ? "live" : "draft"), [scope, path]);
  const whole = item.kind === "doc" || item.kind === "script";
  const [use, setUse] = useState(item.description);
  const [body, setBody] = useState("");
  const [was, setWas] = useState<string | null>(null);
  const [live, setLive] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const locked = shared || gone;
  const admin = page.access?.role === "lumina_admin";
  const script = page.contents?.scripts.find((s) => s.name === item.name);
  const problems = (page.contents?.problems ?? []).filter((p) => !shared && item.files.some((f) => p.path === f || (p.path.endsWith("/") && f.startsWith(p.path))));

  useEffect(() => {
    if (!file.data) return;
    const text = whole ? file.data.content : bodyOf(file.data.content);
    setBody(text);
    setWas(text);
  }, [file.data, whole]);

  const changed = was !== null && (body !== was || use.trim() !== item.description);
  const waits = item.state !== "live";

  async function run(action: () => Promise<SetupPage>, said: string) {
    setBusy(true);
    setError(null);
    try {
      onDone(await action(), said);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  function save(e: FormEvent) {
    e.preventDefault();
    if (locked) return;
    void run(
      () =>
        setupApi.saveItem(scope, {
          kind: item.kind,
          name: item.name,
          live,
          ...(body !== was ? { text: body } : {}),
          ...(item.kind !== "doc" && use.trim() !== item.description ? { description: use.trim() } : {}),
        }),
      live ? `${item.name} is live. New investigations use it like this.` : `${item.name} is saved, and not live yet.`,
    );
  }

  const tag = stateTag(item);
  const more = item.files.filter((f) => f !== path);
  const folder = path.slice(0, path.lastIndexOf("/") + 1);

  if (deleting) {
    return (
      <Dialog title={`Delete ${item.name}?`} onClose={() => setDeleting(false)}>
        <p className="dlg-p">
          {item.state === "new"
            ? "It was never live, so no investigation used it."
            : "Investigations that start from now on do without it. The version from before is kept, and you can go back to it."}
        </p>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button className="btn" onClick={() => setDeleting(false)}>
            Keep it
          </button>
          <button
            className="btn danger"
            disabled={busy}
            onClick={() => void run(() => setupApi.removeItem(scope, item.kind, item.name, true), `${item.name} is deleted.`)}
          >
            Delete
          </button>
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog title={item.name} onClose={onClose}>
      <form className="up" onSubmit={save}>
        <div className="it-sub">
          <span className={`tag ${tag.cls}`}>{tag.text}</span>
          <span className="muted">
            {words.one[0].toUpperCase() + words.one.slice(1)}{" "}
            {shared || scope === "global" ? "for all projects" : `only for ${page.project_name}`}
            {item.pinned && ", always read at the start"}
          </span>
        </div>
        {shared && (
          <p className="hint note">
            Every project has this one.{" "}
            {admin ? (
              <>
                <Link to={placeOf("global", item.kind)}>Change it for all projects</Link>.
              </>
            ) : (
              "Only a LUMINA Admin changes it."
            )}{" "}
            To have another one only here, add one with the same name.
          </p>
        )}
        {gone && <p className="hint note">It is deleted, but agents use it until you make that live.</p>}
        {item.approval === "pending" && (
          <p className="hint note">
            {admin ? <Link to="/admin/scripts">Read and approve it</Link> : "A LUMINA Admin has to approve it."} Until then,
            the agent works without it.
          </p>
        )}
        {problems.map((p) => (
          <div key={p.path + p.message} className={p.level === "error" ? "error" : "hint warn"}>
            {p.message}
          </div>
        ))}
        {item.kind !== "doc" && (
          <label className="field">
            {words.use}
            <textarea rows={2} value={use} readOnly={locked} onChange={(e) => setUse(e.target.value)} maxLength={1024} />
          </label>
        )}
        <label className="field">
          {words.body}
          <textarea className="mono" rows={11} value={body} readOnly={locked || was === null} onChange={(e) => setBody(e.target.value)} />
        </label>
        {item.kind === "script" && script && (
          <p className="hint">
            {script.args.length ? `The agent can give it: ${script.args.map(argText).join(", ")}.` : "It has no inputs."} Change
            them under All files, in its manifest.yaml. <span className={`tag ${APPROVAL[script.approval].cls}`}>{APPROVAL[script.approval].text}</span>
          </p>
        )}
        {more.length > 0 && item.kind === "skill" && (
          <p className="hint">More files in it: {more.map((f) => f.slice(folder.length)).join(", ")}</p>
        )}
        {!locked && (changed || waits) && <LiveBox live={live} onChange={setLive} page={page.items.some((i) => i.state !== "live" && i !== item) ? page : undefined} />}
        {(error || file.error) && (
          <div className="error" role="alert">
            {error || file.error}
          </div>
        )}
        <div className="dlg-actions">
          {!locked && (
            <span className="it-more">
              <button type="button" className="btn red" disabled={busy} onClick={() => setDeleting(true)}>
                Delete
              </button>
              <button type="button" className="btn" disabled={busy} onClick={onReplace}>
                Replace with a file
              </button>
            </span>
          )}
          <button type="button" className="btn" onClick={onClose}>
            {locked ? "Close" : "Cancel"}
          </button>
          {gone && (
            <button
              type="button"
              className="btn pri"
              disabled={busy}
              onClick={() => void run(() => setupApi.removeItem(scope, item.kind, item.name, true), `${changeText(item)}. It is live now.`)}
            >
              Make that live
            </button>
          )}
          {!locked && (
            <button className="btn pri" disabled={busy || !(changed || (waits && live))}>
              {!changed && waits ? "Make live" : "Save"}
            </button>
          )}
        </div>
      </form>
    </Dialog>
  );
}
