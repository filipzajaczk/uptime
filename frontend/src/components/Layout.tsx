import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useIncidents } from "../api/hooks";

type Theme = "dark" | "light";
const THEME_KEY = "uptime-theme";

function storedTheme(): Theme {
  try {
    return localStorage.getItem(THEME_KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function Layout() {
  const [theme, setTheme] = useState<Theme>(storedTheme);
  const open = useIncidents({ open: true });
  const openCount = open.data?.length ?? 0;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      // Bez zapisu motyw wróci do domyślnego po odświeżeniu.
    }
  }, [theme]);

  return (
    <div className="shell">
      <header className="rail">
        <NavLink to="/" className="brand" aria-label="Uptime, stan celów">
          <img src="/favicon.svg" alt="" width="28" height="28" />
          <span>Uptime</span>
        </NavLink>
        <nav aria-label="Główna nawigacja">
          <NavLink to="/" end>
            Stan
          </NavLink>
          <NavLink to="/awarie">
            Awarie
            {openCount > 0 && (
              <span className="count" aria-label={`trwające: ${openCount}`}>
                {openCount}
              </span>
            )}
          </NavLink>
          <NavLink to="/cele">Cele</NavLink>
          <NavLink to="/ustawienia">Ustawienia</NavLink>
        </nav>
        <button
          type="button"
          className="theme-switch"
          onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
        >
          {theme === "dark" ? "Jasny motyw" : "Ciemny motyw"}
        </button>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
