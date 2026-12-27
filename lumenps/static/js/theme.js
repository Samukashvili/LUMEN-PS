// Runs before first paint so the page never flashes the wrong theme.
(() => { try { const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; } catch {} })();
