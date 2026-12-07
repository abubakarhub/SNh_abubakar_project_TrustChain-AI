import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { preloadFeatures } from "motion/react";

import "@fontsource-variable/ibm-plex-sans/index.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./styles.css";
import App from "./App";

// Motion fetches its layout-animation code on demand. Fetch it now, so the
// first tab switch already has its sliding indicator.
void preloadFeatures();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
