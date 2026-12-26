import { useState } from "react";
import { api, type Investigation } from "../api";

function DownIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M12 4v12m0 0l-5-5m5 5l5-5M5 15v5h14v-5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** What a report is called on someone's disk, without the ending. The reports of several runs all
 * begin at v1, so the name says which run it is. */
export function reportFileName(inv: Investigation, version: number): string {
  const { ticket_key, project_key, run_number: run = 1 } = inv;
  return `lumina-${ticket_key ?? project_key}${run > 1 ? `-run${run}` : ""}-v${version}`;
}

/** A button that fetches a file and lets the browser save it. A plain link can't do it: without
 * company sign-in LUMINA needs the name of the person, which is a header. */
function SaveButton({
  get,
  file,
  onDone,
  className,
  title,
  children,
}: {
  get: () => Promise<Blob>;
  file: string;
  onDone?: () => void;
  className: string;
  title: string;
  children: React.ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true);
    setError(null);
    try {
      const url = URL.createObjectURL(await get());
      const a = document.createElement("a");
      a.href = url;
      a.download = file;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
      onDone?.();
    } catch (e) {
      setError(`Not downloaded: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {error && (
        <span className="error" role="alert">
          {error}
        </span>
      )}
      <button type="button" className={className} disabled={busy} title={title} onClick={save}>
        {children}
      </button>
    </>
  );
}

/** Saves a report as the one HTML file it is, in the look it was made in. */
export function DownloadReport({
  inv,
  version,
  className,
  label = "Download",
  onDone,
}: {
  inv: Investigation;
  version: number;
  className: string;
  label?: string;
  onDone?: () => void;
}) {
  return (
    <SaveButton
      get={async () => new Blob([await api.reportHtml(inv.id, version, true)], { type: "text/html" })}
      file={`${reportFileName(inv, version)}.html`}
      onDone={onDone}
      className={className}
      title="Saves the report as one HTML file, which opens in any browser, also without LUMINA"
    >
      <DownIcon />
      {label}
    </SaveButton>
  );
}

/** The fault tree in the team's own format, for the team's viewer. */
export function DownloadTree({ inv, version, onDone }: { inv: Investigation; version: number; onDone?: () => void }) {
  return (
    <SaveButton
      get={() => api.faultTreeJson(inv.id, version)}
      file={`${reportFileName(inv, version)}-fault-tree.json`}
      onDone={onDone}
      className="ebtn sm"
      title="The fault tree in the team's fault-tree format (1.0.0), for the team's viewer"
    >
      Fault tree JSON
    </SaveButton>
  );
}
