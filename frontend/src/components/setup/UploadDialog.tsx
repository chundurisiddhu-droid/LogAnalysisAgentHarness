// Adds one skill, document, sub-agent or script: from a file, which LUMINA looks into to find out
// what it is, or written here. A zip can also hold several of them.

import { useState, type FormEvent } from "react";
import {
  setupApi,
  type ItemKind,
  type SetupFound,
  type SetupItem,
  type SetupPage,
  type SetupScope,
} from "../../api";
import { useAsync } from "../../useAsync";
import { Dialog } from "../Dialog";
import { Icon } from "../Icon";
import { argText, cleanName, finalName, KIND, LISTS, SKILL_SAMPLE, type ListKind } from "./words";

export interface Uploaded {
  scope: SetupScope;
  kind: ItemKind | "files";
  name: string;
  page: SetupPage;
  /** One sentence for the person who did it. */
  said: string;
}

const KIND_OF_FOUND: Record<ItemKind | "files", string> = {
  skill: "This is a skill",
  subagent: "This is a sub-agent",
  script: "This is a Python script",
  doc: "This looks like a document",
  instructions: "These are instructions for the agent",
  files: "This zip has several things",
};

function what(i: Pick<SetupItem, "kind" | "name">) {
  return i.kind === "instructions" ? "the instructions" : `${KIND[i.kind].one} ${i.name}`;
}

export function UploadDialog({
  scope: here,
  projects,
  scopeName,
  kind: hint = "skill",
  write = false,
  replace,
  onDone,
  onClose,
}: {
  /** Where someone is: "global" or a project. */
  scope: SetupScope;
  /** For a LUMINA Admin, who can choose where it goes. */
  projects?: { key: string; name: string }[];
  /** The name of the project, for whoever can't choose. */
  scopeName?: string;
  /** The list someone is looking at. */
  kind?: ListKind;
  /** Without a file. */
  write?: boolean;
  /** The file takes the place of this one. */
  replace?: SetupItem;
  onDone: (done: Uploaded) => void;
  onClose: () => void;
}) {
  const [scope, setScope] = useState<SetupScope>(here);
  const [found, setFound] = useState<SetupFound | null>(null);
  const [fileName, setFileName] = useState("");
  const [kind, setKind] = useState<ItemKind | "files">(replace?.kind ?? hint);
  const [name, setName] = useState(replace?.name ?? "");
  const [use, setUse] = useState(replace?.description ?? "");
  const [body, setBody] = useState("");
  const [live, setLive] = useState(true);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const target = useAsync(() => setupApi.page(scope), [scope]);

  const list = kind !== "instructions" && kind !== "files" ? kind : null;
  const words = list && KIND[list];
  const form = write || !!found;
  const final = list ? finalName(list, name) : "";
  const known = !replace && target.data?.items.find((i) => i.kind === kind && i.name === final && i.state !== "removed");
  const shared = target.data?.global_items.some((i) => i.kind === kind && i.name === final);
  const instructions = kind === "instructions" && target.data?.items.some((i) => i.kind === "instructions" && i.state !== "removed");
  const where = scope === "global" ? "all projects" : (projects?.find((p) => p.key === scope)?.name ?? scopeName ?? scope);
  const title = replace
    ? `Replace ${replace.name || "the instructions"} with a file`
    : write
      ? `Write a ${KIND[hint].one}`
      : `Upload a ${KIND[hint].one}`;

  async function read(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const f = await setupApi.recognize(here, file, replace?.kind ?? hint);
      if (replace && f.kind !== replace.kind) {
        throw new Error(`${KIND_OF_FOUND[f.kind]}, not the kind of file that ${replace.name || "this"} is.`);
      }
      setFound(f);
      setFileName(file.name);
      setKind(f.kind);
      if (!replace) setName(f.name);
      setUse(f.description || replace?.description || "");
      setBody(f.text);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      // The file goes as it is, unless someone changed its text or its line here.
      const page = await setupApi.saveItem(scope, {
        kind,
        name: final,
        live,
        ...(found && kind === "files" ? { files: found.files } : {}),
        ...(found && list && list !== "doc" ? { files: found.files } : {}),
        ...(list && list !== "doc" ? { description: use.trim() } : {}),
        ...(kind !== "files" && (!found || body !== found.text || list === "doc" || kind === "instructions") ? { text: body } : {}),
        ...(found && list === "script" ? { args: found.args } : {}),
      });
      const saved = page.items.find((i) => i.kind === kind && i.name === final);
      const thing = kind === "files" ? fileName : kind === "instructions" ? "The instructions" : final;
      const verb = kind === "instructions" ? "are" : "is";
      onDone({
        scope,
        kind,
        name: final,
        page,
        said: !live
          ? `${thing} ${verb} saved, and not live yet.`
          : saved?.approval && saved.approval !== "approved"
            ? `${thing} is added. A LUMINA Admin has to approve it before it runs.`
            : `${thing} ${verb} live for ${where}. New investigations use ${kind === "instructions" ? "them" : "it"}.`,
      });
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  const ready =
    form &&
    (kind === "files" || kind === "instructions" || (!!final && (kind === "doc" || !!use.trim()))) &&
    (kind === "files" || !!body.trim());

  return (
    <Dialog title={title} onClose={onClose}>
      <form className="up" onSubmit={save}>
        {!form && (
          <>
            <div
              className={`up-drop${over ? " on" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                setOver(true);
              }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setOver(false);
                void read(e.dataTransfer.files[0]);
              }}
            >
              <Icon name="up" size={28} />
              <b>{busy ? "Reading the file…" : "Drop the file here"}</b>
              <label className="btn up-file">
                Choose a file
                <input
                  type="file"
                  accept=".md,.zip,.txt,.py,.csv,.json,.yaml,.yml,.xml,.dbc,.html"
                  disabled={busy}
                  onChange={(e) => {
                    void read(e.target.files?.[0]);
                    e.target.value = "";
                  }}
                />
              </label>
              <span className="hint">
                A <code>.md</code>, <code>.py</code> or other text file, or a <code>.zip</code>. LUMINA finds out what it is.
              </span>
            </div>
            {(replace?.kind ?? hint) === "skill" && (
              <details className="up-more">
                <summary>What does a skill look like?</summary>
                <p>
                  A text file with a name and a line about when to use it at the top, then the know-how. If it needs
                  more files, put them in a folder with it and zip that folder.
                </p>
                <pre>{SKILL_SAMPLE}</pre>
              </details>
            )}
          </>
        )}
        {found && (
          <div className={`up-found${found.sure ? " sure" : ""}`}>
            {found.sure && <Icon name="check" size={20} />}
            <div>
              <b>
                {found.sure || kind === "files" || replace ? KIND_OF_FOUND[found.kind] : "The file doesn't say what it is, so please look"}
              </b>
              <span className="hint">
                {fileName}
                {found.kind !== "files" && Object.keys(found.files).length > 1 && `, ${Object.keys(found.files).length} files`}
              </span>
              {found.note && <span className="up-note">{found.note}</span>}
            </div>
            <button type="button" className="lk" onClick={() => setFound(null)}>
              Other file
            </button>
          </div>
        )}
        {found?.kind === "files" && (
          <ul className="up-several">
            {found.items.map((i) => (
              <li key={i.kind + i.name}>
                <b>{what(i)}</b>
                {i.description && <span className="hint">{i.description}</span>}
              </li>
            ))}
          </ul>
        )}
        {found && !found.sure && !replace && list && (
          <div className="up-kinds" role="group" aria-label="What it is">
            It is a
            {LISTS.filter((k) => k !== "script").map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={kind === k}
                onClick={() => {
                  setKind(k);
                  setName(k === "doc" ? fileName : finalName(k, name.replace(/\.\w+$/, "")));
                }}
              >
                {KIND[k].one}
              </button>
            ))}
          </div>
        )}
        {form && list && words && (
          <>
            {!replace && (
              <label className="field">
                Name
                <input
                  value={name}
                  onChange={(e) => setName(cleanName(list, e.target.value))}
                  placeholder={words.namePlace}
                  required
                  maxLength={list === "doc" ? 200 : 64}
                />
                {known ? (
                  <span className="hint warn">There is a {words.one} with this name already. This one takes its place.</span>
                ) : (
                  shared &&
                  scope !== "global" && (
                    <span className="hint warn">
                      All projects have a {words.one} with this name. {where} uses this one instead.
                    </span>
                  )
                )}
              </label>
            )}
            {list !== "doc" && (
              <label className="field">
                {words.use}
                <textarea rows={2} value={use} onChange={(e) => setUse(e.target.value)} placeholder={words.usePlace} required maxLength={1024} />
                <span className="hint">{words.useHint}</span>
              </label>
            )}
            {(write || (found && !found.sure) || !found?.text.trim()) && (
              <label className="field">
                {words.body}
                <textarea className="mono" rows={7} value={body} onChange={(e) => setBody(e.target.value)} placeholder={words.bodyPlace} required />
              </label>
            )}
            {list === "script" && found && (
              <p className="hint">
                {found.args.length > 0
                  ? `The agent can give it: ${found.args.map(argText).join(", ")}.`
                  : "LUMINA found no inputs in it. The agent can only give it what the script reads as --name with argparse."}
              </p>
            )}
          </>
        )}
        {form && instructions && (
          <p className="hint warn">There are instructions for {where} already. These take their place.</p>
        )}
        {form && projects && !replace && (
          <div className="field" role="radiogroup" aria-label="Which projects get it">
            Which projects get it
            <div className="up-scopes">
              <label className={`choice${scope !== "global" ? " on" : ""}`}>
                <input
                  type="radio"
                  name="up-scope"
                  checked={scope !== "global"}
                  disabled={projects.length === 0}
                  onChange={() => setScope(here !== "global" ? here : projects[0].key)}
                />
                <span>
                  Only
                  <select
                    aria-label="Project"
                    value={scope === "global" ? "" : scope}
                    disabled={projects.length === 0}
                    onChange={(e) => e.target.value && setScope(e.target.value)}
                  >
                    {scope === "global" && <option value="">one project…</option>}
                    {projects.map((p) => (
                      <option key={p.key} value={p.key}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </span>
              </label>
              <label className={`choice${scope === "global" ? " on" : ""}`}>
                <input type="radio" name="up-scope" checked={scope === "global"} onChange={() => setScope("global")} />
                All projects
              </label>
            </div>
          </div>
        )}
        {form && <LiveBox live={live} onChange={setLive} page={target.data} />}
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          {form && (
            <button className="btn pri" disabled={!ready || busy}>
              {replace ? "Replace" : "Add"}
            </button>
          )}
        </div>
      </form>
    </Dialog>
  );
}

/** Should it count at once? Other changes that wait are not touched. */
export function LiveBox({ live, onChange, page }: { live: boolean; onChange: (live: boolean) => void; page?: SetupPage }) {
  const others = page?.draft_changed;
  return (
    <label className="up-live">
      <input type="checkbox" checked={live} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <b>Make it live right away</b>
        <span className="hint">
          {live
            ? `Investigations that start from now on use it.${others ? " The other changes that are not live yet go on waiting." : ""}`
            : "It waits until you make it live, so that you can try it on a past investigation first."}
        </span>
      </span>
    </label>
  );
}
