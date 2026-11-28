/* POS screen: catalogue cards, barcode scan, cart, payment by cash / card / transfer / credit. */
(() => {
  "use strict";
  const cfg = JSON.parse(document.getElementById("pos-config").textContent);
  const $ = (id) => document.getElementById(id);
  const fmt = (n) => Math.round(n).toLocaleString("ru-RU").replace(/ /g, " ");
  const num = (id) => Math.max(0, Number($(id).value) || 0);
  const round = (n) => Math.round(n * 1000) / 1000;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const initial = (name) => esc(String(name).trim().charAt(0).toUpperCase());
  const STORAGE_KEY = `pos-cart-${cfg.user}`;
  const cart = new Map(); // product id -> {id, name, price, stock, unit, image, qty}
  const customers = cfg.customers;
  let busy = false;
  let selectedCustomer = null;
  let category = "";

  // ---------- persistence: the cart survives a page reload ----------
  function save() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify([...cart.values()])); } catch (_) { /* private mode */ }
  }
  function load() {
    try {
      for (const item of JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]")) cart.set(item.id, item);
    } catch (_) { /* ignore broken storage */ }
  }

  // ---------- money ----------
  const subtotal = () => [...cart.values()].reduce((s, i) => s + i.price * i.qty, 0);
  const total = () => Math.max(0, subtotal() - num("discount"));

  function updateTotals() {
    const t = total();
    const change = num("given") > t ? num("given") - t : 0;
    $("subtotal").textContent = fmt(subtotal());
    $("total").textContent = fmt(t);
    $("usd").textContent = (t / cfg.usdRate).toFixed(2);
    $("change").textContent = fmt(change);
    $("changeRow").hidden = change <= 0;
    $("count").textContent = cart.size;
    document.querySelectorAll(".pay-btn").forEach((b) => (b.disabled = cart.size === 0 || busy));
  }

  // ---------- cart ----------
  const thumb = (item) => item.image
    ? `<img class="thumb" src="${esc(item.image)}" alt="">` : `<span class="thumb">${initial(item.name)}</span>`;

  function render() {
    $("cart").innerHTML = [...cart.values()].map((item) => {
      const over = item.qty > item.stock;
      return `<div class="cart-line ${over ? "over" : ""}" data-id="${item.id}">
        ${thumb(item)}
        <div class="meta"><b>${esc(item.name)}</b><small>${fmt(item.price)} × ${item.qty} = <b>${fmt(item.price * item.qty)}</b></small>
          ${over ? `<br><small class="red">${esc(cfg.i18n.stockWarning)} ${item.stock} ${esc(item.unit)}</small>` : ""}</div>
        <div class="ctl">
          <button class="step" data-act="dec" data-id="${item.id}">−</button>
          <input type="number" min="0" step="any" value="${item.qty}" data-id="${item.id}" class="qty">
          <button class="step" data-act="inc" data-id="${item.id}">+</button>
          <button class="rm" data-id="${item.id}" title="✕">✕</button>
        </div></div>`;
    }).join("");
    $("empty").hidden = cart.size > 0;
    updateTotals();
    save();
  }

  function addToCart(p) {
    // Nothing can be sold before it was received (purchase) or counted (stock count).
    if (Number(p.stock) <= 0) {
      $("msg").textContent = `${p.name}: ${cfg.i18n.outOfStock}`;
      return;
    }
    $("msg").textContent = "";
    const existing = cart.get(p.id);
    if (existing) existing.qty = round(existing.qty + 1);
    else cart.set(p.id, {id: p.id, name: p.name, price: Number(p.price), stock: Number(p.stock), unit: p.unit,
                         image: p.image, qty: 1});
    render();
    $("cart").querySelector(`[data-id="${p.id}"]`)?.classList.add("flash");
  }

  // ---------- catalogue / barcode ----------
  let timer;
  let lastQuery = null;
  async function search(query) {
    const params = new URLSearchParams({q: query, category});
    const res = await fetch(`${cfg.productsUrl}?${params}`, {headers: {Accept: "application/json"}});
    if (res.redirected) { location.reload(); return []; } // session expired -> login page
    return (await res.json()).products;
  }

  function showResults(products) {
    $("notfound").hidden = products.length > 0;
    $("results").innerHTML = products.map((p, i) => {
      const stock = Number(p.stock);
      const cls = stock <= 0 ? "out" : (p.low ? "low" : "");
      return `<button class="tile ${cls}" data-i="${i}" ${stock <= 0 ? `title="${esc(cfg.i18n.outOfStock)}"` : ""}>
        <span class="tile-img">${p.image ? `<img src="${esc(p.image)}" alt="" loading="lazy">` : initial(p.name)}</span>
        <span class="tile-body"><b>${esc(p.name)}</b><span class="price">${fmt(Number(p.price))}</span>
          <small class="muted stock-txt">${stock <= 0 ? esc(cfg.i18n.statusOut) : `${esc(cfg.i18n.stock)}: ${esc(p.stock)} ${esc(p.unit)}`}</small></span>
        ${stock <= 0 ? "" : `<span class="plus">+</span>`}</button>`;
    }).join("");
    $("results")._products = products;
  }

  async function refresh(query) {
    const key = `${query}|${category}`;
    lastQuery = key;
    const products = await search(query);
    if (key === lastQuery) showResults(products);
    return products;
  }

  $("cats").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    document.querySelectorAll("#cats button").forEach((b) => b.classList.toggle("on", b === btn));
    category = btn.dataset.cat;
    refresh($("search").value.trim());
  });
  $("search").addEventListener("input", (e) => {
    clearTimeout(timer);
    timer = setTimeout(() => refresh(e.target.value.trim()), 180);
  });
  // A barcode scanner types the code quickly and presses Enter: one exact hit goes straight to the cart.
  async function scanCode(query) {
    clearTimeout(timer);
    if (!query) return;
    const products = await refresh(query);
    if (products.length === 1) {
      addToCart(products[0]);
      $("search").value = "";
      refresh("");
    } else {
      $("search").value = query; // several or none: leave the code in the search box
    }
  }
  $("search").addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    scanCode(e.target.value.trim());
  });

  // The scanner also works when the cursor is not in the search box (after a click on the cart, etc.):
  // its keystrokes come much faster than a person types, so a fast burst ending with Enter is a scan.
  let scanBuffer = "";
  let scanLast = 0;
  document.addEventListener("keydown", (e) => {
    const typingInField = e.target instanceof Element && e.target.matches("input, textarea, select");
    if (e.target === $("search") || typingInField) return;
    if (document.querySelector(".modal:not([hidden])") || !$("done").hidden) return;
    const now = performance.now();
    if (e.key === "Enter") {
      if (scanBuffer.length >= 4 && now - scanLast < 100) { e.preventDefault(); scanCode(scanBuffer); }
      scanBuffer = "";
      return;
    }
    if (e.key.length !== 1 || e.ctrlKey || e.altKey || e.metaKey) return;
    if (now - scanLast > 60) scanBuffer = "";
    scanBuffer += e.key;
    scanLast = now;
  });
  $("results").addEventListener("click", (e) => {
    const tile = e.target.closest(".tile");
    if (!tile) return;
    addToCart($("results")._products[Number(tile.dataset.i)]);
    $("search").focus();
  });

  $("cart").addEventListener("change", (e) => {
    if (!e.target.classList.contains("qty")) return;
    const item = cart.get(Number(e.target.dataset.id));
    const value = round(Number(e.target.value) || 0);
    if (value <= 0) cart.delete(item.id); else item.qty = value;
    render();
  });
  $("cart").addEventListener("click", (e) => {
    const id = Number(e.target.dataset.id);
    if (e.target.classList.contains("rm")) { cart.delete(id); render(); return; }
    if (!e.target.classList.contains("step")) return;
    const item = cart.get(id);
    item.qty = round(item.qty + (e.target.dataset.act === "inc" ? 1 : -1));
    if (item.qty <= 0) cart.delete(id);
    render();
  });
  ["discount", "given"].forEach((id) => {
    $(id).addEventListener("input", updateTotals);
    $(id).addEventListener("focus", (e) => e.target.select());
  });

  // ---------- payment ----------
  function reset() {
    cart.clear();
    $("discount").value = 0;
    $("given").value = "";
    $("msg").textContent = "";
    render();
    $("search").value = "";
    $("search").focus();
  }

  /** Sends the sale. method: "cash" | "card" | "transfer" | "debt". Returns true on success. */
  async function checkout(method, {customerId = null, prepay = 0} = {}) {
    if (busy || cart.size === 0) return false;
    busy = true; // blocks double clicks / repeated hotkeys => never two sales for one basket
    updateTotals();
    const t = total();
    const payment = {cash: 0, card: 0, transfer: 0};
    if (method === "cash") payment.cash = Math.max(num("given"), t);
    else if (method === "debt") payment.cash = Math.min(prepay, t);
    else payment[method] = t;
    const errorBox = method === "debt" ? $("debtMsg") : $("msg");
    errorBox.textContent = "";
    try {
      const res = await fetch(cfg.checkoutUrl, {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-CSRFToken": cfg.csrf},
        body: JSON.stringify({
          items: [...cart.values()].map((i) => ({id: i.id, qty: i.qty})),
          discount: num("discount"), ...payment, customer: customerId,
        }),
      });
      const data = await res.json().catch(() => ({ok: false, error: `HTTP ${res.status}`}));
      if (!data.ok) { errorBox.textContent = data.error; return false; }
      if (method === "debt") bumpDebt(customerId, t - payment.cash);
      reset();
      refresh("");
      showDone(data);
      return true;
    } catch (err) {
      errorBox.textContent = String(err);
      return false;
    } finally {
      busy = false;
      updateTotals();
    }
  }

  function bumpDebt(customerId, amount) {
    const c = customers.find((x) => x.id === customerId);
    if (c) c.debt = String(Number(c.debt) + amount);
  }

  const saleDoneTitle = $("done").querySelector("h2").textContent;
  const saleDoneLabel = $("doneLabel").textContent;
  function showDone(data) {
    $("done").querySelector("h2").textContent = saleDoneTitle; // a return may have changed it
    $("doneReceipt").hidden = false;
    $("doneLabel").textContent = saleDoneLabel;
    $("doneNo").textContent = data.number;
    $("doneTotal").textContent = fmt(Number(data.total));
    $("doneChange").textContent = fmt(Number(data.change));
    $("doneChangeRow").hidden = Number(data.change) <= 0;
    $("doneReceipt").href = `${data.receipt_url}?print=1`;
    $("done").hidden = false;
    $("doneClose").focus();
  }
  const closeDone = () => { $("done").hidden = true; $("search").focus(); };
  $("doneClose").addEventListener("click", closeDone);

  document.querySelectorAll(".pay-btn").forEach((b) => b.addEventListener("click", () => pay(b.dataset.method)));
  function pay(method) {
    if (cart.size === 0 || busy) return;
    if (method === "debt") openDebt(); else checkout(method);
  }
  $("clear").addEventListener("click", () => { if (!cart.size || confirm(cfg.i18n.clearConfirm)) reset(); });

  // ---------- credit dialog ----------
  function openDebt() {
    selectedCustomer = null;
    $("debtTotal").textContent = fmt(total());
    $("custSearch").value = "";
    $("prepay").value = "";
    $("debtMsg").textContent = "";
    $("custAdd").open = customers.length === 0;
    renderCustomers();
    $("debtModal").hidden = false;
    (customers.length ? $("custSearch") : $("newName")).focus();
  }
  const closeDebt = () => { $("debtModal").hidden = true; $("search").focus(); };

  function renderCustomers() {
    const q = $("custSearch").value.trim().toLowerCase();
    const list = customers.filter((c) => !q || c.name.toLowerCase().includes(q) || (c.phone || "").includes(q));
    $("custList").innerHTML = list.length ? list.slice(0, 50).map((c) => `
      <button class="cust ${selectedCustomer === c.id ? "on" : ""}" data-id="${c.id}">
        <b>${esc(c.name)}</b> <span class="muted">${esc(c.phone)}</span>
        ${Number(c.debt) > 0 ? `<span class="badge warn">${esc(cfg.i18n.balance)}: ${fmt(Number(c.debt))}</span>` : ""}
      </button>`).join("") : `<p class="muted center">${esc(cfg.i18n.noCustomers)}</p>`;
    $("debtConfirm").disabled = selectedCustomer === null;
  }

  $("custSearch").addEventListener("input", renderCustomers);
  $("custList").addEventListener("click", (e) => {
    const btn = e.target.closest(".cust");
    if (!btn) return;
    selectedCustomer = Number(btn.dataset.id);
    renderCustomers();
    $("debtConfirm").focus();
  });

  async function addCustomer() {
    const name = $("newName").value.trim();
    if (!name) { $("newName").focus(); return; }
    $("newSave").disabled = true;
    $("debtMsg").textContent = "";
    try {
      const res = await fetch(cfg.customerUrl, {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-CSRFToken": cfg.csrf},
        body: JSON.stringify({name, phone: $("newPhone").value.trim()}),
      });
      const data = await res.json().catch(() => ({ok: false, error: `HTTP ${res.status}`}));
      if (!data.ok) { $("debtMsg").textContent = data.error; return; }
      customers.unshift(data.customer);
      selectedCustomer = data.customer.id; // the new customer is selected right away
      $("newName").value = "";
      $("newPhone").value = "";
      $("custAdd").open = false;
      $("custSearch").value = "";
      renderCustomers();
      $("debtConfirm").focus();
    } finally {
      $("newSave").disabled = false;
    }
  }
  $("newSave").addEventListener("click", addCustomer);
  [$("newName"), $("newPhone")].forEach((el) => el.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); addCustomer(); }
  }));

  $("debtCancel").addEventListener("click", closeDebt);
  $("debtConfirm").addEventListener("click", async () => {
    if (selectedCustomer === null) return;
    $("debtConfirm").disabled = true;
    const ok = await checkout("debt", {customerId: selectedCustomer, prepay: num("prepay")});
    if (ok) $("debtModal").hidden = true;
    else $("debtConfirm").disabled = false;
  });

  // ---------- returns without a receipt number: reason -> find the sold line -> quantity ----------
  let chosenLine = null;
  let retTimer;

  function openReturn() {
    if (!cfg.canReturn) return;
    chosenLine = null;
    $("retReason").value = "";
    $("retSearch").value = "";
    $("retNote").value = "";
    $("retMsg").textContent = "";
    $("retStep2").hidden = true;
    $("retStep3").hidden = true;
    $("retConfirm").disabled = true;
    $("returnModal").hidden = false;
    $("retReason").focus();
  }
  const closeReturn = () => { $("returnModal").hidden = true; $("search").focus(); };

  async function loadReturnable() {
    const res = await fetch(`${cfg.returnableUrl}?q=${encodeURIComponent($("retSearch").value.trim())}`);
    const {items} = await res.json();
    $("retList")._items = items;
    $("retList").innerHTML = items.length ? items.map((it, i) => `
      <button type="button" class="ret-row ${chosenLine && chosenLine.id === it.id ? "on" : ""}" data-i="${i}">
        <span><b>${esc(it.name)}</b><br><small>${esc(it.date)} · ${esc(cfg.i18n.saleNo)}${it.sale}${it.customer ? " · " + esc(it.customer) : ""}${it.cashier ? " · " + esc(it.cashier) : ""}</small></span>
        <span class="r"><b>${fmt(Number(it.price))}</b><br><small>${esc(cfg.i18n.canReturn)}: ${esc(it.returnable)} / ${esc(it.sold)} ${esc(it.unit)}</small></span>
      </button>`).join("") : `<p class="muted center">${esc(cfg.i18n.noCustomers)}</p>`;
  }

  let refundMethod = "cash";
  function pickRefundMethod(method) {
    refundMethod = method;
    document.querySelectorAll(".ret-method").forEach((b) => b.classList.toggle("on", b.dataset.m === method));
  }
  function showRefundMethods(line) {
    const paid = line.paid || {};
    document.querySelectorAll(".ret-method").forEach((b) => {
      const amount = paid[b.dataset.m];
      b.classList.toggle("paid", Boolean(amount));
      b.querySelector("small").textContent = amount ? `${cfg.i18n.paidWith}: ${fmt(Number(amount))}` : "";
    });
    $("retPaidInfo").textContent = paid.debt ? `${cfg.i18n.debtFirst} (${fmt(Number(paid.debt))})` : "";
    pickRefundMethod(line.method);
  }

  function updateRefund() {
    const qty = Math.min(Number($("retQty").value) || 0, chosenLine ? Number(chosenLine.returnable) : 0);
    $("retAmount").textContent = fmt(qty * (chosenLine ? Number(chosenLine.price) : 0));
    $("retConfirm").disabled = !chosenLine || qty <= 0 || !$("retReason").value;
  }

  if (cfg.canReturn) {
    $("openReturn").addEventListener("click", openReturn);
    $("retClose").addEventListener("click", closeReturn);
    $("retCancel").addEventListener("click", closeReturn);
    $("retReason").addEventListener("change", () => {
      $("retStep2").hidden = !$("retReason").value; // the reason is asked first
      if ($("retReason").value) { loadReturnable(); $("retSearch").focus(); }
      updateRefund();
    });
    $("retSearch").addEventListener("input", () => { clearTimeout(retTimer); retTimer = setTimeout(loadReturnable, 200); });
    $("retSearch").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); loadReturnable(); } });
    $("retList").addEventListener("click", (e) => {
      const row = e.target.closest(".ret-row");
      if (!row) return;
      chosenLine = $("retList")._items[Number(row.dataset.i)];
      document.querySelectorAll(".ret-row").forEach((r) => r.classList.toggle("on", r === row));
      $("retChosen").innerHTML = `<b>${esc(chosenLine.name)}</b> · ${esc(cfg.i18n.saleNo)}${chosenLine.sale} · ${esc(chosenLine.date)}
        <br><small class="muted">${esc(cfg.i18n.canReturn)}: ${esc(chosenLine.returnable)} ${esc(chosenLine.unit)} · ${fmt(Number(chosenLine.price))}</small>`;
      $("retQty").value = 1;
      $("retQty").max = chosenLine.returnable;
      showRefundMethods(chosenLine); // pre-select the way the customer paid; the cashier may pick another
      $("retStep3").hidden = false;
      updateRefund();
      $("retQty").focus();
      $("retQty").select();
    });
    $("retQty").addEventListener("input", updateRefund);
    $("retMethods").addEventListener("click", (e) => {
      const button = e.target.closest(".ret-method");
      if (button) pickRefundMethod(button.dataset.m);
    });
    $("retConfirm").addEventListener("click", async () => {
      if (!chosenLine || busy) return;
      busy = true;
      $("retConfirm").disabled = true;
      $("retMsg").textContent = "";
      try {
        const res = await fetch(cfg.returnUrl, {
          method: "POST",
          headers: {"Content-Type": "application/json", "X-CSRFToken": cfg.csrf},
          body: JSON.stringify({item: chosenLine.id, qty: Number($("retQty").value), reason: $("retReason").value,
                                method: refundMethod, note: $("retNote").value}),
        });
        const data = await res.json().catch(() => ({ok: false, error: `HTTP ${res.status}`}));
        if (!data.ok) { $("retMsg").textContent = data.error; return; }
        $("returnModal").hidden = true;
        showReturnDone(data);
        refresh($("search").value.trim()); // stock changed
      } finally {
        busy = false;
        updateRefund();
      }
    });
  }

  function showReturnDone(data) {
    $("doneNo").textContent = data.sale;
    $("doneLabel").textContent = cfg.i18n.refund;
    $("doneTotal").textContent = fmt(Number(data.cash_back));
    $("doneChangeRow").hidden = true;
    $("doneReceipt").hidden = true;
    $("done").querySelector("h2").textContent = `↩ ${cfg.i18n.returnDone}`;
    $("done").hidden = false;
    $("doneClose").focus();
  }

  // ---------- keyboard ----------
  document.addEventListener("keydown", (e) => {
    if (!$("done").hidden) {
      if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); closeDone(); }
      return;
    }
    if (!$("debtModal").hidden) {
      if (e.key === "Escape") { e.preventDefault(); closeDebt(); }
      return;
    }
    if (!$("returnModal").hidden) {
      if (e.key === "Escape") { e.preventDefault(); closeReturn(); }
      return;
    }
    if (e.key === "F4") { e.preventDefault(); openReturn(); return; }
    const keys = {F8: "cash", F9: "card", F10: "transfer", F11: "debt"};
    if (keys[e.key]) { e.preventDefault(); pay(keys[e.key]); return; }
    if (e.key === "F2") { e.preventDefault(); $("search").focus(); $("search").select(); }
    if (e.key === "Escape" && cart.size && confirm(cfg.i18n.clearConfirm)) reset();
  });

  // Live stock on the product cards (another cashier may sell the last item); skipped while a dialog is open.
  setInterval(() => {
    if (document.visibilityState !== "visible" || document.querySelector(".modal:not([hidden])")) return;
    refresh($("search").value.trim());
  }, 15000);

  load();
  render();
  refresh("");
})();
