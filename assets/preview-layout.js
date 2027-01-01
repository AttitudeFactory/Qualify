/* m-25454613 / m-25454614: the editor's preview paints the owner's texts and logo where the
   final video puts them. `assets/video-text-layout.js` is the final video's own calculation
   (px of its 1080×1920 canvas); here the browser measures the letters with the family and
   weight it draws, and every box becomes `cqw` of the 9:16 frame (`container-type:
   inline-size`), so a resize needs nothing.

   React renders each text's overlay (`[data-seq-text]`, its look in `data-*`) with two EMPTY
   boxes it never renders children in: `[data-vt-under]` («Sombra» at its place, which does
   not move with the letters) and `[data-vt-words]` (the box behind the letters and one line
   per line, moved by the entrance and the exit). This script fills them and marks the
   overlay `data-laid`; the CSS draws the text as before without that mark: the script did
   not load, or the final video refuses the text (`text-fit.js` says why).

   The logo is `[data-vt-logo]` (an <img> React renders; the script sets where it goes).
   `[data-vt-notes]` says what covers what, with sentences that come from Python (`data-*`);
   it never stops anything. Dragging is `assets/preview-drag.js`, over `hold`.

   One observer of the page, no timers: it runs after React's commit and before the browser paints, and a
   text whose look did not change is not touched, so what it writes never wakes it twice. */
(function (root) {
  "use strict";

  var W = 1080;
  var H = 1920;
  var OVERLAP_PX = 8; // two boxes that only touch are not one over the other
  var HOLD_MS = 10000; // a position the screen never answers goes back to the saved one
  var SHOWN_MAX = 24; // a text quoted in a sentence is cut here, with «…»
  var LOOK = ["data-text", "data-place", "data-layout", "data-size", "data-x", "data-y", "data-bg", "data-ink"];

  /* px of the canvas → `cqw` of the frame. */
  function unit(px) {
    return Math.round((px / W) * 1e6) / 1e4 + "cqw";
  }

  /* A «Sombra» stretch as the final video draws it (`LayerStill.tsx` `Scrim`). */
  function scrimCss(s) {
    var height = Math.abs(s.end - s.start);
    var solid = height > 0 ? (Math.abs(s.solid - s.start) / height) * 100 : 0;
    return {
      top: unit(Math.min(s.start, s.end)),
      height: unit(height),
      background:
        "linear-gradient(" + (s.edge === "bottom" ? "180deg" : "0deg") + ", rgba(0,0,0,0) 0%, rgba(0,0,0," +
        s.textAlpha + ") " + solid.toFixed(2) + "%, rgba(0,0,0," + s.maxAlpha + ") 100%)",
    };
  }

  function overlaps(a, b) {
    var w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
    var h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
    return w > OVERLAP_PX && h > OVERLAP_PX;
  }

  function second(t) {
    var r = Math.round(t * 10) / 10;
    return String(r).replace(".", ",");
  }

  function quoted(text) {
    var chars = Array.from(String(text || "").trim().replace(/\s+/g, " "));
    return chars.length > SHOWN_MAX ? chars.slice(0, SHOWN_MAX - 1).join("") + "…" : chars.join("");
  }

  /* What covers what. `texts`: `{text, start, end, moved, box}` in the order they are
     drawn (a later one goes over an earlier one, all of them over the logo); `logo` its box
     or null; `say`: `{overLogo, overText, range, always}`, the sentences. Two texts neither
     of which was moved have their own rule (one per place), so they are not said here. */
  function coverNotes(texts, logo, total, say) {
    var out = [];
    function when(from, to) {
      if (from <= 0.05 && to >= total - 0.05) return say.always;
      return say.range.replace("{from}", second(from)).replace("{to}", second(to));
    }
    function add(line, over, under, from, to) {
      var values = {
        text: quoted(over.text),
        other: under ? quoted(under.text) : "",
        when: when(from, to),
      };
      // one pass: the owner's words may hold «$&», «$$» or «{when}»
      out.push(
        line.replace(/\{(text|other|when)\}/g, function (_, k) {
          return values[k];
        })
      );
    }
    texts.forEach(function (over, i) {
      if (!over.box) return;
      if (logo && overlaps(over.box, logo) && over.end > over.start) {
        add(say.overLogo, over, null, over.start, over.end);
      }
      texts.slice(0, i).forEach(function (under) {
        if (!under.box || !(over.moved || under.moved) || !overlaps(over.box, under.box)) return;
        var from = Math.max(over.start, under.start);
        var to = Math.min(over.end, under.end);
        if (to - from > 0.05) add(say.overText, over, under, from, to);
      });
    });
    return out;
  }

  /* -- a position the finger holds before the screen has it ----------------------------- */

  function attr(el, name) {
    return el.getAttribute(name) || "";
  }

  function saved(el) {
    return attr(el, "data-x") + "," + attr(el, "data-y") + "," + attr(el, "data-place");
  }

  function near(a, b) {
    return Math.abs(a - b) < 0.0006;
  }

  /* Where `el` (a text's overlay or the logo) goes now: the held position until the screen
     has answered every move sent, says another thing or takes too long; else the saved one
     (null = its place). */
  function positionOf(el) {
    var sx = attr(el, "data-x");
    var own = sx === "" ? null : { x: Number(sx), y: Number(attr(el, "data-y")) };
    var hold = el.__qHold;
    if (!hold) return own;
    if (hold.id !== attr(el, "data-vt-id")) {
      el.__qHold = null; // React gave this box to another text
      return own;
    }
    if (hold.live) return hold.at;
    if (hold.until && Date.now() >= hold.until) {
      el.__qHold = null; // an answer never came
      return own;
    }
    var now = saved(el);
    if (now !== hold.from) {
      // an earlier move of the same element arriving late is not news; anything else is
      var answered = hold.sent.findIndex(function (p) {
        return own && near(p.x, own.x) && near(p.y, own.y);
      });
      if (answered < 0) {
        el.__qHold = null;
        return own;
      }
      hold.sent = hold.sent.slice(answered + 1);
      hold.from = now;
    }
    // «A → B → A» before the first answer: A is on screen but B is still to come
    if (!hold.sent.length && own && near(own.x, hold.at.x) && near(own.y, hold.at.y)) {
      el.__qHold = null;
    }
    return el.__qHold ? hold.at : own;
  }

  var pure = { positionOf: positionOf, unit: unit, scrimCss: scrimCss, overlaps: overlaps, coverNotes: coverNotes, quoted: quoted, W: W, H: H };
  if (typeof module !== "undefined" && module.exports) module.exports = pure;
  if (!root || !root.document || root.__qPreviewLayout) return;

  var document = root.document;
  var canvas = null;
  var fontsSeen = 0; // one more each time fonts arrive: every text is measured again

  function each(list, fn) {
    Array.prototype.forEach.call(list, fn);
  }

  /* The element goes to `at` in the browser alone; `live`: the finger is still on it. */
  function hold(el, at, live) {
    var id = attr(el, "data-vt-id");
    var was = el.__qHold && el.__qHold.id === id ? el.__qHold : null;
    el.__qHold = { id: id, at: at, live: !!live, from: was ? was.from : saved(el), sent: was ? was.sent : [] };
    if (!live) {
      var mine = el.__qHold;
      mine.sent = mine.sent.concat([at]);
      mine.until = Date.now() + HOLD_MS;
      root.setTimeout(function () {
        if (el.__qHold === mine) paintAll(); // `positionOf` lets it go
      }, HOLD_MS);
    }
    paint(hostOf(el));
  }

  /* The drag was called off: back to where it was. */
  function drop(el, before) {
    el.__qHold = before || null;
    paint(hostOf(el));
  }

  /* -- the texts ------------------------------------------------------------------------ */

  function hostOf(el) {
    return el && el.closest ? el.closest("[data-edit-seq-host]") : null;
  }

  function div(style, parent) {
    var el = document.createElement("div");
    Object.keys(style).forEach(function (name) {
      el.style[name] = style[name];
    });
    parent.appendChild(el);
    return el;
  }

  function calc() {
    return root.__qVideoTextLayout || null;
  }

  function unlay(el) {
    el.__qLaid = null;
    if (!el.hasAttribute("data-laid")) return;
    el.removeAttribute("data-laid");
    each(el.querySelectorAll("[data-vt-under], [data-vt-words]"), function (box) {
      box.textContent = "";
    });
  }

  function paintText(host, el) {
    var lib = calc();
    var words = el.querySelector("[data-vt-words]");
    var under = el.querySelector("[data-vt-under]");
    if (!lib || !words || !under) return;
    var at = positionOf(el);
    var family = root.getComputedStyle(words).fontFamily;
    var key = LOOK.map(function (name) {
      return name === "data-x" || name === "data-y" ? "" : attr(el, name);
    })
      .concat([at ? at.x + "," + at.y : "", family, attr(host, "data-vt-heading"), String(fontsSeen)])
      .join("\u0001");
    if (el.__qLaidKey === key && (el.__qLaid ? words.firstChild : true)) return;
    el.__qLaidKey = key;
    canvas = canvas || document.createElement("canvas");
    var m = lib.canvasMeasurer(canvas.getContext("2d"), { heading: family });
    var laid = null;
    if (attr(el, "data-text").trim()) {
      try {
        laid = lib.textLayout(
          {
            text: attr(el, "data-text"),
            place: attr(el, "data-place") || "bottom",
            layout: attr(el, "data-layout") || "scrim",
            size: attr(el, "data-size") || "medium",
            bg: attr(el, "data-bg"),
            ink: attr(el, "data-ink"),
            position: at,
            headingFamily: attr(host, "data-vt-heading"),
          },
          m.measure,
          m.ink
        );
      } catch (err) {
        if (root.console) root.console.warn("preview-layout", err); // never without its text
      }
    }
    if (!laid || !laid.ok) {
      unlay(el);
      return;
    }
    under.textContent = "";
    words.textContent = "";
    laid.scrims.forEach(function (s) {
      var css = scrimCss(s);
      css.position = "absolute";
      css.left = "0";
      css.right = "0";
      div(css, under);
    });
    laid.shades.forEach(function (s) {
      div(
        {
          position: "absolute",
          left: unit(s.rect.x),
          top: unit(s.rect.y),
          width: unit(s.rect.w),
          height: unit(s.rect.h),
          background: "rgba(0,0,0," + s.alpha + ")",
          filter: "blur(" + unit(s.blur) + ")",
        },
        words
      );
    });
    var b = laid.backdrop;
    if (b) {
      div(
        {
          position: "absolute",
          left: unit(b.x),
          top: unit(b.y),
          width: unit(b.w),
          height: unit(b.h),
          background: b.color,
          borderRadius: unit(b.radius),
        },
        words
      ).setAttribute("data-vt-backdrop", "");
    }
    laid.lines.forEach(function (l) {
      var line = div(
        {
          position: "absolute",
          left: unit(l.x),
          top: unit(l.y),
          fontSize: unit(laid.size),
          lineHeight: unit(laid.lineHeight),
        },
        words
      );
      line.setAttribute("data-vt-line", "");
      line.textContent = l.text;
    });
    // the entrance and the exit grow around the middle of the letters, as the final video's
    words.style.transformOrigin = unit(laid.box.x + laid.box.w / 2) + " " + unit(laid.box.y + laid.box.h / 2);
    el.__qLaid = { box: laid.box, backdrop: b, size: laid.size, lines: laid.lines, moved: !!at, spans: null };
    if (!el.hasAttribute("data-laid")) el.setAttribute("data-laid", "");
  }

  /* «Letra por letra» over the laid lines: a span per letter (made once per layout). The
     spaces a line break eats are not in the lines, as in the final video. */
  function letters(el) {
    var laid = el.__qLaid;
    if (!laid || !el.hasAttribute("data-laid")) return null;
    if (!laid.spans) {
      laid.spans = [];
      each(el.querySelectorAll("[data-vt-line]"), function (line) {
        var chars = Array.from(line.textContent);
        line.textContent = "";
        chars.forEach(function (ch) {
          var span = document.createElement("span");
          span.textContent = ch;
          line.appendChild(span);
          laid.spans.push(span);
        });
      });
    }
    return laid.spans;
  }

  /* -- the logo --------------------------------------------------------------------------- */

  function paintLogo(img) {
    var lib = calc();
    if (!lib || !img.naturalWidth || !img.naturalHeight) {
      img.__qLaid = null;
      return;
    }
    var at = positionOf(img);
    if (!at) return;
    var box = lib.logoBox({
      x: at.x,
      y: at.y,
      width: Number(attr(img, "data-w")) || 0.22,
      naturalWidth: img.naturalWidth,
      naturalHeight: img.naturalHeight,
    });
    var style = {
      left: unit(box.left),
      top: unit(box.top),
      width: unit(box.width),
      height: unit(box.height),
      transform: "none",
    };
    Object.keys(style).forEach(function (name) {
      if (img.style[name] !== style[name]) img.style[name] = style[name];
    });
    var rect = { x: box.left, y: box.top, w: box.width, h: box.height };
    img.__qLaid = { box: rect, backdrop: null, moved: true };
    if (!img.hasAttribute("data-laid")) img.setAttribute("data-laid", "");
  }

  /* -- the frames of what can be taken (`preview-drag.js`) -------------------------------- */

  function elementOf(host, handle) {
    var index = attr(handle, "data-vt-text");
    return host.querySelector(index === "" ? "[data-vt-logo]" : '[data-seq-text="' + index + '"]');
  }

  /* The 44 px a finger needs are of the screen: another width of the frame (choosing one
     makes room for its panel), another share. The handles never change that width. */
  var sizes = root.ResizeObserver
    ? new root.ResizeObserver(function (seen) {
        each(seen, function (entry) {
          var host = hostOf(entry.target);
          if (host) placeHandles(host);
        });
      })
    : null;

  function placeHandles(host) {
    var handles = host.querySelectorAll("[data-vt-handle]");
    var fresh = false;
    var frame = host.querySelector(".q-edit-preview__frame");
    var wide = frame ? frame.clientWidth : 0;
    if (frame && sizes && !frame.__qWatched) {
      frame.__qWatched = true;
      sizes.observe(frame);
    }
    each(handles, function (handle) {
      var el = elementOf(host, handle);
      var laid = el && el.__qLaid;
      if (!laid) {
        if (handle.hasAttribute("data-laid")) handle.removeAttribute("data-laid");
        return;
      }
      var r = laid.backdrop || laid.box;
      // a finger needs 44 px of the screen; the border stays on what is drawn
      var least = wide > 0 ? (44 / wide) * W : 0;
      var px = Math.max((least - r.w) / 2, 0);
      var py = Math.max((least - r.h) / 2, 0);
      var set = {
        "--q-x": unit(r.x - px),
        "--q-y": unit(r.y - py),
        "--q-w": unit(r.w + 2 * px),
        "--q-h": unit(r.h + 2 * py),
        "--q-px": unit(px),
        "--q-py": unit(py),
      };
      Object.keys(set).forEach(function (name) {
        if (handle.style.getPropertyValue(name) !== set[name]) handle.style.setProperty(name, set[name]);
      });
      if (!handle.hasAttribute("data-laid")) {
        handle.setAttribute("data-laid", "");
        fresh = true;
      }
    });
    // `edit-preview.js` marks the ones that show now when it paints: a logo just added
    // changes nothing it follows
    if (fresh && host.isConnected) repaint(host);
  }

  /* -- what covers what ------------------------------------------------------------------- */

  function sequenceOf(host) {
    var raw = attr(host, "data-edit-seq");
    if (host.__qLaidSeqRaw !== raw) {
      host.__qLaidSeqRaw = raw;
      try {
        host.__qLaidSeq = JSON.parse(raw || "{}");
      } catch (err) {
        host.__qLaidSeq = {};
      }
    }
    return host.__qLaidSeq;
  }

  function sayCovers(host) {
    var out = host.querySelector("[data-vt-notes]");
    if (!out) return;
    var live = false;
    var seq = sequenceOf(host);
    var texts = [];
    each(host.querySelectorAll("[data-seq-text]"), function (el) {
      if (el.__qHold && el.__qHold.live) live = true;
      var index = parseInt(attr(el, "data-seq-text"), 10);
      var row = (seq.texts || [])[index];
      if (!row || !el.__qLaid) return;
      texts.push({
        text: row.text,
        start: row.start,
        end: row.end,
        moved: el.__qLaid.moved,
        box: el.__qLaid.backdrop || el.__qLaid.box,
      });
    });
    var logo = host.querySelector("[data-vt-logo]");
    if (logo && logo.__qHold && logo.__qHold.live) live = true;
    if (live) return; // said once, when the finger lets go
    var lines = coverNotes(texts, logo && logo.__qLaid ? logo.__qLaid.box : null, seq.total || 0, {
      overLogo: attr(out, "data-over-logo"),
      overText: attr(out, "data-over-text"),
      range: attr(out, "data-range"),
      always: attr(out, "data-always"),
    });
    var key = lines.join("\n");
    if (out.__qLines === key) return;
    out.__qLines = key;
    out.textContent = "";
    lines.forEach(function (line) {
      var p = document.createElement("p");
      p.textContent = line;
      out.appendChild(p);
    });
  }

  /* -- when ------------------------------------------------------------------------------- */

  function paint(host) {
    if (!host || !host.querySelector) return;
    each(host.querySelectorAll("[data-seq-text]"), function (el) {
      var had = el.__qLaid;
      paintText(host, el);
      // a layout made while «Letra por letra» is typing shows the letters typed so far
      if (el.__qLaid !== had && host.isConnected) repaint(host);
    });
    each(host.querySelectorAll("[data-vt-logo]"), paintLogo);
    placeHandles(host);
    if (root.__qPreviewDrag) root.__qPreviewDrag.sync(host); // which one is chosen
    sayCovers(host);
  }

  function repaint(host) {
    var seq = root.__qEditPreview && root.__qEditPreview.seq;
    if (seq && seq.state(host).seq) seq.paint(host);
  }

  function paintAll() {
    each(document.querySelectorAll("[data-edit-seq-host]"), paint);
  }

  root.__qPreviewLayout = {
    paint: paint,
    paintAll: paintAll,
    repaint: repaint,
    hold: hold,
    drop: drop,
    letters: letters,
    elementOf: elementOf,
    positionOf: positionOf,
    unit: unit,
    pure: pure,
  };

  new root.MutationObserver(paintAll).observe(document.body, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: LOOK.concat(["data-w", "data-vt-id", "data-vt-heading", "data-vt-chosen", "data-vt-handle", "data-edit-seq"]),
  });
  document.addEventListener(
    "load",
    function (e) {
      var img = e.target;
      if (img && img.hasAttribute && img.hasAttribute("data-vt-logo")) paint(hostOf(img));
    },
    true
  );
  // the brand's typography arrives after the screen: everything is measured again with it
  if (document.fonts) {
    var again = function () {
      fontsSeen += 1;
      paintAll();
    };
    document.fonts.addEventListener("loadingdone", again);
    document.fonts.ready.then(again);
  }
  paintAll();
})(typeof window !== "undefined" ? window : null);
