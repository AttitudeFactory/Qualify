// Maqueta estática (docs/design-system.md §11). NO es código de la app.
// Dibuja el menú de escritorio (mismos nombres, orden y rutas que Qualify/ui/layout.py) y
// maneja ?panel=abierto|cerrado y ?menu=contraido, más los botones de abrir/cerrar.
(function () {
  const P = {
    house: '<path d="M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z"/>',
    msg: '<path d="M14 9a2 2 0 0 1-2 2H6l-4 4V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z"/><path d="M18 9h2a2 2 0 0 1 2 2v11l-4-4h-6a2 2 0 0 1-2-2v-1"/>',
    sliders: '<path d="M21 4h-7M10 4H3M21 12h-9M8 12H3M21 20h-5M12 20H3M14 2v4M8 10v4M16 18v4"/>',
    images: '<rect x="2" y="6" width="16" height="14" rx="2"/><path d="M6 2h14a2 2 0 0 1 2 2v12M2 16l5-5 5 5"/>',
    wand: '<path d="m21.6 2.4-1.2-1.2a1.2 1.2 0 0 0-1.7 0L2.4 17.5a1.2 1.2 0 0 0 0 1.7l1.2 1.2a1.2 1.2 0 0 0 1.7 0L21.6 4.1a1.2 1.2 0 0 0 0-1.7zM14 7l3 3M5 6v4M19 14v4M10 2v2M7 8H3M21 16h-4M11 3H9"/>',
    list: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 4h7M14 9h7M14 15h7M14 20h7"/>',
    checks: '<path d="m3 17 2 2 4-4M3 7l2 2 4-4M13 6h8M13 12h8M13 18h8"/>',
    cal: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18M8 14h.01M12 14h.01M16 14h.01M8 18h.01M12 18h.01"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
    mega: '<path d="m3 11 18-5v12L3 14v-3zM11.6 16.8a3 3 0 1 1-5.8-1.6"/>',
    pct: '<path d="M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76ZM15 9l-6 6M9 9h.01M15 15h.01"/>',
    trend: '<path d="m22 7-8.5 8.5-5-5L2 17M16 7h6v6"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>',
    bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
    swatch: '<path d="M11 17a4 4 0 0 1-8 0V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2zM16.7 13H19a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H7M7 17h.01M11 8l2.3-2.3a2.4 2.4 0 0 1 3.4 0l2.6 2.6a2.4 2.4 0 0 1 0 3.4L10 21"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    out: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    spark: '<path d="M9.9 15.5A2 2 0 0 0 8.5 14.1l-6.1-1.6a.5.5 0 0 1 0-1l6.1-1.6A2 2 0 0 0 9.9 8.5l1.6-6.1a.5.5 0 0 1 1 0l1.6 6.1a2 2 0 0 0 1.4 1.4l6.1 1.6a.5.5 0 0 1 0 1l-6.1 1.6a2 2 0 0 0-1.4 1.4l-1.6 6.1a.5.5 0 0 1-1 0zM20 3v4M22 5h-4"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    panel: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18M16 15l-3-3 3-3"/>',
    menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
    left: '<path d="m15 18-6-6 6-6"/>',
    up: '<path d="m18 15-6-6-6 6"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M6.3 17.7l-1.4 1.4M19.1 4.9l-1.4 1.4"/>',
    send: '<path d="m22 2-7 20-4-9-9-4zM22 2 11 13"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
  };
  const icon = (n, s = 18) =>
    `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[n]}</svg>`;
  window.qIcon = icon;
  document.querySelectorAll("[data-i]").forEach((el) => (el.innerHTML = icon(el.dataset.i, +el.dataset.s || 18)));

  const nav = document.getElementById("nav");
  if (nav) {
    const cur = nav.dataset.current;
    const row = (label, ic, href, extra = "") =>
      `<a class="row" href="${href}" ${label === cur ? 'aria-current="page"' : ""} title="${label}">${icon(ic)}<span class="label">${label}</span>${extra}</a>`;
    nav.innerHTML = `
      <div class="nav-biz">
        <button class="icon-btn logo-btn" aria-label="Expandir el menú" data-toggle-zen>${icon("panel")}</button>
        <span class="logo" aria-hidden="true">B</span>
        <span class="biz-name">Bianki Shawarma</span>
        <button class="icon-btn collapse" aria-label="Contraer el menú" data-toggle-zen>${icon("panel")}</button>
      </div>
      <a class="backed" href="#">Con el respaldo de Qualify</a>
      <div class="group">${row("Inicio", "house", "#")}</div>
      <div class="group listen" role="group" aria-label="Atiende"><span class="group-title label">ATIENDE</span>
        ${row("Por responder", "msg", "escritorio-por-responder.html", '<span class="count">3</span>')}
        ${row("Ajustes de chats", "sliders", "#")}</div>
      <div class="group publish" role="group" aria-label="Publica"><span class="group-title label">PUBLICA</span>
        ${row("Galería", "images", "#")}
        ${row("Crear publicación", "wand", "escritorio-crear.html")}
        ${row("Por aprobar", "list", "#", '<span class="count n">2</span>')}
        ${row("Aprobados", "checks", "#")}
        ${row("Tu semana", "cal", "#", '<span class="count n">4</span>')}
        ${row("Publicar ahora", "upload", "#")}
        ${row("Anuncios", "mega", "#")}
        ${row("Promociones", "pct", "#")}</div>
      <div class="group">
        ${row("Resultados", "trend", "#")}
        ${row("Creadores", "users", "#", '<span class="soon">Pronto</span>')}
        ${row("Oportunidades", "bell", "#", '<span class="soon">Pronto</span>')}</div>
      <div class="group nav-foot">
        ${row("Tu marca", "swatch", "#")}
        ${row("Tus redes", "link", "#")}
        ${row("Configuración", "gear", "#")}
        ${row("Salir", "out", "#")}</div>`;
  }

  // --- estado: ?panel=abierto|cerrado, ?menu=contraido ---
  const q = new URLSearchParams(location.search);
  const root = document.querySelector(".ground");
  const panel = document.getElementById("assist");
  const toggle = document.getElementById("assist-toggle");
  const autoZen = () => window.innerWidth < 1280 && panel && !panel.hidden;
  function setZen(on) { root && root.classList.toggle("zen", on); }
  let userZen = q.get("menu") === "contraido";
  function setPanel(open, focus) {
    if (!panel) return;
    panel.hidden = !open;
    toggle && toggle.setAttribute("aria-expanded", String(open));
    setZen(userZen || autoZen());
    if (focus) (open ? panel.querySelector("h2") : toggle)?.focus();
  }
  setPanel(q.get("panel") !== "cerrado", false);
  toggle && toggle.addEventListener("click", () => setPanel(panel.hidden, true));
  document.querySelectorAll("[data-close-assist]").forEach((b) => b.addEventListener("click", () => setPanel(false, true)));
  panel && panel.addEventListener("keydown", (e) => { if (e.key === "Escape") setPanel(false, true); });
  document.addEventListener("keydown", (e) => {
    if (!panel) return;
    if ((e.metaKey || e.ctrlKey) && e.key === "/") { e.preventDefault(); setPanel(panel.hidden, true); }
    if ((e.metaKey || e.ctrlKey) && e.key === ".") { e.preventDefault(); userZen = !userZen; setZen(userZen || autoZen()); }
  });
  document.querySelectorAll("[data-toggle-zen]").forEach((b) => b.addEventListener("click", () => { userZen = !userZen; setZen(userZen || autoZen()); }));
  window.addEventListener("resize", () => setZen(userZen || autoZen()));

  // celular: hojas acopladas (data-sheet) — plegada / media
  document.querySelectorAll(".sheet").forEach((s) => {
    const peek = s.querySelector(".peek");
    const sync = () => { const open = s.classList.contains("open"); peek.setAttribute("aria-expanded", String(open)); s.querySelector(".assist-body").hidden = !open; s.querySelector(".grab").hidden = !open; };
    peek.addEventListener("click", () => { s.classList.toggle("open"); sync(); });
    sync();
  });
})();
