import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { useTheme } from "./design/theme";
import { Brand, Login, useSession } from "./session";
import { Shell } from "./shell";
import "./design/tokens.css";
import "./design/components.css";
import "./shell.css";

function App() {
  const { theme, setTheme } = useTheme();
  const { session, notice, expire, open, signOut, signingOut } = useSession();
  if (signingOut) return <main className="v2-login"><div className="v2-login-card stack"><Brand />
    <p role="status">Encerrando a sessão…</p></div></main>;
  return session ? <Shell session={session} expire={expire} signOut={signOut} theme={theme} setTheme={setTheme} /> :
    <Login open={open} notice={notice} theme={theme} setTheme={setTheme} />;
}

const root = document.getElementById("console-v2");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
