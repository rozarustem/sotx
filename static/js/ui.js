/* Top-bar drop-downs (<details class="dropdown">): only one open at a time,
   closed by a click outside or the Escape key. */
(() => {
  "use strict";
  const menus = () => document.querySelectorAll("details.dropdown[open]");
  document.addEventListener("click", (event) => {
    for (const menu of menus()) if (!menu.contains(event.target)) menu.open = false;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") for (const menu of menus()) menu.open = false;
  });
})();

/* Finance: the eye button hides / shows all register balances; the choice is remembered on this computer. */
(() => {
  "use strict";
  const KEY = "sotx.balancesHidden";
  const apply = (hidden) => document.body.classList.toggle("balances-hidden", hidden);
  try { apply(localStorage.getItem(KEY) === "1"); } catch (_) { /* storage blocked: start visible */ }
  document.addEventListener("click", (event) => {
    if (!event.target.closest("[data-balance-toggle]")) return;
    const hidden = !document.body.classList.contains("balances-hidden");
    apply(hidden);
    try { localStorage.setItem(KEY, hidden ? "1" : "0"); } catch (_) { /* not remembered, still works */ }
  });
})();

/* Dialogs: a button with data-open-dialog="id" opens <dialog id>; data-set-<field>="value" pre-fills that field. */
(() => {
  "use strict";
  document.addEventListener("click", (event) => {
    const opener = event.target.closest("[data-open-dialog]");
    if (opener) {
      const dialog = document.getElementById(opener.dataset.openDialog);
      if (!dialog) return;
      for (const [key, value] of Object.entries(opener.dataset)) {
        if (!key.startsWith("set")) continue;
        const field = dialog.querySelector(`[name="${key.slice(3).toLowerCase()}"]`);
        if (field) field.value = value;
      }
      dialog.showModal();
      dialog.querySelector("input:not([type=hidden]), select")?.focus();
      return;
    }
    const closer = event.target.closest("[data-close-dialog]");
    if (closer) closer.closest("dialog")?.close();
  });
})();

/* Barcode fields (data-scan-field): a scanner types the code and presses Enter - keep the form open. */
document.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.matches && event.target.matches("[data-scan-field]")) event.preventDefault();
});
