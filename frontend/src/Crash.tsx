// Last line of defence: if a page throws while drawing, say so (with the error to send)
// instead of leaving a blank screen.
import { Component, type ReactNode } from "react";

export class CrashGuard extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error) {
    console.error("The page couldn't be drawn:", error);
  }
  render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div className="page">
        <div className="measure">
          <h1>Something on this page broke</h1>
          <p className="lede">
            The game hit an error while drawing this page. Your world is safe: nothing was changed. Copy the text below
            when you report it.
          </p>
          <pre className="crash-text">{`${error.message}\n${error.stack ?? ""}`.slice(0, 4000)}</pre>
          <p className="begin-row">
            <button className="btn btn-primary" onClick={() => location.reload()}>
              Reload
            </button>
            <a className="btn" href="#/" onClick={() => this.setState({ error: null })}>
              Back to your worlds
            </a>
          </p>
        </div>
      </div>
    );
  }
}
