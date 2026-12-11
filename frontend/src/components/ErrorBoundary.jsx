import { Component } from "react";

/* If a page throws, show a calm page instead of a white screen. */
export default class ErrorBoundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(err) { console.error(err); }
  componentDidUpdate(prev) { if (prev.resetKey !== this.props.resetKey && this.state.failed) this.setState({ failed: false }); }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="page notfound">
        <div className="nf">
          <p className="mono eyebrow">Error</p>
          <h1 className="page-title">Something went wrong</h1>
          <p className="page-lead">This page hit a problem. Reloading usually fixes it.</p>
          <div className="nf__links"><button className="btn btn--solid" onClick={() => location.reload()}>Reload</button><a className="btn btn--ghost" href="/">Back home</a></div>
        </div>
      </div>
    );
  }
}
