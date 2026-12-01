/* m-25188444 · Dibuja el cuadro de la vista previa de cada elemento `data-pv="<id>"`
   desde sus datos en guia-data.js (window.mkPreviewData), después de que mock.js copió
   cada pantalla al celular y al escritorio. Se arma con DOM (createElement, textContent,
   setAttribute): nada de la página se vuelve a leer como HTML. Solo para mirar: nada se
   reproduce. */
(function () {
  "use strict";
  var SVG = "http://www.w3.org/2000/svg";
  // los trazos de cada ícono (lucide), como datos: [etiqueta, atributos]
  var ICON = {
    sparkles: [["path", { d: "M9.94 15.5A2 2 0 0 0 8.5 14.06l-6.13-1.58a.5.5 0 0 1 0-.96L8.5 9.94A2 2 0 0 0 9.94 8.5l1.58-6.13a.5.5 0 0 1 .96 0L14.06 8.5A2 2 0 0 0 15.5 9.94l6.13 1.58a.5.5 0 0 1 0 .96L15.5 14.06a2 2 0 0 0-1.44 1.44l-1.58 6.13a.5.5 0 0 1-.96 0z" }]],
    play: [["path", { d: "M7 4v16l13-8z", fill: "currentColor" }]],
    pause: [["path", { d: "M8 5v14M16 5v14" }]],
    volx: [
      ["path", { d: "M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5z" }],
      ["path", { d: "m22 9-6 6M16 9l6 6" }]
    ],
    vol: [
      ["path", { d: "M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5z" }],
      ["path", { d: "M16 9a5 5 0 0 1 0 6M19.4 18.4a9 9 0 0 0 0-12.8" }]
    ]
  };
  // Los textos firmados (ED-07) y los nuevos de esta propuesta (notas.md §3)
  var GUIDE = "Así lo hará la IA (guía del reel)";
  var GUIDE_SHORT = "Guía del reel";
  var STOP = "No es tu video final.";
  var BRIEF_K = "Así lo hará la IA (lo que contaste)";
  var EMPTY = "Falta contar qué pasa en la parte con IA {n}.";
  var EMPTY_NEXT = "Tócala en la pista para contarlo.";

  function cls(name) { return /^[a-z0-9-]+$/.test(name || "") ? name : ""; }

  // un elemento con sus clases, atributos y hijos (nodos o texto, siempre como texto)
  function el(tag, className, attrs, kids) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    (kids || []).forEach(function (kid) {
      if (kid === null || kid === undefined || kid === "") return;
      node.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid);
    });
    return node;
  }

  function svg(name) {
    var icon = document.createElementNS(SVG, "svg");
    icon.setAttribute("class", "i");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("aria-hidden", "true");
    (ICON[name] || []).forEach(function (part) {
      var shape = document.createElementNS(SVG, part[0]);
      Object.keys(part[1]).forEach(function (k) { shape.setAttribute(k, part[1][k]); });
      icon.appendChild(shape);
    });
    return icon;
  }

  function frame(s) {
    var n = Number(s.n) || 1;
    var name = "Parte con IA " + n;
    var plan = s.mode === "guide" || s.mode === "brief";
    var out = [];
    var said = [];
    // 1 · lo de abajo: el tramo del reel, la foto del producto, o lo del dueño
    if (s.mode === "guide") {
      out.push(el("span", "pv__base " + cls(s.base || "pic-reel"), { "data-guide": "" }));
    } else if (s.mode === "brief") {
      // P5 (firmado): la primera referencia de la parte, si no la foto del producto, si no el
      // recuadro oscuro de hoy — siempre atenuada y quieta
      out.push(s.base ? el("span", "pv__base " + cls(s.base), { "data-guide": "" })
        : el("span", "pv__base pv__card"));
    } else {
      out.push(el("span", "pv__base " + cls(s.base || "pic-a")));
    }
    if (plan) out.push(el("span", "pv__veil"));
    // el bloque que entra con un fundido, encima (lo suyo, a todo color, o la otra guía)
    if (s.next) {
      var next = el("span", "pv__base pv__next " + cls(s.next.pic), s.next.guide ? { "data-guide": "" } : {});
      next.style.opacity = String(Number(s.next.op || 0.5) * (s.next.guide ? 0.6 : 1));
      out.push(next);
    }
    if (s.smoke) out.push(el("span", "preview__smoke"));
    if (s.text) out.push(el("span", "preview__text", {}, [String(s.text)]));
    // 2 · la descripción (parte sin reel)
    if (s.mode === "brief") {
      var empty = !String(s.brief || "").trim();
      var q = empty ? EMPTY.replace("{n}", n) + " " + EMPTY_NEXT : "«" + s.brief + "»";
      out.push(el("span", "pv__brief", empty ? { "data-empty": "" } : {}, [
        empty ? "" : el("span", "pv__brief-k", {}, [BRIEF_K]),
        el("span", "pv__brief-q", {}, [q])
      ]));
      said.push(empty ? q : BRIEF_K + ": " + s.brief);
    }
    // 3 · las cápsulas: la marca de hoy y, debajo, la etiqueta de la guía
    if (plan) {
      var rest = " · se crea al tocar «Crear»";
      var marks = [el("span", "q-ai-mark", { role: "img", "aria-label": name + rest }, [
        svg("sparkles"),
        el("span", "q-ai-mark__t", {}, [name, el("span", "wide", {}, [rest])])
      ])];
      said.unshift(name + rest);
      if (s.mode === "guide") {
        var label = String(s.label || GUIDE);
        var short = String(s.short || GUIDE_SHORT);
        var full = label + (s.sound ? ", sin sonido" : "") + (s.paused ? ". " + STOP : "");
        marks.push(el("span", "q-ai-mark pv__guide", { role: "img", "aria-label": full }, [
          s.sound ? svg("volx") : "",
          el("span", "q-ai-mark__t", {}, [
            el("span", "wide", {}, [label]),
            el("span", "narrow", {}, [short]),
            s.paused ? el("span", "pv__stop", {}, [STOP]) : ""
          ])
        ]));
        said.push(full);
      }
      out.push(el("span", "pv__marks", {}, marks));
    }
    if (s.paused) out.push(el("span", "preview__play", { "aria-hidden": "true" }, [svg("play")]));
    if (s.sound !== undefined) {
      out.push(el("span", "sound-btn", {
        role: "button",
        "aria-pressed": s.sound ? "true" : "false",
        "aria-label": s.sound ? "Quitar sonido" : "Activar sonido"
      }, [svg(s.sound ? "vol" : "volx")]));
    }
    var attrs = { role: "region", "aria-label": "Vista previa de tu video", "data-said": said.join(" · ") };
    if (plan) attrs["data-plan"] = "";
    return el("div", "pv", attrs, out);
  }
  window.mkPreview = frame;

  function hydrate(root) {
    var data = window.mkPreviewData || {};
    root.querySelectorAll("[data-pv]").forEach(function (slot) {
      var id = slot.getAttribute("data-pv");
      // solo un id conocido: los datos salen de guia-data.js, nunca de la página
      if (!Object.prototype.hasOwnProperty.call(data, id)) return;
      slot.replaceWith(frame(data[id]));
    });
  }
  document.addEventListener("DOMContentLoaded", function () {
    // mock.js (cargado antes) ya copió cada pantalla al celular y al escritorio
    hydrate(document.body);
  });
})();
