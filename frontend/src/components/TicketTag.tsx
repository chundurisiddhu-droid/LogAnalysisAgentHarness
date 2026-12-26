import { useState, type ReactNode } from "react";
import { api, type ReportBrief, type TicketTag } from "../api";
import { fmtWhen } from "../format";
import { Icon } from "./Icon";
import { DoneIcon } from "./PostToTicket";

/** The project's tag on the ticket, for the card of a report in the conversation: the button that
 * adds it, and the line that says what became of it. */
export function useTicketTag(
  id: string,
  report: ReportBrief | undefined,
  onChanged: () => void,
): { button: ReactNode; line: ReactNode } {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const tag = report?.ticket_tag;
  if (!report || !tag) return { button: null, line: null };

  async function add() {
    setBusy(true);
    setError("");
    try {
      await api.addTicketTag(id, report!.version);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
    onChanged();
  }

  const button = tag.state === "open" && (
    <button
      type="button"
      className="ebtn sm"
      title={`Adds the tag ${tag.tag} to ${tag.ticket_key}, if the ticket does not have it yet`}
      onClick={() => void add()}
      disabled={busy}
    >
      <Icon name="tag" size={15} />
      {busy ? "Adding…" : "Add tag"}
    </button>
  );
  const line = (
    <>
      {error && (
        <p className="pt-st bad" role="alert">
          <Icon name="alert" size={16} />
          <span>{error}</span>
        </p>
      )}
      <TagLine tag={tag} busy={busy} retry={() => void add()} />
    </>
  );
  return { button, line };
}

function TagLine({ tag, busy, retry }: { tag: TicketTag; busy: boolean; retry: () => void }) {
  const name = <span className="tg">{tag.tag}</span>;
  if (tag.state === "adding") {
    return (
      <p className="pt-st no">
        <Icon name="tag" size={16} />
        <span>
          LUMINA is adding the tag {name} to {tag.ticket_key}…
        </span>
      </p>
    );
  }
  if (tag.state === "failed") {
    return (
      <p className="pt-st bad" role="alert">
        <Icon name="alert" size={16} />
        <span>
          <b>
            The tag {name} could not be added to {tag.ticket_key}.
          </b>{" "}
          {tag.error}{" "}
          <button type="button" className="elk" onClick={retry} disabled={busy}>
            {busy ? "Adding…" : "Try again"}
          </button>
        </span>
      </p>
    );
  }
  if (tag.state === "stopped") {
    return (
      <p className="pt-st no">
        <Icon name="tag" size={16} />
        <span>
          <b>No tag was added,</b> because {tag.by} stopped this analysis before it was done.
        </span>
      </p>
    );
  }
  if (tag.state === "open") return null;
  const when = tag.at ? `, ${fmtWhen(tag.at)}` : "";
  const how =
    tag.state === "there"
      ? "It was there already, so nothing was added."
      : tag.by
        ? `${tag.by} added it${when}.`
        : `Added automatically${when}.`;
  return (
    <p className="pt-st" role="status">
      <DoneIcon />
      <span>
        <b>{tag.ticket_key} has the tag</b> {name} {how}{" "}
        {tag.url && (
          <a className="elk" href={tag.url} target="_blank" rel="noreferrer">
            See it in {tag.tracker}
          </a>
        )}
      </span>
    </p>
  );
}
