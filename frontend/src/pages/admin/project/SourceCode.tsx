// The tab Source code of a project (docs/21): does the agent get only the code graph, or the source
// code too? On the left what is decided, on the right what LUMINA found in the folder.

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { sourceApi, type SourceCopy, type SourceFound, type SourcePage } from "../../../api";
import { Dialog } from "../../../components/Dialog";
import { Icon } from "../../../components/Icon";
import { Snippet } from "../../../components/Snippet";
import { count, fmtBytes, fmtCount, fmtDay, inText } from "../../../format";
import {
  alwaysOut,
  flip,
  fmtLines,
  folders,
  openAtFirst,
  quoted,
  rightsCommand,
  totals,
  whyOut,
  type Folder,
} from "../../../sourceTree";

const AND = new Intl.ListFormat("en-GB");
const EVERY = 1500; // while LUMINA reads the folder

type Said = { ok: boolean; text: string } | null;

/** "18,204 of the 18,240 log statements" */
const onLine = (f: SourceFound) => `${fmtCount(f.on_line)} of the ${fmtCount(f.statements)} ${f.what}`;

function Difference() {
  return (
    <>
      <div>
        <h2>What is the difference?</h2>
        <span className="sub">An example: the music has no sound after a phone call.</span>
      </div>
      <div className="src-ex">
        <span className="tag old">With the code graph</span>
        <p>
          The agent knows that <b className="mono">onCallEnded()</b> calls <b className="mono">awaitIdle()</b> in line
          209, before the music gets its sound back.
        </p>
      </div>
      <div className="src-ex">
        <span className="tag ok">With the source code</span>
        <p>It also sees how long it waits, and that nobody looks at the answer:</p>
        <div className="src-code">
          <div className="hit">
            <i>209</i>
            <span>boolean ready = router.awaitIdle(20, MILLISECONDS);</span>
          </div>
          <div>
            <i>210</i>
            <span> </span>
          </div>
          <div>
            <i>211</i>
            <span>mixer.setMuted(Stream.MEDIA, false);</span>
          </div>
        </div>
      </div>
      <p className="src-p muted">Time limits, conditions and errors that nobody logs are only in the code.</p>
    </>
  );
}

const STEPS = [
  ["read", "Read the folder"],
  ["compare", "Compare it with the code graph"],
  ["finish", "Write LUMINA's copy"],
] as const;

function Busy({ check }: { check: SourceCopy }) {
  const at = STEPS.findIndex(([k]) => k === (check.progress.stage ?? "read"));
  return (
    <>
      <div>
        <h2>LUMINA looks at the folder</h2>
        <span className="sub" role="status">
          {check.progress.done ? `${count(check.progress.done, "file")} so far. ` : ""}This takes about a minute for a large
          project. You can leave the page.
        </span>
      </div>
      <ol className="gu-steps src-steps" aria-label="How far it is">
        {STEPS.map(([k, label], i) => (
          <li key={k} className={i < at ? "done" : i === at ? "now" : undefined} aria-current={i === at || undefined}>
            {label}
          </li>
        ))}
      </ol>
    </>
  );
}

function NoRights({ page, folder }: { page: SourcePage; folder: string }) {
  return (
    <>
      <div>
        <div className="src-h">
          <h2>LUMINA can't read this folder</h2>
          <span className="tag fail">{page.on ? "Not taken" : "Not on"}</span>
        </div>
        <span className="sub">
          LUMINA has no right to open it. LUMINA runs on this server as the user <span className="mono">{page.runs_as}</span>.
        </span>
      </div>
      <p className="src-p">
        Ask the person who looks after the server to run this, then check again. It gives LUMINA the right to read, not to
        write:
      </p>
      <Snippet title="For the server" text={rightsCommand(folder, page.runs_as)} />
    </>
  );
}

function OtherCode({
  page,
  copy,
  toGraph,
  busy,
  onAnyway,
  onFolder,
  onBack,
}: {
  page: SourcePage;
  copy: SourceCopy;
  toGraph: string;
  busy: boolean;
  onAnyway: () => void;
  onFolder: (folder: string) => void;
  onBack?: () => void;
}) {
  const f = copy.found!;
  const graph = page.graph!;
  const few = f.graph_files_here * 2 < f.graph_files;
  return (
    <>
      <div>
        <div className="src-h">
          <h2>The folder has other code than the graph</h2>
          <span className="tag warn">{page.on ? "Not taken" : "Not on"}</span>
        </div>
        <span className="sub">
          {few
            ? `${f.graph_files_here ? `Only ${fmtCount(f.graph_files_here)}` : "None"} of the ${fmtCount(f.graph_files)} files in graph v${graph.number} are in this folder.`
            : `Only ${onLine(f)} in graph v${graph.number} are on their line in this folder.`}
        </span>
      </div>
      <table className="t">
        <thead>
          <tr>
            <th scope="col">
              <span className="sr">What</span>
            </th>
            <th scope="col">Commit</th>
            <th scope="col">Date</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">Code graph v{graph.number}, live</th>
            <td className="mono">{graph.built_at_commit.slice(0, 7) || <span className="muted">Not known</span>}</td>
            <td>{fmtDay(graph.code_date)}</td>
          </tr>
          <tr>
            <th scope="row">The folder</th>
            <td className="mono">{f.commit.slice(0, 7) || <span className="muted">Not known</span>}</td>
            <td>{fmtDay(f.commit_day) || <span className="muted">Not known</span>}</td>
          </tr>
        </tbody>
      </table>
      <p className="src-p">
        The agent would read lines that are not in the software of the tickets, and draw wrong conclusions. You can:
      </p>
      <ul className="src-do">
        {f.hint && (
          <li>
            <b>Take the folder that fits better:</b> <span className="mono">{f.hint}</span>{" "}
            <button type="button" className="lk" disabled={busy} onClick={() => onFolder(f.hint)}>
              Check this one
            </button>
          </li>
        )}
        <li>
          <b>{graph.built_at_commit ? "Set the folder to the graph's commit," : "Bring the folder to the code of the graph,"}</b> then
          check again.
          {graph.built_at_commit && f.commit && (
            <pre className="gm-pre">
              git -C {quoted(copy.folder)} checkout {graph.built_at_commit.slice(0, 12)}
            </pre>
          )}
        </li>
        <li>
          <b>Or bring a new code graph</b> made from the code in this folder. <Link to={toGraph}>Open Code graph</Link>
        </li>
      </ul>
      <div className="src-acts">
        {onBack && (
          <button type="button" className="btn" onClick={onBack}>
            Leave it as it was
          </button>
        )}
        <button type="button" className="btn" disabled={busy} onClick={onAnyway}>
          {page.on ? "Take it anyway…" : "Turn on anyway…"}
        </button>
      </div>
    </>
  );
}

function FolderRow({
  f,
  open,
  can,
  onFold,
  onFlip,
}: {
  f: Folder;
  open: Set<string>;
  can: boolean;
  onFold: (path: string) => void;
  onFlip: (path: string) => void;
}) {
  const box = useRef<HTMLInputElement>(null);
  const part = f.seen > 0 && f.seen < f.files;
  useEffect(() => {
    if (box.current) box.current.indeterminate = part;
  }, [part]);
  const isOpen = open.has(f.path);
  return (
    <>
      <li className={`${f.depth ? "in" : ""}${f.seen ? "" : " out"}`} style={{ paddingLeft: 38 + f.depth * 26 }}>
        {f.folders.length > 0 && (
          <button
            type="button"
            className="src-fold"
            style={{ left: 6 + f.depth * 26 }}
            aria-expanded={isOpen}
            aria-label={`Folders in ${f.path}`}
            onClick={() => onFold(f.path)}
          >
            <Icon name={isOpen ? "down" : "right"} size={14} />
          </button>
        )}
        <label>
          <input ref={box} type="checkbox" checked={f.seen > 0} disabled={!can} onChange={() => onFlip(f.path)} />
          <span className="mono">{f.path}</span>
        </label>
        <span className="src-n">
          {part ? `${fmtCount(f.seen)} of ${count(f.files, "file")}` : count(f.files, "file")}
        </span>
      </li>
      {isOpen && f.folders.map((x) => <FolderRow key={x.path} f={x} open={open} can={can} onFold={onFold} onFlip={onFlip} />)}
    </>
  );
}

function Found({
  page,
  copy,
  out,
  setOut,
  busy,
  onSave,
}: {
  page: SourcePage;
  copy: SourceCopy;
  out: string[];
  setOut: (out: string[]) => void;
  busy: boolean;
  onSave: () => void;
}) {
  const f = copy.found!;
  const [open, setOpen] = useState(() => new Set(openAtFirst(f.tree, page.left_out)));
  const [list, setList] = useState(false);
  const tree = useMemo(() => folders(f.tree, out), [f, out]);
  const sum = totals(f, copy.left_out, out);
  const gone = out.filter((o) => !f.tree[o]);
  const loose = f.tree[""]?.[0] ?? 0;
  const never = alwaysOut(f.left);
  const names = f.left_names.length;
  const all = Object.values(f.left).reduce((a, n) => a + (n ?? 0), 0);
  const changed = page.on && out.join("\n") !== page.left_out.join("\n");
  const graph = `graph v${page.graph!.number}`;
  const fold = (path: string) =>
    setOpen((was) => {
      const now = new Set(was);
      if (!now.delete(path)) now.add(path);
      return now;
    });
  return (
    <>
      <div>
        <div className="src-h">
          <h2>What the agent can read</h2>
          <span className={`tag ${copy.fits ? "ok" : "warn"}`}>
            {copy.fits ? `Same code as ${graph}` : `Other code than ${graph}`}
          </span>
        </div>
        <span className="sub">
          {copy.fits
            ? `${f.statements ? `${onLine(f)} in the graph are on their line here.` : "Folder and graph have the same commit."} `
            : `Only ${onLine(f)} in the graph are on their line. The agent is told so. `}
          {copy.copied_at && page.on && `Copied ${inText(copy.copied_at)}. LUMINA takes a new copy with every new graph.`}
        </span>
        {!copy.fits && copy.reason && <span className="sub">Reason: {copy.reason}</span>}
      </div>
      <div className="gm-tiles src-tiles">
        <div>
          <span>Files</span>
          <strong>{fmtCount(sum.files)}</strong>
          <small>of {fmtCount(f.all_files)}</small>
        </div>
        <div>
          <span>Lines</span>
          <strong>{fmtLines(sum.lines)}</strong>
          <small>the agent reads a few</small>
        </div>
        <div>
          <span>Copy in LUMINA</span>
          <strong>{fmtBytes(sum.bytes)}</strong>
          <small>for each graph version</small>
        </div>
        <div>
          <span>Folders left out</span>
          <strong>{sum.outFolders}</strong>
          <small>{count(sum.outFiles, "file")}</small>
        </div>
      </div>
      <div role="group" aria-labelledby="src-tree-h">
        <div className="src-tree-h">
          <b id="src-tree-h">Folders</b>
          <span className="hint">Untick what the agent must not see.</span>
        </div>
        <ul className="src-tree">
          {tree.map((x) => (
            <FolderRow
              key={x.path}
              f={x}
              open={open}
              can={page.can_change && !busy}
              onFold={fold}
              onFlip={(path) => setOut(flip(f.tree, out, path))}
            />
          ))}
          {loose > 0 && (
            <li className="src-loose">
              <span>{loose === 1 ? "In no folder, the agent sees it" : "In no folder, the agent sees them"}</span>
              <span className="src-n">{count(loose, "file")}</span>
            </li>
          )}
        </ul>
        {gone.length > 0 && (
          <p className="hint src-gone">
            Also left out, but not in the folder now: <span className="mono">{gone.join(", ")}</span>
          </p>
        )}
      </div>
      {never && (
        <div className="src-left">
          <p>
            <b>Always left out:</b> {never}.{" "}
            {names > 0 && (
              <button type="button" className="lk" aria-expanded={list} onClick={() => setList(!list)}>
                {list ? "Hide the list" : "Show the list"}
              </button>
            )}
          </p>
          {list && (
            <ul>
              {f.left_names.map(([name, why, size]) => (
                <li key={name}>
                  <span className="mono">{name}</span>
                  <span>{whyOut(why, size)}</span>
                </li>
              ))}
              {all > names && <li>And {fmtCount(all - names)} more</li>}
            </ul>
          )}
        </div>
      )}
      {changed && (
        <div className="src-save">
          <span>The change is not saved yet.</span>
          <button type="button" className="btn" disabled={busy} onClick={() => setOut(page.left_out)}>
            Undo
          </button>
          <button type="button" className="btn pri" disabled={busy} onClick={onSave}>
            Save the folders
          </button>
        </div>
      )}
    </>
  );
}

function OffDialog({
  name,
  page,
  onOff,
  onClose,
}: {
  name: string;
  page: SourcePage;
  onOff: (deleteCopies: boolean) => Promise<void>;
  onClose: () => void;
}) {
  const [del, setDel] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const which = AND.format([...page.copies].reverse().map(([n]) => `v${n}`));
  const size = page.copies.reduce((sum, [, bytes]) => sum + bytes, 0);
  return (
    <Dialog title={`Turn off the source code for ${name}?`} onClose={onClose}>
      <p className="dlg-p">
        The agent gets only the code graph again. This counts at once, also for investigations that are running. Reports
        keep the code lines they cite.
      </p>
      {page.copies.length > 0 && (
        <label className="toggle src-tick">
          <input type="checkbox" checked={del} onChange={(e) => setDel(e.target.checked)} />
          <span>
            Also delete LUMINA's copies of the source code ({which}, {fmtBytes(size)}). Your folder stays as it is.
          </span>
        </label>
      )}
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className="btn pri"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError(null);
            onOff(del).catch((e: Error) => {
              setError(e.message);
              setBusy(false);
            });
          }}
        >
          Turn off
        </button>
      </div>
    </Dialog>
  );
}

function AnywayDialog({
  on,
  onYes,
  onClose,
}: {
  on: boolean;
  onYes: (reason: string) => Promise<void>;
  onClose: () => void;
}) {
  const [why, setWhy] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Dialog title={on ? "Take other code than the graph?" : "Turn on with other code than the graph?"} onClose={onClose}>
      <p className="dlg-p">
        The agent is told that the lines may differ, and it can't rule anything out with this code. Reports say so too.
      </p>
      <label className="field">
        {on ? "Why take it anyway?" : "Why turn it on anyway?"}
        <textarea
          rows={3}
          value={why}
          onChange={(e) => setWhy(e.target.value)}
          placeholder="Required. It goes into the audit log."
        />
      </label>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className="btn pri"
          disabled={busy || !why.trim()}
          onClick={() => {
            setBusy(true);
            setError(null);
            onYes(why.trim()).catch((e: Error) => {
              setError(e.message);
              setBusy(false);
            });
          }}
        >
          {on ? "Take it anyway" : "Turn on anyway"}
        </button>
      </div>
    </Dialog>
  );
}

export function SourceCode({
  projectKey,
  name,
  onChanged,
}: {
  projectKey: string;
  name: string;
  /** The rest of LUMINA Admin shows how it stands, too. */
  onChanged: () => void;
}) {
  const [page, setPage] = useState<SourcePage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<"graph" | "code">("graph");
  const [folder, setFolder] = useState("");
  const [bad, setBad] = useState(""); // what is wrong with the folder
  const [out, setOut] = useState<string[]>([]);
  const [said, setSaid] = useState<Said>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"off" | "anyway" | null>(null);
  const [passed, setPassed] = useState(""); // a check that the person left behind
  const started = useRef(false);
  const kept = useRef("");
  const waited = useRef(""); // the check that this page shows as running

  const take = useCallback((p: SourcePage) => {
    setPage(p);
    setError(null);
    if (!started.current) {
      started.current = true;
      setPick(p.on || p.check ? "code" : "graph");
      setFolder(p.check?.folder || p.folder);
    }
    // Ticks that are not saved yet stay, also when the folder is checked again.
    const now = p.left_out.join("\n");
    if (kept.current !== now) setOut(p.left_out);
    kept.current = now;
  }, []);
  const load = useCallback(
    () => sourceApi.page(projectKey).then(take, (e: Error) => setError(e.message)),
    [projectKey, take],
  );
  useEffect(() => void load(), [load]);

  const check = page?.check && page.check.id !== passed ? page.check : null;
  const checking = page?.check?.status === "checking";
  useEffect(() => {
    if (!checking) return;
    waited.current = page.check!.id;
    const timer = window.setInterval(load, EVERY);
    return () => window.clearInterval(timer);
  }, [checking, load, page?.check]);
  useEffect(() => {
    // It has just come to its end, and LUMINA took the copy by itself because the source code is on.
    if (!page || checking || !waited.current) return;
    if (page.on && page.used?.id === waited.current) setSaid({ ok: true, text: "LUMINA has a new copy, and the agent reads it from now on." });
    waited.current = "";
    onChanged();
  }, [page, checking, onChanged]);

  if (!page) return error ? <div className="error">{error}</div> : null;

  async function run(what: () => Promise<SourcePage>, then?: (p: SourcePage) => Said) {
    setBusy(true);
    setSaid(null);
    setBad("");
    try {
      const p = await what();
      take(p);
      if (then) setSaid(then(p));
      onChanged();
    } finally {
      setBusy(false);
    }
  }
  const tryIt = (at: string) => {
    setFolder(at);
    setPassed("");
    void run(() => sourceApi.check(projectKey, at)).catch((e: Error) => setBad(e.message));
  };
  const turnOn = (copy: SourceCopy, reason = "") =>
    run(
      () => sourceApi.turnOn(projectKey, copy.id, out, reason),
      (p) => {
        setFolder(p.folder);
        return {
          ok: true,
          text: copy.fits
            ? "The source code is on. The agent gets it from now on."
            : "The source code is on, although it doesn't fit the graph.",
        };
      },
    );
  const failed = (e: Error) => setSaid({ ok: false, text: e.message });

  const { graph, used, can_change: can } = page;
  const typed = folder.trim().replace(/(?<=.)\/+$/, "");
  const withCode = pick === "code";
  const toGraph = `/admin/projects/${projectKey}/graph`;
  // What was found counts only for the folder that is in the field, while nothing is on yet.
  const of = (copy: SourceCopy | null) => (copy && (page.on || copy.folder === typed) ? copy : null);
  const other = check?.status === "ready" && !check.fits ? of(check) : null;
  const found = other ? null : (of(check?.status === "ready" ? check : null) ?? of(used));
  const rights = check?.status === "failed" && check.error_kind === "rights" ? of(check) : null;
  const wrong = check?.status === "failed" && !rights && of(check) ? check.error : "";
  const problem = bad || (wrong && check?.error_kind !== "job" ? wrong : "");
  const goOn = !page.on && !checking && found;

  let right: ReactNode;
  if (!withCode || !graph) right = <Difference />;
  else if (checking) right = <Busy check={page.check!} />;
  else if (rights) right = <NoRights page={page} folder={rights.folder} />;
  else if (other)
    right = (
      <OtherCode
        page={page}
        copy={other}
        toGraph={toGraph}
        busy={busy || !can}
        onAnyway={() => setDialog("anyway")}
        onFolder={tryIt}
        onBack={
          page.on
            ? () => {
                setPassed(other.id);
                setFolder(page.folder);
              }
            : undefined
        }
      />
    );
  else if (found)
    right = (
      <Found
        key={found.id}
        page={page}
        copy={found}
        out={out}
        setOut={(next) => {
          setOut(next);
          setSaid(null);
        }}
        busy={busy}
        onSave={() =>
          run(
            () => sourceApi.setFolders(projectKey, out),
            (p) => ({
              ok: true,
              text:
                p.check?.status === "checking"
                  ? "Saved. A folder came back, so LUMINA takes a new copy first."
                  : "Saved. It counts from the agent's next step on.",
            }),
          ).catch(failed)
        }
      />
    );
  else if (page.on)
    right = (
      <>
        <div>
          <div className="src-h">
            <h2>No source code for graph v{graph.number}</h2>
            <span className="tag warn">Only the graph</span>
          </div>
          <span className="sub">LUMINA has no copy of the source code that belongs to the live graph.</span>
        </div>
        <p className="src-p">
          Bring the folder to the code of v{graph.number}, then check it again. Until then the agent gets only the code
          graph.
        </p>
      </>
    );
  else right = <Difference />;

  return (
    <div className="pr-two src-two">
      <section className="card pad" aria-labelledby="src-h">
        <div>
          <div className="src-h">
            <h2 id="src-h">What the agent gets</h2>
            <span className={`tag ${!page.on ? "old" : used?.fits ? "ok" : "warn"}`}>
              Source code is {page.on ? "on" : "off"}
            </span>
          </div>
          <span className="sub">For every investigation of {name}. People can't choose it when they start one.</span>
        </div>
        <div role="radiogroup" aria-labelledby="src-h" className="src-pick">
          <label className={`choice${withCode ? "" : " on"}`}>
            <input
              type="radio"
              name="source"
              checked={!withCode}
              disabled={!can}
              onChange={() => {
                setPick("graph");
                setSaid(null);
              }}
            />
            <span>
              <b>Only the code graph</b>
              <small>
                Names of functions, who calls whom, and the log statements. The agent doesn't see what a function does
                inside.
              </small>
            </span>
          </label>
          <label className={`choice${withCode ? " on" : ""}`}>
            <input
              type="radio"
              name="source"
              checked={withCode}
              disabled={!can}
              onChange={() => {
                setPick("code");
                setSaid(null);
              }}
            />
            <span>
              <b>The code graph and the source code</b>
              <small>
                The agent finds the place with the log lines and the code graph, and then reads the code there. It can't
                change the code or run it.
              </small>
            </span>
          </label>
        </div>
        {withCode && !graph && (
          <p className="src-note">
            <Icon name="alert" size={17} />
            <span>
              {name} needs a code graph first: the agent finds the code with it. <Link to={toGraph}>Open Code graph</Link>
            </span>
          </p>
        )}
        {withCode && graph && (
          <form
            className="src-form"
            onSubmit={(e) => {
              e.preventDefault();
              tryIt(typed);
            }}
          >
            <label className="field">
              Folder with the source code
              <input
                className={`mono${problem ? " bad" : ""}`}
                value={folder}
                placeholder={`/data/src/${projectKey.toLowerCase()}`}
                spellCheck={false}
                disabled={!can || checking}
                onChange={(e) => {
                  setFolder(e.target.value);
                  setBad("");
                  setSaid(null);
                }}
              />
              {problem ? (
                <span className="tg-bad" role="alert">
                  {problem}
                </span>
              ) : (
                <span className="hint">
                  On this server. It needs the same code as the live graph: v{graph.number}
                  {graph.built_at_commit ? (
                    <>
                      , commit <span className="mono">{graph.built_at_commit.slice(0, 7)}</span>
                    </>
                  ) : (
                    <>, code of {fmtDay(graph.code_date)}</>
                  )}
                  .
                </span>
              )}
            </label>
            <p className="src-note">
              <Icon name="alert" size={17} />
              <span>
                The lines the agent reads go to the model through the LLM proxy. Everyone who opens the investigation sees
                them.
              </span>
            </p>
            {wrong && check?.error_kind === "job" && <div className="trk-result fail">The check stopped: {wrong}</div>}
            {said && (
              <div className={`trk-result ${said.ok ? "ok" : "fail"}`} role="status">
                {said.text}
              </div>
            )}
            {can && (
              <div className="src-acts">
                <button type="submit" className={`btn${goOn || page.on ? "" : " pri"}`} disabled={busy || checking}>
                  {checking ? "Checking…" : page.on || found || other || rights ? "Check again" : "Check the folder"}
                </button>
                {goOn && (
                  <button
                    type="button"
                    className="btn pri"
                    disabled={busy}
                    onClick={() => void turnOn(goOn).catch(failed)}
                  >
                    Turn on
                  </button>
                )}
              </div>
            )}
          </form>
        )}
        {!withCode && said && (
          <div className={`trk-result ${said.ok ? "ok" : "fail"}`} role="status">
            {said.text}
          </div>
        )}
        {!withCode && page.on && (
          <div className="src-acts">
            <button type="button" className="btn" onClick={() => setPick("code")}>
              Cancel
            </button>
            <button type="button" className="btn pri" onClick={() => setDialog("off")}>
              Turn off…
            </button>
          </div>
        )}
        {error && <div className="error">{error}</div>}
      </section>
      <section className="card pad" aria-label="What LUMINA found">
        {right}
      </section>
      {dialog === "off" && (
        <OffDialog
          name={name}
          page={page}
          onClose={() => setDialog(null)}
          onOff={async (del) => {
            await run(
              () => sourceApi.turnOff(projectKey, del),
              () => ({
                ok: true,
                text: del
                  ? "Off. LUMINA deleted its copies."
                  : "Off. LUMINA keeps its copies, so you can turn it on again at once.",
              }),
            );
            setPick("graph");
            setDialog(null);
          }}
        />
      )}
      {dialog === "anyway" && other && (
        <AnywayDialog
          on={page.on}
          onClose={() => setDialog(null)}
          onYes={async (reason) => {
            await turnOn(other, reason);
            setDialog(null);
          }}
        />
      )}
    </div>
  );
}
