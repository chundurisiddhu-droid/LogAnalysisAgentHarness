import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ownMcpKeysApi, type OwnMcpKeyCreated } from "../api";
import { FirstCall, OwnMcpKeys } from "../components/OwnMcpKeys";
import { Release } from "../components/Release";
import { Snippet } from "../components/Snippet";
import { useCompany } from "../identity";
import { YOUR_KEY, claudeCodeCommand, mcpUrl, otherConfig, vsCodeConfig } from "../mcpClients";
import { TOOL_GROUPS } from "../mcpTools";
import { useAsync } from "../useAsync";

const SECTIONS = [
  ["key", "Get your key"],
  ["connect", "Connect your assistant"],
  ["ask", "What to say"],
  ["run", "How an investigation runs"],
  ["tools", "What it can do"],
  ["know", "Good to know"],
  ["help", "When it doesn't work"],
] as const;

type Id = (typeof SECTIONS)[number][0];

function Section({ id, title, children }: { id: Id; title?: string; children: ReactNode }) {
  const n = SECTIONS.findIndex(([s]) => s === id);
  return (
    <section id={id} aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>
        <span className="gd-n">{n + 1}</span>
        {title ?? SECTIONS[n][1]}
      </h2>
      {children}
    </section>
  );
}

const ASSISTANTS = ["Claude Code", "VS Code", "Other assistants"] as const;

/** ``made``: the person's new key. It is in the text to copy, so that nobody has to put it in. */
function Connect({ made }: { made: OwnMcpKeyCreated | null }) {
  const key = made?.key ?? YOUR_KEY;
  const [on, setOn] = useState<(typeof ASSISTANTS)[number]>("Claude Code");
  return (
    <>
      <div className="gd-tabs" role="group" aria-label="Your assistant">
        {ASSISTANTS.map((a) => (
          <button key={a} type="button" aria-pressed={on === a} onClick={() => setOn(a)}>
            {a}
          </button>
        ))}
      </div>
      {on === "Claude Code" && (
        <>
          <p>
            Run this once in a terminal
            {made ? (
              <>
                . <strong>Your new key is in it already.</strong>
              </>
            ) : (
              <>
                , with your key in place of <code>{YOUR_KEY}</code>.
              </>
            )}{" "}
            After that, LUMINA is there in every folder you work in.
          </p>
          <Snippet title="In a terminal" text={claudeCodeCommand(key)} />
          {made && <FirstCall made={made} />}
          <p>
            <strong>Check it:</strong> <code>claude mcp list</code> must say <em>Connected</em> next to{" "}
            <code>lumina</code>. A Claude Code that was already open needs a restart. In it, <code>/mcp</code> shows the
            same.
          </p>
          <p>
            To put in another key, run <code>claude mcp remove lumina --scope user</code> first, then the command above
            again.
          </p>
        </>
      )}
      {on === "VS Code" && (
        <>
          <p>
            For Copilot in VS Code. Open the Command Palette, run <strong>MCP: Open User Configuration</strong>, and add
            this to the file. If the file already has <code>inputs</code> or <code>servers</code>, add only the new
            entries to them.
          </p>
          <Snippet title="mcp.json of your user profile" text={vsCodeConfig()} />
          <p>
            Leave the text as it is: VS Code asks for your key when it first connects, and stores it safely. The key is
            never in the file.{made && " Copy it from above when VS Code asks."}
          </p>
          {made && <FirstCall made={made} />}
          <p>
            <strong>Check it:</strong> ask Copilot to list the LUMINA projects.
          </p>
        </>
      )}
      {on === "Other assistants" && (
        <>
          <p>
            Any assistant that can use an MCP server over <em>Streamable HTTP</em> and send a header works. It needs the
            address below and the header <code>Authorization: Bearer</code> with your key. Many read this shape. In
            Cursor, it goes into <code>.cursor/mcp.json</code> in your home folder.
            {made && (
              <>
                {" "}
                <strong>Your new key is in it already.</strong>
              </>
            )}
          </p>
          <Snippet title="Address" text={mcpUrl()} />
          <Snippet title="Configuration" text={otherConfig(key)} />
          {made && <FirstCall made={made} />}
          <p>
            <strong>Claude Desktop's chat and claude.ai don't work</strong> with a LUMINA that only the company network
            can reach: they connect from Anthropic's servers, not from your computer. Use Claude Code there.
          </p>
        </>
      )}
      <p className="gd-note">
        The key goes into a file of your own, never into a file of a repository: whoever has it acts under your name.
      </p>
    </>
  );
}

const ASK: [string, string][] = [
  ["See if it works", "List the LUMINA projects."],
  ["Investigate a ticket", "Investigate ticket SUZ-4821 in project SUZ with LUMINA. Give me the root cause and the report link."],
  ["See what is already known", "What did LUMINA find on SUZ-4821? Show me the log lines it cites."],
  ["Use a log from your computer", "Investigate device.log with LUMINA in project SUZ. The call drops after 30 seconds."],
  ["Work without logs", "Investigate SUZ-4821 in LUMINA without files."],
  ["Tell the agent more", "Tell LUMINA that the tester restarted the device at 10:42, then get me the new report."],
  ["Correct the report", "Finding F2 is ruled out, the watchdog is off in this build. Send that to LUMINA as a review."],
  ["Find similar bugs", "Search LUMINA for watchdog resets of the last 30 days."],
  ["Find what you started", "What did I start in LUMINA this week?"],
  ["Say if the cause was right", "The root cause of SUZ-4821 was only partly right: the supply came too late. Tell LUMINA."],
];

const NO_KEY = (
  <>
    <code>401</code>, or "LUMINA needs your MCP key"
  </>
);
const TROUBLE: [ReactNode, ReactNode][] = [
  [
    <>
      <code>401</code>, and "This MCP key rests"
    </>,
    "You haven't signed in to LUMINA for 90 days. Open this page's address in the browser, sign in once, and the key works again.",
  ],
  [
    <>
      <code>ECONNREFUSED</code>, a timeout, or "Unable to connect"
    </>,
    <>
      Open this page's address in a browser on the same computer. If that fails too, connect to the company network. If
      it works, your assistant probably goes through a web proxy: add LUMINA's host name to <code>NO_PROXY</code>{" "}
      before you start it.
    </>,
  ],
  [
    "An error about a certificate",
    <>
      The assistant doesn't trust the company's certificate. For Claude Code, set <code>NODE_EXTRA_CA_CERTS</code> to
      the file with the company's root certificate (<code>.pem</code>) before you start it. Your IT team has that file.
    </>,
  ],
  [
    <>
      <code>403</code>, "Requests from other sites are refused"
    </>,
    "The assistant runs inside a web page. Use one that runs on your computer.",
  ],
  [
    "The assistant looks for the answer itself",
    <>
      Say "with LUMINA" in your request. In Claude Code, <code>/mcp</code> shows if LUMINA is connected.
    </>,
  ],
  [
    '"The agent is waiting for an answer"',
    "Someone started this turn in the web app, and the agent has a question. Answer or skip it on the investigation's page.",
  ],
  [
    '"You don\'t have access to … yet"',
    "Your key opens the same projects as you. Open the link in the message and ask for the project. After the yes, the same key works.",
  ],
  [
    "A project is locked",
    "Its investigations can still be read, but nothing new starts. The message has the reason, if the LUMINA Admin gave one.",
  ],
  [
    "Its log files were deleted",
    "The report can still be read, but the investigation can't go on. Ask for a new investigation of the ticket.",
  ],
];

/** /guide/mcp: how to use LUMINA from an AI assistant, for the people who do. docs/11 has the
 * technical side. */
export function McpGuide() {
  const company = useCompany();
  const name = company?.name ?? null;
  const own = useAsync(() => (name ? ownMcpKeysApi.list() : Promise.resolve(null)), [name]);
  // Kept here: the command further down has it too.
  const [made, setMade] = useState<OwnMcpKeyCreated | null>(null);
  const canMake = own.data?.can_make ?? false;
  const keyTitle = canMake ? "Your key" : "Get your key";
  const asking = Boolean(name) && !own.data && !own.error;
  // A link to one section: the browser looked for it before the page was there.
  useEffect(() => {
    if (window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView?.();
  }, []);

  return (
    <div className="page guide">
      <nav className="gd-toc" aria-label="On this page">
        <b>On this page</b>
        {SECTIONS.map(([id, title]) => (
          <a key={id} href={`#${id}`}>
            {id === "key" ? keyTitle : title}
          </a>
        ))}
      </nav>
      <article className="ecard gd">
        <header>
          <h1>Use LUMINA from your AI assistant</h1>
          <p>
            Claude Code, Copilot and other assistants can use LUMINA for you: fetch a ticket, start an investigation,
            follow it and bring back the report. They do it over MCP, a standard way to give assistants tools. You stay
            in your editor or terminal, and everything also shows here in LUMINA.
          </p>
        </header>

        <Section id="key" title={keyTitle}>
          {own.error && <div className="error">{own.error}</div>}
          {!canMake && !asking && (
            <p>
              Ask your LUMINA Admin for an <strong>MCP key</strong>. It starts with <code>lmn_</code>, and LUMINA shows
              it only once, when it is made.
            </p>
          )}
          {own.data && (
            <OwnMcpKeys
              keys={own.data.keys}
              canMake={canMake}
              made={made}
              setMade={setMade}
              reload={own.reload}
            />
          )}
          {/* While a new key waits to be used, the command below it is what counts. */}
          {!made && !asking && (
            <ul>
              <li>The key is yours alone. Whatever your assistant does in LUMINA is recorded under your name.</li>
              <li>Treat it like a password. Don't send it to a group, and don't put it into a repository.</li>
              <li>
                Lost it, or someone else saw it?{" "}
                {canMake ? "Remove it here and make a new one." : "The LUMINA Admin revokes it and makes a new one."}
              </li>
              {company && (
                <li>
                  A key stops when you haven't signed in to LUMINA in the browser for 90 days. Sign in once and it works
                  again.
                </li>
              )}
            </ul>
          )}
          {!canMake && !asking && (
            <p className="muted">
              You are the LUMINA Admin? Make keys under <Link to="/admin/mcp-keys">MCP keys</Link>.
            </p>
          )}
        </Section>

        <Section id="connect">
          <Connect made={made} />
        </Section>

        <Section id="ask">
          <p>
            Use your own words. Say "LUMINA", so that the assistant doesn't look for the answer itself. Name a Jira ticket
            by its key, an RTC work item by its number, or paste the link.
          </p>
          <div className="gd-scroll">
            <table className="gd-t">
              <thead>
                <tr>
                  <th scope="col">You want to</th>
                  <th scope="col">Say, for example</th>
                </tr>
              </thead>
              <tbody>
                {ASK.map(([want, say]) => (
                  <tr key={want}>
                    <th scope="row">{want}</th>
                    <td>{say}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            In Claude Code there is also a ready-made request for a whole investigation, with the project and the ticket:{" "}
            <code>/mcp__lumina__investigate SUZ SUZ-4821</code>
          </p>
        </Section>

        <Section id="run">
          <ol>
            <li>
              <strong>The ticket.</strong> LUMINA fetches it. If it was investigated before, your assistant shows you
              that and asks: start a new investigation, or continue the old one?
            </li>
            <li>
              <strong>The files.</strong> LUMINA downloads the attachments, opens the archives and picks the logs. To
              choose yourself, ask your assistant to list the files first.
            </li>
            <li>
              <strong>The work.</strong> It takes minutes. Your assistant asks LUMINA how far it is, and you can watch
              every step on the investigation's page. If you close the assistant, the investigation goes on.
            </li>
            <li>
              <strong>The report.</strong> You get the root cause with its label, the next steps and a link that you can
              share. Whoever can open the project in LUMINA can open it.
            </li>
          </ol>
          <p>
            The agent <strong>asks no questions</strong> in an investigation that your assistant started. It writes down
            what it assumed instead. If an assumption is wrong, say so, and it writes the next version of the report.
          </p>
        </Section>

        <Section id="tools">
          <p>Your assistant picks the right tool itself. The names help when it asks you to allow one.</p>
          {TOOL_GROUPS.map((g) => (
            <div key={g.title} className="gd-scroll">
              <h3>
                {g.title} <small>{g.note}</small>
              </h3>
              <table className="gd-t tools">
                <tbody>
                  {g.tools.map((t) => (
                    <tr key={t.name}>
                      <th scope="row">
                        <code>{t.name}</code>
                      </th>
                      <td>{t.does}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          <p>
            <strong>Only in the web app:</strong> answering a question of the agent, running an investigation again with
            another model, posting to the ticket, deleting, the skill builder, and everything in LUMINA Admin.
          </p>
        </Section>

        <Section id="know">
          <ul>
            <li>
              <strong>Labels, not percentages.</strong> A finding is <em>Confirmed</em>, a <em>Hypothesis</em> or{" "}
              <em>Ruled out</em>. If your assistant tells you how sure LUMINA is in percent, it made that up.
            </li>
            <li>
              <strong>What your assistant reads leaves LUMINA.</strong> Ticket text and log lines go to the model behind
              your assistant. Use only an assistant that your company allows for this data.
            </li>
            <li>
              <strong>Others see it.</strong> An investigation started this way is like any other: whoever can open the
              project can read it. Its page says <em>via MCP</em>.
            </li>
            <li>
              <strong>Open the report too.</strong> The assistant gives you a summary. The evidence, with every log line,
              is in the report.
            </li>
          </ul>
        </Section>

        <Section id="help">
          <p>
            In Claude Code, <code>claude mcp get lumina</code> shows what went wrong.
          </p>
          <div className="gd-scroll">
            <table className="gd-t">
              <thead>
                <tr>
                  <th scope="col">What you see</th>
                  <th scope="col">What to do</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">{NO_KEY}</th>
                  <td>
                    The key is missing, has a typing mistake, or was removed.{" "}
                    {canMake ? (
                      <>
                        <a href="#key">Your key</a> shows the first characters of the ones that work. Make a new one if
                        yours isn't there.
                      </>
                    ) : (
                      "The LUMINA Admin sees the first characters of every key and whether it is still active, and can make you a new one."
                    )}
                  </td>
                </tr>
                {TROUBLE.map(([see, fix], n) => (
                  <tr key={n}>
                    <th scope="row">{see}</th>
                    <td>{fix}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            Still stuck? Tell your LUMINA Admin what you see, when it happened, the link of the investigation if there is
            one, and the release. <Release />
          </p>
        </Section>
      </article>
    </div>
  );
}
