import { useEffect, useState } from "react";

import { applyTheme, loadThemeChoice, saveThemeChoice, type ThemeChoice } from "./theme";

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export default function App() {
  const [theme, setTheme] = useState<ThemeChoice>(loadThemeChoice);

  useEffect(() => {
    applyTheme(theme);
    saveThemeChoice(theme);
  }, [theme]);

  return (
    <div className="app">
      <header className="topbar">
        <h1>TRex GUI</h1>
        <span className="badge">Stateless</span>
        <label className="theme-picker">
          Theme
          <select
            aria-label="Theme"
            value={theme}
            onChange={(e) => setTheme(e.target.value as ThemeChoice)}
          >
            {THEMES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </header>
      <main className="content">
        <p className="muted">Not connected. The connection manager is coming in #5.</p>
      </main>
    </div>
  );
}
