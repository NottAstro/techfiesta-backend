import { TLink } from "../lib/app.jsx";
import { Spiral } from "../components/Spiral.jsx";

export default function NotFound() {
  return (
    <div className="page notfound">
      <div className="nf" data-ui>
        <Spiral className="spiral--mini" />
        <p className="mono eyebrow">404</p>
        <h1 className="page-title">Page not found</h1>
        <p className="page-lead">That address doesn’t exist. Go back home or browse the events.</p>
        <div className="nf__links"><TLink to="/" className="btn btn--solid mono">Back home <i>→</i></TLink><TLink to="/events" className="btn btn--ghost mono">Browse events</TLink></div>
      </div>
    </div>
  );
}
