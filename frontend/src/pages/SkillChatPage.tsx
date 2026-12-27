import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { skillsApi, type SkillChat } from "../api";
import { useShell } from "../components/AppShell";
import { Dialog } from "../components/Dialog";
import { Icon } from "../components/Icon";
import { ShellHeader } from "../components/ShellHeader";
import { ChatFeed } from "../components/skills/ChatFeed";
import { Components } from "../components/skills/Components";
import { EditText } from "../components/skills/EditText";
import { HowToShow, SkillDoc } from "../components/skills/SkillDoc";
import { Sources } from "../components/skills/Sources";
import { ACCEPT, skillText, tabState } from "../components/skills/words";
import { useIsAdmin, useUserName } from "../identity";

const WORKING = 1500;
const IDLE = 15_000; // an admin decides, or someone else writes in the same chat

type Tab = "components" | "sources" | "skill";

/** /skill-builder/:key/:id: a chat with LUMINA that builds one skill. */
export function SkillChatPage() {
  const { key = "", id = "" } = useParams();
  return <Chat key={id} projectKey={key} id={id} />;
}

/** The chat, asked for again and again: every second or so while LUMINA works. */
function useChat(key: string, id: string) {
  const [chat, setChat] = useState<SkillChat>();
  const [error, setError] = useState("");
  const turn = useRef(0); // an answer that was on its way when something newer came doesn't count
  const show = useCallback((next: SkillChat) => {
    turn.current++;
    setChat(next);
    setError("");
  }, []);
  const load = useCallback(async () => {
    const mine = ++turn.current;
    try {
      const next = await skillsApi.chat(key, id);
      if (mine === turn.current) {
        setChat(next);
        setError("");
      }
    } catch (e) {
      if (mine === turn.current) setError((e as Error).message);
    }
  }, [key, id]);
  useEffect(() => void load(), [load]);
  const working = chat?.status === "working";
  useEffect(() => {
    const timer = window.setInterval(() => void load(), working ? WORKING : IDLE);
    return () => window.clearInterval(timer);
  }, [load, working]);
  return { chat, error, load, show };
}

function Chat({ projectKey, id }: { projectKey: string; id: string }) {
  const { sidebar, toggleSidebar, projects } = useShell();
  const { chat, error, load, show } = useChat(projectKey, id);
  const navigate = useNavigate();
  const admin = useIsAdmin();
  const [tab, setTab] = useState<Tab>("components");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [uploading, setUploading] = useState("");
  const [skipped, setSkipped] = useState(false); // the SWAD
  const [raw, setRaw] = useState(false);
  const [dialog, setDialog] = useState<"send" | "edit" | "throw" | null>(null);
  const [over, setOver] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const feed = useRef<HTMLDivElement>(null);

  // When the skill is written or changed, it shows.
  const written = chat?.skill ? `${chat.skill.number} ${chat.skill.changed_at}` : "";
  useEffect(() => {
    if (written) setTab("skill");
  }, [written]);
  // The newest message stays in sight, unless someone reads further up.
  const last = chat?.items[chat.items.length - 1];
  const newest = last && `${last.id} ${last.kind === "steps" ? last.data.steps.length : ""}`;
  const near = useRef(true);
  useEffect(() => {
    const el = feed.current;
    if (el && near.current) el.scrollTop = el.scrollHeight;
  }, [newest]);
  // Who started the chat has seen now what the admin decided.
  const news = chat?.news && chat.mine;
  useEffect(() => {
    if (news) void skillsApi.seen(projectKey, id).catch(() => undefined);
  }, [news, projectKey, id]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [text]);

  const me = useUserName() ?? "";

  /** Do it, and show the chat as it is afterwards. */
  async function act(what: () => Promise<SkillChat>): Promise<boolean> {
    setBusy(true);
    setProblem("");
    near.current = true;
    try {
      show(await what());
      return true;
    } catch (e) {
      setProblem((e as Error).message);
      void load();
      return false;
    } finally {
      setBusy(false);
    }
  }

  const header = (
    <ShellHeader sidebar={sidebar} toggleSidebar={toggleSidebar} slim>
      <div className="ph-h kb-ph">
        <div className="ph-t">Skill builder</div>
      </div>
      <label className="kb-pj">
        Project
        <select
          className="fld"
          value={projectKey}
          onChange={(e) => navigate(`/skill-builder?project=${e.target.value}`)}
        >
          {(projects.data ?? []).map((p) => (
            <option key={p.key} value={p.key}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <span className="kb-sp" />
      <Link className="ebtn" to="/skill-builder">
        All skills
      </Link>
      <Link className="ebtn" to={`/skill-builder?project=${projectKey}`}>
        New chat
      </Link>
    </ShellHeader>
  );
  if (!chat)
    return (
      <>
        {header}
        {error && (
          <div className="page">
            <div className="error">{error}</div>
          </div>
        )}
      </>
    );

  const working = chat.status === "working";
  const waits = (chat.change || chat.skill_status) === "waiting";
  const open = !chat.why_not && !working && !waits && !busy;
  const say = (words: string) => act(() => skillsApi.write(projectKey, id, words));
  const create = chat.skill || !open ? undefined : (name: string) => void say(`Create the skill for ${name}.`);
  const maySend = chat.skill !== null && ["draft", "rejected"].includes(chat.skill.status);
  const wantsSwad =
    open && !chat.skill && !skipped && chat.documents.length === 0 && ["say", "state"].includes(last?.kind ?? "");

  async function write() {
    if (!text.trim() || !open) return;
    if (await say(text)) setText("");
  }
  async function add(given: File | undefined) {
    if (!given || !open) return;
    setUploading(given.name);
    await act(() => skillsApi.addDocument(projectKey, id, given));
    setUploading("");
  }
  const choose = () => file.current?.click();
  const withFiles = (e: DragEvent) => open && e.dataTransfer.types.includes("Files");
  const next = suggestions(chat);

  return (
    <>
      {header}
      <div className="kb-in kb-u">
        <section
          className={over ? "kb-chat over" : "kb-chat"}
          aria-label="Chat with LUMINA"
          onDragOver={(e) => {
            if (!withFiles(e)) return;
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setOver(false)}
          onDrop={(e) => {
            if (!withFiles(e)) return;
            e.preventDefault();
            setOver(false);
            void add(e.dataTransfer.files[0]);
          }}
        >
          <div
            className="kb-feed"
            ref={feed}
            aria-live="polite"
            tabIndex={0}
            onScroll={(e) => {
              const el = e.currentTarget;
              near.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
            }}
          >
            <ChatFeed
              items={chat.items}
              me={me}
              working={working}
              canAnswer={open}
              onAnswer={async (item, picks) => {
                await act(() => skillsApi.write(projectKey, id, text, { item, picks })).then((ok) => ok && setText(""));
              }}
            />
            {working && last?.kind !== "steps" && (
              <div className="kb-think" role="status">
                <i className="kb-dot" />
                {chat.stopping ? "LUMINA stops…" : "LUMINA thinks…"}
              </div>
            )}
            {uploading && (
              <div className="kb-think" role="status">
                <i className="kb-dot" />
                Uploading {uploading}…
              </div>
            )}
            {wantsSwad && !uploading && (
              <div className="kb-drop">
                <b>Add the SWAD of this project</b>
                <span className="muted">Word, PDF, HTML, Markdown or text. It stays on your LUMINA server.</span>
                <div>
                  <button type="button" className="ebtn dark sm" onClick={choose}>
                    <Icon name="up" size={16} />
                    Choose the file
                  </button>
                  <button type="button" className="ebtn sm" onClick={() => setSkipped(true)}>
                    Go on without it
                  </button>
                </div>
              </div>
            )}
          </div>
          <div className="kb-dock">
            {(problem || error) && (
              <div className="error" role="alert">
                {problem || error}
              </div>
            )}
            {chat.why_not ? (
              <p className="muted">{chat.why_not}</p>
            ) : waits ? (
              <p className="muted">An admin looks at the skill now. Take it back to change it.</p>
            ) : (
              <>
                {open && next.length > 0 && (
                  <div className="kb-next" aria-label="What you could say next">
                    {next.map((t) => (
                      <button key={t} type="button" onClick={() => void say(t)}>
                        {t}
                      </button>
                    ))}
                  </div>
                )}
                <div className="kb-box">
                  <button type="button" className="plus" aria-label="Add a document" title="Add a document" disabled={!open} onClick={choose}>
                    <Icon name="plus" size={18} />
                  </button>
                  <textarea
                    ref={box}
                    aria-label="Message to LUMINA"
                    title="Enter sends it, Shift and Enter starts a new line"
                    rows={1}
                    value={text}
                    placeholder={
                      working
                        ? "LUMINA works on it…"
                        : chat.skill
                          ? "What should be different?"
                          : "For example: create the detection skill"
                    }
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
                      e.preventDefault();
                      void write();
                    }}
                  />
                  {working ? (
                    <button
                      type="button"
                      className="ebtn sm"
                      disabled={chat.stopping}
                      onClick={() => void skillsApi.stop(projectKey, id).then(load)}
                    >
                      {chat.stopping ? "Stopping…" : "Stop"}
                    </button>
                  ) : (
                    <button type="button" className="btn-red kb-go" aria-label="Send" disabled={!open || !text.trim()} onClick={() => void write()}>
                      <Icon name="send" size={17} />
                    </button>
                  )}
                </div>
              </>
            )}
            <input
              ref={file}
              type="file"
              hidden
              accept={ACCEPT}
              aria-label="Document"
              onChange={(e) => {
                void add(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </div>
        </section>
        <section className="kb-side" aria-label="Components, sources and skill">
          <Tabs chat={chat} tab={tab} setTab={setTab} />
          {tab === "components" && <Components chat={chat} onCreate={create} onChanged={() => void load()} />}
          {tab === "sources" && <Sources chat={chat} onAdd={open ? choose : undefined} onChanged={() => void load()} />}
          {tab === "skill" && !chat.skill && (
            <div className="kb-wait">
              <b>No skill yet</b>
              <p>Say in the chat for which component you want one.</p>
            </div>
          )}
          {tab === "skill" && chat.skill && (
            <div className="kb-skill">
              <div className="kb-sh">
                <div>
                  <h2 className="mono">{chat.skill_name}</h2>
                  <p>{skillText(chat)}</p>
                </div>
                <HowToShow raw={raw} onRaw={setRaw} />
              </div>
              <SkillDoc
                skill={chat.skill}
                raw={raw}
                projectKey={projectKey}
                documents={chat.documents}
                onChange={
                  open
                    ? (section) => {
                        setText(`In "${section}": `);
                        box.current?.focus();
                      }
                    : undefined
                }
              />
              <div className="kb-foot">
                {waits ? (
                  <>
                    <span className="hint">Sent {chat.skill.sent_by && `by ${chat.skill.sent_by}`}. The admin sees what each line comes from.</span>
                    <span className="kb-sp" />
                    <button type="button" className="ebtn sm" disabled={busy} onClick={() => void act(() => skillsApi.takeBack(projectKey, id))}>
                      Take it back
                    </button>
                  </>
                ) : maySend ? (
                  <>
                    {(chat.mine || admin) && (
                      <button type="button" className="elk" disabled={!open} onClick={() => setDialog("throw")}>
                        {chat.in_use ? "Throw the change away" : "Throw it away"}
                      </button>
                    )}
                    <span className="kb-sp" />
                    <button type="button" className="ebtn sm" disabled={!open} onClick={() => setDialog("edit")}>
                      Edit the text
                    </button>
                    <button type="button" className="ebtn red sm" disabled={!open} onClick={() => setDialog("send")}>
                      {chat.in_use ? "Send the change to the admin" : "Send to the admin"}
                    </button>
                  </>
                ) : (
                  <>
                    <span className="hint">
                      Something wrong or missing? Say it in the chat, or edit the text. An admin checks your change before
                      the agent gets it.
                    </span>
                    <span className="kb-sp" />
                    <button type="button" className="ebtn sm" disabled={!open} onClick={() => setDialog("edit")}>
                      Edit the text
                    </button>
                  </>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
      {dialog === "send" && (
        <SendDialog
          chat={chat}
          onClose={() => setDialog(null)}
          onSend={async (note) => {
            setDialog(null);
            await act(() => skillsApi.send(projectKey, id, note));
          }}
        />
      )}
      {dialog === "edit" && chat.skill && (
        <EditText
          skill={chat.skill}
          onClose={() => setDialog(null)}
          onSave={async (useWhen, body) => {
            show(await skillsApi.edit(projectKey, id, useWhen, body));
            setDialog(null);
          }}
        />
      )}
      {dialog === "throw" && (
        <Dialog
          title={chat.in_use ? "Throw the change away?" : "Throw this skill away?"}
          className="ra-dlg kb-u"
          onClose={() => setDialog(null)}
        >
          <p>
            {chat.in_use
              ? `Version ${chat.in_use} stays in use, and the chat stays.`
              : "The skill and this chat are gone for good. The components and documents of the project stay."}
          </p>
          <div className="dlg-actions">
            <button type="button" className="ebtn" onClick={() => setDialog(null)}>
              Keep it
            </button>
            <button
              type="button"
              className="ebtn red"
              onClick={() => {
                setDialog(null);
                void skillsApi
                  .throwAway(projectKey, id)
                  .then((left) => (left ? show(left) : navigate(`/skill-builder?project=${projectKey}`)))
                  .catch((e: Error) => setProblem(e.message));
              }}
            >
              Throw it away
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}

/** Two or three things that people are likely to say now. */
function suggestions(chat: SkillChat): string[] {
  if (chat.skill || chat.items[chat.items.length - 1]?.kind === "ask") return [];
  const known = chat.components.filter((c) => c.decided && !c.skill);
  // Those that the document names as well come first: the agent knows most about them.
  known.sort((a, b) => Number(b.chapters.length > 0) - Number(a.chapters.length > 0) || b.tags.length - a.tags.length);
  return known.slice(0, 3).map((c) => `Create the skill for ${c.name}.`);
}

function Tabs({ chat, tab, setTab }: { chat: SkillChat; tab: Tab; setTab: (t: Tab) => void }) {
  const state = tabState(chat);
  const one = (t: Tab, name: string, more?: ReactNode) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === t}
      className={tab === t ? "runp-tab on" : "runp-tab"}
      onClick={() => setTab(t)}
    >
      {name}
      {more}
    </button>
  );
  return (
    <div className="runp-tabs" role="tablist">
      {one("components", "Components", chat.components.length > 0 && <span className="runp-n">{chat.components.length}</span>)}
      {one("sources", "Sources", <span className="runp-n">{chat.documents.length + Number(chat.graph !== null)}</span>)}
      {one("skill", "Skill", state && <span className={`chip ${state[1]}`}>{state[0]}</span>)}
    </div>
  );
}

function SendDialog({ chat, onSend, onClose }: { chat: SkillChat; onSend: (note: string) => Promise<void>; onClose: () => void }) {
  const [note, setNote] = useState("");
  const change = chat.in_use !== null && chat.change !== "";
  return (
    <Dialog title={change ? "Send the change to the admin?" : "Send the skill to the admin?"} className="ra-dlg kb-u" onClose={onClose}>
      <p>
        {change
          ? `An admin of ${chat.project_name} sees what is different, and approves or rejects it. Until then the agent gets version ${chat.in_use}.`
          : `An admin of ${chat.project_name} reads it and approves or rejects it. The agent gets it only after that. You see here what they decide.`}
      </p>
      <label className="field">
        A note for the admin (if you like)
        <textarea
          rows={3}
          value={note}
          placeholder="For example, a ticket where this would have helped"
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <div className="dlg-actions">
        <button type="button" className="ebtn" onClick={onClose}>
          Not yet
        </button>
        <button type="button" className="ebtn red" onClick={() => void onSend(note)}>
          Send to the admin
        </button>
      </div>
    </Dialog>
  );
}
