import type { FileTree } from "../api";
import { FileTreeView } from "./FileTree";

/** Which files of an uploaded archive go to the agent. */
export function ChooseFiles({
  tree,
  name,
  projectName,
  ticked,
  onChange,
  onClose,
}: {
  tree: FileTree;
  name: string;
  projectName: string;
  ticked: Set<string>;
  onChange: (next: Set<string>) => void;
  onClose: () => void;
}) {
  return (
    <div className="tdlg-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={`Files in ${name}`} className="tdlg" style={{ maxWidth: 960 }}>
        <div className="tdlg-head">
          <h2 style={{ margin: 0, fontSize: 20 }}>Files in {name}</h2>
          <span className="muted" style={{ fontSize: 13.5 }}>
            Files that match {projectName}'s rules, or look like logs, are ticked for you.
            Only ticked files go to the agent.
          </span>
        </div>
        <div className="tdlg-body">
          <FileTreeView trees={[tree]} ticked={ticked} onChange={onChange} label={`Files in ${name}`} />
        </div>
        <div className="tdlg-foot">
          <span />
          <button type="button" className="ebtn red" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
