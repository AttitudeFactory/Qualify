/* m-25454613 / m-25454614: the owner moves a text or the logo on the preview.

   What takes each one is its handle, `[data-vt-handle]` (React renders them,
   `preview-layout.js` puts them over what is drawn, `edit-preview.js` marks the ones that
   show now). Here only the browser moves things: `__qPreviewLayout.hold` paints the
   position while the finger is down, and the screen hears it ONCE, on release, through the
   hidden `[data-vt-trigger]` button (`{id, action, x, y}` in `window.__qPreviewMove`):
   «choose», «release» or «move», with the centre the final video will use, already inside
   the safe zone.

   - A mouse drags anything it presses. A finger first chooses with a tap: until then the
     page scrolls under it; the chosen one takes the finger (`touch-action`, by the CSS).
   - The middle of the video pulls, across and down, and its guide shows.
   - A cancelled pointer, a second finger or Escape puts it back where it was; released out
     of the frame, it stays at the edge.
   - Keyboard: Tab, arrows (1 %, with Shift 5 %), one send per burst; Escape lets go. */
(function () {
  "use strict";
  if (window.__qPreviewDrag) return;

  var W = 1080;
  var H = 1920;
  var LIFT_MOUSE = 4; // px of the screen before a press is a drag
  var LIFT_TOUCH = 8;
  var MAGNET = 18; // px of the canvas
  var STEP = 0.01;
  var STEP_BIG = 0.05;
  var KEYS_REST_MS = 500; // arrows in a row are one move
  var PICK_MS = 6000; // a choice the screen never answers goes back to the screen's
  var WIDE = 0.85; // of the safe zone: there is no room to go sideways

  var drag = null;
  var keys = null;
  var swallow = false;

  function layout() {
    return window.__qPreviewLayout;
  }

  function hostOf(el) {
    return el && el.closest ? el.closest("[data-edit-seq-host]") : null;
  }

  function handleOf(el) {
    return el && el.closest ? el.closest("[data-vt-handle]") : null;
  }

  function idOf(handle) {
    return handle.getAttribute("data-vt-handle") || "";
  }

  /* -- what is chosen: the screen's word, or the tap it has not answered yet ------------- */

  function picked(host) {
    var said = host.getAttribute("data-vt-chosen") || "";
    var mine = host.__qPick;
    if (mine && mine.from === said && Date.now() < mine.until) return mine.id;
    host.__qPick = null;
    return said;
  }

  function pick(host, id) {
    host.__qPick = {
      id: id,
      from: host.getAttribute("data-vt-chosen") || "",
      until: Date.now() + PICK_MS,
    };
    sync(host);
  }

  function pickedHandle(host) {
    var id = picked(host);
    var found = null;
    if (!id) return null;
    Array.prototype.forEach.call(host.querySelectorAll("[data-vt-handle]"), function (handle) {
      if (idOf(handle) === id) found = handle;
    });
    return found;
  }

  function sync(host) {
    forgetWhy(host);
    var id = picked(host);
    var changed = false;
    Array.prototype.forEach.call(host.querySelectorAll("[data-vt-handle]"), function (handle) {
      var on = !!id && idOf(handle) === id;
      if (on !== handle.hasAttribute("data-picked")) {
        changed = true;
        if (on) handle.setAttribute("data-picked", "");
        else handle.removeAttribute("data-picked");
      }
      var pressed = on ? "true" : "false";
      if (handle.getAttribute("aria-pressed") !== pressed) handle.setAttribute("aria-pressed", pressed);
    });
    // the chosen text shows whole while the video is paused, even as it is still appearing
    if (changed && host.isConnected) layout().repaint(host);
  }

  function send(host, id, action, at) {
    var trigger = host.querySelector("[data-vt-trigger]");
    if (!trigger) return;
    window.__qPreviewMove = { id: id, action: action, x: at ? at.x : 0, y: at ? at.y : 0 };
    trigger.click();
  }

  function choose(host, handle) {
    var id = idOf(handle);
    if (picked(host) === id) return;
    say(host, "[data-vt-why]", "");
    pick(host, id);
    send(host, id, "choose");
  }

  function release(host) {
    var handle = pickedHandle(host);
    if (!handle) return false;
    var id = idOf(handle);
    say(host, "[data-vt-why]", "");
    pick(host, "");
    send(host, id, "release");
    return true;
  }

  /* -- words ------------------------------------------------------------------------------ */

  function say(host, where, words) {
    var out = host.querySelector(where);
    if (out && out.textContent !== words) out.textContent = words;
  }

  function third(value) {
    return value < 1 / 3 ? 0 : value < 2 / 3 ? 1 : 2;
  }

  /* «Texto 1: Hoy 2x1. Arriba a la izquierda» */
  function sayWhere(host, handle, at) {
    var out = host.querySelector("[data-vt-said]");
    if (!out) return;
    var rows = [];
    try {
      rows = JSON.parse(out.getAttribute("data-words") || "[]");
    } catch (err) {
      rows = [];
    }
    var words = (rows[third(at.y)] || [])[third(at.x)] || "";
    say(host, "[data-vt-said]", (handle.getAttribute("aria-label") || "") + ". " + words);
  }

  /* Why it does not go sideways, only when that is what was tried. */
  function sayWhy(host, el, asked, laid) {
    var out = host.querySelector("[data-vt-why]");
    if (!out) return;
    var zone = window.__qVideoTextLayout.SAFE_ZONE;
    var words = "";
    if (Math.abs(asked - (laid.box.x + laid.box.w / 2)) > MAGNET + 1) {
      if (el.getAttribute("data-layout") === "band") words = out.getAttribute("data-band") || "";
      else if (laid.box.w >= WIDE * (zone[2] - zone[0])) {
        words = out.getAttribute(el.hasAttribute("data-vt-logo") ? "data-logo" : "data-wide") || "";
      }
    }
    if (words || drag) say(host, "[data-vt-why]", words);
    host.__qWhy = words ? { el: el, of: shapeOf(el) } : null;
  }

  /* What a «why it does not go sideways» is about: where, how big and what it says. */
  function shapeOf(el) {
    var b = el.__qLaid ? el.__qLaid.box : { x: 0, y: 0, w: 0, h: 0 };
    return { box: [b.x, b.y, b.w, b.h], text: el.getAttribute("data-text") };
  }

  /* 2 px of the canvas are the rounding of the position sent, not a change. */
  function sameShape(a, b) {
    return (
      a.text === b.text &&
      a.box.every(function (v, i) {
        return Math.abs(v - b.box[i]) <= 2;
      })
    );
  }

  /* Said of a thing that moved, grew or says something else since: it goes. */
  function forgetWhy(host) {
    var why = host.__qWhy;
    if (!why || drag || keys || sameShape(shapeOf(why.el), why.of)) return;
    host.__qWhy = null;
    say(host, "[data-vt-why]", "");
  }

  /* -- moving ----------------------------------------------------------------------------- */

  function round(value) {
    return Math.round(value * 1e4) / 1e4;
  }

  /* The centre the final video uses: the letters' (or the logo's), already limited. */
  function centre(el) {
    var box = el.__qLaid.box;
    var band = el.getAttribute("data-layout") === "band";
    return { x: band ? 0.5 : round((box.x + box.w / 2) / W), y: round((box.y + box.h / 2) / H) };
  }

  function clamp(value) {
    return Math.min(Math.max(value, 0), 1);
  }

  function live(host, on) {
    if (on) host.setAttribute("data-vt-live", "");
    else {
      host.removeAttribute("data-vt-live");
      host.removeAttribute("data-vt-snap");
    }
  }

  function pauseVideo(host) {
    var player = window.__qEditPreview && window.__qEditPreview.seq;
    if (player && host.getAttribute("data-edit-state") === "playing") player.pause(host);
  }

  function moveTo(d) {
    d.waiting = 0;
    if (drag !== d) return;
    var wide = d.frame.clientWidth || 1;
    var x = d.x + ((d.at.x - d.from.x) / wide) * W;
    var y = d.y + ((d.at.y - d.from.y) / wide) * W;
    if (Math.abs(x - W / 2) <= MAGNET) x = W / 2;
    if (Math.abs(y - H / 2) <= MAGNET) y = H / 2;
    layout().hold(d.el, { x: clamp(x / W), y: clamp(y / H) }, true);
    var laid = d.el.__qLaid;
    if (!laid) return cancel();
    var snaps = [];
    if (Math.abs(laid.box.x + laid.box.w / 2 - W / 2) < 1) snaps.push("x");
    if (Math.abs(laid.box.y + laid.box.h / 2 - H / 2) < 1) snaps.push("y");
    d.host.setAttribute("data-vt-snap", snaps.join(" "));
    sayWhy(d.host, d.el, x, laid);
  }

  function begin(e, host, handle) {
    var el = layout().elementOf(host, handle);
    if (!el || !el.__qLaid) return;
    flushKeys();
    var box = el.__qLaid.box;
    drag = {
      host: host,
      handle: handle,
      el: el,
      frame: host.querySelector(".q-edit-preview__frame"),
      pointer: e.pointerId,
      lift: e.pointerType === "mouse" ? LIFT_MOUSE : LIFT_TOUCH,
      from: { x: e.clientX, y: e.clientY },
      at: { x: e.clientX, y: e.clientY },
      x: box.x + box.w / 2,
      y: box.y + box.h / 2,
      before: el.__qHold,
      start: centre(el),
      moved: false,
      waiting: 0,
    };
    if (handle.setPointerCapture) {
      try {
        handle.setPointerCapture(e.pointerId);
      } catch (err) {
        /* the pointer is already gone: its `pointercancel` puts everything back */
      }
    }
  }

  function end(d) {
    drag = null;
    if (d.waiting) window.cancelAnimationFrame(d.waiting);
    live(d.host, false);
  }

  function cancel() {
    var d = drag;
    if (!d) return;
    end(d);
    if (d.moved) {
      swallow = true;
      say(d.host, "[data-vt-why]", "");
      layout().drop(d.el, d.before);
    }
  }

  function commit(host, handle, el, start, before) {
    var at = centre(el);
    if (at.x === start.x && at.y === start.y) {
      layout().drop(el, before);
      choose(host, handle);
      return;
    }
    layout().hold(el, at, false);
    pick(host, idOf(handle));
    sayWhere(host, handle, at);
    send(host, idOf(handle), "move", at);
  }

  document.addEventListener("pointerdown", function (e) {
    if (drag) {
      if (e.pointerId !== drag.pointer) cancel(); // a second finger
      return;
    }
    swallow = false;
    var handle = handleOf(e.target);
    var host = hostOf(handle);
    if (!host || !layout() || (e.button || 0) !== 0 || e.isPrimary === false) return;
    if (e.pointerType !== "mouse" && picked(host) !== idOf(handle)) return; // the page scrolls
    begin(e, host, handle);
  });

  document.addEventListener("pointermove", function (e) {
    var d = drag;
    if (!d || e.pointerId !== d.pointer) return;
    d.at = { x: e.clientX, y: e.clientY };
    if (!d.moved) {
      if (Math.hypot(d.at.x - d.from.x, d.at.y - d.from.y) < d.lift) return;
      d.moved = true;
      pauseVideo(d.host);
      live(d.host, true);
      if (picked(d.host) !== idOf(d.handle)) pick(d.host, idOf(d.handle));
    }
    if (!d.waiting) {
      d.waiting = window.requestAnimationFrame(function () {
        moveTo(d);
      });
    }
  });

  document.addEventListener("pointerup", function (e) {
    var d = drag;
    if (!d || e.pointerId !== d.pointer) return;
    if (!d.moved) return end(d); // a tap: the click chooses it
    d.at = { x: e.clientX, y: e.clientY };
    moveTo(d);
    if (drag !== d) return;
    end(d);
    swallow = true;
    commit(d.host, d.handle, d.el, d.start, d.before);
  });

  ["pointercancel", "lostpointercapture"].forEach(function (name) {
    document.addEventListener(name, function (e) {
      if (drag && e.pointerId === drag.pointer) cancel();
    });
  });
  window.addEventListener("blur", cancel);
  document.addEventListener("contextmenu", function (e) {
    if (drag && e.preventDefault) e.preventDefault(); // a long press is not a menu here
  });
  // With a selection on the page, the press would drag it natively and cancel our pointer.
  document.addEventListener("dragstart", function (e) {
    if (drag) e.preventDefault();
  });

  document.addEventListener("click", function (e) {
    var target = e.target;
    if (swallow && target && target.closest && target.closest(".q-edit-preview__frame")) {
      swallow = false;
      return;
    }
    var handle = handleOf(target);
    var host = hostOf(handle || target);
    if (!host) return;
    if (handle) {
      choose(host, handle);
      if (handle.focus) handle.focus({ preventScroll: true });
      return;
    }
    if (target.closest("button") || !target.closest(".q-edit-preview__frame")) return;
    flushKeys();
    release(host);
  });

  /* -- the keyboard ------------------------------------------------------------------------ */

  var ARROWS = {
    ArrowLeft: [-1, 0],
    ArrowRight: [1, 0],
    ArrowUp: [0, -1],
    ArrowDown: [0, 1],
  };

  function flushKeys() {
    var k = keys;
    if (!k) return;
    keys = null;
    window.clearTimeout(k.timer);
    if (k.el.__qLaid) commit(k.host, k.handle, k.el, k.start, k.before);
  }

  function nudge(host, handle, arrow, big) {
    var el = layout().elementOf(host, handle);
    if (!el || !el.__qLaid) return;
    if (keys && keys.handle !== handle) flushKeys();
    if (!keys) {
      pauseVideo(host);
      keys = { host: host, handle: handle, el: el, start: centre(el), before: el.__qHold, timer: 0 };
    }
    var step = big ? STEP_BIG : STEP;
    var from = centre(el);
    var to = { x: clamp(from.x + arrow[0] * step), y: clamp(from.y + arrow[1] * step) };
    say(host, "[data-vt-why]", "");
    layout().hold(el, to, true);
    if (el.__qLaid && arrow[0] && centre(el).x === from.x) {
      sayWhy(host, el, from.x * W + arrow[0] * 2 * MAGNET, el.__qLaid);
    }
    window.clearTimeout(keys.timer);
    keys.timer = window.setTimeout(flushKeys, KEYS_REST_MS);
  }

  document.addEventListener("keydown", function (e) {
    var handle = handleOf(e.target);
    var host = hostOf(handle || e.target);
    if (e.key === "Escape") {
      if (drag) {
        e.preventDefault();
        return cancel();
      }
      if (!host || !layout()) return;
      flushKeys();
      if (release(host)) e.preventDefault();
      return;
    }
    if (!handle || !host || !layout() || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      choose(host, handle);
      return;
    }
    if (!ARROWS[e.key]) return;
    e.preventDefault(); // the page does not scroll
    nudge(host, handle, ARROWS[e.key], e.shiftKey);
  });
  document.addEventListener("focusout", function (e) {
    if (keys && e.target === keys.handle) flushKeys();
  });

  window.__qPreviewDrag = { sync: sync };
  Array.prototype.forEach.call(document.querySelectorAll("[data-edit-seq-host]"), sync);
})();
