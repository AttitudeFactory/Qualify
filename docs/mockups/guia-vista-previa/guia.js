/* m-25188444 · Dibuja el cuadro de la vista previa desde una especificación corta
   (<script type="application/json" data-pv>), después de que mock.js copió cada pantalla
   al celular y al escritorio. Solo para mirar: nada se reproduce. */
(function () {
  "use strict";
  var ICON = {
    sparkles: '<path d="M9.94 15.5A2 2 0 0 0 8.5 14.06l-6.13-1.58a.5.5 0 0 1 0-.96L8.5 9.94A2 2 0 0 0 9.94 8.5l1.58-6.13a.5.5 0 0 1 .96 0L14.06 8.5A2 2 0 0 0 15.5 9.94l6.13 1.58a.5.5 0 0 1 0 .96L15.5 14.06a2 2 0 0 0-1.44 1.44l-1.58 6.13a.5.5 0 0 1-.96 0z"/>',
    play: '<path d="M7 4v16l13-8z" fill="currentColor"/>',
    pause: '<path d="M8 5v14M16 5v14"/>',
    volx: '<path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5z"/><path d="m22 9-6 6M16 9l6 6"/>',
    vol: '<path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5z"/><path d="M16 9a5 5 0 0 1 0 6M19.4 18.4a9 9 0 0 0 0-12.8"/>'
  };
  function esc(v) {
    return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function svg(name) {
    return '<svg class="i" viewBox="0 0 24 24" aria-hidden="true">' + (ICON[name] || "") + "</svg>";
  }
  // Los textos firmados (ED-07) y los nuevos de esta propuesta (notas.md §3)
  var GUIDE = "Así lo hará la IA (guía del reel)";
  var GUIDE_SHORT = "Guía del reel";
  var STOP = "No es tu video final.";
  var BRIEF_K = "Así lo hará la IA (lo que contaste)";
  var EMPTY = "Falta contar qué pasa en la parte con IA {n}.";
  var EMPTY_NEXT = "Tócala en la pista para contarlo.";

  function cls(name) { return /^[a-z0-9-]+$/.test(name || "") ? name : ""; }

  function frame(s) {
    var n = s.n || 1;
    var name = "Parte con IA " + n;
    var plan = s.mode === "guide" || s.mode === "brief";
    var out = [];
    var said = [];
    // 1 · lo de abajo: el tramo del reel, la foto del producto, o lo del dueño
    if (s.mode === "guide") {
      out.push('<span class="pv__base ' + cls(s.base || "pic-reel") + '" data-guide></span>');
    } else if (s.mode === "brief") {
      // P5 (firmado): la primera referencia de la parte, si no la foto del producto, si no el
      // recuadro oscuro de hoy — siempre atenuada y quieta
      out.push(s.base ? '<span class="pv__base ' + cls(s.base) + '" data-guide></span>'
        : '<span class="pv__base pv__card"></span>');
    } else {
      out.push('<span class="pv__base ' + cls(s.base || "pic-a") + '"></span>');
    }
    if (plan) out.push('<span class="pv__veil"></span>');
    // el bloque que entra con un fundido, encima (lo suyo, a todo color, o la otra guía)
    if (s.next) {
      out.push('<span class="pv__base pv__next ' + cls(s.next.pic) + '"' + (s.next.guide ? " data-guide" : "") +
        ' style="opacity:' + Number(s.next.op || 0.5) * (s.next.guide ? 0.6 : 1) + '"></span>');
    }
    if (s.smoke) out.push('<span class="preview__smoke"></span>');
    if (s.text) out.push('<span class="preview__text">' + esc(s.text) + "</span>");
    // 2 · la descripción (parte sin reel)
    if (s.mode === "brief") {
      var empty = !String(s.brief || "").trim();
      var q = empty ? EMPTY.replace("{n}", n) + " " + EMPTY_NEXT : "«" + s.brief + "»";
      out.push('<span class="pv__brief"' + (empty ? " data-empty" : "") + ">" +
        (empty ? "" : '<span class="pv__brief-k">' + BRIEF_K + "</span>") +
        '<span class="pv__brief-q">' + esc(q) + "</span></span>");
      said.push(empty ? q : BRIEF_K + ": " + s.brief);
    }
    // 3 · las cápsulas: la marca de hoy y, debajo, la etiqueta de la guía
    if (plan) {
      var rest = " · se crea al tocar «Crear»";
      var marks = '<span class="q-ai-mark" role="img" aria-label="' + esc(name + rest) + '">' + svg("sparkles") +
        '<span class="q-ai-mark__t">' + esc(name) + '<span class="wide">' + esc(rest) + "</span></span></span>";
      said.unshift(name + rest);
      if (s.mode === "guide") {
        var label = s.label || GUIDE;
        var short = s.short || GUIDE_SHORT;
        var muted = s.sound ? svg("volx") : "";
        var stop = s.paused ? '<span class="pv__stop">' + STOP + "</span>" : "";
        var full = label + (s.sound ? ", sin sonido" : "") + (s.paused ? ". " + STOP : "");
        marks += '<span class="q-ai-mark pv__guide" role="img" aria-label="' + esc(full) + '">' + muted +
          '<span class="q-ai-mark__t"><span class="wide">' + esc(label) + '</span><span class="narrow">' + esc(short) +
          "</span>" + stop + "</span></span>";
        said.push(full);
      }
      out.push('<span class="pv__marks">' + marks + "</span>");
    }
    if (s.paused) out.push('<span class="preview__play" aria-hidden="true">' + svg("play") + "</span>");
    if (s.sound !== undefined) {
      out.push('<span class="sound-btn" role="button" aria-pressed="' + (s.sound ? "true" : "false") + '" aria-label="' +
        (s.sound ? "Quitar sonido" : "Activar sonido") + '">' + svg(s.sound ? "vol" : "volx") + "</span>");
    }
    return '<div class="pv"' + (plan ? " data-plan" : "") + ' role="region" aria-label="Vista previa de tu video"' +
      ' data-said="' + esc(said.join(" · ")) + '">' + out.join("") + "</div>";
  }
  window.mkPreview = frame;

  function hydrate(root) {
    root.querySelectorAll("script[type='application/json'][data-pv]").forEach(function (el) {
      var box = document.createElement("div");
      box.innerHTML = frame(JSON.parse(el.textContent));
      el.replaceWith(box.firstChild);
    });
  }
  document.addEventListener("DOMContentLoaded", function () {
    // mock.js (cargado antes) ya copió cada pantalla al celular y al escritorio
    hydrate(document.body);
  });
})();
