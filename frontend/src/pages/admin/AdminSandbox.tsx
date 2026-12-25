import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { sandboxApi, type SandboxSettings } from "../../api";
import { useAsync } from "../../useAsync";
import { ScriptTabs } from "./AdminScripts";

const ENGINE_TEXT: Record<string, string> = {
  off: "Off: the agent can't run Python",
  podman: "Podman (RHEL)",
  docker: "Docker",
  process: "Plain process (development only, no isolation)",
};

/** /admin/scripts/sandbox: where the agent's Python scripts run, and the limits per run. */
export function AdminSandbox() {
  const saved = useAsync(sandboxApi.get);
  const [form, setForm] = useState<SandboxSettings | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (saved.data) setForm(saved.data);
  }, [saved.data]);

  const set = <K extends keyof SandboxSettings>(k: K, v: SandboxSettings[K]) =>
    setForm((f) => (f ? { ...f, [k]: v } : f));
  const changed = !!form && !!saved.data && JSON.stringify(form) !== JSON.stringify(saved.data);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true);
    setMsg(null);
    try {
      const { engines: _, ...body } = form;
      await sandboxApi.save(body);
      saved.reload();
      setMsg({ ok: true, text: "Saved. Turns that start from now on use it." });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function runTest() {
    setBusy(true);
    setTest(null);
    try {
      setTest(await sandboxApi.test());
    } catch (err) {
      setTest({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const num = (k: keyof SandboxSettings) => ({
    type: "number" as const,
    value: String(form?.[k] ?? ""),
    onChange: (e: { target: { value: string } }) => set(k, Number(e.target.value) as never),
  });

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Python scripts</h1>
          <p>Where the agent runs approved scripts, and the limits for each run.</p>
        </div>
      </div>
      <ScriptTabs />
      {saved.error && <div className="error">{saved.error}</div>}
      {form && (
        <div className="sb-grid">
          <section className="card" aria-labelledby="sb-h">
            <h2 id="sb-h">Settings</h2>
            <form onSubmit={save}>
              <label className="field">
                Engine
                <select value={form.engine} onChange={(e) => set("engine", e.target.value)}>
                  {(form.engines ?? ["off", "podman", "docker"]).map((e) => (
                    <option key={e} value={e}>
                      {ENGINE_TEXT[e] ?? e}
                    </option>
                  ))}
                </select>
              </label>
              {(form.engine === "podman" || form.engine === "docker") && (
                <>
                  <div className="sb-row">
                    <label className="field">
                      Image
                      <input className="mono" value={form.image} onChange={(e) => set("image", e.target.value)} />
                    </label>
                    <label className="field">
                      Command (empty: {form.engine} on the PATH)
                      <input
                        className="mono"
                        value={form.command}
                        onChange={(e) => set("command", e.target.value)}
                        placeholder={`/usr/bin/${form.engine}`}
                      />
                    </label>
                  </div>
                  {form.engine === "podman" && (
                    <label className="sb-check">
                      <input
                        type="checkbox"
                        checked={form.selinux_relabel}
                        onChange={(e) => set("selinux_relabel", e.target.checked)}
                      />
                      <span>
                        Relabel the mounted folders for SELinux
                        <small>Needed on RHEL with SELinux enforcing (adds “,z” to each mount).</small>
                      </span>
                    </label>
                  )}
                </>
              )}
              <div className="sb-row">
                <label className="field">
                  Time limit per run (seconds)
                  <input {...num("timeout_seconds")} min={10} max={3600} />
                </label>
                <label className="field">
                  Memory (MB)
                  <input {...num("memory_mb")} min={256} max={65536} />
                </label>
              </div>
              <div className="sb-row">
                <label className="field">
                  CPUs
                  <input {...num("cpus")} min={0.5} max={32} step={0.5} />
                </label>
                <label className="field">
                  Processes
                  <input {...num("pids_limit")} min={16} max={4096} />
                </label>
              </div>
              <div className="sb-row">
                <label className="field">
                  /tmp inside the sandbox (MB)
                  <input {...num("tmp_mb")} min={16} max={8192} />
                </label>
                <div />
              </div>
              <div className="proxy-actions">
                {msg && <span className={msg.ok ? "tag ok" : "error"}>{msg.text}</span>}
                <button type="submit" className="btn pri" disabled={busy || !changed}>
                  Save
                </button>
              </div>
            </form>
          </section>
          <section className="card" aria-labelledby="sb-t">
            <h2 id="sb-t">How it runs</h2>
            <p>
              Each run is a new container from the image: no network, the investigation's files,
              notes and its scripts mounted read-only, and only <code>/out/&lt;n&gt;</code>{" "}
              writable. The agent reads what a script printed and the files it wrote. A run that
              goes over the time limit is stopped.
            </p>
            <p>
              The image is built once with the libraries the scripts may use (pandas, numpy,
              python-can and a few more), saved to a file and loaded on the server: see{" "}
              <code>deploy/sandbox/README.md</code> in the release. Only scripts you approved
              run, under <Link to="/admin/scripts">Approvals</Link>.
            </p>
            <h2>Test the sandbox</h2>
            <p>
              Runs a small script with the saved settings: the Python version, the libraries, and
              that there is no network and the inputs can't be written.
            </p>
            <div>
              <button className="btn" disabled={busy || changed} onClick={runTest}>
                {changed ? "Save first, then test" : "Test the sandbox"}
              </button>
            </div>
            {test && (
              <>
                <span className={`tag ${test.ok ? "ok" : "fail"}`} style={{ alignSelf: "flex-start" }}>
                  {test.ok ? "Works" : "Didn't work"}
                </span>
                <pre className="sb-out">{test.text}</pre>
              </>
            )}
          </section>
        </div>
      )}
    </>
  );
}
