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

createRoot(document.getElementById("root")).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>
);
// the built-in list renders at once (as before); backend details fill in behind it
loadCatalog().catch(() => {});
