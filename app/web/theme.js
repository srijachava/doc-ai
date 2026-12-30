/* Apply the saved theme before styles load to avoid a light flash on dark pages. */
(() => {
  'use strict';
  const storageKey = 'folio-theme';
  const system = window.matchMedia?.('(prefers-color-scheme: dark)');
  let preference = null;
  try { preference = localStorage.getItem(storageKey); } catch { /* Storage can be blocked. */ }
  if (!['dark', 'light'].includes(preference)) preference = null;

  function apply() {
    const dark = preference ? preference === 'dark' : Boolean(system?.matches);
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light';
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = dark ? '#111815' : '#f7f8fa';
    const button = document.getElementById('theme-toggle');
    if (button) {
      button.setAttribute('aria-pressed', String(dark));
      button.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
      button.title = dark ? 'Switch to light mode' : 'Switch to dark mode';
    }
  }

  apply();
  document.addEventListener('DOMContentLoaded', () => {
    apply();
    document.getElementById('theme-toggle')?.addEventListener('click', () => {
      preference = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      try { localStorage.setItem(storageKey, preference); } catch { /* Keep it for this visit. */ }
      apply();
    });
  });
  system?.addEventListener('change', () => { if (!preference) apply(); });
  window.addEventListener('storage', (event) => {
    if (event.key !== storageKey && event.key !== null) return;
    preference = ['dark', 'light'].includes(event.newValue) ? event.newValue : null;
    apply();
  });
})();
