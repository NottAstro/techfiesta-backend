import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App.jsx";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/pages.css";
import "./styles/art.css";
import "./styles/clean.css";
import { loadCatalog } from "./lib/live.js";

// useTransitions={false}: React Router 7 renders route changes as low-priority transitions by default, and the 3D
// world's per-frame work delays those, so the page would change visibly later than the URL. Render them at once, as v6 did.
createRoot(document.getElementById("root")).render(
  <BrowserRouter useTransitions={false}>
    <App />
  </BrowserRouter>
);
// the built-in list renders at once (as before); backend details fill in behind it
loadCatalog().catch(() => {});
