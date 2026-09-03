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

  /**
   * @typedef {object} MaatlogEnhancer
   * @property {string} selector CSS selector of the elements this feature owns.
   * @property {(element: Element) => void} apply Upgrade one matching element.
   */

  /** @type {Map<string, MaatlogEnhancer>} */
  const enhancers = new Map();
  /** Elements already upgraded, per enhancer. @type {Map<string, WeakSet<Element>>} */
  const enhancedElements = new Map();

  /**
   * Register one feature of the theme runtime.
   *
   * Every feature goes through this single mechanism so that content appended
   * later (infinite scroll) can be upgraded by exactly the same code path.
   *
   * @param {string} name
   * @param {MaatlogEnhancer} enhancer
   * @returns {void}
   */
  function registerEnhancer(name, enhancer) {
    enhancers.set(name, enhancer);
    if (!enhancedElements.has(name)) {
      enhancedElements.set(name, new WeakSet());
    }
  }

  /**
   * Apply every registered enhancer to *root* and its descendants.
   *
   * Idempotent: an element already upgraded by an enhancer is skipped, so the
   * same subtree may be enhanced again without duplicating listeners or UI.
   * A throwing enhancer is contained: the page and the other features survive.
   *
   * @param {Document | Element} [root]
   * @returns {void}
   */
  function enhance(root = document) {
    for (const [name, enhancer] of enhancers) {
      const seen = enhancedElements.get(name);
      if (seen === undefined) {
        continue;
      }
      /** @type {Element[]} */
      const targets = [];
      if (root instanceof Element && root.matches(enhancer.selector)) {
        targets.push(root);
      }
      for (const element of root.querySelectorAll(enhancer.selector)) {
        targets.push(element);
      }
      for (const element of targets) {
        if (seen.has(element)) {
          continue;
        }
        seen.add(element);
        try {
          enhancer.apply(element);
        } catch {
          // One broken feature must not take the page or the other features down.
        }
      }
    }
  }

  /**
   * Mark the heading the reader is looking at in the page TOC.
   *
   * Progressive enhancement: without IntersectionObserver, or without a TOC,
   * the sidebar stays a plain list of links, which is the whole contract.
   *
   * @param {Element} toc
   * @returns {void}
   */
  function enhanceTocScrollspy(toc) {
    if (typeof IntersectionObserver !== "function") {
      return;
    }

    /** @type {Map<Element, HTMLAnchorElement>} */
    const linkByHeading = new Map();
    for (const link of toc.querySelectorAll('a[href^="#"]')) {
      if (!(link instanceof HTMLAnchorElement)) {
        continue;
      }
      const id = decodeURIComponent(link.hash.slice(1));
      const heading = id ? document.getElementById(id) : null;
      if (heading) {
        linkByHeading.set(heading, link);
      }
    }
    if (linkByHeading.size === 0) {
      return;
    }

    // TOC の並びは文書順。最初に見えている見出しが「いま読んでいる場所」。
    const headings = [...linkByHeading.keys()];
    /** @type {Set<Element>} */
    const visible = new Set();
    /** @type {HTMLAnchorElement | null} */
    let current = null;

    /** @returns {void} */
    function refresh() {
      const active = headings.find((heading) => visible.has(heading));
      if (!active) {
        // 交差している見出しが無い間は直前の表示を保つ。点滅させない。
        return;
      }
      const link = linkByHeading.get(active);
      if (!link || link === current) {
        return;
      }
      if (current) {
        current.removeAttribute("aria-current");
      }
      link.setAttribute("aria-current", "true");
      current = link;
    }

    // sticky ヘッダの裏に隠れている見出しは「見えている」と数えない。
    const banner = document.querySelector(".maatlog-banner");
    const offset = banner instanceof HTMLElement ? Math.round(banner.getBoundingClientRect().height) : 0;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            visible.add(entry.target);
          } else {
            visible.delete(entry.target);
          }
        }
        refresh();
      },
      { rootMargin: `-${offset}px 0px -70% 0px` },
    );

    for (const heading of headings) {
      observer.observe(heading);
    }
  }

  /**
   * Wire the banner light/dark button.
   *
   * A theme may ship its own banner without the toggle; everything else still
   * works, so a non-button element is simply ignored.
   *
   * @param {Element} element
   * @returns {void}
   */
  function enhanceThemeToggle(element) {
    if (!(element instanceof HTMLButtonElement)) {
      return;
    }

    syncToggle(element);

    element.addEventListener("click", () => {
      const next = effectiveTheme() === "dark" ? "light" : "dark";
      applyTheme(next);
      storeTheme(next);
      syncToggle(element);
    });

    if (window.matchMedia) {
      // Only the reported state needs updating; the palette follows the media query.
      window.matchMedia(DARK_QUERY).addEventListener("change", () => {
        if (readStoredTheme() === null) {
          syncToggle(element);
        }
      });
    }
  }

  registerEnhancer("toc-scrollspy", {
    selector: ".maatlog-toc-headings",
    apply: enhanceTocScrollspy,
  });
  registerEnhancer("theme-toggle", {
    selector: ".maatlog-theme-toggle",
    apply: enhanceThemeToggle,
  });

  document.documentElement.classList.add("maatlog-js");
  applyTheme(readStoredTheme());

  // Features registered by other scripts would go through the same registry;
  // the theme itself ships exactly one runtime file (see tmp/FRONTEND.md).
  // Public API: window.maatlog.registerEnhancer, window.maatlog.enhance.
  const globalScope = /** @type {typeof window & { maatlog?: Record<string, unknown> }} */ (window);
  globalScope.maatlog = Object.assign(globalScope.maatlog ?? {}, { registerEnhancer, enhance });

  document.addEventListener("DOMContentLoaded", () => {
    enhance(document);
  });
})();
