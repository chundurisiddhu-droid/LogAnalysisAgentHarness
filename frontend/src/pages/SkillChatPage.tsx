import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, skillsApi, type SkillChat, type SkillMessage } from "../api";
import { useShell } from "../components/AppShell";
import { Dialog } from "../components/Dialog";
import { Icon } from "../components/Icon";
import { Menu } from "../components/Menu";
import { ShellHeader } from "../components/ShellHeader";
import { ChatFeed } from "../components/skills/ChatFeed";
import { EditText } from "../components/skills/EditText";
import { Chips, DropHere, useAdded, useChoose, useDrop } from "../components/skills/files";
import { FilesDrawer } from "../components/skills/FilesDrawer";
import { SkillPaper } from "../components/skills/SkillPaper";
import { Meter, UsageDrawer } from "../components/skills/Usage";
import { statusOf } from "../components/skills/words";
import { useIsAdmin, useUserName } from "../identity";
import { useAsync } from "../useAsync";

const WORKING = 1500;
const IDLE = 15_000; // an admin decides, or someone else writes in the same chat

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
  const { sidebar, toggleSidebar } = useShell();
  const { chat, error, load, show } = useChat(projectKey, id);
  const models = useAsync(api.models);
  const files = useAdded(projectKey);
  const navigate = useNavigate();
  const admin = useIsAdmin();
  const me = useUserName() ?? "";
  const [text, setText] = useState("");
  const [about, setAbout] = useState(""); // a line of the skill
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [raw, setRaw] = useState(false);
  const [dialog, setDialog] = useState<"send" | "edit" | "throw" | "files" | "usage" | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const feed = useRef<HTMLDivElement>(null);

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

  const working = chat?.status === "working";
  const waits = (chat?.change || chat?.skill_status) === "waiting";
  const talks = chat !== undefined && !chat.why_not && !waits; // the box is there
  const open = talks && !working && !busy;
  const { input, choose } = useChoose(files.add);
  const over = useDrop(talks && !working && dialog === null ? files.add : null);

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
  const say = (words: string, more: SkillMessage = {}) => act(() => skillsApi.write(projectKey, id, words, more));

  const maySend = open && !files.sending && (text.trim() !== "" || files.ids.length > 0);
  /** What is in the box, with the files and the line. Answers take it along. */
  async function write(answers?: SkillMessage["answers"]) {
    if (!answers && !maySend) return;
    const more = { ...(answers && { answers }), ...(files.ids.length > 0 && { documents: files.ids }), ...(about && { about }) };
    if (!(await say(text, more))) return;
    setText("");
    setAbout("");
    files.clear();
  }

  const start = `/skill-builder?project=${projectKey}`;
  const status = chat && statusOf(chat);
  const skill = chat?.skill;
  const header = (
    <ShellHeader sidebar={sidebar} toggleSidebar={toggleSidebar} slim>
      <nav className="kb-path" aria-label="Where you are">
        <Link to="/skill-builder">Skill builder</Link>
        <span>/</span>
        <Link to={start}>{chat?.project_name ?? projectKey}</Link>
        <span>/</span>
        <b className={chat?.skill_name ? "mono" : ""}>{chat?.skill_name || "New skill"}</b>
      </nav>
      {status && <span className={`chip ${status[1]}`}>{status[0]}</span>}
      <span className="kb-sp" />
      {chat && (
        <button type="button" className="ebtn" onClick={() => setDialog("files")}>
          <Icon name="file" size={16} />
          Files
          <span className="kb-n">{chat.documents.length}</span>
        </button>
      )}
      {chat && skill && (
        <Menu label="More" className="ebtn icon" button={<Icon name="dots" />}>
          <button type="button" className="mn-i" onClick={() => setRaw(!raw)}>
            {raw ? "Back to the review" : "See the file the agent gets"}
          </button>
          <button type="button" className="mn-i" disabled={!open} onClick={() => setDialog("edit")}>
            Edit the text by hand
          </button>
          {(chat.mine || admin) && ["draft", "rejected"].includes(skill.status) && (
            <button type="button" className="mn-i" disabled={!open} onClick={() => setDialog("throw")}>
              {chat.in_use ? "Throw the change away" : "Throw it away"}
            </button>
          )}
        </Menu>
      )}
      {chat && skill && ["draft", "rejected"].includes(skill.status) && !chat.why_not && (
        <button type="button" className="ebtn red" disabled={!open} onClick={() => setDialog("send")}>
          {chat.in_use ? "Send the change to the admin" : "Send to the admin"}
        </button>
      )}
      {waits && !chat?.why_not && (
        <button type="button" className="ebtn" disabled={busy} onClick={() => void act(() => skillsApi.takeBack(projectKey, id))}>
          Take it back
        </button>
      )}
      {skill?.status === "approved" && (
        <Link className="ebtn dark" to={start}>
          Build another skill
        </Link>
      )}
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

  return (
    <>
      {header}
      <div className={skill ? "kb-in kb-u pair" : "kb-in kb-u"}>
        <section className="kb-chat" aria-label="Chat with LUMINA">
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
            <div className="kb-col">
              <ChatFeed
                items={chat.items}
                me={me}
                working={working}
                canAnswer={open || (talks && busy)}
                onAnswer={(item, picks) => write({ item, picks })}
                onDo={open ? (by) => void say(`Do what ${by} says.`) : undefined}
              />
              {working && last?.kind !== "steps" && (
                <div className="kb-work" role="status">
                  <p>
                    <i className="kb-dot" />
                    <b>{chat.stopping ? "LUMINA stops" : "LUMINA works"}</b>
                  </p>
                </div>
              )}
            </div>
          </div>
          <div className="kb-dock">
            <div className="kb-col">
              {(problem || error) && (
                <div className="error" role="alert">
                  {problem || error}
                </div>
              )}
              {chat.why_not ? (
                <p className="muted">{chat.why_not}</p>
              ) : waits ? (
                <p className="muted">The admin looks at it now. Take it back if you want to change it.</p>
              ) : working ? (
                <div className="kb-stop">
                  <span className="muted">LUMINA works. You can leave this page, it goes on.</span>
                  <button
                    type="button"
                    className="ebtn sm"
                    disabled={chat.stopping}
                    onClick={() => void skillsApi.stop(projectKey, id).then(load)}
                  >
                    {chat.stopping ? "Stopping…" : "Stop"}
                  </button>
                </div>
              ) : (
                <div className="kb-box">
                  {about && (
                    <div className="kb-ab1">
                      <span>“{about.replace(/`/g, "")}”</span>
                      <button type="button" aria-label="Write about the whole skill" onClick={() => setAbout("")}>
                        <Icon name="x" size={14} />
                      </button>
                    </div>
                  )}
                  <Chips added={files.added} onRemove={files.remove} />
                  <div className="kb-line">
                    <button type="button" className="kb-plus" aria-label="Add files" title="Add files, several at once" onClick={choose}>
                      <Icon name="plus" size={18} />
                    </button>
                    <textarea
                      ref={box}
                      aria-label="Message to LUMINA"
                      title="Enter sends it, Shift and Enter starts a new line"
                      rows={1}
                      value={text}
                      placeholder={about ? "What should it say?" : skill ? "What should be different?" : "Which skill do you need?"}
                      onChange={(e) => setText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
                        e.preventDefault();
                        void write();
                      }}
                    />
                    <button type="button" className="btn-red" aria-label="Send" disabled={!maySend} onClick={() => void write()}>
                      <Icon name="send" size={17} />
                    </button>
                  </div>
                  {input}
                </div>
              )}
              <Meter
                chat={chat}
                models={models.data ?? []}
                onModel={talks ? (model) => void act(() => skillsApi.chooseModel(projectKey, id, model)) : undefined}
                onOpen={() => setDialog("usage")}
              />
            </div>
          </div>
        </section>
        {skill && (
          <section className="kb-side" aria-label="The skill">
            {raw ? (
              <>
                <div className="kb-rawh">
                  <b>The file the agent gets</b>
                  <button type="button" className="kb-lk" onClick={() => setRaw(false)}>
                    Back to the review
                  </button>
                </div>
                <pre tabIndex={0} aria-label="The skill as the agent gets it">
                  {skill.text}
                </pre>
              </>
            ) : (
              <SkillPaper
                chat={chat}
                skill={skill}
                onChange={
                  open
                    ? (line) => {
                        setAbout(line);
                        box.current?.focus();
                      }
                    : undefined
                }
              />
            )}
          </section>
        )}
        {over && <DropHere />}
      </div>
      {dialog === "files" && (
        <FilesDrawer
          projectKey={projectKey}
          projectName={chat.project_name}
          graph={chat.graph}
          mayAdd={!chat.why_not}
          onClose={() => {
            setDialog(null);
            void load();
          }}
        />
      )}
      {dialog === "usage" && <UsageDrawer name={chat.skill_name} usage={chat.usage} onClose={() => setDialog(null)} />}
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
      {dialog === "edit" && skill && (
        <EditText
          skill={skill}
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
              : "The skill and this chat are gone for good. The files of the project stay."}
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
                  .then((left) => (left ? show(left) : navigate(start)))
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

function SendDialog({ chat, onSend, onClose }: { chat: SkillChat; onSend: (note: string) => Promise<void>; onClose: () => void }) {
  const [note, setNote] = useState("");
  const change = chat.in_use !== null && chat.change !== "";
  const isOpen = chat.skill?.sections.some((s) => s.lines.some((l) => !l.sources.length));
  return (
    <Dialog title={change ? "Send the change to the admin?" : "Send the skill to the admin?"} className="ra-dlg kb-u" onClose={onClose}>
      <p>
        {change
          ? `An admin of ${chat.project_name} sees what is different, and approves or rejects it. Until then the agent gets version ${chat.in_use}.`
          : `An admin of ${chat.project_name} reads it and approves or rejects it. The agent gets it only after that. You see here what they decide.`}
        {isOpen && " Some things in it are still open. The admin sees that too."}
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
