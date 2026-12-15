import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

const root = document.getElementById("console-v2");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <main>
        <h1>Luminor SBC Console 2.0</h1>
        <p>Prévia local do console administrativo.</p>
      </main>
    </StrictMode>,
  );
}
