/* m-25205615 — mockup of the AI-part second handles (D9). Own small script: data lives in
   SCENES, nodes are built with createElement/textContent (never HTML strings). */
(function () {
  "use strict";

  var MAX_TOTAL = 60, PART_MIN = 1, PART_MAX = 10, GEN_MIN = 4;

  /* ── scenes (one per case of the ticket) ─────────────────────────────── */
  function ai(n, len, extra) {
    var b = { kind: "ai", n: n, name: "Parte con IA " + n, len: len, pic: "pic-reel", mode: "Nueva", state: "plan" };
    for (var k in extra) b[k] = extra[k];
    return b;
  }
  function vid(n, len, pic) { return { kind: "video", n: n, name: "Video " + n, len: len, pic: pic || "pic-a" }; }
  function photo(n, pic) { return { kind: "photo", n: n, name: "Foto " + n, len: 2, pic: pic || "pic-b" }; }
  var REFS = [{ pic: "pic-a", label: "Foto del producto" }, { pic: "pic-reel", label: "Video del reel" }, { pic: "pic-c", label: "Foto de tu marca" }];

  var SCENES = {
    antes: { blocks: [vid(1, 4), ai(1, 5), photo(1), vid(2, 5, "pic-d")], chosen: 1,
      texts: [{ name: "Combo a 20 mil", start: 2, len: 6 }], refs: "folded" },
    corto: { blocks: [vid(1, 4), ai(1, 2), photo(1), vid(2, 5, "pic-d")], chosen: 1,
      texts: [{ name: "Combo a 20 mil", start: 2, len: 6 }], refs: "folded" },
    tope10: { blocks: [vid(1, 4), ai(1, 10), photo(1)], chosen: 1, texts: [], refs: "none" },
    lleno: { blocks: [vid(1, 10, "pic-a"), vid(2, 10, "pic-d"), ai(1, 6), vid(3, 10, "pic-c"), vid(4, 10, "pic-a"), vid(5, 10, "pic-d"), photo(1)],
      chosen: 2, texts: [], refs: "none" },
    hecha: { blocks: [vid(1, 4), ai(1, 2, { state: "ready", gen: 4, ts: 1, te: 3 }), photo(1), vid(2, 5, "pic-d")], chosen: 1,
      texts: [{ name: "Combo a 20 mil", start: 2, len: 6 }], refs: "folded" },
    hecha5: { blocks: [vid(1, 4), ai(1, 5, { state: "ready", gen: 5, ts: 0, te: 5 }), photo(1)], chosen: 1, texts: [], refs: "none" },
    uniones: { blocks: [vid(1, 4), ai(1, 2), vid(2, 5, "pic-d")], chosen: 1, texts: [], refs: "none",
      joins: { 1: { kind: "fundido", d: 0.8 }, 2: { kind: "fundido", d: 0.8 } } },
    teclado: { blocks: [vid(1, 4), ai(1, 3), photo(1)], chosen: 1, texts: [], refs: "none", keyboard: true },
    plegado: { blocks: [vid(1, 4), ai(1, 5), ai(2, 3, { mode: "Sigue a la anterior" }), photo(1)], chosen: 1, texts: [], refs: "folded" },
    abierto: { blocks: [vid(1, 4), ai(1, 5), ai(2, 3, { mode: "Sigue a la anterior" }), photo(1)], chosen: 1, texts: [], refs: "open", openFor: 1 }
  };

  /* ── helpers ──────────────────────────────────────────────────────────── */
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  var SVGNS = "http://www.w3.org/2000/svg";
  var PATHS = {
    sparkles: ["M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"],
    fundido: ["M9 6a6 6 0 1 0 0 12a6 6 0 1 0 0-12", "M15 6a6 6 0 1 1 0 12"],
    corte: ["M12 4v16"],
    check: ["M5 12l5 5L20 7"],
    alert: ["M12 3l9 16H3z", "M12 10v4", "M12 17h.01"],
    info: ["M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18", "M12 11v5", "M12 8h.01"]
  };
  function icon(name, cls) {
    var s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("class", "i" + (cls ? " " + cls : ""));
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("aria-hidden", "true");
    (PATHS[name] || []).forEach(function (d) {
      var p = document.createElementNS(SVGNS, "path");
      p.setAttribute("d", d);
      s.appendChild(p);
    });
    return s;
  }
  function num(x) { return (Math.round(x * 2) / 2).toString().replace(".", ","); }
  function fmt(t) {
    var m = Math.floor(t / 60), s = t - m * 60, whole = Math.floor(s);
    var out = m + ":" + (whole < 10 ? "0" : "") + whole;
    return s !== whole ? out + ",5" : out;
  }
  function secs(x) { return num(x) + " s"; }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function lenOf(b) { return b.kind === "ai" && b.state !== "plan" ? b.te - b.ts : b.len; }
  function layout(sc) {
    var t = 0;
    sc.blocks.forEach(function (b) { b.start = t; b.len = lenOf(b); t += b.len; });
    sc.total = t;
  }
  function low(name) { return name.charAt(0).toLowerCase() + name.slice(1); }
  function the(name) { return (/^Video/.test(name) ? "el " : "la ") + low(name); }
  function made(b) { return b.kind === "ai" && b.state !== "plan"; }

  /* fundidos that no longer fit fall back to «Corte» (the server's _fitting does the same).
     Same rule as transition_room_problems (recipe.py:612-632): the part's own fundido in plus
     the next part's fundido in may not be longer than the part (equal is allowed). */
  function fitJoins(sc, base, side) {
    var joins = clone(base || {}), changed = [];
    sc.blocks.forEach(function (b, i) {
      var left = joins[i], right = joins[i + 1];
      function sum() {
        return (left && left.kind === "fundido" ? left.d : 0) + (right && right.kind === "fundido" ? right.d : 0);
      }
      var order = side === "start" ? [i, i + 1] : [i + 1, i];
      order.forEach(function (j) {
        if (sum() > b.len && joins[j] && joins[j].kind === "fundido") {
          joins[j] = { kind: "corte", d: 0, was: "fundido" };
          changed.push(j);
          left = joins[i]; right = joins[i + 1];
        }
      });
    });
    sc.joins = joins;
    return changed;
  }

  /* ── state per rendered device ────────────────────────────────────────── */
  var VIEWS = [];

  function mount(root) {
    var key = root.getAttribute("data-scene"), device = root.getAttribute("data-device") || "phone";
    var sc = clone(SCENES[key]);
    var v = { root: root, sc: sc, device: device, key: key, drag: null, status: "", scroll: null, focus: null, baseJoins: clone(sc.joins || {}) };
    if (root.getAttribute("data-show") === "dots") v.forceDots = true;
    if (root.getAttribute("data-show") === "unused") v.forceUnused = true;
    if (root.getAttribute("data-show") === "slip") { v.forceUnused = true; v.forceSlip = true; }
    if (root.getAttribute("data-show") === "move") v.forceMove = true;
    VIEWS.push(v);
    render(v);
  }

  function partLimits(v, b) {
    var others = v.sc.total - b.len;
    var room = MAX_TOTAL - others;
    return { max: Math.min(PART_MAX, room), room: room };
  }

  /* ── render ───────────────────────────────────────────────────────────── */
  function render(v) {
    var sc = v.sc;
    layout(sc);
    var oldScroller = v.root.querySelector(".q-tl__scroller");
    if (oldScroller && v.scroll == null) v.scroll = oldScroller.scrollLeft;
    while (v.root.firstChild) v.root.removeChild(v.root.firstChild);

    var dev = el("div", "dev " + (v.device === "desk" ? "dev--desk" : "dev--phone"));
    var body = el("div", "ed-body");
    dev.appendChild(body);
    var ctx = el("div", "ed-ctx");
    ctx.appendChild(el("b", null, "Arma tu video"));
    ctx.appendChild(el("span", "q-nums", "Dura " + fmt(sc.total) + " de " + fmt(MAX_TOTAL)));
    body.appendChild(ctx);

    var tl = el("div", "q-tl");
    tl.style.setProperty("--tl-total", String(v.drag && v.drag.freeze ? Math.max(v.drag.freeze, sc.total) : sc.total));
    tl.style.setProperty("--tl-px", "44px");
    var top = el("div", "q-tl__top");
    var chosen = sc.blocks[sc.chosen];
    top.appendChild(el("span", "q-tl__clock", fmt(chosen ? chosen.start : 0) + " de " + fmt(sc.total)));
    tl.appendChild(top);

    var frame = el("div", "q-tl__frame");
    var names = el("div", "q-tl__names");
    names.setAttribute("aria-hidden", "true");
    names.appendChild(el("span", "q-tl__name q-tl__name--ruler"));
    names.appendChild(el("span", "q-tl__name q-tl__name--media", "Fotos y videos"));
    frame.appendChild(names);
    var scroller = el("div", "q-tl__scroller");
    var canvas = el("div", "q-tl__canvas");
    scroller.appendChild(canvas);
    frame.appendChild(scroller);
    tl.appendChild(frame);

    /* ruler */
    var ruler = el("div", "q-tl__ruler");
    ruler.setAttribute("aria-hidden", "true");
    var every = v.device === "desk" ? 5 : 1;
    for (var t = 0; t <= sc.total; t += every) {
      var tick = el("span", "q-tl__tick", fmt(t));
      tick.style.setProperty("--b-start", String(t));
      ruler.appendChild(tick);
    }
    canvas.appendChild(ruler);

    /* media lane */
    var lane = el("div", "q-tl__lane q-tl__lane--media q-tl__media");
    lane.setAttribute("role", "group");
    lane.setAttribute("aria-label", "Fotos y videos");
    sc.blocks.forEach(function (b, i) { lane.appendChild(blockItem(v, b, i)); });
    lane.appendChild(joinsLayer(v));
    if (chosen && chosen.kind === "ai") decorateChosen(v, lane, chosen);
    canvas.appendChild(lane);

    /* references «Para la IA» */
    if (sc.refs !== "none") refsLanes(v, canvas, names);

    /* texts stay at their hour (§5.10) */
    if (sc.texts && sc.texts.length) {
      names.appendChild(el("span", "q-tl__name", "Textos"));
      var tlane = el("div", "q-tl__lane");
      tlane.setAttribute("role", "group");
      tlane.setAttribute("aria-label", "Textos");
      sc.texts.forEach(function (x) {
        var it = el("div", "q-tl__item");
        it.style.setProperty("--b-start", String(x.start));
        it.style.setProperty("--b-len", String(x.len));
        var bt = el("button", "q-tl__block");
        bt.type = "button";
        bt.setAttribute("data-tl-block", "text");
        bt.setAttribute("aria-label", "Texto «" + x.name + "», de " + fmt(x.start) + " a " + fmt(x.start + x.len));
        bt.appendChild(el("span", "q-tl__label", "Aa " + x.name));
        it.appendChild(bt);
        tlane.appendChild(it);
      });
      canvas.appendChild(tlane);
    }

    var head = el("span", "q-tl__head q-tl__head--fixed");
    head.setAttribute("aria-hidden", "true");
    frame.appendChild(head);
    frame.style.position = "relative";

    var status = el("p", "q-tl__status", v.status);
    status.setAttribute("role", "status");
    tl.appendChild(status);
    body.appendChild(tl);

    if (chosen) {
      var island = el("div", "q-island q-tl-actions");
      var quitar = el("button", "btn soft danger", "Quitar");
      quitar.type = "button";
      island.appendChild(quitar);
      body.appendChild(island);
      if (chosen.kind === "ai") body.appendChild(panel(v, chosen));
    }
    v.root.appendChild(dev);

    /* phone: keep the scroll, or center the chosen part under the head */
    if (v.scroll != null) scroller.scrollLeft = v.scroll;
    else if (chosen) scroller.scrollLeft = Math.max(0, (chosen.start + chosen.len / 2) * 44);
    v.scroll = null;
    if (v.focus) {
      var f = v.root.querySelector('[data-focus="' + v.focus + '"]');
      if (f) f.focus({ preventScroll: true });
    }
  }

  function blockItem(v, b, i) {
    var sc = v.sc, isChosen = i === sc.chosen;
    var it = el("div", "q-tl__item" + (isChosen && (v.drag || v.moving || v.forceMove) ? " q-tl__item--lifted" : ""));
    it.style.setProperty("--b-start", String(b.start));
    it.style.setProperty("--b-len", String(b.len));
    if (isChosen) it.setAttribute("data-tl-chosen", "true");
    var bt = el("button", "q-tl__block");
    bt.type = "button";
    bt.setAttribute("data-tl-block", b.kind === "ai" ? "ai" : b.kind);
    bt.setAttribute("aria-pressed", isChosen ? "true" : "false");
    var pic = el("span", "q-tl__pic " + b.pic);
    pic.setAttribute("aria-hidden", "true");
    bt.appendChild(pic);
    var range = "de " + fmt(b.start) + " a " + fmt(b.start + b.len);
    if (b.kind === "ai") {
      bt.setAttribute("data-ai-state", b.state);
      bt.setAttribute("aria-label", b.name + ", " + b.mode + ", " + range + (b.state === "plan" ? ", sin crear" : ", lista"));
      var l1 = el("span", "q-tl__ai-line");
      l1.setAttribute("aria-hidden", "true");
      var mode = el("span", "q-tl__mode");
      if (isChosen && made(b)) mode.title = "Mueve la parte";
      mode.appendChild(icon("sparkles"));
      mode.appendChild(el("span", "q-tl__mode-word", b.mode));
      l1.appendChild(mode);
      bt.appendChild(l1);
      var l2 = el("span", "q-tl__ai-line");
      l2.setAttribute("aria-hidden", "true");
      if (b.state === "plan") {
        var st = el("span", "q-tl__state");
        st.setAttribute("data-tone", "neutral");
        st.appendChild(el("span", "q-tl__state-word", b.name));
        st.appendChild(el("span", "q-tl__secs", " · " + secs(b.len)));
        l2.appendChild(st);
      } else {
        var ok = el("span", "q-tl__state");
        ok.setAttribute("data-tone", "ok");
        ok.appendChild(icon("check", "sm"));
        ok.appendChild(el("span", "q-tl__state-word", "Lista"));
        l2.appendChild(ok);
      }
      bt.appendChild(l2);
    } else {
      bt.setAttribute("aria-label", b.name + ", " + range);
      var chip = el("span", "q-tl__chip", b.name);
      chip.setAttribute("aria-hidden", "true");
      bt.appendChild(chip);
    }
    var canSlip = isChosen && made(b);
    if (canSlip) {
      bt.title = "Mueve qué tramo se usa";
      it.setAttribute("data-slip", "1");
      bt.addEventListener("pointerdown", function (e) {
        if (e.pointerType !== "mouse") return; /* phone: only from the panel (rule in notas.md) */
        var onCapsule = e.target.closest && e.target.closest(".q-tl__mode");
        if (onCapsule) { v.moving = true; render(v); window.addEventListener("pointerup", function stop() { window.removeEventListener("pointerup", stop); v.moving = false; render(v); }); return; }
        var ruler = v.root.querySelector(".q-tl__ruler");
        startSlip(v, b, e, ruler.getBoundingClientRect().width / v.sc.total, false);
      });
    }
    bt.addEventListener("click", function () {
      if (v.justSlid) { v.justSlid = false; return; }
      sc.chosen = sc.chosen === i ? -1 : i;
      v.status = "";
      render(v);
    });
    it.appendChild(bt);
    if (isChosen && b.kind === "ai" && (b.state === "plan" || b.state === "ready" || b.state === "review")) {
      it.appendChild(handle(v, b, "start"));
      it.appendChild(handle(v, b, "end"));
    }
    return it;
  }

  /* ── the two handles: role="slider" ───────────────────────────────────── */
  function sliderValues(v, b, side) {
    var lim = partLimits(v, b);
    if (b.state === "plan") {
      return { min: PART_MIN, max: lim.max, now: b.len,
        text: secs(b.len) + ", de " + fmt(b.start) + " a " + fmt(b.start + b.len) + " de tu video" };
    }
    if (side === "start") {
      return { min: 0, max: b.te - 1, now: b.ts,
        text: "Empieza en el segundo " + num(b.ts) + " de la parte hecha; usas " + secs(b.te - b.ts) + " de " + secs(b.gen) };
    }
    var room = Math.min(b.gen, b.ts + lim.room);
    return { min: b.ts + 1, max: room, now: b.te,
      text: "Termina en el segundo " + num(b.te) + " de la parte hecha; usas " + secs(b.te - b.ts) + " de " + secs(b.gen) };
  }

  function handle(v, b, side) {
    var h = el("div", "q-tl__handle q-tl__handle--" + side);
    var vals = sliderValues(v, b, side);
    h.setAttribute("role", "slider");
    h.setAttribute("tabindex", "0");
    h.setAttribute("data-focus", side);
    var what = b.state === "plan" ? "Cuánto dura la " + low(b.name) : (side === "start" ? "Dónde empieza" : "Dónde termina") + " lo que usas de la " + low(b.name);
    if (b.state === "plan") what += side === "start" ? " (tirador de inicio)" : " (tirador de final)";
    h.setAttribute("aria-label", what.charAt(0).toUpperCase() + what.slice(1));
    h.setAttribute("aria-valuemin", String(vals.min));
    h.setAttribute("aria-valuemax", String(vals.max));
    h.setAttribute("aria-valuenow", String(vals.now));
    h.setAttribute("aria-valuetext", vals.text);
    h.setAttribute("aria-describedby", "tir-help");
    h.appendChild(el("span", "q-tl__grip"));
    h.addEventListener("pointerdown", function (e) { startDrag(v, b, side, e); });
    h.addEventListener("keydown", function (e) { onKey(v, b, side, e); });
    h.addEventListener("focus", function () {
      if (!v.kbd) { v.kbd = side; v.focus = side; v.baseJoins = clone(v.sc.joins || {}); render(v); }
    });
    h.addEventListener("blur", function () {
      setTimeout(function () {
        var a = document.activeElement, f = a && v.root.contains(a) ? a.getAttribute("data-focus") : null;
        if (f === "start" || f === "end") return;
        commitJoins(v, b);
        v.kbd = null; v.focus = f; render(v);
      }, 0);
    });
    return h;
  }

  /* ── changing the seconds (drag, keys, panel buttons share this) ──────── */
  function apply(v, b, side, value) {
    var lim = partLimits(v, b), hit = "";
    if (b.state === "plan") {
      var want = Math.round(value);
      var n = Math.max(PART_MIN, Math.min(want, lim.max));
      if (want > n) hit = lim.max < PART_MAX ? "room" : "ten";
      if (want < PART_MIN) hit = "one";
      b.len = n;
    } else if (side === "start") {
      var ts = Math.max(0, Math.min(Math.round(value * 2) / 2, b.te - 1));
      if (value < 0) hit = "begin";
      if (b.te - ts > lim.room) { ts = b.te - lim.room; hit = "room"; }
      b.ts = ts;
    } else {
      var te = Math.round(value * 2) / 2, top = Math.min(b.gen, b.ts + lim.room);
      if (te > top) { hit = te > b.gen && top === b.gen ? "made" : "room"; te = top; }
      b.te = Math.max(b.ts + 1, te);
    }
    layout(v.sc);
    var changed = fitJoins(v.sc, v.baseJoins, side);
    return { hit: hit, changed: changed };
  }

  function balloonText(v, b, hit) {
    if (hit === "ten") return "10 s · lo más que dura una parte";
    if (hit === "room") return "Tu video llegó a " + MAX_TOTAL + " s";
    if (hit === "one") return "1 s · lo mínimo";
    if (hit === "made") return "Hasta aquí llega lo que se creó";
    if (hit === "begin") return "Aquí empieza lo que se creó";
    if (b.state === "plan") return secs(b.len) + " · " + fmt(b.start) + " a " + fmt(b.start + b.len) + (b.len < GEN_MIN ? " · se crea de 4 s" : "");
    return "Usas " + secs(b.te - b.ts) + " de " + secs(b.gen);
  }

  function announce(v, b, res) {
    var parts = [];
    if (b.state === "plan") parts.push("La " + low(b.name) + " dura " + secs(b.len) + ". Lo que viene después se corrió.");
    else parts.push("Usas " + secs(b.te - b.ts) + " de " + the(b.name) + ". Recortar es gratis.");
    res.changed.forEach(function (j) {
      var other = v.sc.blocks[j === v.sc.chosen ? j - 1 : j];
      parts.push("La unión con " + (other ? the(other.name) : "lo de al lado") + " pasó a «Corte»: en " + secs(b.len) + " no cabe el fundido.");
    });
    if (res.hit) parts.unshift(balloonText(v, b, res.hit) + ".");
    v.status = parts.join(" ");
  }

  /* keyboard: the join changes count when the focus leaves the handles */
  function commitJoins(v, b) {
    var base = v.baseJoins || {}, now = v.sc.joins || {}, msgs = [];
    Object.keys(now).forEach(function (k) {
      if (base[k] && base[k].kind === "fundido" && now[k].kind === "corte") {
        var j = Number(k), other = v.sc.blocks[j === v.sc.chosen ? j - 1 : j];
        msgs.push("La unión con " + (other ? the(other.name) : "lo de al lado") + " pasó a «Corte»: en " + secs(b.len) + " no cabe el fundido.");
      }
    });
    if (msgs.length) v.status = msgs.join(" ");
    v.baseJoins = clone(now);
  }

  /* after creating: slide the used stretch (same length) — timeline body drag, or the panel strip */
  function slipTo(v, b, ts) {
    var len = b.te - b.ts, hit = "";
    var n = Math.round(ts * 2) / 2;
    if (n < 0) { n = 0; hit = "begin"; }
    if (n + len > b.gen) { n = b.gen - len; hit = "made"; }
    b.ts = n; b.te = n + len;
    layout(v.sc);
    return hit;
  }
  function slipText(b) { return "Usas de " + fmt(b.ts) + " a " + fmt(b.te) + " de lo creado"; }
  function startSlip(v, b, e, pxPerSec, fromPanel) {
    e.preventDefault();
    v.slip = { x0: e.clientX, base: b.ts, px: pxPerSec, hit: "", panel: fromPanel, moved: false };
    function move(ev) {
      var dx = (ev.clientX - v.slip.x0) / v.slip.px;
      if (Math.abs(ev.clientX - v.slip.x0) > 3) v.slip.moved = true;
      v.slip.hit = slipTo(v, b, v.slip.base + dx);
      render(v);
    }
    function up() {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      v.justSlid = v.slip.moved;
      v.slip = null;
      v.status = slipText(b) + ". No cambia cuánto dura. Es gratis.";
      render(v);
    }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    render(v);
  }

  function startDrag(v, b, side, e) {
    e.preventDefault();
    var ruler = v.root.querySelector(".q-tl__ruler");
    var px = ruler.getBoundingClientRect().width / v.sc.total;
    var desk = getComputedStyle(v.root.querySelector(".q-tl__scroller")).overflowX === "visible";
    v.baseJoins = clone(v.sc.joins || {});
    v.drag = { side: side, x0: e.clientX, px: px, freeze: desk ? v.sc.total : 0,
      base: { len: b.len, ts: b.ts, te: b.te }, hit: "", res: { changed: [] } };
    v.focus = side;
    function move(ev) {
      var dx = (ev.clientX - v.drag.x0) / v.drag.px, val;
      if (b.state === "plan") val = v.drag.base.len + (side === "end" ? dx : -dx);
      else val = side === "start" ? v.drag.base.ts + dx : v.drag.base.te + dx;
      var res = apply(v, b, side, val);
      v.drag.hit = res.hit;
      v.drag.res = res;
      render(v);
    }
    function up() {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      var res = v.drag.res;
      v.drag = null;
      announce(v, b, res);
      v.baseJoins = clone(v.sc.joins || {});
      render(v);
    }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    render(v);
  }

  function step(b) { return b.state === "plan" ? 1 : 0.5; }
  function current(b, side) { return b.state === "plan" ? b.len : (side === "start" ? b.ts : b.te); }

  function onKey(v, b, side, e) {
    var s = step(b), now = current(b, side), val = null;
    if (e.key === "ArrowRight" || e.key === "ArrowUp") val = now + s;
    else if (e.key === "ArrowLeft" || e.key === "ArrowDown") val = now - s;
    else if (e.key === "Home") val = b.state === "plan" ? PART_MIN : (side === "start" ? 0 : b.ts + 1);
    else if (e.key === "End") val = b.state === "plan" ? PART_MAX : (side === "start" ? b.te - 1 : b.gen);
    else if (e.key === "Escape") { v.sc.chosen = -1; v.focus = null; v.kbd = null; render(v); return; }
    if (val == null) return;
    e.preventDefault();
    /* v.baseJoins stays as it was when the handle got the focus: a fundido that stops fitting
       comes back if it fits again, and the change counts only when the focus leaves (blur). */
    var res = apply(v, b, side, val);
    v.focus = side;
    v.kbdHit = res.hit;
    announce(v, b, { hit: res.hit, changed: [] });
    render(v);
  }

  /* ── what shows around the chosen part while it changes ──────────────── */
  function decorateChosen(v, lane, b) {
    var active = v.drag || v.kbd;
    var hit = v.drag ? v.drag.hit : v.kbdHit;
    var slipping = (v.slip && !v.slip.panel) || v.forceSlip;
    if (slipping || v.moving || v.forceMove) {
      if (slipping) {
        if (b.ts > 0) lane.appendChild(unused(b.start - b.ts, b.ts));
        if (b.gen - b.te > 0) lane.appendChild(unused(b.start + b.len, b.gen - b.te));
      }
      var txt = slipping ? "Mueve qué tramo se usa · " + fmt(b.ts) + " a " + fmt(b.te) : "Mueve la parte";
      if (slipping && v.slip && v.slip.hit) txt = balloonText(v, b, v.slip.hit);
      var mid = b.start + b.len / 2;
      var bb = el("div", "q-tl__balloon q-nums", txt);
      bb.style.left = v.device === "desk" ? "calc(" + (mid / v.sc.total * 100) + "% - 80px)" : "calc(" + mid * 44 + "px - 80px)";
      bb.setAttribute("aria-hidden", "true");
      lane.appendChild(bb);
      return;
    }
    if (b.state === "plan" && (active || v.forceDots)) {
      var dots = el("div", "q-tl__dots");
      dots.setAttribute("aria-hidden", "true");
      var lim = partLimits(v, b);
      for (var k = 1; k <= PART_MAX; k++) {
        var d = el("i", "q-tl__dot");
        d.style.setProperty("--d-at", String(b.start + k));
        if (k === b.len) d.setAttribute("data-on", "1");
        if (k > lim.max) d.setAttribute("data-off", "1");
        dots.appendChild(d);
      }
      lane.appendChild(dots);
    }
    if (b.state !== "plan" && (active || v.forceUnused)) {
      if (b.ts > 0) lane.appendChild(unused(b.start - b.ts, b.ts));
      if (b.gen - b.te > 0) lane.appendChild(unused(b.start + b.len, b.gen - b.te));
    }
    if (active || v.forceDots || v.forceUnused) {
      var side = v.drag ? v.drag.side : (v.kbd || "end");
      var at = side === "start" ? b.start : b.start + b.len;
      var desk = v.device === "desk";
      var bal = el("div", "q-tl__balloon q-nums", balloonText(v, b, hit));
      var tot = v.drag && v.drag.freeze ? Math.max(v.drag.freeze, v.sc.total) : v.sc.total;
      bal.style.left = desk ? "calc(" + (at / tot * 100) + "% - 40px)" : "calc(" + at * 44 + "px - 40px)";
      bal.setAttribute("aria-hidden", "true");
      lane.appendChild(bal);
    }
  }
  function unused(start, len) {
    var u = el("div", "q-tl__unused");
    u.setAttribute("aria-hidden", "true");
    u.style.setProperty("--u-start", String(start));
    u.style.setProperty("--u-len", String(len));
    u.appendChild(el("span", null, "No se usa"));
    return u;
  }

  function joinsLayer(v) {
    var layer = el("div", "q-tl__joins");
    var joins = v.sc.joins || {};
    Object.keys(joins).forEach(function (k) {
      var j = joins[k], i = Number(k), b = v.sc.blocks[i];
      if (!b) return;
      var btn = el("button", "q-tl__join");
      btn.type = "button";
      btn.style.setProperty("--j-at", String(b.start));
      btn.setAttribute("data-join-kind", j.kind);
      btn.setAttribute("aria-label", "Unión entre " + v.sc.blocks[i - 1].name + " y " + b.name + ": " + (j.kind === "fundido" ? "Fundido de " + secs(j.d) : "Corte"));
      var dot = el("span", "q-tl__join-dot");
      dot.appendChild(icon(j.kind === "fundido" ? "fundido" : "corte"));
      btn.appendChild(dot);
      layer.appendChild(btn);
    });
    return layer;
  }

  /* ── «Para la IA»: folded per part (#897), following its part (#892) ──── */
  function refsLanes(v, canvas, names) {
    var g = el("div", "q-tl__group");
    var gs = el("span");
    gs.appendChild(icon("sparkles"));
    gs.appendChild(document.createTextNode("Para la IA · no sale en tu video"));
    g.appendChild(gs);
    canvas.appendChild(g);
    names.appendChild(el("span", "q-tl__name q-tl__name--group"));
    names.appendChild(el("span", "q-tl__name q-tl__name--ref", "Referencias"));
    var lane = el("div", "q-tl__lane");
    lane.style.background = "transparent";
    v.sc.blocks.forEach(function (b, i) {
      if (b.kind !== "ai") return;
      var row = el("div", "q-tl__refrow");
      row.style.setProperty("--b-start", String(b.start));
      row.style.setProperty("--b-len", String(b.len));
      var open = v.sc.refs === "open" && v.sc.openFor === i;
      var f = el("button", "q-tl__folded");
      f.type = "button";
      f.setAttribute("aria-expanded", open ? "true" : "false");
      f.setAttribute("aria-label", "Referencias de la " + low(b.name) + ": " + REFS.length + ". " + (open ? "Plegarlas" : "Verlas"));
      var s = el("span");
      var pics = el("span", "mini-pics");
      pics.setAttribute("aria-hidden", "true");
      REFS.forEach(function (r) { pics.appendChild(el("i", r.pic)); });
      s.appendChild(pics);
      s.appendChild(el("span", "q-tl__secs", open ? "Plegar" : String(REFS.length)));
      f.appendChild(s);
      f.addEventListener("click", function () {
        if (open) { v.sc.refs = "folded"; v.sc.openFor = null; } else { v.sc.refs = "open"; v.sc.openFor = i; }
        render(v);
      });
      row.appendChild(f);
      lane.appendChild(row);
    });
    canvas.appendChild(lane);
    if (v.sc.refs === "open") {
      var b = v.sc.blocks[v.sc.openFor];
      REFS.forEach(function (r, k) {
        names.appendChild(el("span", "q-tl__name q-tl__name--ref", k === 0 ? b.name : ""));
        var rl = el("div", "q-tl__lane q-tl__lane--ref");
        var zone = el("span", "q-tl__zone");
        zone.style.setProperty("--b-start", String(b.start));
        zone.style.setProperty("--b-len", String(b.len));
        rl.appendChild(zone);
        var it = el("div", "q-tl__item");
        it.style.setProperty("--b-start", String(b.start));
        it.style.setProperty("--b-len", String(b.len));
        var bt = el("button", "q-tl__block");
        bt.type = "button";
        bt.setAttribute("data-tl-block", "ref");
        bt.setAttribute("aria-label", r.label + ", para la " + low(b.name));
        var pic = el("span", "q-tl__refpic " + r.pic);
        pic.setAttribute("aria-hidden", "true");
        bt.appendChild(pic);
        var tx = el("span", "q-tl__reftxt");
        tx.appendChild(el("span", "q-tl__refword", r.label));
        bt.appendChild(tx);
        it.appendChild(bt);
        rl.appendChild(it);
        canvas.appendChild(rl);
      });
    }
  }

  /* ── panel of the chosen AI part ──────────────────────────────────────── */
  function stepBtn(label, enabled, why, onClick) {
    var b = el("button", "btn soft sm", label);
    b.type = "button";
    if (!enabled) { b.setAttribute("aria-disabled", "true"); if (why) b.title = why; }
    b.addEventListener("click", function () { if (enabled) onClick(); });
    return b;
  }

  function panel(v, b) {
    var p = el("section", "q-tl-panel");
    p.setAttribute("aria-label", "Panel de la " + low(b.name));
    var head = el("div", "q-tl-panel__head");
    var title = el("h3", "q-tl-panel__title");
    title.appendChild(icon("sparkles"));
    title.appendChild(document.createTextNode(b.name));
    head.appendChild(title);
    var pill = el("span", "pill", b.state === "plan" ? "Sin crear · gratis hasta «Crear»" : "Lista");
    pill.setAttribute("data-tone", b.state === "plan" ? "neutral" : "ok");
    head.appendChild(pill);
    p.appendChild(head);
    var lim = partLimits(v, b);

    function change(side, val) {
      v.baseJoins = clone(v.sc.joins || {});
      var res = apply(v, b, side, val);
      announce(v, b, res);
      v.baseJoins = clone(v.sc.joins || {});
      render(v);
    }

    if (b.state === "plan") {
      var f = el("div", "stack");
      var lbl = el("span", "field-label", "Cuánto dura en tu video");
      lbl.id = "dur-" + v.key + v.device;
      f.appendChild(lbl);
      var row = el("div", "stepper");
      row.setAttribute("role", "group");
      row.setAttribute("aria-labelledby", lbl.id);
      row.appendChild(stepBtn("− 1 s", b.len > PART_MIN, "1 s es lo mínimo.", function () { change("end", b.len - 1); }));
      var val = el("span", "stepper__v", secs(b.len));
      row.appendChild(val);
      var plusWhy = lim.max < PART_MAX ? "Tu video pasaría de " + MAX_TOTAL + " s." : "Una parte con IA dura hasta 10 s.";
      row.appendChild(stepBtn("+ 1 s", b.len < lim.max, plusWhy, function () { change("end", b.len + 1); }));
      f.appendChild(row);
      if (b.len >= lim.max) f.appendChild(el("p", "field-help", plusWhy + (lim.max < PART_MAX ? " Acorta otra parte para darle más." : "")));
      else f.appendChild(el("p", "field-help", "De 1 a 10 s. También puedes arrastrar sus barras en la línea de tiempo."));
      p.appendChild(f);
      if (b.len < GEN_MIN) {
        var c = el("div", "callout");
        c.setAttribute("data-tone", "info");
        c.appendChild(icon("info"));
        c.appendChild(el("p", null, "Se crea de 4 s y usa 4 s de tu mes. Cuando esté lista, eliges qué " + b.len + " s usar arrastrando sus barras."));
        p.appendChild(c);
      }
    } else {
      var m = el("div", "made");
      m.appendChild(el("span", "field-label", "Qué parte del video usar"));
      var strip = el("div", "made__strip");
      var len = b.te - b.ts;
      strip.setAttribute("role", "slider");
      strip.setAttribute("tabindex", "0");
      strip.setAttribute("data-focus", "slip");
      strip.setAttribute("aria-label", "Tramo que se usa de la " + low(b.name));
      strip.setAttribute("aria-valuemin", "0");
      strip.setAttribute("aria-valuemax", String(b.gen - len));
      strip.setAttribute("aria-valuenow", String(b.ts));
      strip.setAttribute("aria-valuetext", slipText(b));
      strip.setAttribute("aria-describedby", "slip-help");
      strip.title = "Mueve qué tramo se usa";
      strip.addEventListener("keydown", function (e) {
        var val = null;
        if (e.key === "ArrowRight" || e.key === "ArrowUp") val = b.ts + 0.5;
        else if (e.key === "ArrowLeft" || e.key === "ArrowDown") val = b.ts - 0.5;
        else if (e.key === "Home") val = 0;
        else if (e.key === "End") val = b.gen;
        if (val == null) return;
        e.preventDefault();
        var hit = slipTo(v, b, val);
        v.focus = "slip";
        v.status = (hit ? balloonText(v, b, hit) + ". " : "") + slipText(b) + ".";
        render(v);
      });
      strip.addEventListener("pointerdown", function (e) {
        v.focus = "slip";
        startSlip(v, b, e, strip.getBoundingClientRect().width / b.gen, true);
      });
      var use = el("span", "made__use");
      use.style.left = (b.ts / b.gen * 100) + "%";
      use.style.width = ((b.te - b.ts) / b.gen * 100) + "%";
      strip.appendChild(use);
      m.appendChild(strip);
      var leg = el("div", "made__legend");
      leg.appendChild(el("span", null, "0:00"));
      leg.appendChild(el("span", null, "Usas " + secs(b.te - b.ts) + " de " + secs(b.gen)));
      leg.appendChild(el("span", null, fmt(b.gen)));
      m.appendChild(leg);
      var r0 = el("div", "stepper-row");
      r0.appendChild(el("span", null, "Correr"));
      var s0 = el("div", "stepper");
      s0.appendChild(stepBtn("← ½ s", b.ts > 0, "Ya empieza al principio de lo que se creó.", function () { slipTo(v, b, b.ts - 0.5); v.status = slipText(b) + "."; render(v); }));
      s0.appendChild(el("span", "stepper__v", fmt(b.ts) + "–" + fmt(b.te)));
      s0.appendChild(stepBtn("½ s →", b.te < b.gen, "Ya llega al final de lo que se creó.", function () { slipTo(v, b, b.ts + 0.5); v.status = slipText(b) + "."; render(v); }));
      r0.appendChild(s0);
      m.appendChild(r0);
      var r1 = el("div", "stepper-row");
      r1.appendChild(el("span", null, "Empieza"));
      var s1 = el("div", "stepper");
      s1.appendChild(stepBtn("− ½ s", b.ts > 0, "Ya empieza al principio de lo que se creó.", function () { change("start", b.ts - 0.5); }));
      s1.appendChild(el("span", "stepper__v", fmt(b.ts)));
      s1.appendChild(stepBtn("+ ½ s", b.te - b.ts > 1, "Tiene que quedar al menos 1 s.", function () { change("start", b.ts + 0.5); }));
      r1.appendChild(s1);
      m.appendChild(r1);
      var r2 = el("div", "stepper-row");
      r2.appendChild(el("span", null, "Termina"));
      var s2 = el("div", "stepper");
      s2.appendChild(stepBtn("− ½ s", b.te - b.ts > 1, "Tiene que quedar al menos 1 s.", function () { change("end", b.te - 0.5); }));
      s2.appendChild(el("span", "stepper__v", fmt(b.te)));
      var endTop = Math.min(b.gen, b.ts + lim.room);
      s2.appendChild(stepBtn("+ ½ s", b.te < endTop, b.te >= b.gen ? "Ya llega al final de lo que se creó." : "Tu video pasaría de " + MAX_TOTAL + " s.", function () { change("end", b.te + 0.5); }));
      r2.appendChild(s2);
      m.appendChild(r2);
      p.appendChild(m);
      var cost = el("p", "cost");
      cost.appendChild(icon("check"));
      cost.appendChild(document.createTextNode("Recortar es gratis: no usa segundos de tu mes."));
      p.appendChild(cost);
    }
    var done = el("div", "q-tl-panel__done");
    var listo = el("button", "btn soft accent", "Listo");
    listo.type = "button";
    listo.addEventListener("click", function () { v.sc.chosen = -1; v.status = ""; render(v); });
    done.appendChild(listo);
    p.appendChild(done);
    return p;
  }

  /* ── boot ─────────────────────────────────────────────────────────────── */
  function boot() {
    if (!document.getElementById("tir-help")) {
      var help = el("span", "sr", "Usa las flechas para cambiar los segundos.");
      help.id = "tir-help";
      document.body.appendChild(help);
      var help2 = el("span", "sr", "Usa las flechas para correr el tramo que se usa. No cambia cuánto dura.");
      help2.id = "slip-help";
      document.body.appendChild(help2);
    }
    var roots = document.querySelectorAll("[data-scene]");
    for (var i = 0; i < roots.length; i++) mount(roots[i]);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
