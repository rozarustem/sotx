/* Live pages: every block marked data-live="key" is refreshed from the server every few seconds,
   so totals, balances and stock change on screen when another cashier sells - without a reload.
   Runs only while the tab is visible; never touches a block the user is typing in. */
(() => {
  "use strict";
  const blocks = () => [...document.querySelectorAll("[data-live]")];
  if (!blocks().length) return;

  const INTERVAL = 15000;
  let running = false;

  async function tick() {
    if (running || document.visibilityState !== "visible") return;
    if (document.querySelector(".modal:not([hidden]), dialog[open]")) return; // do not change the screen under a dialog
    running = true;
    try {
      const res = await fetch(location.href, {headers: {"X-Live": "1"}, credentials: "same-origin"});
      if (!res.ok || res.redirected) return; // signed out / blocked: leave the page as it is
      const fresh = new DOMParser().parseFromString(await res.text(), "text/html");
      for (const block of blocks()) {
        if (block.contains(document.activeElement) && document.activeElement !== document.body) continue;
        const next = fresh.querySelector(`[data-live="${block.dataset.live}"]`);
        if (next && next.innerHTML !== block.innerHTML) block.innerHTML = next.innerHTML;
      }
      document.dispatchEvent(new Event("live:updated"));
    } catch (_) {
      /* network hiccup: try again next time */
    } finally {
      running = false;
    }
  }

  setInterval(tick, INTERVAL);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") tick(); });
})();
