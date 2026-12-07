// Light and dark theme. The choice is saved in this browser; "system" follows the device setting.
// The colours themselves live in styles.css, keyed on the data-theme attribute of <html>.
// index.html sets that attribute before the first paint, using the same storage key.

export type ThemeChoice = "system" | "light" | "dark";
type Theme = "light" | "dark";

const KEY = "trustchain-theme";
const PAGE_COLOR: Record<Theme, string> = { light: "#f6f7f8", dark: "#101214" }; // --bg in styles.css

const deviceDark = () => window.matchMedia("(prefers-color-scheme: dark)");

export function savedTheme(): ThemeChoice {
  try {
    const value = window.localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system"; // storage is blocked: follow the device
  }
}

function resolve(choice: ThemeChoice): Theme {
  if (choice !== "system") return choice;
  return deviceDark().matches ? "dark" : "light";
}

function paint(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", PAGE_COLOR[theme]);
}

/** Save the choice and show it. A change made by the user crossfades where the browser supports it. */
export function applyTheme(choice: ThemeChoice, byUser = false): void {
  try {
    if (choice === "system") window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, choice);
  } catch {
    // storage is blocked: the choice still applies until the page is closed
  }
  const theme = resolve(choice);
  const changed = document.documentElement.dataset.theme !== theme;
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const page = document as Document & { startViewTransition?: (update: () => void) => unknown };
  if (byUser && changed && !calm && page.startViewTransition) page.startViewTransition(() => paint(theme));
  else paint(theme);
}

/** While the choice is "system", keep following the device setting. Returns a function that stops. */
export function followDevice(choice: ThemeChoice): () => void {
  if (choice !== "system") return () => {};
  const query = deviceDark();
  const onChange = () => paint(resolve("system"));
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
