/* Price labels: previews on the list, the visual designer, and the print page (with barcode scanning). */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const PX_PER_MM = 96 / 25.4;
  const PT_TO_MM = 0.3528;

  // ---------- list: scale each label preview to its card ----------
  function fitPreviews() {
    document.querySelectorAll("[data-fit]").forEach((box) => {
      const label = box.querySelector(".label");
      if (!label) return;
      label.style.transform = "";
      const scale = Math.min(2, (box.clientWidth - 24) / label.offsetWidth, (box.clientHeight - 24) / label.offsetHeight);
      label.style.transform = `scale(${scale})`;
    });
  }
  if (document.querySelector("[data-fit]")) {
    fitPreviews();
    window.addEventListener("resize", fitPreviews);
  }

  // ---------- designer ----------
  const root = $("labelDesigner");
  if (root) {
    const design = JSON.parse($("labelDesign").textContent);
    const canvas = $("ldCanvas");
    let selected = -1;
    let scale = 8; // px per mm on screen
    let dirty = false;

    const snap = (v) => Math.round(v * 2) / 2;
    const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

    function content(e) {
      const v = design.sample;
      if (e.field === "barcode") {
        return `<div class="label-bars">${v.barcode_svg || ""}</div>${e.digits ? `<div class="label-digits">${esc(v.barcode)}</div>` : ""}`;
      }
      if (e.field === "image") return v.image ? `<img src="${esc(v.image)}" alt="">` : "🖼";
      if (e.field === "text") return esc(e.text || design.fields.text);
      return esc(v[e.field] || design.fields[e.field]);
    }

    function fitScale() {
      const stage = canvas.parentElement;
      scale = clamp(Math.min((stage.clientWidth - 48) / design.width, 420 / design.height), 3, 14);
    }

    function render() {
      canvas.style.width = `${design.width * scale}px`;
      canvas.style.height = `${design.height * scale}px`;
      canvas.innerHTML = design.elements.map((e, i) => {
        const justify = e.align === "left" ? "flex-start" : e.align === "right" ? "flex-end" : "center";
        return `<div class="label-el f-${e.field}${i === selected ? " on" : ""}" data-i="${i}" style="left:${e.x * scale}px;top:${e.y * scale}px;width:${e.w * scale}px;height:${e.h * scale}px;font-size:${e.size * PT_TO_MM * scale}px;text-align:${e.align};justify-content:${justify};${e.bold ? "font-weight:700;" : ""}">${content(e)}<span class="ld-handle" data-i="${i}"></span></div>`;
      }).join("");
      syncProps();
    }

    function changed() { dirty = true; $("ldStatus").textContent = "●"; render(); }

    function syncProps() {
      const e = design.elements[selected];
      $("ldProps").hidden = !e;
      if (!e) return;
      $("ldPropTitle").textContent = design.fields[e.field];
      for (const [id, key] of [["ldX", "x"], ["ldY", "y"], ["ldW", "w"], ["ldH", "h"], ["ldSize", "size"]]) {
        if (document.activeElement !== $(id)) $(id).value = e[key];
      }
      $("ldAlign").value = e.align;
      $("ldBold").checked = e.bold;
      $("ldDigits").checked = e.digits;
      if (document.activeElement !== $("ldText")) $("ldText").value = e.text;
      $("ldTextRow").hidden = e.field !== "text";
      $("ldDigitsRow").hidden = e.field !== "barcode";
    }

    function keepInside(e) {
      e.w = clamp(e.w, 1, design.width);
      e.h = clamp(e.h, 1, design.height);
      e.x = clamp(e.x, 0, design.width - e.w);
      e.y = clamp(e.y, 0, design.height - e.h);
    }

    // add a field
    root.querySelectorAll("[data-add]").forEach((btn) => btn.addEventListener("click", () => {
      const field = btn.dataset.add;
      const tall = field === "barcode" || field === "image";
      const e = {field, x: 1, y: 1, w: Math.min(tall ? 40 : 30, design.width - 2), h: Math.min(tall ? 12 : 6, design.height - 2),
                 size: 8, bold: false, align: "center", text: "", digits: true};
      design.elements.push(e);
      selected = design.elements.length - 1;
      changed();
      canvas.focus();
    }));

    // drag to move, drag the corner to resize
    let drag = null;
    canvas.addEventListener("pointerdown", (ev) => {
      const el = ev.target.closest(".label-el");
      selected = el ? Number(el.dataset.i) : -1;
      render();
      if (!el) return;
      const e = design.elements[selected];
      drag = {mode: ev.target.classList.contains("ld-handle") ? "resize" : "move", x0: ev.clientX, y0: ev.clientY,
              start: {...e}};
      canvas.setPointerCapture(ev.pointerId);
      ev.preventDefault();
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (!drag) return;
      const e = design.elements[selected];
      const dx = (ev.clientX - drag.x0) / scale;
      const dy = (ev.clientY - drag.y0) / scale;
      if (drag.mode === "move") {
        e.x = snap(drag.start.x + dx);
        e.y = snap(drag.start.y + dy);
      } else {
        e.w = snap(drag.start.w + dx);
        e.h = snap(drag.start.h + dy);
      }
      keepInside(e);
      changed();
    });
    canvas.addEventListener("pointerup", () => { drag = null; });

    // keyboard: arrows nudge 0.5 mm, Delete removes
    canvas.addEventListener("keydown", (ev) => {
      const e = design.elements[selected];
      if (!e) return;
      const moves = {ArrowLeft: [-0.5, 0], ArrowRight: [0.5, 0], ArrowUp: [0, -0.5], ArrowDown: [0, 0.5]};
      if (moves[ev.key]) {
        e.x += moves[ev.key][0];
        e.y += moves[ev.key][1];
        keepInside(e);
        changed();
        ev.preventDefault();
      } else if (ev.key === "Delete") {
        design.elements.splice(selected, 1);
        selected = -1;
        changed();
      }
    });

    // properties panel
    for (const [id, key] of [["ldX", "x"], ["ldY", "y"], ["ldW", "w"], ["ldH", "h"], ["ldSize", "size"]]) {
      $(id).addEventListener("input", () => {
        const e = design.elements[selected];
        if (!e || $(id).value === "") return;
        e[key] = Number($(id).value);
        if (key === "size") e.size = clamp(e.size, 4, 72); else keepInside(e);
        changed();
      });
    }
    $("ldAlign").addEventListener("change", () => { design.elements[selected].align = $("ldAlign").value; changed(); });
    $("ldBold").addEventListener("change", () => { design.elements[selected].bold = $("ldBold").checked; changed(); });
    $("ldDigits").addEventListener("change", () => { design.elements[selected].digits = $("ldDigits").checked; changed(); });
    $("ldText").addEventListener("input", () => { design.elements[selected].text = $("ldText").value; changed(); });
    $("ldDelete").addEventListener("click", () => { design.elements.splice(selected, 1); selected = -1; changed(); });

    // name and size
    $("ldName").value = design.name;
    $("ldWidth").value = design.width;
    $("ldHeight").value = design.height;
    $("ldName").addEventListener("input", () => { design.name = $("ldName").value; dirty = true; });
    for (const [id, key] of [["ldWidth", "width"], ["ldHeight", "height"]]) {
      $(id).addEventListener("change", () => {
        design[key] = clamp(Number($(id).value) || design[key], 10, 200);
        $(id).value = design[key];
        design.elements.forEach(keepInside);
        fitScale();
        changed();
      });
    }

    // save
    $("ldSave").addEventListener("click", async () => {
      $("ldSave").disabled = true;
      try {
        const res = await fetch(root.dataset.saveUrl, {
          method: "POST", headers: {"Content-Type": "application/json", "X-CSRFToken": root.dataset.csrf},
          body: JSON.stringify({name: design.name, width: design.width, height: design.height, elements: design.elements}),
        });
        const data = await res.json();
        $("ldStatus").textContent = data.ok ? `✓ ${data.message}` : "✕";
        dirty = !data.ok;
      } catch (_) {
        $("ldStatus").textContent = "✕";
      } finally {
        $("ldSave").disabled = false;
      }
    });
    window.addEventListener("beforeunload", (ev) => { if (dirty) { ev.preventDefault(); ev.returnValue = ""; } });

    fitScale();
    render();
    window.addEventListener("resize", () => { fitScale(); render(); });
  }

  // ---------- print page: quantities, search, barcode scanner ----------
  const form = $("labelPrint");
  if (form) {
    const rows = [...form.querySelectorAll("#lpRows tr[data-id]")];
    const scan = $("lpScan");
    const msg = $("lpMsg");
    const printButton = $("lpPrint");

    // The print button works only when at least one label is chosen: no empty sheets.
    const totalCount = () => rows.reduce((sum, r) => sum + Math.max(0, Number(r.querySelector("input").value) || 0), 0);
    function showTotal() {
      const total = totalCount();
      $("lpTotal").textContent = total ? `${form.dataset.selected}: ${total}` : "";
      printButton.disabled = total === 0;
      printButton.title = total ? "" : form.dataset.pick;
    }
    form.addEventListener("input", (ev) => { if (ev.target.name?.startsWith("q_")) showTotal(); });
    form.addEventListener("submit", (ev) => {
      if (totalCount() > 0) return;
      ev.preventDefault();
      msg.textContent = form.dataset.pick;
    });

    function bump(row) {
      const input = row.querySelector("input");
      input.value = Number(input.value || 0) + 1;
      row.classList.remove("flash");
      void row.offsetWidth; // restart the highlight animation
      row.classList.add("flash");
      row.scrollIntoView({block: "center"});
      showTotal();
    }

    function filter(text) {
      const q = text.toLowerCase();
      rows.forEach((r) => { r.hidden = Boolean(q) && !r.dataset.name.includes(q); });
    }

    scan.addEventListener("input", () => filter(scan.value.trim()));
    // A scanner types the code and presses Enter: the product with exactly this barcode gets +1 label.
    scan.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      const code = scan.value.trim();
      if (!code) return;
      const row = rows.find((r) => r.dataset.barcode === code);
      if (row) {
        filter("");
        bump(row);
        msg.textContent = `+1 · ${row.cells[0].textContent}`;
        scan.value = "";
      } else {
        msg.textContent = `${form.dataset.notFound}: ${code}`;
      }
    });

    // Opened from one product (🏷 in the list) or the shop has a single product: start with 1 label.
    const preset = rows.find((r) => r.dataset.id === form.dataset.preset) || (rows.length === 1 ? rows[0] : null);
    if (preset) bump(preset);
    showTotal();
    if (!preset) msg.textContent = form.dataset.pick;
  }
})();
