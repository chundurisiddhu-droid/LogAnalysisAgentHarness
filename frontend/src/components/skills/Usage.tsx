// What a skill has used so far, in calls, tokens and cost, and the model of the next answers.

import type { ReactNode } from "react";
import type { ModelRef, SkillChat, SkillSum, SkillUsage } from "../../api";
import { fmtCount } from "../../format";
import { Drawer } from "../Dialog";
import { money } from "../RunPanels";
import { shortCount, stepName } from "./words";

/** In columns, so small costs all have four digits. With a * when the proxy didn't report the cost of every call. */
export const costOf = (s: SkillSum) =>
  `${s.cost > 0 && s.cost < 1 ? s.cost.toFixed(4) : money(s.cost)}${s.cost_missing ? " *" : ""}`;

/** The line below the box: which model, and what it used. It counts up while LUMINA works. */
export function Meter({
  chat,
  models,
  onModel,
  onOpen,
}: {
  chat: SkillChat;
  models: ModelRef[];
  /** None: the chat can only be read. */
  onModel?: (id: string) => void;
  onOpen: () => void;
}) {
  const t = chat.usage.total;
  return (
    <div className="kb-meter">
      {onModel && chat.model ? (
        <select
          aria-label="Model for the next answers"
          title="Model for the next answers"
          value={chat.model.id}
          onChange={(e) => onModel(e.target.value)}
        >
          {(models.some((m) => m.id === chat.model?.id) ? models : [chat.model, ...models]).map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
      ) : (
        <span>{chat.model?.name}</span>
      )}
      <span className="kb-sp" />
      {t.calls > 0 && (
        <button type="button" title="Show the numbers of each step" onClick={onOpen}>
          <span>{t.calls === 1 ? "1 call" : `${fmtCount(t.calls)} calls`}</span>
          <span>{shortCount(t.input_tokens + t.output_tokens)} tokens</span>
          <b>Cost {costOf(t)}</b>
        </button>
      )}
    </div>
  );
}

/** One row of numbers for each. */
function Rows({ title, rows }: { title: string; rows: { name: ReactNode; sum: SkillSum }[] }) {
  return (
    <table className="kb-nums">
      <thead>
        <tr>
          <th scope="col">{title}</th>
          <th scope="col">Calls</th>
          <th scope="col">Tokens in</th>
          <th scope="col">Tokens out</th>
          <th scope="col">Cost</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ name, sum }, i) => (
          <tr key={i}>
            <th scope="row">{name}</th>
            <td>{fmtCount(sum.calls)}</td>
            <td>{fmtCount(sum.input_tokens)}</td>
            <td>{fmtCount(sum.output_tokens)}</td>
            <td>{costOf(sum)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function UsageDrawer({ name, usage, onClose }: { name: string; usage: SkillUsage; onClose: () => void }) {
  const t = usage.total;
  return (
    <Drawer title="Calls, tokens and cost" onClose={onClose}>
      <p className="muted">
        What LUMINA used to build {name ? <b className="mono">{name}</b> : "this skill"}, up to now. Everyone can see it.
      </p>
      <div className="kb-four">
        <div>
          <span>Cost</span>
          <b>{costOf(t)}</b>
        </div>
        <div>
          <span>Model calls</span>
          <b>{fmtCount(t.calls)}</b>
        </div>
        <div>
          <span>Tokens in</span>
          <b>{fmtCount(t.input_tokens)}</b>
          <small>{fmtCount(t.cached_tokens)} from the cache</small>
        </div>
        <div>
          <span>Tokens out</span>
          <b>{fmtCount(t.output_tokens)}</b>
        </div>
      </div>
      <Rows
        title="Step"
        rows={usage.steps.map((s) => ({
          name: (
            <>
              {stepName(s)}
              <small>{s.model_name}</small>
            </>
          ),
          sum: s,
        }))}
      />
      {usage.models.length > 1 && <Rows title="Model" rows={usage.models.map((m) => ({ name: m.model_name, sum: m }))} />}
      <p className="muted">
        The cost is what your LLM proxy reports, as in investigations.
        {t.cost_missing && " *: the proxy didn't report the cost of some calls."}
      </p>
    </Drawer>
  );
}
