/* Line editor for purchase and transfer documents: product search per row, quantities, totals. */
(() => {
  "use strict";
  const table = document.getElementById("docItems");
  if (!table) return;
  const body = table.tBodies[0];
  const tpl = document.getElementById("rowTpl");
  const withCost = table.dataset.cols === "cost";
  const fmt = (n) => Math.round(n).toLocaleString("ru-RU").replace(/ /g, " ");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

  function addRow(focus = true) {
    body.appendChild(tpl.content.cloneNode(true));
    const row = body.lastElementChild;
    if (focus) row.querySelector(".pick-input").focus();
    return row;
  }

  function recalc() {
    if (!withCost) return;
    let total = 0;
    for (const row of body.rows) {
      const line = (Number(row.querySelector("[name=qty]").value) || 0) * (Number(row.querySelector("[name=cost]").value) || 0);
      row.querySelector(".line-total").textContent = fmt(line);
      total += line;
    }
    document.getElementById("docTotal").textContent = fmt(total);
  }

  let timer;
  async function search(input) {
    const list = input.parentElement.querySelector(".pick-list");
    const res = await fetch(`${table.dataset.api}?q=${encodeURIComponent(input.value.trim())}`);
    const {products} = await res.json();
    list._products = products;
    list.innerHTML = products.slice(0, 30).map((p, i) =>
      `<button type="button" data-i="${i}"><span>${esc(p.name)} <small class="muted">${esc(p.barcode)}</small></span>
       <small class="muted">${esc(p.stock)} ${esc(p.unit)}</small></button>`).join("");
    list.hidden = products.length === 0;
    // Barcode scanner: an exact single hit is picked immediately.
    if (products.length === 1 && products[0].barcode === input.value.trim()) pick(input, products[0]);
  }

  function pick(input, product) {
    const cell = input.parentElement;
    cell.querySelector("[name=product]").value = product.id;
    input.value = product.name;
    cell.querySelector(".pick-list").hidden = true;
    const row = cell.parentElement;
    const qty = row.querySelector("[name=qty]");
    if (!qty.value) qty.value = 1;
    if (withCost && !row.querySelector("[name=cost]").value) row.querySelector("[name=cost]").value = product.cost || "";
    recalc();
    qty.focus();
    qty.select();
    if (row === body.lastElementChild) addRow(false);
  }

  body.addEventListener("input", (e) => {
    if (e.target.classList.contains("pick-input")) {
      e.target.parentElement.querySelector("[name=product]").value = "";
      clearTimeout(timer);
      timer = setTimeout(() => search(e.target), 200);
    } else {
      recalc();
    }
  });
  body.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.tagName === "INPUT") {
      e.preventDefault(); // Enter must not submit the whole document by accident
      if (e.target.classList.contains("pick-input")) {
        const list = e.target.parentElement.querySelector(".pick-list");
        if (list._products?.length) pick(e.target, list._products[0]);
      }
    }
  });
  body.addEventListener("click", (e) => {
    const option = e.target.closest(".pick-list button");
    if (option) {
      const list = option.parentElement;
      pick(list.parentElement.querySelector(".pick-input"), list._products[Number(option.dataset.i)]);
      return;
    }
    if (e.target.classList.contains("rm")) {
      e.target.closest("tr").remove();
      if (!body.rows.length) addRow();
      recalc();
    }
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".product-pick")) body.querySelectorAll(".pick-list").forEach((l) => (l.hidden = true));
  });
  document.getElementById("addRow").addEventListener("click", () => addRow());
  addRow(false);
})();
