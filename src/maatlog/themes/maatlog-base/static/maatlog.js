/**
 * MaatLog theme runtime.
 *
 * Loaded synchronously from the document head so a stored light/dark choice is
 * applied before the first paint. The immediate part must not touch anything
 * below <html>; the banner toggle is wired up on DOMContentLoaded.
 */

(() => {
  /** @typedef {"light" | "dark"} MaatlogTheme */

  const STORAGE_KEY = "maatlog-theme";
  const DARK_QUERY = "(prefers-color-scheme: dark)";

  /**
   * Read the reader's stored choice.
   *
   * @returns {MaatlogTheme | null} null when unset, unknown, or unreadable.
   */
  function readStoredTheme() {
    try {
      const stored = window.localStorage.getItem(STORAGE_KEY);
      return stored === "light" || stored === "dark" ? stored : null;
    } catch {
      // Private windows and blocked site data throw on access, not on read.
      return null;
    }
  }

  /**
   * @param {MaatlogTheme} theme
   * @returns {void}
   */
  function storeTheme(theme) {
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // The choice stays session-only; switching still works on this page.
    }
  }

  /**
   * @returns {MaatlogTheme} the operating system preference.
   */
  function systemTheme() {
    return window.matchMedia && window.matchMedia(DARK_QUERY).matches ? "dark" : "light";
  }

  /**
   * Apply a theme, or hand control back to prefers-color-scheme when null.
   *
   * @param {MaatlogTheme | null} theme
   * @returns {void}
   */
  function applyTheme(theme) {
    const root = document.documentElement;
    if (theme === null) {
      delete root.dataset.theme;
    } else {
      root.dataset.theme = theme;
    }

    // Sphinx emits the dark Pygments sheet with media="(prefers-color-scheme: dark)".
    // Rewriting the media attribute is the only way to follow an explicit choice.
    const pygmentsDark = document.getElementById("pygments_dark_css");
    if (pygmentsDark instanceof HTMLLinkElement) {
      if (theme === null) {
        pygmentsDark.media = DARK_QUERY;
      } else {
        pygmentsDark.media = theme === "dark" ? "all" : "not all";
      }
    }
  }

  /**
   * @returns {MaatlogTheme} the theme the reader currently sees.
   */
  function effectiveTheme() {
    const attribute = document.documentElement.dataset.theme;
    return attribute === "light" || attribute === "dark" ? attribute : systemTheme();
  }

  /**
   * @param {HTMLButtonElement} button
   * @returns {void}
   */
  function syncToggle(button) {
    button.setAttribute("aria-pressed", String(effectiveTheme() === "dark"));
  }

  document.documentElement.classList.add("maatlog-js");
  applyTheme(readStoredTheme());

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.querySelector(".maatlog-theme-toggle");
    if (!(button instanceof HTMLButtonElement)) {
      // A theme may ship its own banner without the toggle; everything else still works.
      return;
    }

    syncToggle(button);

    button.addEventListener("click", () => {
      const next = effectiveTheme() === "dark" ? "light" : "dark";
      applyTheme(next);
      storeTheme(next);
      syncToggle(button);
    });

    if (window.matchMedia) {
      // Only the reported state needs updating; the palette follows the media query.
      window.matchMedia(DARK_QUERY).addEventListener("change", () => {
        if (readStoredTheme() === null) {
          syncToggle(button);
        }
      });
    }
  });
})();
