import { Component, type ReactNode } from "react";

/** A fault in a page would otherwise leave the whole window empty, and nobody could say what is wrong. */
export class PageProblem extends Component<{ at: string; children: ReactNode }, { at: string; problem: string | null }> {
  state = { at: this.props.at, problem: null as string | null };

  static getDerivedStateFromError(error: unknown) {
    return { problem: error instanceof Error ? error.message : String(error) };
  }

  /** Another page may be fine. */
  static getDerivedStateFromProps(props: { at: string }, state: { at: string }) {
    return props.at === state.at ? null : { at: props.at, problem: null };
  }

  render() {
    if (this.state.problem === null) return this.props.children;
    return (
      <main className="page">
        <div className="page-head">
          <h1>This page can't be shown</h1>
        </div>
        <div className="error" role="alert">
          {this.state.problem}
        </div>
        <p className="muted">
          Nothing was lost on the server. Load the page again. If that doesn't help, tell a LUMINA Admin what this page
          says, and its address.
        </p>
        <div className="inv-actions">
          <button type="button" className="btn-red" onClick={() => window.location.reload()}>
            Load again
          </button>
          <a className="ebtn" href="/">
            Back to Home
          </a>
        </div>
      </main>
    );
  }
}
