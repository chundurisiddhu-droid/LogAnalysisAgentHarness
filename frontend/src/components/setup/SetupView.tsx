// What the agent knows (docs/07, F-42): skills, instructions, documents, sub-agents and Python
// scripts, for all projects or for one. For LUMINA Admin's pages and for the page of a Project
// Admin. Each thing goes live by itself or waits; what waits goes live together from the bar on top.

import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { setupApi, type SetupItem, type SetupPage, type SetupScope } from "../../api";
import { count, inText } from "../../format";
import { Dialog } from "../Dialog";
import { Icon } from "../Icon";
import { Files } from "./Files";
import { ItemDialog } from "./ItemDialog";
import { Problems } from "./Problems";
import { TestRuns } from "./TestRuns";
import { LiveBox, UploadDialog, type Uploaded } from "./UploadDialog";
import { DiffDialog, Versions } from "./Versions";
import { changesText, changeText, KIND, LISTS, placeOf, stateTag, waiting, type ListKind } from "./words";

type Show = ListKind | "instructions" | "versions" | "try" | "files";
const SHOWS: Show[] = [...LISTS, "instructions", "versions", "try", "files"];
const DISCARDED = "The changes are thrown away.";

export function SetupView({
  scope,
  page,
  setPage,
  reload,
  projects,
}: {
  scope: SetupScope;
  page: SetupPage;
  setPage: (p: SetupPage) => void;
  reload: () => void;
  /** For a LUMINA Admin, who can upload for any project. */
  projects?: { key: string; name: string }[];
}) {
  const [params, setParams] = useSearchParams();
  const asked = params.get("show") as Show;
  const show = SHOWS.includes(asked) ? asked : "skill";
  const [dialog, setDialog] = useState<
    | { kind: "upload"; write: boolean; replace?: SetupItem }
    | { kind: "item"; item: SetupItem; shared: boolean }
    | { kind: "live" | "changes" | "discard" }
    | null
  >(null);
  // What was just done, here or on the page someone came from.
  const { state, key: visit } = useLocation();
  const navigate = useNavigate();
  const [said, setSaid] = useState<string | null>(null);
  useEffect(() => setSaid((state as { said?: string } | null)?.said ?? null), [visit, state]);

  const close = () => setDialog(null);
  const go = (to: Show) => setParams(to === "skill" ? {} : { show: to });
  const done = (next: SetupPage, text: string) => {
    setPage(next);
    setDialog(null);
    setSaid(text);
  };
  const uploaded = (u: Uploaded) => {
    // Added for another project, or to another list than the one that is open: show it there.
    const elsewhere = u.scope !== scope;
    if (!elsewhere) done(u.page, u.said);
    else close();
    if (elsewhere) navigate(placeOf(u.scope, u.kind), { state: { said: u.said } });
    else if (u.kind !== "files" && u.kind !== show) setParams(u.kind === "skill" ? {} : { show: u.kind }, { state: { said: u.said } });
  };

  const here = page.items.filter((i) => i.state !== "removed");
  const n = (kind: ListKind) => here.filter((i) => i.kind === kind).length + others(page, kind).length;
  const entry = (to: Show, name: string, count?: number) => (
    <button key={to} className={`sv-nav-i${show === to ? " on" : ""}`} aria-current={show === to ? "true" : undefined} onClick={() => go(to)}>
      {name}
      {count !== undefined && <span>{count}</span>}
    </button>
  );

  return (
    <div className="sv">
      {said && (
        <div className="sv-said" role="status">
          <Icon name="check" size={16} />
          <span>{said}</span>
          <button className="lk" onClick={() => setSaid(null)}>
            OK
          </button>
        </div>
      )}
      {waiting(page).length > 0 && (
        <Waiting page={page} onTry={() => go("try")} onOpen={(kind) => setDialog({ kind })} />
      )}
      <div className="sv-in">
        <nav className="sv-nav" aria-label="What the agent knows">
          <span className="adm-lbl">What the agent knows</span>
          {entry("skill", KIND.skill.many, n("skill"))}
          {entry("instructions", "Instructions")}
          {entry("doc", KIND.doc.many, n("doc"))}
          {entry("subagent", KIND.subagent.many, n("subagent"))}
          {entry("script", KIND.script.many, n("script"))}
          <span className="adm-lbl">More</span>
          {entry("versions", "Versions", page.versions.length)}
          {entry("try", "Try it")}
          {entry("files", "All files")}
        </nav>
        {show === "instructions" ? (
          <Instructions key={scope} scope={scope} page={page} onDone={done} onUpload={() => setDialog({ kind: "upload", write: false })} />
        ) : show === "versions" ? (
          <Versions scope={scope} page={page} onDone={done} />
        ) : show === "try" ? (
          <TestRuns scope={scope} page={page} reload={reload} />
        ) : show === "files" ? (
          <Files scope={scope} page={page} setPage={setPage} />
        ) : (
          <List
            kind={show}
            page={page}
            onOpen={(item, shared) => setDialog({ kind: "item", item, shared })}
            onWrite={() => setDialog({ kind: "upload", write: true })}
            onUpload={() => setDialog({ kind: "upload", write: false })}
          />
        )}
      </div>
      {dialog?.kind === "upload" && (
        <UploadDialog
          scope={scope}
          scopeName={page.project_name ?? undefined}
          projects={projects}
          kind={LISTS.includes(show as ListKind) ? (show as ListKind) : "skill"}
          write={dialog.write}
          replace={dialog.replace}
          onDone={uploaded}
          onClose={close}
        />
      )}
      {dialog?.kind === "item" && (
        <ItemDialog
          scope={scope}
          page={page}
          item={dialog.item}
          shared={dialog.shared}
          onReplace={() => setDialog({ kind: "upload", write: false, replace: dialog.item })}
          onDone={done}
          onClose={close}
        />
      )}
      {dialog?.kind === "live" && <MakeLive scope={scope} page={page} onDone={done} onClose={close} />}
      {dialog?.kind === "changes" && (
        <DiffDialog scope={scope} old="live" next="draft" title="What is not live yet" onClose={close} />
      )}
      {dialog?.kind === "discard" && <Discard scope={scope} page={page} onDone={done} onClose={close} />}
    </div>
  );
}

/** What all projects have, without what this project has its own of. */
const others = (page: SetupPage, kind: ListKind) =>
  page.global_items.filter(
    (g) => g.kind === kind && !page.items.some((i) => i.kind === kind && i.name === g.name && i.state !== "removed"),
  );

/** Something waits: see it, try it, throw it away, or make it live. */
function Waiting({ page, onTry, onOpen }: { page: SetupPage; onTry: () => void; onOpen: (kind: "live" | "changes" | "discard") => void }) {
  const items = waiting(page);
  const errors = items.reduce((sum, i) => sum + i.problems, 0);
  return (
    <div className="sv-bar" role="status">
      <span className="sv-bar-t">
        <b>{items.length === 1 ? "1 change is not live yet." : `${items.length} changes are not live yet.`}</b>{" "}
        <span title={changesText(items, items.length)}>{changesText(items, 2)}</span>
        , by {page.draft_by}, {inText(page.draft_at)}. {errors > 0 && <span className="tag fail">{errors} to fix</span>}
      </span>
      <button className="lk" onClick={() => onOpen("changes")}>
        See the changes
      </button>
      <button className="btn" onClick={() => onOpen("discard")}>
        Throw away
      </button>
      <button className="btn" onClick={onTry}>
        Try it first
      </button>
      <button className="btn pri" onClick={() => onOpen("live")}>
        Make live
      </button>
    </div>
  );
}

function List({
  kind,
  page,
  onOpen,
  onWrite,
  onUpload,
}: {
  kind: ListKind;
  page: SetupPage;
  onOpen: (item: SetupItem, shared: boolean) => void;
  onWrite: () => void;
  onUpload: () => void;
}) {
  const words = KIND[kind];
  const project = page.scope === "project" ? page.project_name : null;
  const rows = [
    ...page.items.filter((i) => i.kind === kind).map((item) => ({ item, shared: false })),
    ...others(page, kind).map((item) => ({ item, shared: true })),
  ];
  return (
    <section className="card sv-card" aria-labelledby="sv-h">
      <div className="sv-h">
        <div>
          <h2 id="sv-h">{words.many}</h2>
          <p>
            {words.about}
            {kind === "script" && !page.sandbox_on && " Python is switched off on this server, so none runs now."}
          </p>
        </div>
        <div className="sv-acts">
          <button className="btn" onClick={onWrite}>
            Write one here
          </button>
          <button className="btn pri" onClick={onUpload}>
            <Icon name="up" size={16} />
            Upload {words.one}
          </button>
        </div>
      </div>
      <div className="sv-scroll">
        {rows.length > 0 ? (
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "26%" }}>
                  Name
                </th>
                <th scope="col">{words.use}</th>
                {project && (
                  <th scope="col" style={{ width: "17%" }}>
                    Used in
                  </th>
                )}
                <th scope="col" style={{ width: "18%" }}>
                  State
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ item, shared }) => {
                const tag = stateTag(item);
                return (
                  <tr key={String(shared) + item.name} className="pick" onClick={() => onOpen(item, shared)}>
                    <th scope="row" className="long">
                      <button
                        className="sv-name"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpen(item, shared);
                        }}
                      >
                        {item.name}
                      </button>
                    </th>
                    <td className="long">
                      <span className="sv-use" title={item.description}>
                        {item.description || <span className="muted">Nothing said</span>}
                      </span>
                      {item.pinned && <span className="muted">Always read at the start</span>}
                      {item.overrides_global && !shared && <span className="muted">Instead of the one for all projects</span>}
                    </td>
                    {project && <td className="long">{shared ? "All projects" : `Only ${project}`}</td>}
                    <td>
                      <span className={`tag ${tag.cls}`}>{tag.text}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <div className="sv-empty">
            <b>No {words.one}s yet</b>
            <p>
              Upload a file, or write one here.{" "}
              {project ? `What you add is only for ${project}.` : "What you add is for every project."}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}

function Instructions({
  scope,
  page,
  onDone,
  onUpload,
}: {
  scope: SetupScope;
  page: SetupPage;
  onDone: (page: SetupPage, said: string) => void;
  onUpload: () => void;
}) {
  const project = page.scope === "project" ? page.project_name : null;
  const mine = page.items.find((i) => i.kind === "instructions");
  const has = Boolean(mine && mine.state !== "removed");
  const shared = page.global_items.some((i) => i.kind === "instructions");
  const [text, setText] = useState("");
  const [was, setWas] = useState<string | null>(has ? null : "");
  const [first, setFirst] = useState("");
  const [live, setLive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const version = `${page.draft_at} ${page.live_number}`;

  useEffect(() => {
    let on = true;
    const failed = (e: Error) => on && setError(e.message);
    if (has)
      setupApi.file(scope, "AGENTS.md").then((f) => {
        if (!on) return;
        setText(f.content);
        setWas(f.content);
      }, failed);
    else {
      setText("");
      setWas("");
    }
    return () => {
      on = false;
    };
  }, [scope, has, version]);
  useEffect(() => {
    if (shared) setupApi.file(scope, "AGENTS.md", "global").then((f) => setFirst(f.content), () => undefined);
  }, [scope, shared]);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const next = await setupApi.saveItem(scope, { kind: "instructions", text, live });
      onDone(next, live ? "The instructions are live. New investigations use them." : "The instructions are saved, and not live yet.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card sv-card all" aria-labelledby="sv-h">
      <div className="sv-h">
        <div>
          <h2 id="sv-h">Instructions</h2>
          <p>
            The agent reads them at the start of every investigation{project && ` in ${project}`}. Keep them short, and put
            know-how for one kind of problem into a skill.
          </p>
        </div>
        <div className="sv-acts">
          <button className="btn" onClick={onUpload}>
            <Icon name="up" size={16} />
            Upload AGENTS.md
          </button>
        </div>
      </div>
      <div className="sv-text">
        {project && (
          <details className="sv-first" open={Boolean(first) && first.length < 600}>
            <summary>First, the instructions for all projects{!shared && ": there are none"}</summary>
            {first && <pre>{first}</pre>}
            {shared && page.access?.role === "lumina_admin" && <Link to={placeOf("global", "instructions")}>Change them</Link>}
          </details>
        )}
        <label className="field">
          {project ? `Then these, only for ${project}` : "For all projects"}
          <textarea
            className="mono"
            rows={5}
            value={text}
            readOnly={was === null}
            onChange={(e) => setText(e.target.value)}
            placeholder="Times in the logs are UTC unless a file says otherwise."
          />
        </label>
        {error && <div className="error">{error}</div>}
        <div className="sv-save">
          <LiveBox live={live} onChange={setLive} page={waiting(page).some((i) => i.kind !== "instructions") ? page : undefined} />
          <button className="btn pri" disabled={busy || was === null || text === was} onClick={() => void save()}>
            Save
          </button>
        </div>
      </div>
    </section>
  );
}

/** Makes everything that waits live, as the next version. */
function MakeLive({
  scope,
  page,
  onDone,
  onClose,
}: {
  scope: SetupScope;
  page: SetupPage;
  onDone: (page: SetupPage, said: string) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const items = waiting(page);
  const errors = (page.contents?.problems ?? []).filter((p) => p.level === "error");
  const unapproved = items.filter((i) => i.approval === "pending");
  const next = Math.max(0, ...page.versions.map((v) => v.number)) + 1;

  async function go() {
    setBusy(true);
    setError(null);
    try {
      // The version list says what changed, also when nobody wrote it down.
      const said = note.trim() || changesText(items, 6);
      onDone(await setupApi.publish(scope, said), `Version ${next} is live. New investigations use it.`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <Dialog title={items.length === 1 ? "Make this change live?" : `Make these ${items.length} changes live?`} onClose={onClose}>
      <p className="dlg-p">
        Investigations that start from now on use {items.length === 1 ? "it" : "them"}, {page.scope === "global" ? "in all projects" : `in ${page.project_name}`}.
        Those that run finish with what they started with. You can go back at any time.
      </p>
      <ul className="sv-changes">
        {items.map((i) => (
          <li key={i.kind + i.name}>
            <span>{changeText(i)}</span>
            {i.problems > 0 && <span className="tag fail">{count(i.problems, "thing")} to fix</span>}
          </li>
        ))}
      </ul>
      {errors.length > 0 && (
        <>
          <div className="error">Fix these first:</div>
          <Problems page={{ ...page, contents: { ...page.contents!, problems: errors } }} />
        </>
      )}
      {unapproved.length > 0 && (
        <p className="hint note">
          {unapproved.map((i) => i.name).join(", ")} {unapproved.length === 1 ? "waits" : "wait"} for a LUMINA Admin's approval.
          You can make everything live now; a script runs once it is approved.
        </p>
      )}
      <label className="field">
        Note for the list of versions
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="You can leave this empty" maxLength={2000} />
      </label>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Not yet
        </button>
        <button className="btn pri" disabled={busy || errors.length > 0} onClick={() => void go()}>
          Make live
        </button>
      </div>
    </Dialog>
  );
}

function Discard({
  scope,
  page,
  onDone,
  onClose,
}: {
  scope: SetupScope;
  page: SetupPage;
  onDone: (page: SetupPage, said: string) => void;
  onClose: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog title="Throw these changes away?" onClose={onClose}>
      <ul className="sv-changes">
        {waiting(page).map((i) => (
          <li key={i.kind + i.name}>{changeText(i)}</li>
        ))}
      </ul>
      <p className="dlg-p">
        {page.live_number ? `Version ${page.live_number} stays live. ` : ""}What you throw away can't be brought back.
      </p>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Keep them
        </button>
        <button
          className="btn danger"
          onClick={() => setupApi.discard(scope).then((p) => onDone(p, DISCARDED), (e: Error) => setError(e.message))}
        >
          Throw away
        </button>
      </div>
    </Dialog>
  );
}
