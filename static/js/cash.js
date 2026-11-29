/* Kirim / Chiqim dialogs: the reason decides the fields (data-reasons, from CashForm.reason_config).
   - "Qarzni qabul qilish" / "Qarzni to'lash": every open debt of that side in one list - what kind of debt,
     who, which receipt / invoice and its goods; picking one fills in the amount it still owes;
   - "Qarz olindi" / "Qarz berildi": the person's name. */
(() => {
  "use strict";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

  document.querySelectorAll("form[data-cash-form]").forEach((form) => {
    const config = JSON.parse(form.dataset.reasons || "{}");
    const field = (name) => form.elements[name];
    const box = form.querySelector(".debt-docs");
    const list = form.querySelector(".debt-docs-list");
    const filter = form.querySelector(".debt-filter");

    function showPerson(visible) {
      const input = field("person");
      input.closest(".field").hidden = !visible;
      input.required = visible;
      if (!visible) input.value = "";
    }

    function pick(ref, amount) {
      field("document").value = ref;
      field("amount").value = amount ? Number(amount) : "";
    }

    function render(documents) {
      list.innerHTML = documents.map((d) => `
        <label class="debt-doc" data-text="${esc([d.kind, d.who, d.document, ...d.items].join(" ").toLowerCase())}">
          <input type="radio" name="debt_doc" value="${esc(d.id)}" data-open="${d.open}">
          <span class="debt-doc-body">
            <span class="debt-doc-top"><span class="badge">${esc(d.kind)}</span> <b>${esc(d.who)}</b>
              <b class="red debt-doc-sum">${esc(d.open_text)}</b></span>
            <small>${esc([d.document, d.date].filter(Boolean).join(" · "))}</small>
            <small>${d.items.map(esc).join("<br>")}</small>
          </span></label>`).join("") || `<p class="muted">${esc(form.dataset.empty)}</p>`;
      if (documents.length === 1) list.querySelector("input").click(); // the only debt: pick it
    }

    async function loadDebts(side) {
      pick("", "");
      list.innerHTML = "";
      filter.value = "";
      box.hidden = !side;
      if (!side) return;
      const response = await fetch(`${form.dataset.debtsUrl}?side=${side}`, {headers: {"X-Requested-With": "fetch"}});
      if (response.ok) render((await response.json()).documents);
    }

    function showReason() {
      const current = config[field("reason").value] || {};
      showPerson(Boolean(current.person));
      loadDebts(current.debts || "");
    }

    list.addEventListener("change", (e) => { if (e.target.name === "debt_doc") pick(e.target.value, e.target.dataset.open); });
    filter.addEventListener("input", () => {
      const q = filter.value.trim().toLowerCase();
      list.querySelectorAll(".debt-doc").forEach((row) => { row.hidden = Boolean(q) && !row.dataset.text.includes(q); });
    });
    field("reason").addEventListener("change", showReason);
    showReason();
  });
})();
