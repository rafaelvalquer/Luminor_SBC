import { useLayoutEffect, useState } from "react";

const preferenceKey = "luminor-console-v2-theme";
export type Theme = "system" | "light" | "dark";

function readTheme(): Theme {
  try {
    const value = window.localStorage.getItem(preferenceKey);
    if (value === "dark" || value === "light") return value;
  } catch {
    // The theme can still be changed for the current page.
  }
  return "system";
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(readTheme);

  useLayoutEffect(() => {
    const root = document.getElementById("console-v2");
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    function applyTheme() {
      root?.setAttribute("data-theme", theme === "system" ? (media.matches ? "dark" : "light") : theme);
    }
    applyTheme();
    if (theme === "system") media.addEventListener("change", applyTheme);
    try {
      if (theme === "system") window.localStorage.removeItem(preferenceKey);
      else window.localStorage.setItem(preferenceKey, theme);
    } catch {
      // Restricted browser contexts can use the in-memory preference.
    }
    return () => media.removeEventListener("change", applyTheme);
  }, [theme]);

  return { theme, setTheme };
}
