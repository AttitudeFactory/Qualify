/* The timeline's drag and drop (ED-10 m-25026648; Deivid 2026-11-16: «quiero un drag
   and drop para mover los componentes»), on `ui.timeline`'s blocks. The math is
   `assets/timeline-drag-core.js` (`window.__qTimelineDragCore`, tested with node).

   - A mouse lifts a block once it moves `MOUSE_LIFT_PX` while pressed; a finger or a pen
     holds still `LONG_PRESS_MS` first, so a swipe still slides the tracks (the phone's
     playhead). A quick press-release is left alone: it is the click that chooses it.
   - A video or a photo («Fotos y videos») follows the pointer and the others make room
     with its width, live; released, it settles into its slot and the screen hears
     `(id, "move", index)`. A text or an effect slides along its track; a bubble shows
     the time it would start at (½ s magnet) and the screen hears `(id, "time", start)`.
   - Near the scroller's edges the tracks scroll on their own (phone only: on a desktop
     they fit the width). Every position is measured against the canvas, so the
     scroller's own scroll never skews it.
   - A held block never leaves its track: it moves only along X, inside the row (or the
     video's length), never up or down out of it.
   - Escape, a cancelled pointer, a drop on its own place or one off the tracks
     (`.q-tl__scroller`; Deivid 2026-11-17: «puedo sacar los componentes fuera de la time
     line no quiero eso») puts everything back.
   No visible grip (D-T6): the keyboard keeps its ←/→ (`assets/timeline.js`).

   The screen hears a drop through the hidden `[data-tl-drag-trigger]` button
   (`ui.timeline._drag_trigger`), like the keys. Sent by `rx.call_script` with
   `timeline.js`; the guard keeps one set of document listeners. */
(function () {
  "use strict";
  if (window.__qTimelineDrag) return;
  window.__qTimelineDrag = true;

  var SETTLE_MS = 160; // `.q-tl__item--settle`'s transition
  var GIVE_UP_MS = 2500; // no new order came back: put everything back
  // the seconds handles show their result before the screen answers: a slow answer must not
  // make it blink back, so they wait longer, then settle from what the screen serves
  var SECS_GIVE_UP_MS = 10000;

  var drag = null;
  var swallowClick = false;

  function core() {
    return window.__qTimelineDragCore;
  }

  function isPhone(root) {
    var frame = root.querySelector(".q-tl__frame");
    return !frame || getComputedStyle(frame).getPropertyValue("--tl-mode").trim() !== "desk";
  }

  function canvasX(d, clientX) {
    var box = d.canvas.getBoundingClientRect();
    return clientX - box.left - d.canvas.clientLeft;
  }

  // Is the pointer off the tracks (`.q-tl__scroller`, else the timeline itself)? A drop
  // there changes nothing (Deivid, 2026-11-17).
  function outsideTracks(d, clientX, clientY) {
    var area = d.scroller || d.root;
    if (!area || clientX === undefined || clientY === undefined) return false;
    var box = area.getBoundingClientRect();
    return !core().insideTracks({
      x: clientX,
      y: clientY,
      left: box.left,
      right: box.right,
      top: box.top,
      bottom: box.bottom,
    });
  }

  // The liquid lens under the chosen block follows it in the same frame
  // (`window.__qTimeline.lens`, `assets/timeline.js`): never a glide of its own behind
  // a dragged, settling or shifting block. `instant`: after a re-render, in place.
  function syncLens(root, instant) {
    var t = window.__qTimeline;
    if (t && t.lens) t.lens(root, instant);
  }

  function itemsOf(lane) {
    return Array.prototype.slice.call(lane.querySelectorAll(":scope > .q-tl__item"));
  }

  function liftHint(root, on) {
    var hint = root.querySelector(":scope > .q-tl__lift");
    if (!hint) {
      hint = document.createElement("p");
      hint.className = "q-tl__lift";
      hint.setAttribute("role", "status");
      root.appendChild(hint);
    }
    hint.textContent = on ? root.getAttribute("data-tl-lift-text") || "" : "";
  }

  function arm() {
    if (!drag || drag.armed || drag.aborted) return;
    var d = drag;
    d.armed = true;
    window.clearTimeout(d.timer);
    d.canvas = d.root.querySelector(".q-tl__canvas");
    d.scroller = d.root.querySelector(".q-tl__scroller");
    d.phone = isPhone(d.root);
    d.x0 = canvasX(d, d.clientX0);
    if (d.mode === "move") {
      d.items = itemsOf(d.lane);
      d.from = d.to = d.items.indexOf(d.item);
      var origin = d.items.length ? d.items[0].getBoundingClientRect().left : 0;
      var boxes = d.items.map(function (it) {
        return it.getBoundingClientRect();
      });
      // m-25114465 (review): each block's STEP on the row, not its drawn width — blocks
      // laid over each other at their transitions would count each overlap twice
      d.widths = core().stepWidths(
        boxes.map(function (b) {
          return b.left - origin;
        }),
        boxes.map(function (b) {
          return b.width;
        })
      );
      d.left0 = boxes[d.from] ? boxes[d.from].left - origin : 0;
      // the block stays inside the row: the row's real span (the steps' sum)
      d.bound = {
        left: d.left0,
        width: boxes[d.from] ? boxes[d.from].width : 0,
        span: d.widths.reduce(function (sum, w) {
          return sum + w;
        }, 0),
      };
      d.items.forEach(function (it) {
        if (it !== d.item) it.classList.add("q-tl__item--shifting");
      });
      // m-25142725: what slides with each block — a reference whole under an AI part and
      // that part's column (`data-tl-follow` = its block id); the held one's go with the
      // pointer at once, the others' glide as their blocks do
      d.ids = d.items.map(blockId);
      d.shifts = [];
      d.followers = Array.prototype.slice
        .call(d.root.querySelectorAll(".q-tl__refs [data-tl-follow]"))
        .filter(function (el) {
          var owner = el.getAttribute("data-tl-follow");
          return !!owner && d.ids.indexOf(owner) >= 0;
        });
      d.followers.forEach(function (el) {
        if (el.getAttribute("data-tl-follow") !== d.id) el.classList.add("q-tl__item--shifting");
      });
      // m-25142725 «plegar» (Deivid 2026-11-30): with the reference group folded, the
      // held AI part's short row (as long as the part, one of the followers) rides with
      // it and its balloon says where it lands; the group never unfolds here
      d.travel = null;
      d.followers.forEach(function (el) {
        if (
          !d.travel &&
          el.getAttribute("data-tl-follow") === d.id &&
          el.classList.contains("q-tl__ref-fold-row")
        ) {
          d.travel = el;
        }
      });
      if (d.travel) {
        d.balloon = d.travel.getAttribute("data-tl-balloon") || "";
        d.secondPx = core().scaleOf({
          phone: d.phone,
          px: parseFloat(getComputedStyle(d.root).getPropertyValue("--tl-px")),
          total: parseFloat(getComputedStyle(d.root).getPropertyValue("--tl-total")) || 0,
          width: d.lane.getBoundingClientRect().width,
        });
        paintBalloon(d, 0);
      }
    } else {
      var total = parseFloat(getComputedStyle(d.root).getPropertyValue("--tl-total")) || 0;
      d.start = parseFloat(d.block.getAttribute("data-tl-start")) || 0;
      d.length = parseFloat(d.block.getAttribute("data-tl-len")) || 0;
      d.total = total;
      // a phone's fixed scale; a desktop's lane fills the width (its px per second)
      d.px = core().scaleOf({
        phone: d.phone,
        px: parseFloat(getComputedStyle(d.root).getPropertyValue("--tl-px")),
        total: total,
        width: d.lane.getBoundingClientRect().width,
      });
      d.newStart = d.start;
      d.item.setAttribute("data-tl-time", core().clock(d.start));
      // ED-04: an effect may go up or down to another row of «Efectos» (never out of
      // them); a text, a photo or a video only ever moves in X
      // m-25142725: a reference likewise, among the rows of its own kind
      var rows = core().rowKind(d.block.getAttribute("data-tl-block"));
      if (rows) {
        d.lanes = Array.prototype.slice.call(d.root.querySelectorAll(rows.lanes));
        d.laneFrom = d.laneTo = d.lanes.indexOf(d.lane);
        if (d.laneFrom < 0) d.lanes = null;
        // Deivid 2026-11-20: no «+ Pista» — one more row shows under the last one while
        // an effect is held; dropped there it opens a new row (not for the only effect
        // of the last row: that would be its own row again)
        var last = d.lanes ? d.lanes.length - 1 : -1;
        d.newLane =
          rows.newLane && !!d.lanes && !(d.laneFrom === last && itemsOf(d.lane).length < 2);
        if (d.newLane) d.root.setAttribute("data-tl-new-lane", "");
      }
      // the block stays inside the video (unknown length: no bound to keep)
      d.bound =
        total > 0
          ? { left: d.start * d.px, width: d.length * d.px, span: total * d.px }
          : null;
    }
    d.item.classList.add("q-tl__item--lifted");
    d.root.setAttribute("data-tl-dragging", d.mode);
    liftHint(d.root, true);
    syncLens(d.root);
    if (d.touch && window.navigator && window.navigator.vibrate) window.navigator.vibrate(12);
    loop();
  }

  function update() {
    var d = drag;
    if (!d || !d.armed) return;
    var dx = canvasX(d, d.clientX) - d.x0;
    if (d.bound) {
      // never out of its track: only X moves, inside the track's own range
      dx = core().clampShift({
        dx: dx,
        left: d.bound.left,
        width: d.bound.width,
        span: d.bound.span,
      });
    }
    d.dx = dx;
    d.outside = outsideTracks(d, d.clientX, d.clientY);
    if (d.outside) d.root.setAttribute("data-tl-outside", "");
    else d.root.removeAttribute("data-tl-outside");
    d.dy = laneDy(d);
    d.item.style.transform = moveOf(dx, d.dy);
    if (d.mode === "move") {
      // held outside the tracks: the others are back in place — that is the drop
      var to = d.outside ? d.from : core().dropIndex(d.widths, d.from, d.left0 + dx);
      if (to !== d.to) {
        d.to = to;
        var shifts = core().layoutShifts(d.widths, d.from, d.to);
        d.shifts = shifts;
        d.items.forEach(function (it, i) {
          if (it !== d.item) it.style.transform = shifts[i] ? "translateX(" + shifts[i] + "px)" : "";
        });
        if (d.travel) paintBalloon(d, shifts[d.from] || 0);
      }
      paintFollowers(d, d.shifts, dx);
    } else {
      var start = core().shiftedStart({
        start: d.start,
        length: d.length,
        total: d.total,
        dx: dx,
        px: d.px,
      });
      if (start !== d.newStart) {
        d.newStart = start;
        d.item.setAttribute("data-tl-time", core().clock(start));
      }
    }
    syncLens(d.root);
  }

  // ED-04: the row of «Efectos» an effect is held over, and how far down or up it shows.
  function laneDy(d) {
    if (!d.lanes) return 0;
    var tops = [];
    var bottoms = [];
    d.lanes.forEach(function (lane) {
      // a transform never moves a row's box: these are where the rows rest
      var box = lane.getBoundingClientRect();
      tops.push(box.top);
      bottoms.push(box.bottom);
    });
    if (d.newLane && tops.length) {
      // the new row under the last one: the same height, the same gap
      var gap = tops.length > 1 ? tops[1] - bottoms[0] : 4;
      var height = bottoms[0] - tops[0];
      var top = bottoms[bottoms.length - 1] + gap;
      tops.push(top);
      bottoms.push(top + height);
    }
    d.laneTo = core().laneAt({ y: d.clientY, tops: tops, bottoms: bottoms, from: d.laneFrom });
    return core().laneShift({ tops: tops, from: d.laneFrom, to: d.laneTo });
  }

  // m-25142725: a block of «Fotos y videos» moved (its id in the row's order).
  function blockId(it) {
    var block = it.querySelector("[data-tl-block]");
    return block ? block.getAttribute("data-tl-id") || "" : "";
  }

  // m-25142725: the references and columns under each block slide as far as it does —
  // the held one's by `dx`, the others' by their `shifts` (`core.followShifts`).
  function paintFollowers(d, shifts, dx) {
    if (!d.followers || !d.followers.length) return;
    var by = core().followShifts({ ids: d.ids, shifts: shifts, from: d.from, dx: dx });
    d.followers.forEach(function (el) {
      var px = by[el.getAttribute("data-tl-follow")];
      el.style.transform = px ? "translateX(" + px + "px)" : "";
    });
  }

  // m-25142725 «plegar»: «0:07 · sus referencias van con ella» over the held AI part —
  // where it lands (its slot's start), in the block's time bubble (`data-tl-time`, which
  // every clean-up already takes away).
  function paintBalloon(d, shift) {
    var text = core().travelBalloon({ template: d.balloon, left: d.left0 + shift, px: d.secondPx });
    if (text) d.item.setAttribute("data-tl-time", text);
  }

  // X alone for everything; an effect on another row also moves in Y.
  function moveOf(dx, dy) {
    return dy ? "translate(" + dx + "px, " + dy + "px)" : "translateX(" + dx + "px)";
  }

  // Near an edge of the phone's scroller the tracks scroll under the held block.
  function loop() {
    var d = drag;
    if (!d || !d.armed || d.released) return;
    if (d.phone && d.scroller && d.clientX !== undefined) {
      var box = d.scroller.getBoundingClientRect();
      // held above or below the tracks: they stay still (a drop there changes nothing)
      var level = d.clientY >= box.top && d.clientY <= box.bottom;
      var step = level
        ? core().autoScrollStep({ x: d.clientX, left: box.left, right: box.right })
        : 0;
      if (step) {
        var max = d.scroller.scrollWidth - d.scroller.clientWidth;
        var next = core().clampScroll(d.scroller.scrollLeft, step, max);
        if (next !== d.scroller.scrollLeft) {
          d.scroller.scrollLeft = next;
          update();
        }
      }
    }
    d.raf = window.requestAnimationFrame(loop);
  }

  // ED-04: what a drag leaves on the page goes with it — the blocks it lifted wherever
  // they are now (React may have reused or moved them: a «0:01,5» bubble was left on a
  // row after a drop, Deivid 2026-11-20) and the new row's room.
  function strays(d) {
    // a drag that began since (`drag`, not this one) keeps its own blocks and its row
    var active = drag && drag !== d ? drag : null;
    function held(it) {
      return (
        !!active &&
        (it === active.item ||
          (active.items || []).indexOf(it) >= 0 ||
          (active.followers || []).indexOf(it) >= 0)
      );
    }
    // m-25142725: the references and columns that slid with the blocks go back with them
    var all = (d.items || [d.item]).concat(d.followers || []).filter(function (it) {
      return !held(it);
    });
    Array.prototype.forEach.call(
      d.root.querySelectorAll(
        ".q-tl__item[data-tl-time], .q-tl__item--lifted, .q-tl__item--settle"
      ),
      function (it) {
        if (all.indexOf(it) < 0 && !held(it)) all.push(it);
      }
    );
    if (!active) d.root.removeAttribute("data-tl-new-lane");
    return all;
  }

  function clearTransforms(d) {
    strays(d).forEach(function (it) {
      it.classList.remove(
        "q-tl__item--lifted",
        "q-tl__item--shifting",
        "q-tl__item--settle",
        "q-tl__item--return"
      );
      it.style.transform = "";
      it.removeAttribute("data-tl-time");
    });
    if (!drag || drag === d) {
      // an older drag cleaning up late never strips a newer one's root state
      d.root.removeAttribute("data-tl-dragging");
      d.root.removeAttribute("data-tl-outside");
      liftHint(d.root, false);
    }
    syncLens(d.root, true);
  }

  function putBack(d) {
    var all = strays(d);
    all.forEach(function (it) {
      it.classList.add("q-tl__item--return");
      it.style.transform = "";
    });
    d.item.removeAttribute("data-tl-time");
    if (!drag || drag === d) {
      // an older drag cleaning up late never strips a newer one's root state
      d.root.removeAttribute("data-tl-dragging");
      d.root.removeAttribute("data-tl-outside");
      liftHint(d.root, false);
    }
    syncLens(d.root);
    window.setTimeout(function () {
      all.forEach(function (it) {
        it.classList.remove(
          "q-tl__item--return",
          "q-tl__item--lifted",
          "q-tl__item--shifting",
          "q-tl__item--settle"
        );
      });
    }, SETTLE_MS + 60);
  }

  // The screen re-renders the track (new order or new start): every transform goes
  // before that frame is painted (a MutationObserver runs before the paint).
  function clearOnRender(d) {
    var done = false;
    var observer = new MutationObserver(function (records) {
      if (done) return;
      // the lens's own moves are not the screen's answer
      var answer = records.some(function (r) {
        var t = r.target && r.target.nodeType === 1 ? r.target : r.target.parentElement;
        return !(t && t.closest && t.closest(".q-glass-blob"));
      });
      if (!answer) return;
      done = true;
      observer.disconnect();
      clearTransforms(d);
      remarkJoins(d.root);
    });
    // ED-04: an effect may land on another row, or be refused (the live line says
    // why): every row of «Efectos» and the live line are the screen's answer too
    // m-25142725: and the reference tracks, whose blocks and columns slid with the parts —
    // the first change of either clears both in the same frame
    var refs = d.followers && d.followers.length ? d.root.querySelector(".q-tl__refs") : null;
    var watched = [d.lane].concat(d.lanes || []);
    if (refs) watched.push(refs);
    watched.forEach(function (lane) {
      observer.observe(lane, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: ["style", "data-tl-id", "data-tl-start"],
      });
    });
    var status = d.mode === "move" ? null : d.root.querySelector(".q-tl__status");
    if (status) observer.observe(status, { childList: true, characterData: true, subtree: true });
    window.setTimeout(function () {
      if (done) return;
      done = true;
      observer.disconnect();
      putBack(d);
    }, GIVE_UP_MS);
  }

  function report(root, id, what, value) {
    var trigger = root.querySelector("[data-tl-drag-trigger]");
    if (!trigger) return;
    window.__qTimelineDrop = { id: id, what: what, value: value };
    trigger.click();
  }

  document.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (drag) return; // a drop still settling
    var block = e.target && e.target.closest ? e.target.closest("[data-tl-block]") : null;
    var root = block ? block.closest("[data-q-timeline]") : null;
    if (!root || root.hasAttribute("data-tl-no-drag")) return;
    var kind = block.getAttribute("data-tl-block");
    var item = block.closest(".q-tl__item");
    var lane = item ? item.parentElement : null;
    if (!item || !lane) return;
    // m-25205615 (PR 2, T10): the centre of a created part that is chosen slides what it plays
    if (kind === "ai" && slideStart(e, block, root, item)) return;
    // ED-07 (m-25026638): a «parte con IA» («ai») moves as a photo or a video
    var mode = core().dragMode(kind);
    if (mode === "move" && itemsOf(lane).length < 2) return; // nothing to swap with
    var touch = e.pointerType !== "mouse";
    drag = {
      root: root,
      block: block,
      item: item,
      lane: lane,
      mode: mode,
      id: block.getAttribute("data-tl-id") || "",
      pointer: e.pointerId,
      touch: touch,
      clientX0: e.clientX,
      clientY0: e.clientY,
      clientX: e.clientX,
      clientY: e.clientY,
      t0: Date.now(),
      armed: false,
      aborted: false,
      released: false,
      timer: touch ? window.setTimeout(arm, core().LONG_PRESS_MS) : null,
    };
  });

  document.addEventListener(
    "pointermove",
    function (e) {
      var d = drag;
      if (!d || e.pointerId !== d.pointer || d.aborted || d.released) return;
      d.clientX = e.clientX;
      d.clientY = e.clientY;
      if (!d.armed) {
        var verdict = core().liftDecision({
          touch: d.touch,
          dist: Math.hypot(e.clientX - d.clientX0, e.clientY - d.clientY0),
          elapsed: Date.now() - d.t0,
        });
        if (verdict === "cancel") {
          window.clearTimeout(d.timer);
          drag = null;
          return;
        }
        if (verdict !== "lift") return;
        arm();
      }
      e.preventDefault();
      update();
    },
    { passive: false }
  );

  // A lifted block: the finger drags it, never the page nor the tracks.
  document.addEventListener(
    "touchmove",
    function (e) {
      if (drag && drag.armed) e.preventDefault();
    },
    { passive: false }
  );

  // A long press on a block opens no menu and selects no text.
  document.addEventListener("contextmenu", function (e) {
    var held = "[data-q-timeline] [data-tl-block], [data-q-timeline] [data-tl-handle]";
    if (e.target && e.target.closest && e.target.closest(held)) {
      e.preventDefault();
    }
  });

  // A drag ends on a pointerup; the click that may follow does not choose the block.
  document.addEventListener(
    "click",
    function (e) {
      if (!swallowClick) return;
      swallowClick = false;
      e.preventDefault();
      e.stopPropagation();
    },
    true
  );

  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !drag || !drag.armed || drag.released) return;
    e.preventDefault();
    var d = drag;
    drag = null;
    window.cancelAnimationFrame(d.raf);
    putBack(d);
  });

  function release(e) {
    var d = drag;
    if (!d || e.pointerId !== d.pointer || d.released) return;
    window.clearTimeout(d.timer);
    if (!d.armed) {
      drag = null; // a plain click: React's own `on_click` chooses the block
      return;
    }
    d.released = true;
    window.cancelAnimationFrame(d.raf);
    swallowClick = true;
    window.setTimeout(function () {
      swallowClick = false;
    }, 0);
    var same =
      d.mode === "move"
        ? d.to === d.from
        : Math.abs(d.newStart - d.start) < core().STEP / 2 && d.laneTo === d.laneFrom;
    // dropped off the tracks: it goes back to its place and nothing changes
    var verdict = core().dropVerdict({
      cancelled: e.type === "pointercancel",
      outside: outsideTracks(d, e.clientX, e.clientY),
      same: same,
    });
    if (verdict === "back") {
      drag = null;
      putBack(d);
      return;
    }
    d.item.classList.add("q-tl__item--settle");
    if (d.mode === "move") {
      var shifts = core().layoutShifts(d.widths, d.from, d.to);
      d.item.style.transform = "translateX(" + shifts[d.from] + "px)";
      // m-25142725: the held one's references settle into its slot with it
      (d.followers || []).forEach(function (el) {
        if (el.getAttribute("data-tl-follow") === d.id) el.classList.add("q-tl__item--settle");
      });
      paintFollowers(d, shifts, shifts[d.from]);
    } else {
      d.item.style.transform = moveOf((d.newStart - d.start) * d.px, d.dy || 0);
    }
    syncLens(d.root);
    window.setTimeout(function () {
      drag = null;
      clearOnRender(d);
      if (d.mode === "move") report(d.root, d.id, "move", d.to);
      // «time@N»: an effect dropped on another row (the screen keeps it there only if
      // it fits in time; else it comes back and the panel says why)
      else report(d.root, d.id, core().timeWhat({ from: d.laneFrom, to: d.laneTo }), d.newStart);
    }, SETTLE_MS);
  }

  document.addEventListener("pointerup", release);
  document.addEventListener("pointercancel", release);

  /* ── m-25205615 (D9, PR 2; T10, P4 = B): sliding what a created part plays ───────────────
     With the part created AND chosen, on a desktop with a mouse, dragging the CENTRE of its
     block slides the stretch it plays — start and end together, in half seconds, inside what
     was made, its length unchanged (nothing after it moves, nothing is charged). The capsule
     (the mode, `.q-tl__mode`) stays the part's grip: it moves the part as always. On a phone
     the stretch is slid from the panel only (T12): nothing here. The block's own `data-tl-slide`
     holds the stretch (`start`, `end`, `made`, `step`); the live bubble is the block's. A plain
     click (no move) still chooses or lets go. Released, the screen hears `(id, "slide",
     newStart)` — ONE event; nothing is read per step: the numbers were taken at the grab. */
  var slide = null;

  function slideStart(e, block, root, item) {
    if (e.pointerType !== "mouse" || trim || slide) return false;
    if (block.getAttribute("aria-pressed") !== "true") return false;
    var data = parseSecs(block.getAttribute("data-tl-slide"));
    if (!data || !(data.made > 0)) return false;
    if (e.target && e.target.closest && e.target.closest(".q-tl__mode")) return false;
    if (isPhone(root)) return false;
    var lane = item.parentElement;
    slide = {
      root: root,
      item: item,
      data: data,
      id: block.getAttribute("data-tl-id") || "",
      pointer: e.pointerId,
      x0: e.clientX,
      armed: false,
      last: { start: data.start, end: data.end },
      words: parseSecs(root.getAttribute("data-tl-secs-words")) || {},
      px: core().scaleOf({
        phone: false,
        px: parseFloat(getComputedStyle(root).getPropertyValue("--tl-px")),
        total: parseFloat(getComputedStyle(root).getPropertyValue("--tl-total")) || 0,
        width: lane.getBoundingClientRect().width,
      }),
    };
    return true;
  }

  document.addEventListener(
    "pointermove",
    function (e) {
      var s = slide;
      if (!s || e.pointerId !== s.pointer) return;
      var dx = e.clientX - s.x0;
      if (!s.armed) {
        if (Math.abs(dx) < core().MOUSE_LIFT_PX) return;
        s.armed = true;
        s.item.classList.add("q-tl__item--sliding");
      }
      e.preventDefault();
      var got = core().slideValue({
        start: s.data.start,
        end: s.data.end,
        made: s.data.made,
        dx: dx,
        px: s.px,
        step: s.data.step,
      });
      if (got.start === s.last.start && s.item.hasAttribute("data-tl-time")) return;
      s.last = got;
      s.item.setAttribute(
        "data-tl-time",
        String(s.words.slide || "Mueve qué tramo se usa · {desde} a {hasta}")
          .replace("{desde}", core().clockExact(got.start))
          .replace("{hasta}", core().clockExact(got.end))
      );
    },
    { passive: false }
  );

  function slideClear(s) {
    s.item.removeAttribute("data-tl-time");
    s.item.classList.remove("q-tl__item--sliding");
  }

  var slideGivenUp = null; // the pointer of a slide Escape gave up, still down

  function slideEnd(e) {
    var s = slide;
    if (!s && slideGivenUp !== null && e.pointerId === slideGivenUp) {
      slideGivenUp = null;
      swallowClick = true;
      window.setTimeout(function () {
        swallowClick = false;
      }, 0);
      return;
    }
    if (!s || e.pointerId !== s.pointer) return;
    slide = null;
    slideClear(s);
    if (!s.armed) return; // a plain click: React's own `on_click` chooses or lets go
    swallowClick = true;
    window.setTimeout(function () {
      swallowClick = false;
    }, 0);
    if (e.type === "pointercancel" || s.last.start === s.data.start) return;
    report(s.root, s.id, "slide", s.last.start);
  }

  document.addEventListener("pointerup", slideEnd, true);
  document.addEventListener("pointercancel", slideEnd, true);
  document.addEventListener(
    "keydown",
    function (e) {
      if (e.key !== "Escape" || !slide || !slide.armed) return;
      e.preventDefault();
      e.stopPropagation();
      var s = slide;
      slide = null;
      slideClear(s);
      // the pointer is still down: when it is released (`slideEnd`) its click must not
      // choose or let go of the block, as after a slide
      slideGivenUp = s.pointer;
    },
    true
  );

  /* ── ED-03 (m-25026623): the trim handles ────────────────────────────────────────────
     A handle (`[data-tl-handle]`, outside the chosen block) is taken AT ONCE by a finger
     or a mouse — no long press: it is its own control, never the block's move, and its
     `touch-action: none` keeps the tracks from scrolling under it. While it moves:
     its value follows the pointer on the two magnets (`core.trimValue`: ½ s of the video,
     or ¼ s to the playhead and the other blocks' edges), inside its `aria-valuemin`/
     `-max`; a bubble says the time; a box over the block shows what is kept; the
     preview shows that frame (`__qEditPreview.seq.showSource`, or the final video's
     time for a text or effect). Near the phone's edges the tracks scroll on their own.
     Released, the screen hears `(id, "start"|"end", value)` and, once the new sequence
     is in, the preview plays the block from its start. Escape or a cancelled pointer
     puts it back.

     m-25205615 (D9, «antes de crear»): the two handles of an AI part not created yet
     (`data-tl-secs`, its joins' frames) change its WHOLE seconds — 1 s a step, 1 to 10 and
     what the video's 60 s leave; the part does not move, what comes after slides, and the
     joins show as they would be while the handle moves. Their words come from the screen
     (`data-tl-secs-words`). The keyboard: ←/→/↑/↓ ±1 s, Home/End to the bounds, Escape
     gives back what it had when the keys began; the joins are judged when the focus
     leaves the handle (`secsKeys`). */
  var trim = null;

  function previewOf(root) {
    var box = root.closest("[data-edit-sync]");
    return box ? box.querySelector("[data-edit-seq-host]") : null;
  }

  function seqApi() {
    var p = window.__qEditPreview;
    return p && p.seq ? p.seq : null;
  }

  // The playhead and every other block's edges, in seconds of the track: the ¼ s magnet.
  function magnetTargets(root, item) {
    var out = [];
    var scrub = root.querySelector(".q-tl__scrub");
    if (scrub) out.push(parseFloat(scrub.value) || 0);
    var blocks = root.querySelectorAll("[data-tl-block]");
    for (var i = 0; i < blocks.length; i++) {
      if (blocks[i].closest(".q-tl__item") === item) continue;
      var start = parseFloat(blocks[i].getAttribute("data-tl-start")) || 0;
      var len = parseFloat(blocks[i].getAttribute("data-tl-len")) || 0;
      out.push(start, start + len);
    }
    return out;
  }

  function trimBox(t) {
    var box = t.item.querySelector(":scope > .q-tl__trim");
    if (!box) {
      box = document.createElement("div");
      box.className = "q-tl__trim";
      box.setAttribute("aria-hidden", "true");
      t.item.appendChild(box);
    }
    return box;
  }

  // What the handle at `value` keeps of the block, drawn over it (px from its left).
  function paintTrim(t) {
    var start = t.edge === "start" ? t.value : t.from;
    var end = t.edge === "start" ? t.end : t.value;
    var left = ((start - t.from) / t.speed) * t.px;
    var width = Math.max(((end - start) / t.speed) * t.px, 0);
    var shift = ((t.value - t.value0) / t.speed) * t.px;
    // ED-14 option B («Crece sin verse», Deivid 2026-11-24): the handle and the box (the
    // silhouette) wait at the edge — of what is seen AND of the track itself, never in
    // the room the desktop leaves beside it — while the value goes on (`core.trimDrawing`)
    var edges = drawEdges(t);
    var drawn = core().trimDrawing({
      shift: shift,
      edge: t.edge,
      boxLeft: left,
      boxWidth: width,
      handleLeft: t.handleLeft,
      handleWidth: t.handleWidth,
      blockEdge: t.edge === "start" ? t.blockStart : t.blockEnd,
      limitLeft: canvasX(t, edges.left),
      limitRight: canvasX(t, edges.right),
    });
    var box = trimBox(t);
    box.style.left = drawn.boxLeft + "px";
    box.style.width = drawn.boxWidth + "px";
    t.handle.style.transform = "translateX(" + drawn.handle + "px)";
    if (t.photo) {
      // ED-14: a photo's handle says how long it shows — «Se ve 2,5 s» — in the words of
      // its own `aria-valuetext` (`timeline_vm.media_blocks`), only the number changes
      var secs = String(t.value).replace(".", ",");
      var number = /[\d.,]+(?=\s*s$)/;
      var text = number.test(t.photoWords) ? t.photoWords.replace(number, secs) : secs + " s";
      t.handle.setAttribute("data-tl-time", text);
    } else {
      // «Desde 0:06» / «Hasta 0:09» (the handle's own word), to the hundredth
      var word = t.handle.getAttribute("data-tl-word") || "";
      t.handle.setAttribute(
        "data-tl-time",
        (word ? word + " " : "") + core().clockExact(t.value)
      );
    }
    placeBubble(t);
  }

  // ED-14 (Deivid 2026-11-24): what is seen of the tracks — the scroller's box inside the
  // screen — in viewport px.
  function viewBox(t) {
    var area = t.scroller || t.root;
    var box = area.getBoundingClientRect();
    var screen = document.documentElement.clientWidth || window.innerWidth || box.right;
    return { left: Math.max(box.left, 0), right: Math.min(box.right, screen) };
  }

  // …and the track itself (its lane: from its first second to its last), in viewport px:
  // a drag draws nothing past either (`core.dragEdges`).
  function drawEdges(t) {
    var view = viewBox(t);
    var lane = t.lane ? t.lane.getBoundingClientRect() : view;
    return core().dragEdges({
      viewLeft: view.left,
      viewRight: view.right,
      trackLeft: lane.left,
      trackRight: lane.right,
    });
  }

  // The bubble over the handle moves sideways to stay on screen (`core.bubbleShift`),
  // also at 375 px. Its width is the `::after`'s own; an estimate when the browser does
  // not say it.
  function placeBubble(t) {
    var handleBox = t.handle.getBoundingClientRect();
    var label = t.handle.getAttribute("data-tl-time") || "";
    // the bubble's width is read once per text (the style read forces a layout)
    t.afterW = t.afterW || {};
    var width = t.afterW[label];
    if (width === undefined) {
      width = parseFloat(getComputedStyle(t.handle, "::after").width);
      t.afterW[label] = width;
    }
    if (!isFinite(width) || width <= 0) width = label.length * 7.5 + 12;
    // inside the timeline's tracks (not only the screen): away from the clock and the
    // playhead above the desktop's end
    var view = drawEdges(t);
    var shift = core().bubbleShift({
      center: handleBox.left + handleBox.width / 2,
      width: width,
      viewLeft: view.left,
      viewRight: view.right,
      margin: 4,
    });
    t.handle.style.setProperty("--tl-bubble-x", shift + "px");
  }

  // The preview shows the handle's frame: a video's own second, a photo's end on the
  // final video (ED-14: `at + value`, kept inside the photo as it plays now, so the
  // preview shows the photo and never the next block), or a text's or effect's moment
  // of the final video.
  function showTrimFrame(t) {
    var api = seqApi();
    var host = previewOf(t.root);
    if (!api || !host) return;
    if (t.video && api.showSource) {
      api.showSource(host, t.index, t.value);
    } else if (api.goTo) {
      if (api.pause) api.pause(host, true);
      var to = t.value;
      // a photo and an AI part not created yet: a frame inside the block, never the next one
      if (t.photo || t.secs) to = t.at + Math.max(Math.min(t.value, t.value0) - 0.05, 0);
      api.goTo(host, to, true);
    }
  }

  // m-25205615: what an AI part's seconds handle draws while it moves — the box with the
  // new length, the bubble (its words from the screen), what comes after slid by the
  // difference and the joins as they would be.
  function secsJoins(t) {
    var kept = core().joinsKept({
      before: t.secs.before,
      after: t.secs.after,
      length: t.value,
      fps: t.secs.fps,
      free: t.secs.free,
      side: t.edge,
    });
    var next = t.later[0] || null;
    if (kept.cut.indexOf("before") >= 0) t.item.setAttribute("data-tl-join-cut", "1");
    else t.item.removeAttribute("data-tl-join-cut");
    if (next) {
      if (kept.cut.indexOf("after") >= 0) next.setAttribute("data-tl-join-cut", "1");
      else next.removeAttribute("data-tl-join-cut");
    }
  }

  /* PR #944, round 9 (Deivid's 3140: the frame past its block, parts after it off the track):
     the live value goes through the SAME layer as a release (`secsLive` → `secsPaint`), so the
     block, the parts after it, their rows, the ruler, the clock and the total are all drawn
     in seconds over the new total — on a desktop the scale itself follows it. Nothing here is
     in px of a scale taken when the handle was grabbed: the frame is the block's own box
     (`left: 0; width: 100%` of it), the handles ride the block's edges, and the dots read the
     block's width as it is drawn now. */
  function paintSecs(t) {
    secsLive(t);
    var box = trimBox(t);
    box.style.left = "0px";
    box.style.width = "100%";
    t.handle.setAttribute(
      "data-tl-time",
      core().secondsBalloon({
        value: t.value,
        start: t.start - (t.gain || 0),
        hit: t.hit,
        words: t.words,
        why: t.mode === "edge" ? (t.hit === "prev-min" ? t.secs.edge.whyMin : t.secs.edge.whyMax) : "",
        // a part already created (its trim): «Usas 2,5 s de 4 s», and where what was made ends
        made: t.madeAll,
        edge: t.edge,
      })
    );
    secsJoins(t);
    bubbleSoon(t);
  }

  // The bubble is placed once the step's writes are in, in the frame itself: it measures the
  // handle (a layout the frame needs anyway) and then writes its one number — a step never
  // reads after it wrote.
  function bubbleSoon(t) {
    if (t.bubbleQueued) return;
    t.bubbleQueued = true;
    window.requestAnimationFrame(function () {
      t.bubbleQueued = false;
      if (t.handle.isConnected !== false && t.handle.hasAttribute("data-tl-time")) placeBubble(t);
    });
  }

  function secsUpdate(t) {
    // Round 10: the drag is measured in the VIEWPORT (the pointer's move since the grab) plus
    // what the auto-scroll itself scrolled (`t.auto`) — never against the canvas' box: the
    // live total resizes the canvas and the browser takes `scrollLeft` down with it, which
    // would move a canvas-based reading with the finger standing still.
    var dx = t.clientX - t.clientX0 + (t.auto || 0);
    var next;
    if (t.mode === "edge") {
      // D9 P1 = B: dragged to the left the part asks for more seconds, from the block before
      next = core().secondsEdge({
        value: t.value0,
        want: Math.round(t.value0 - dx / t.px),
        prevLose: t.secs.edge.lose,
        prevGain: t.secs.edge.gain,
      });
    } else {
      next = core().secondsValue({
        value: t.value0,
        dx: dx,
        px: t.px,
        edge: t.edge,
        min: t.min,
        max: t.max,
        step: t.step,
        cap: t.cap, // an avatar's handle reaches 30 s; a part's, 10
        made: t.made,
      });
    }
    if (t.painted && next.value === t.value && next.hit === t.hit) return;
    t.value = next.value;
    t.hit = next.hit;
    if (t.mode === "edge") {
      t.gain = next.gain;
      t.prev = { id: t.secs.edge.id, value: t.secs.edge.len - next.gain };
    }
    t.painted = true;
    paintSecs(t);
    showTrimFrame(t);
  }

  /* Round 10: while a seconds handle is held the screen may draw nodes again (an answer to
     another part, a new render): the marks of the live layer would stay on nodes that left
     the page until the next move. A cheap observer on the timeline's tree — it acts only when
     a node the layer drew on, or the held part's own, is no longer on the page — asks for one
     repaint on the next frame (the nodes found by their ids again, as `secsPaint` always does). */
  function secsWatchNodes(t) {
    if (!window.MutationObserver) return;
    var queued = false;
    t.nodes = new MutationObserver(function () {
      if (trim !== t || queued) return;
      var layer = null;
      optimistic.forEach(function (l) {
        if (l.root === t.root) layer = l;
      });
      var alive =
        t.item.isConnected !== false &&
        t.handle.isConnected !== false &&
        (!layer ||
          layer.drawn.every(function (el) {
            return el.isConnected !== false;
          }));
      if (alive) return;
      queued = true;
      window.requestAnimationFrame(function () {
        queued = false;
        if (trim !== t || !secsRebind(t)) return;
        optimistic.forEach(function (l) {
          if (l.root === t.root) l.cache = null; // a node the layer drew on was replaced
        });
        paintSecs(t);
      });
    });
    t.nodes.observe(t.root, { childList: true, subtree: true });
  }

  // the held part's item and handle, found again by id when the screen replaced them
  function secsRebind(t) {
    if (!t.root.isConnected) return false;
    if (t.item.isConnected === false || t.handle.isConnected === false) {
      var h = t.root.querySelector(
        '[data-tl-handle="' + t.edge + '"][data-tl-id="' + t.id + '"]'
      );
      var it = h ? h.closest(".q-tl__item") : null;
      if (!h || !it) return false;
      optimistic.forEach(function (l) {
        if (l.root === t.root) l.cache = null; // nodes were replaced: read again
      });
      t.handle = h;
      t.item = it;
      it.classList.add("q-tl__item--trimming");
      t.later = secsNeighbours(t.root, it, it.parentElement, t.id).later;
    }
    return true;
  }

  function trimUpdate() {
    var t = trim;
    if (!t) return;
    if (t.secs) {
      secsUpdate(t);
      return;
    }
    var dx = canvasX(t, t.clientX) - t.x0;
    // the value follows the pointer inside the handle's own bounds only (5 s, the
    // video's material, the video): past the edge of what is seen it keeps going while
    // the handle waits there (ED-14 option B, `paintTrim` / `core.pinShift`)
    var next = core().trimValue({
      value: t.value0,
      dx: dx,
      px: t.px,
      speed: t.speed,
      at: t.at,
      from: t.from,
      targets: t.targets,
      min: t.min,
      max: t.max,
    }).value;
    if (t.photo) {
      // ED-14: a photo's seconds sit on the ½ s magnet only (the screen keeps them so)
      next = core().stepValue(next, t.min, t.max);
    }
    if (next === t.value && t.painted) return;
    t.value = next;
    t.painted = true;
    paintTrim(t);
    showTrimFrame(t);
  }

  // The auto-scroll's step for where the pointer is, from the scroller's box taken when the
  // handle was grabbed (0 = the pointer is not near an edge: nothing to scroll).
  function trimStep(t) {
    if (!t.zone) return 0;
    return core().autoScrollStep({ x: t.clientX, left: t.zone.left, right: t.zone.right });
  }

  // The loop runs ONLY while the pointer is in the auto-scroll zone (Deivid's 3140: a frame
  // loop ran for the whole drag and cost 120 ms a frame on a desktop). A move into the zone
  // wakes it; out of the zone it ends by itself.
  function trimWake(t) {
    if (!t.phone || !t.scroller || t.raf || !trimStep(t)) return;
    t.raf = window.requestAnimationFrame(trimLoop);
  }

  function trimLoop() {
    var t = trim;
    if (!t || !t.phone || !t.scroller) return;
    t.raf = 0;
    var step = trimStep(t);
    if (step) {
      // ED-14: as far as the tracks went when the handle was taken — the box it draws
      // never widens them, so the drag never pushes the timeline out of view
      // an AI part's seconds change the canvas' width while it is held: the limit is the
      // width it has now (round 10), and what this loop scrolls counts for the drag (`auto`)
      var max = t.secs ? t.scroller.scrollWidth - t.scroller.clientWidth : t.maxScroll;
      var next = core().clampScroll(t.scroller.scrollLeft, step, max);
      if (next !== t.scroller.scrollLeft) {
        if (t.secs) t.auto = (t.auto || 0) + (next - t.scroller.scrollLeft);
        t.scroller.scrollLeft = next;
        trimUpdate();
      }
      t.raf = window.requestAnimationFrame(trimLoop);
    }
  }

  function trimClear(t) {
    window.cancelAnimationFrame(t.raf);
    var box = t.item.querySelector(":scope > .q-tl__trim");
    if (box) box.remove();
    if (t.nodes) t.nodes.disconnect();
    if (t.secs) {
      // m-25205615: the joins' preview goes with it; the live layer too unless
      // the drop took it over (`secsOptimistic`)
      t.later.forEach(function (el) {
        // released: the cuts stay (the screen's answer takes them over) until it comes
        if (!t.keepCuts) el.removeAttribute("data-tl-join-cut");
      });
      if (!t.keepCuts) {
        t.item.removeAttribute("data-tl-join-cut");
        secsLiveEnd(t);
        // a grab that never painted (a click) leaves no empty layer, and nothing read
        optimistic = optimistic.filter(function (l) {
          return l.root !== t.root || l.parts.length > 0 || l.drawn.length > 0;
        });
      }
      t.root.removeAttribute("data-tl-secs-trim");
    }
    t.handle.style.transform = "";
    t.handle.style.removeProperty("--tl-bubble-x");
    t.handle.removeAttribute("data-tl-time");
    t.item.classList.remove("q-tl__item--trimming");
    t.root.removeAttribute("data-tl-trimming");
  }

  // Once the screen's new sequence is in, the preview plays the block from its start.
  function playWhenReady(host, raw, from, tries) {
    var api = seqApi();
    if (!api || !host || !host.isConnected) return;
    if ((host.getAttribute("data-edit-seq") || "") !== raw) {
      if (api.playFrom) api.playFrom(host, from);
      return;
    }
    if (tries > 0) {
      window.requestAnimationFrame(function () {
        playWhenReady(host, raw, from, tries - 1);
      });
    }
  }

  document.addEventListener(
    "pointerdown",
    function (e) {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      if (trim || drag) return;
      var handle = e.target && e.target.closest ? e.target.closest("[data-tl-handle]") : null;
      var root = handle ? handle.closest("[data-q-timeline]") : null;
      if (!root || root.hasAttribute("data-tl-no-drag")) return;
      var item = handle.closest(".q-tl__item");
      var block = item ? item.querySelector("[data-tl-block]") : null;
      if (!item || !block) return;
      e.preventDefault(); // no text selection, no page scroll: the handle moves
      handle.focus({ preventScroll: true });
      var edge = handle.getAttribute("data-tl-handle");
      // D9 P1 = B: a start handle the block before does not let move (a part already
      // created, an avatar, a video not measured…) takes no drag; it says why
      if (handle.getAttribute("aria-disabled") === "true") {
        secsRefuse(handle);
        return;
      }
      var kind = block.getAttribute("data-tl-block");
      var phone = isPhone(root);
      var total = parseFloat(getComputedStyle(root).getPropertyValue("--tl-total")) || 0;
      var lane = item.parentElement;
      var value0 = handleNum(handle, "now") || 0;
      var other = item.querySelector(
        '[data-tl-handle="' + (edge === "start" ? "end" : "start") + '"]'
      );
      var t = {
        root: root,
        item: item,
        handle: handle,
        edge: edge,
        id: handle.getAttribute("data-tl-id") || "",
        video: kind === "video",
        photo: kind === "photo",
        photoWords: handle.getAttribute("aria-valuetext") || "",
        index: Array.prototype.indexOf.call(lane.querySelectorAll(":scope > .q-tl__item"), item),
        pointer: e.pointerId,
        canvas: root.querySelector(".q-tl__canvas"),
        scroller: root.querySelector(".q-tl__scroller"),
        phone: phone,
        px: core().scaleOf({
          phone: phone,
          px: parseFloat(getComputedStyle(root).getPropertyValue("--tl-px")),
          total: total,
          width: lane.getBoundingClientRect().width,
        }),
        speed: parseFloat(handle.getAttribute("data-tl-speed")) || 1,
        at: parseFloat(handle.getAttribute("data-tl-at")) || 0,
        from: parseFloat(handle.getAttribute("data-tl-from")) || 0,
        end:
          edge === "start" && other
            ? handleNum(other, "now") || 0
            : value0,
        value0: value0,
        value: value0,
        min: handleNum(handle, "min"),
        max: handleNum(handle, "max"),
        clientX: e.clientX,
        clientX0: e.clientX,
        auto: 0,
        painted: false,
      };
      if (!isFinite(t.min)) t.min = undefined;
      if (!isFinite(t.max)) t.max = undefined;
      t.lane = lane;
      if (phone && t.scroller) {
        var zone = t.scroller.getBoundingClientRect();
        t.zone = { left: zone.left, right: zone.right };
      }
      var secs = parseSecs(handle.getAttribute("data-tl-secs"));
      if (!secs) {
        t.x0 = canvasX(t, e.clientX);
        // ED-14: where the handle is now (canvas px) and how far the tracks scroll, for the
        // drag's stop at what is seen of the timeline (`core.viewBounds`)
        var handleBox = handle.getBoundingClientRect();
        t.handleLeft = canvasX(t, handleBox.left);
        t.handleWidth = handleBox.width;
        // the block's edges at rest and its track (lane): where the silhouette may reach
        var itemBox = item.getBoundingClientRect();
        t.blockStart = canvasX(t, itemBox.left);
        t.blockEnd = canvasX(t, itemBox.right);
        t.maxScroll = t.scroller ? t.scroller.scrollWidth - t.scroller.clientWidth : 0;
        t.targets = magnetTargets(root, item);
      }
      // (an AI part's seconds handle draws from the layer's own numbers, never from these
      // boxes: none of them is read at the grab — Deivid's 3140: 140 ms on `pointerdown`)
      if (secs) {
        // m-25205615: an AI part not created yet — whole seconds, the part stays put
        if (keyed) keysFlush(keyed);
        if (keyed && keyed.watch) keyed.watch.disconnect();
        keyed = null;
        t.secs = secs;
        // PR 2: a part already created — its bars trim it in half seconds, inside what was made
        // (`secs.made`: the longest each bar reaches there, and what was made in all)
        t.step = secs.step > 0 ? secs.step : 1;
        t.cap = secs.cap > 0 ? secs.cap : undefined;
        t.made = secs.made ? secs.made[edge] : undefined;
        t.madeAll = secs.made ? secs.made.all : undefined;
        t.words = parseSecs(root.getAttribute("data-tl-secs-words")) || {};
        // an avatar's own words (its bubble, its 30 s) come with the handle itself
        if (secs.words) t.words = secs.words;
        t.start = parseFloat(block.getAttribute("data-tl-start")) || 0;
        t.hit = "";
        // D9 P1 = B: the START handle moves the border with the block before it (`edge`:
        // that block's id, seconds and limits); the first block's keeps the seconds-only way
        t.mode = edge === "start" && secs.edge ? "edge" : "";
        var near = secsNeighbours(root, item, lane, t.id);
        t.later = near.later;
        // Everything the drag reads of the screen is read NOW, once, before the first write
        // (the marks, the class, the attribute below): the steps then only write.
        var primed = secsLayer(root);
        if (!primed.parts.length) primed.cache = null;
        secsCache(primed, t.id);
        // m-25205615 (Deivid's 3140): a strip of the references' rows never shows past the
        // track's end, whatever the live layer has not caught up with yet
        root.setAttribute("data-tl-secs-trim", "1");
        secsWatchNodes(t);
      }
      t.seqRaw = "";
      var host = previewOf(root);
      if (host) t.seqRaw = host.getAttribute("data-edit-seq") || "";
      try {
        handle.setPointerCapture(e.pointerId);
      } catch (err) {
        /* an old browser: the document still hears it */
      }
      trim = t;
      item.classList.add("q-tl__item--trimming");
      root.setAttribute("data-tl-trimming", edge);
      trimUpdate();
      trimWake(t);
    },
    true
  );

  document.addEventListener(
    "pointermove",
    function (e) {
      var t = trim;
      if (!t || e.pointerId !== t.pointer) return;
      e.preventDefault();
      t.clientX = e.clientX;
      trimUpdate();
      trimWake(t);
    },
    { passive: false }
  );

  // ED-14 option B: once the block is back at its new size, the tracks scroll so it is
  // seen whole if it fits, else its dragged edge (`core.revealScroll`). A desktop's tracks
  // do not scroll: the timeline lays itself out again at the new length.
  function revealBlock(t) {
    var scroller = t.scroller;
    if (!scroller || !t.root.isConnected) return;
    var max = scroller.scrollWidth - scroller.clientWidth;
    if (max <= 0) return;
    var block = null;
    var blocks = t.root.querySelectorAll("[data-tl-block]");
    for (var i = 0; i < blocks.length; i++) {
      if (blocks[i].getAttribute("data-tl-id") === t.id) block = blocks[i];
    }
    if (!block) return;
    var box = block.getBoundingClientRect();
    var view = viewBox(t);
    var next = core().revealScroll({
      scrollLeft: scroller.scrollLeft,
      maxScroll: max,
      viewLeft: view.left,
      viewRight: view.right,
      blockLeft: box.left,
      blockRight: box.right,
      edge: t.edge,
      margin: 8,
    });
    if (next !== scroller.scrollLeft) scroller.scrollLeft = next;
  }

  // m-25114465: a block trimmed to a new size moves its neighbours and the joins' points:
  // which points sit under the chosen block's handles is measured again
  // (`timeline.js` `markJoins`), never left as it was before the trim.
  function remarkJoins(root) {
    var tl = window.__qTimeline;
    if (root && tl && tl.markJoins) tl.markJoins(root);
  }

  function trimRelease(e) {
    var t = trim;
    if (!t || e.pointerId !== t.pointer) return;
    trim = null;
    var changed = e.type !== "pointercancel" && Math.abs(t.value - t.value0) >= 0.005;
    if (!changed) {
      trimClear(t);
      return;
    }
    window.cancelAnimationFrame(t.raf);
    if (t.secs) {
      // m-25205615 (Deivid's 3140: «se queda cargando»): nothing costs anything before the
      // part is created, so the drop shows its end result in this very frame — the block at
      // its new width and «N s», what follows slid, the ruler; no dimmed block, no box. The
      // screen's answer comes after, quietly (`secsOptimistic`).
      t.keepCuts = true;
      secsOptimistic(t.root, t.id, t.value, [t.item, t.later[0]], t.prev);
      trimClear(t);
      // D9 P1 = B: ONE event carries both changes — the part's new seconds; the screen moves
      // the block before it by the difference
      report(t.root, t.id, t.mode === "edge" ? "edge" : t.edge, t.value);
      // (the glass and the joins' points are put right ONCE, in the frame `secsPaint` queued:
      // the steps of the drag moved the glass by numbers; `fit` also marks the joins)
      window.requestAnimationFrame(function () {
        revealBlock(t);
      });
      playWhenReady(previewOf(t.root), t.seqRaw, t.at, 150);
      return;
    }
    // the box and the bubble stay until the block comes back at its new size
    var done = false;
    var observer = new MutationObserver(function () {
      if (done) return;
      done = true;
      observer.disconnect();
      trimClear(t);
      window.requestAnimationFrame(function () {
        revealBlock(t);
        remarkJoins(t.root);
      });
    });
    observer.observe(t.item, {
      subtree: true,
      attributes: true,
      attributeFilter: ["style", "aria-valuenow", "data-tl-len"],
    });
    window.setTimeout(function () {
      if (done) return;
      done = true;
      observer.disconnect();
      trimClear(t);
      revealBlock(t); // the block is seen even when its new size came unnoticed
      remarkJoins(t.root);
    }, GIVE_UP_MS);
    report(t.root, t.id, t.edge, t.value);
    // «Al soltar, reproduce el bloque»: from where it starts once the screen answered
    var host = previewOf(t.root);
    // (a photo from where it starts on the final video, ED-14)
    var start = t.video || t.photo || t.secs ? t.at : t.edge === "start" ? t.value : t.from;
    playWhenReady(host, t.seqRaw, start, 150);
  }

  document.addEventListener("pointerup", trimRelease, true);
  document.addEventListener("pointercancel", trimRelease, true);
  // Round 10: a drag that ends with neither (the handle's node left the page, the capture was
  // taken away) gives up like a cancel. After a normal `pointerup` / `pointercancel` the drag
  // is already over (`trim` is null) and this does nothing.
  document.addEventListener(
    "lostpointercapture",
    function (e) {
      if (trim && e.pointerId === trim.pointer) {
        trimRelease({ type: "pointercancel", pointerId: e.pointerId });
      }
    },
    true
  );

  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !trim) return;
    e.preventDefault();
    e.stopPropagation();
    var t = trim;
    trim = null;
    trimClear(t);
  }, true);

  /* ── m-25205615 (D9): the seconds handles of an AI part, with the keyboard ───────────
     ←/→/↑/↓ change one second (the screen keeps it at once), Home/End go to the bounds,
     Escape gives back what it had when the keys began (the part stays chosen). The joins
     are judged when the focus leaves the handle, not at each key: a transition that stops
     fitting comes back if it fits again. A handle that was not touched with keys leaves
     Escape to its usual job. While a handle has the focus (from the keyboard) the bubble
     shows. */
  var keyed = null; // {id, edge, root}: keys changed this part's seconds since it got the focus
  var focusWatch = null;

  // What comes after an AI part and follows it: the blocks after it on its track, the
  // references' rows under them, and its own folded short row (mockup 07).
  function secsNeighbours(root, item, lane, id) {
    var items = itemsOf(lane);
    var later = items.slice(items.indexOf(item) + 1);
    var owners = later.map(blockId);
    var refs = Array.prototype.slice.call(root.querySelectorAll(".q-tl__refs [data-tl-follow]"));
    return {
      later: later,
      followers: refs.filter(function (el) {
        return owners.indexOf(el.getAttribute("data-tl-follow")) >= 0;
      }),
      own: refs.filter(function (el) {
        return (
          el.classList.contains("q-tl__ref-fold-row") && el.getAttribute("data-tl-follow") === id
        );
      }),
    };
  }

  /* m-25205615 (Deivid's 3140: «al soltar se queda cargando»): before the part is created
     nothing is charged or saved, so a release or a key shows its end result AT ONCE — the
     block's width and «N s», what follows it slid, the track's total, the clock's `max` and
     the ruler's marks — and the screen's answer lands quietly after. Nothing here dims,
     spins or blocks.

     PR #944 (Deivid's 3140 again: blocks over each other, a part before 0:00, seconds left
     over): the guess used to be written INTO the custom properties the screen owns
     (`--b-start`, `--b-len`, `--tl-total`). The screen rewrites a property only when ITS
     value changed, so whatever its answer left alone (a bound at the cap, a shrunk part, a
     node reused for another part) stayed as the guess. Now the guess lives in its OWN layer
     and nothing of the screen's is ever written:
       · `--o-start` / `--o-len` on an element marked `data-tl-opt-start` / `-len`, and
         `--o-total` on the timeline marked `data-tl-opt-total` — the stylesheet gives them
         the last word over `--b-start` / `--b-len` / `--tl-total` (qualify-creative.css);
         taking the marks away shows what the screen drew, with nothing to undo;
       · every paint starts from what the screen has drawn NOW (its own properties, the
         blocks looked up by `data-tl-id` again) plus each part's own change — never from
         a value saved earlier, never a sum kept between events;
       · the «N s», the clock's `max` and the ruler's marks, which the screen draws too, are
         put back only if the answer did not draw them itself. */
  var optimistic = []; // one layer per timeline: {root, parts, added, hidden, texts, max, ...}

  function secsLayer(root) {
    // a timeline that left the page takes its layer with it (round 10)
    optimistic = optimistic.filter(function (l) {
      return l.root === root || l.root.isConnected !== false;
    });
    for (var i = 0; i < optimistic.length; i++) {
      if (optimistic[i].root === root) return optimistic[i];
    }
    var layer = {
      root: root,
      parts: [],
      added: [],
      hidden: [],
      texts: [],
      drawn: [],
      vals: new Map(),
      seen: new Map(),
      cache: null,
      lastTotal: NaN,
      live: false,
      rest: 0,
      max: null,
      watch: null,
    };
    optimistic.push(layer);
    return layer;
  }

  function secsBlock(root, id) {
    var found = null;
    Array.prototype.forEach.call(root.querySelectorAll("[data-tl-block]"), function (b) {
      if (b.getAttribute("data-tl-id") === id) found = b;
    });
    return found;
  }

  // the seconds the screen shows for a part right now (never what this script wrote)
  function secsServed(root, id) {
    var block = secsBlock(root, id);
    return block ? parseFloat(block.getAttribute("data-tl-len")) : NaN;
  }

  function secsNum(x) {
    return String(Math.round(x * 1000) / 1000);
  }

  /* The ruler's marks for the live total. Nothing is read here: the screen's own marks and
     their seconds come from the layer's cache (`c.ticks`, read once). Only the DIFFERENCE with
     what the last paint left is written — a mark hidden or shown, one added or taken off — so
     a step that keeps the same whole seconds touches nothing (a mark added and removed at each
     step was also what woke the lens' observer every frame). */
  function secsTicks(o, c, total) {
    var ruler = c.ruler;
    if (!ruler || !isFinite(total)) return;
    var last = Math.floor(total);
    c.ticks.forEach(function (rec) {
      var at = o.hidden.indexOf(rec.el);
      if (rec.s > last && at < 0) {
        rec.el.setAttribute("hidden", "");
        o.hidden.push(rec.el);
      } else if (rec.s <= last && at >= 0) {
        rec.el.removeAttribute("hidden");
        o.hidden.splice(at, 1);
      }
    });
    var top = c.top;
    o.added = o.added.filter(function (el) {
      if (el.__qs > last) {
        if (el.parentElement) el.parentElement.removeChild(el);
        return false;
      }
      top = Math.max(top, el.__qs);
      return true;
    });
    for (var s = top + 1; c.top >= 0 && s <= last; s++) {
      var tick = document.createElement("span");
      tick.className = "q-tl__tick";
      tick.setAttribute("aria-hidden", "true");
      tick.setAttribute("data-steps", core().tickStepsOf(s));
      tick.style.setProperty("--b-start", String(s));
      tick.textContent = core().clock(s);
      tick.__qs = s;
      ruler.appendChild(tick);
      o.added.push(tick);
    }
  }

  /* The screen's own number of a custom property on an element (never what this layer wrote:
     `secsPaint` takes the marks off first). Round 11 (Deivid's 3140: the parts after a
     stretched one stayed where they were): Reflex hands a component's `style` to emotion, so
     `--b-start`, `--b-len` and `--tl-total` come from a CLASS, not from the element's own
     `style` attribute — the inline read found nothing and the parts after, the total and the
     ruler were skipped. The computed style has them either way. */
  function secsOwn(el, name) {
    var inline = parseFloat(el.style.getPropertyValue(name));
    if (isFinite(inline)) return inline;
    return parseFloat(getComputedStyle(el).getPropertyValue(name));
  }

  // A mark is written only when its number changed since the last paint (`layer.vals`:
  // element → {property: text}); `layer.seen` says which marks THIS paint wants.
  function secsMark(layer, el, attr, name, value) {
    var text = secsNum(value);
    var rec = layer.vals.get(el);
    if (!rec) {
      rec = {};
      layer.vals.set(el, rec);
    }
    if (rec[name] !== text) {
      el.setAttribute(attr, "");
      el.style.setProperty(name, text);
      rec[name] = text;
    }
    var want = layer.seen.get(el);
    if (!want) {
      want = {};
      layer.seen.set(el, want);
    }
    want[name] = attr;
    if (layer.drawn.indexOf(el) < 0) layer.drawn.push(el);
  }

  function secsUnmarkOne(el, name, attr) {
    el.removeAttribute(attr);
    el.style.removeProperty(name);
  }

  // the marks a paint did not ask for again go (a part that left the layer)
  function secsSweep(layer) {
    layer.drawn = layer.drawn.filter(function (el) {
      var rec = layer.vals.get(el) || {};
      var want = layer.seen.get(el) || {};
      Object.keys(rec).forEach(function (name) {
        if (want[name]) return;
        secsUnmarkOne(el, name, name === "--o-start" ? "data-tl-opt-start" : name === "--o-len" ? "data-tl-opt-len" : "data-tl-opt-total");
        delete rec[name];
      });
      return Object.keys(want).length > 0;
    });
    layer.seen = new Map();
  }

  function secsUnmark(layer) {
    layer.drawn.forEach(function (el) {
      el.removeAttribute("data-tl-opt-start");
      el.removeAttribute("data-tl-opt-len");
      el.removeAttribute("data-tl-opt-total");
      el.style.removeProperty("--o-start");
      el.style.removeProperty("--o-len");
      el.style.removeProperty("--o-total");
    });
    layer.drawn = [];
    layer.vals = new Map();
    layer.seen = new Map();
  }

  var SECS_WORD = /\d+(?:,\d+)?(?=\s*s\s*$)/;

  // «5» / «2,5»: a part's seconds as its label says them (a trim's half seconds keep theirs)
  function secsText(value) {
    return String(Math.round(value * 2) / 2).replace(".", ",");
  }

  function secsWord(layer, part, item) {
    var word = item ? item.querySelector(".q-tl__secs") : null;
    var node = word && word.firstChild;
    if (!node || node.nodeType !== 3) return;
    var rec = null;
    layer.texts.forEach(function (r) {
      if (r.id === part.id) rec = r;
    });
    if (!rec) {
      rec = { id: part.id, node: node, was: node.nodeValue, mine: null };
      layer.texts.push(rec);
    } else if (rec.node !== node || node.nodeValue !== rec.mine) {
      // the screen drew the label (or another node stands for the part): that is the base
      rec.node = node;
      rec.was = node.nodeValue;
    }
    rec.mine = rec.was.replace(SECS_WORD, secsText(part.value));
    node.nodeValue = rec.mine;
  }

  // The label goes back only if it is still mine; then it says what the screen serves.
  function secsWordBack(layer, part) {
    layer.texts = layer.texts.filter(function (rec) {
      if (rec.id !== part.id) return true;
      if (rec.node.nodeValue === rec.mine) {
        var served = secsServed(layer.root, part.id);
        rec.node.nodeValue = isFinite(served)
          ? rec.was.replace(SECS_WORD, secsText(served))
          : rec.was;
      }
      return false;
    });
  }

  /* What the screen shows, read ONCE per drag (and again only when the screen drew something:
     `layer.cache = null`): the blocks by id, every block's and reference row's `--b-start`,
     the ruler's marks, the total, the track's width and the lens' box. A paint step then reads
     nothing at all — Deivid's 3140 (6 parts, ~1190 nodes) lost 110-250 ms to steps that read
     the computed style after each write. The marks of the layer come off first, so what is
     read is the screen's own number; every read follows in one batch. */
  function secsCache(layer, hint) {
    var live = layer.cache;
    if (live && live.root.isConnected !== false) {
      // every node the cache holds is still on the page (a re-render replaces them)
      var here = function (el) {
        return !el || el.isConnected !== false;
      };
      var alive = here(live.ruler) && here(live.scrub);
      alive = alive && here(live.lens && live.lens.el) && here(live.lens && live.lens.item);
      if (alive && !live.glassOn) {
        // the glass was not shown when this was read and is now: its base is read too
        var glass = live.root.querySelector(".q-glass-blob");
        if (glass && glass.classList.contains("is-on")) alive = false;
      }
      alive =
        alive &&
        Object.keys(live.parts).every(function (id) {
          var p = live.parts[id];
          return here(p.item) && here(p.block) && here(p.lane);
        });
      if (alive) {
        live.starts.forEach(function (_, el) {
          if (!here(el)) alive = false;
        });
        live.ticks.forEach(function (tick) {
          if (!here(tick.el)) alive = false;
        });
      }
      if (alive) return live;
    }
    var root = layer.root;
    // what the marks said until now: the lens (placed by the timeline over the drawn layer)
    // sits where THEY put the chosen block, not where the screen's own numbers would
    var marked = layer.vals;
    secsUnmark(layer);
    // the marks this layer added to the ruler are not the screen's: they go before it is read
    layer.added.forEach(function (el) {
      if (el.parentElement) el.parentElement.removeChild(el);
    });
    layer.added = [];
    layer.hidden.forEach(function (el) {
      el.removeAttribute("hidden");
    });
    layer.hidden = [];
    layer.lastTotal = NaN;
    var c = {
      root: root,
      blocks: {},
      parts: {},
      starts: new Map(),
      ticks: [],
      top: -1,
      ruler: root.querySelector(".q-tl__ruler"),
      scrub: root.querySelector(".q-tl__scrub"),
      lens: null,
      phone: false,
      pxs: 0,
      laneW: 0,
      total: NaN,
    };
    Array.prototype.forEach.call(root.querySelectorAll("[data-tl-block]"), function (b) {
      c.blocks[b.getAttribute("data-tl-id")] = b;
    });
    // ---- reads, all together ----
    c.total = secsOwn(root, "--tl-total");
    [".q-tl__item", ".q-tl__refs [data-tl-follow]"].forEach(function (sel) {
      Array.prototype.forEach.call(root.querySelectorAll(sel), function (el) {
        c.starts.set(el, secsOwn(el, "--b-start"));
      });
    });
    if (c.ruler) {
      Array.prototype.forEach.call(c.ruler.querySelectorAll(".q-tl__tick"), function (tick) {
        var s = secsOwn(tick, "--b-start");
        if (!isFinite(s)) return;
        c.top = Math.max(c.top, s);
        c.ticks.push({ el: tick, s: s });
      });
    }
    c.phone = isPhone(root);
    c.pxs = parseFloat(getComputedStyle(root).getPropertyValue("--tl-px")) || 44;
    var firstId = layer.parts.length ? layer.parts[0].id : hint;
    var first = firstId ? secsPartInfo(c, root, firstId) : null;
    c.laneW = first ? first.lane.getBoundingClientRect().width : 0;
    var lens = root.querySelector(".q-glass-blob"); // (the canvas holds the only one)
    var chosen = root.querySelector('.q-tl__item[data-tl-chosen="true"]');
    var cb = chosen ? chosen.querySelector("[data-tl-block]") : null;
    // The lens' starting point is taken ONCE, while the timeline still owns it (not `__qLive`),
    // and kept on the lens itself: a cache read again with the layer live (another part's
    // answer, nodes replaced) or a second grab before the first one's answer goes on from the
    // same base, never from a box the transform already moved.
    c.glassOn = !!lens && lens.classList.contains("is-on");
    var base = lens && lens.__qLive ? lens.__qBase : null;
    if (base) {
      // the screen drew the chosen block again as a new node: the same base follows the new
      // one (by its id); with none to follow, the glass is given back. A defense: the base
      // never keeps a dead item.
      if (base.item.isConnected === false && chosen && cb && cb.getAttribute("data-tl-id") === base.id) {
        base.item = chosen;
      }
      if (base.item.isConnected !== false) {
        c.lens = base;
      } else {
        secsGlassRest(lens); // nothing left to follow: the timeline's own placing comes back
      }
    } else if (lens && lens.__qLive) {
      secsGlassRest(lens); // its base is gone: the timeline's own placing comes back
    } else if (lens && cb && lens.classList.contains("is-on")) {
      var left0 = parseFloat(lens.style.left);
      var width0 = parseFloat(lens.style.width);
      var mine = marked.get(chosen) || {};
      var start0 = mine["--o-start"] !== undefined ? parseFloat(mine["--o-start"]) : c.starts.get(chosen);
      var len0 =
        mine["--o-len"] !== undefined
          ? parseFloat(mine["--o-len"])
          : parseFloat(cb.getAttribute("data-tl-len"));
      var total0 = (marked.get(root) || {})["--o-total"];
      total0 = total0 !== undefined ? parseFloat(total0) : c.total;
      if (isFinite(left0) && isFinite(width0) && isFinite(start0) && isFinite(len0)) {
        c.lens = {
          el: lens,
          item: chosen,
          id: cb.getAttribute("data-tl-id"),
          left0: left0,
          width0: width0,
          start0: start0,
          len0: len0,
          s0: c.phone ? c.pxs : c.laneW / total0,
        };
      }
    }
    layer.cache = c;
    return c;
  }

  // a part's block, item, track and what follows it, from the cache (looked up once)
  function secsPartInfo(c, root, id) {
    var info = c.parts[id];
    if (info) return info;
    var block = c.blocks[id];
    var item = block ? block.closest(".q-tl__item") : null;
    var lane = item ? item.parentElement : null;
    if (!block || !item || !lane) return null;
    info = { block: block, item: item, lane: lane, near: secsNeighbours(root, item, lane, id) };
    c.parts[id] = info;
    return info;
  }

  /* Draws the whole guess: what the screen shows (the cache) + each pending part's own
     change (`value` - what is served). Reads first (the cache), then ONLY writes — and only
     the writes whose number changed. */
  function secsPaint(layer) {
    var root = layer.root;
    var c = secsCache(layer);
    var moved = []; // [{el, by}]
    var sum = 0;
    var lensLen = NaN;
    layer.parts.forEach(function (part) {
      var info = secsPartInfo(c, root, part.id);
      var served = info ? parseFloat(info.block.getAttribute("data-tl-len")) : NaN;
      if (!info || !isFinite(served)) return;
      var by = part.value - served;
      sum += by;
      var near = info.near;
      [info.item].concat(near.own).forEach(function (el) {
        secsMark(layer, el, "data-tl-opt-len", "--o-len", part.value);
      });
      if (c.lens && info.item === c.lens.item) lensLen = part.value;
      near.later.concat(near.followers).forEach(function (el) {
        var rec = null;
        moved.forEach(function (m) {
          if (m.el === el) rec = m;
        });
        if (rec) rec.by += by;
        else moved.push({ el: el, by: by });
      });
      secsWord(layer, part, info.item);
    });
    var lensStart = NaN;
    moved.forEach(function (m) {
      var start = c.starts.has(m.el) ? c.starts.get(m.el) : secsOwn(m.el, "--b-start");
      if (isFinite(start)) {
        var now = Math.max(start + m.by, 0);
        secsMark(layer, m.el, "data-tl-opt-start", "--o-start", now);
        if (c.lens && m.el === c.lens.item) lensStart = now;
      }
    });
    var total = c.total;
    if (isFinite(total)) {
      total += sum;
      secsMark(layer, root, "data-tl-opt-total", "--o-total", total);
    }
    secsSweep(layer);
    if (isFinite(total)) {
      if (c.scrub) {
        var mine = String(total);
        // the clock's `max` is written only when it changes (each write wakes the timeline's
        // own watcher of it)
        layer.max = { el: c.scrub, mine: mine };
        if (c.scrub.getAttribute("max") !== mine) c.scrub.setAttribute("max", mine);
      }
      if (total !== layer.lastTotal) secsTicks(layer, c, total);
    }
    var held = layer.parts.some(function (part) {
      return part.live;
    });
    if (held) {
      // a handle (or keys not told yet) holds it: the glass, the clock and the ruler's step
      // follow by numbers, and the timeline's watchers stay quiet
      secsLens(c, total, lensStart, lensLen);
      secsFitLive(layer, c, total);
    } else {
      // nothing is held: the timeline puts the glass, the clock and the joins right (once)
      secsRest(layer);
    }
  }

  // The glass goes back to the timeline's own placing (`placeLens` writes `left` / `width`).
  function secsGlassRest(glass) {
    glass.__qLive = false;
    glass.__qBase = null;
    glass.style.transform = "";
    glass.style.transition = "";
  }

  // Nothing of the layer is held any more: the glass and the watchers go back to the
  // timeline and it fits everything to what is drawn — at once.
  function secsSettle(layer) {
    if (layer.rest) window.cancelAnimationFrame(layer.rest);
    layer.rest = 0;
    layer.cache = null; // the glass is placed again: what was read of it is old
    var glass = layer.root.querySelector(".q-glass-blob");
    if (glass) secsGlassRest(glass);
    layer.live = false;
    secsFit(layer.root);
    var tl = window.__qTimeline;
    if (tl && tl.live) tl.live(layer.root, false);
  }

  // ... or in the next frame (a release, a cancel, an answer): once, however many paints.
  function secsRest(layer) {
    if (layer.rest) return;
    layer.rest = window.requestAnimationFrame(function () {
      layer.rest = 0;
      var held = layer.parts.some(function (part) {
        return part.live;
      });
      if (!held && layer.root.isConnected !== false) secsSettle(layer);
    });
  }

  // The glass under the chosen block follows its box with a `translateX` and one `width`
  // written from the numbers (never a box read back): `left`, `top` and `height` stay as the
  // timeline put them, and the blur stays. `fit` puts it right once when the layer ends.
  function secsLens(c, total, start, len) {
    var l = c.lens;
    if (!l || !isFinite(total) || total <= 0) return;
    var s0 = l.s0;
    var s1 = c.phone ? c.pxs : c.laneW / total;
    var start1 = isFinite(start) ? start : l.start0;
    var len1 = isFinite(len) ? len : l.len0;
    if (!(s0 > 0) || !(s1 > 0)) return;
    if (!l.el.__qLive) {
      l.el.__qLive = true;
      l.el.__qBase = l;
      l.el.style.transition = "none";
    }
    l.el.style.transform = "translateX(" + secsNum(start1 * s1 - l.start0 * s0) + "px)";
    l.el.style.width = secsNum(l.width0 - l.len0 * s0 + len1 * s1) + "px";
  }

  // The clock and the ruler's label step for the new scale — from the numbers, nothing read —
  // only when the total changed; the lens and the joins' points wait for the end.
  function secsFitLive(layer, c, total) {
    var tl = window.__qTimeline;
    if (!tl) return;
    if (tl.live && !layer.live) {
      layer.live = true;
      tl.live(layer.root, true);
    }
    if (total === layer.lastTotal) return;
    layer.lastTotal = total;
    if (tl.fitLive && isFinite(total) && total > 0) {
      tl.fitLive(layer.root, { px: c.phone ? c.pxs : c.laneW / total });
    }
  }

  // The timeline draws again what depends on the scale it just got: the lens under the chosen
  // block, the clock, the ruler's label step, the joins' points (`timeline.js` `fit`). Once,
  // when the layer ends or the handle is let go — never at each step.
  function secsFit(root) {
    var tl = window.__qTimeline;
    if (tl && tl.fit) tl.fit(root);
  }

  // the layer has nothing pending: whatever it put on the screen's own things goes
  function secsEnd(layer) {
    secsUnmark(layer);
    layer.added.forEach(function (el) {
      if (el.parentElement) el.parentElement.removeChild(el);
    });
    layer.added = [];
    layer.hidden.forEach(function (el) {
      el.removeAttribute("hidden");
    });
    layer.hidden = [];
    // the clock's `max` goes back to the screen's total unless the answer drew its own
    if (layer.max && layer.max.el.getAttribute("max") === layer.max.mine) {
      var total = secsOwn(layer.root, "--tl-total");
      if (isFinite(total)) layer.max.el.setAttribute("max", String(total));
    }
    layer.max = null;
    if (layer.watch) layer.watch.disconnect();
    layer.watch = null;
    optimistic = optimistic.filter(function (l) {
      return l !== layer;
    });
    // the lens goes back to the timeline's own placing and the timeline's watchers wake again
    layer.cache = null;
    secsSettle(layer);
  }

  function secsDrop(layer, part) {
    window.clearTimeout(part.timer);
    layer.parts = layer.parts.filter(function (p) {
      return p !== part;
    });
    secsWordBack(layer, part);
    part.cuts.forEach(function (el) {
      if (el) el.removeAttribute("data-tl-join-cut");
    });
    if (layer.parts.length) secsPaint(layer);
    else secsEnd(layer);
  }

  // The screen drew something: a part it answered for is done (its value is what it serves
  // now: kept, bounded or shrunk), another's still on its way keeps showing; all of it is
  // painted again from what the screen has drawn.
  function secsAnswered(layer, records) {
    if (optimistic.indexOf(layer) < 0) return;
    layer.cache = null; // the screen drew: what was read of it is read again
    // the parts whose own block or handle the screen wrote (no list: any of them)
    var heard = null;
    if (records && records.length) {
      heard = [];
      records.forEach(function (r) {
        var el = r && r.target;
        var id = el && el.getAttribute ? el.getAttribute("data-tl-id") : null;
        // PR #944, round 9: a part's answer is its block's `data-tl-len` or its end / step
        // handle's `aria-valuenow`. The START handle's `aria-valuenow` also changes when
        // the server answers ANOTHER part and moves this one: that is not its answer
        // (the part would be taken as answered and blink back).
        if (id && el.getAttribute("data-tl-handle") !== "start") heard.push(id);
      });
    }
    layer.parts.slice().forEach(function (part) {
      if (part.live) return; // still held by the pointer: nothing answered it yet
      var served = secsServed(layer.root, part.id);
      if (!isFinite(served)) {
        secsDrop(layer, part); // the part is gone
        return;
      }
      if (heard && heard.indexOf(part.id) < 0) return; // another part's answer: this waits
      part.answers += 1;
      // an older key's answer while a newer one is still on its way: keep showing the newer
      if (served === part.value || part.answers >= part.asks) secsDrop(layer, part);
    });
    if (layer.parts.length) secsPaint(layer);
  }

  function secsPart(layer, id) {
    var found = null;
    layer.parts.forEach(function (p) {
      if (p.id === id) found = p;
    });
    return found;
  }

  // The live value of a handle still held (`paintSecs`): the same layer a release uses, one
  // part per id, flagged `live` so no answer of the screen takes it for done meanwhile.
  function secsLive(t) {
    var layer = secsLayer(t.root);
    // D9 P1 = B: the START handle moves the border with the block before it — that block is
    // a part of the layer too (`t.prev`: its id and the seconds it has now)
    // (a block before the screen no longer shows is left out: nothing of it would ever answer)
    var before = t.prev && isFinite(secsServed(t.root, t.prev.id)) ? [t.prev] : [];
    [{ id: t.id, value: t.value }].concat(before).forEach(function (one) {
      var part = secsPart(layer, one.id);
      if (!part) {
        part = { id: one.id, value: one.value, asks: 0, answers: 0, cuts: [], timer: 0, live: false };
        layer.parts.push(part);
      }
      if (!part.live) {
        part.live = true;
        // a release still waiting for its answer: given up, that is what shows again
        part.prior = part.asks > 0 ? part.value : null;
        window.clearTimeout(part.timer);
      }
      part.value = one.value;
    });
    secsPaint(layer);
  }

  // The handle was let go without a change, or given up: the live guess leaves with it.
  function secsLiveEnd(t) {
    var layer = null;
    optimistic.forEach(function (l) {
      if (l.root === t.root) layer = l;
    });
    if (!layer) return;
    [t.id].concat(t.prev ? [t.prev.id] : []).forEach(function (id) {
      var part = secsPart(layer, id);
      if (!part || !part.live) return;
      part.live = false;
      if (part.prior !== null && part.prior !== undefined) {
        part.value = part.prior;
        secsArm(layer, part);
        secsPaint(layer);
      } else {
        secsDrop(layer, part);
      }
    });
  }

  function secsArm(layer, part) {
    window.clearTimeout(part.timer);
    part.timer = window.setTimeout(function () {
      if (layer.parts.indexOf(part) >= 0) secsDrop(layer, part);
    }, SECS_GIVE_UP_MS);
  }

  // One part the layer waits an answer for: its value, one more ask, its timer.
  function secsHold(layer, id, value, cuts) {
    var part = secsPart(layer, id);
    if (!part) {
      part = { id: id, value: value, asks: 0, answers: 0, cuts: [], timer: 0, live: false };
      layer.parts.push(part);
    }
    part.live = false; // a release takes over what the drag painted
    part.value = value;
    part.asks += 1;
    cuts.forEach(function (el) {
      if (el && part.cuts.indexOf(el) < 0) part.cuts.push(el);
    });
    return part;
  }

  // `prev` ({id, value}): D9 P1 = B, the block before the part, which gave or took the
  // seconds in the same event
  function secsOptimistic(root, id, value, cuts, prev) {
    var served = secsServed(root, id);
    var block = secsBlock(root, id);
    var item = block ? block.closest(".q-tl__item") : null;
    if (!item || !item.parentElement || !isFinite(served)) {
      // nothing to show: the cuts `keepCuts` left hidden must not stay so
      cuts.forEach(function (el) {
        if (el) el.removeAttribute("data-tl-join-cut");
      });
      secsLiveEnd({ root: root, id: id, prev: prev });
      return;
    }
    var layer = secsLayer(root);
    if (!layer.watch && window.MutationObserver) {
      var current = layer;
      layer.watch = new MutationObserver(function (records) {
        secsAnswered(current, records);
      });
      // only what the screen's answer writes (never my own writes: no loop)
      layer.watch.observe(root, {
        subtree: true,
        attributes: true,
        attributeFilter: ["data-tl-len", "aria-valuenow"],
      });
    }
    var held = [secsHold(layer, id, value, cuts)];
    if (prev && isFinite(secsServed(root, prev.id))) {
      held.push(secsHold(layer, prev.id, prev.value, []));
    } else if (prev) {
      // the block before is gone from the screen: what the drag painted of it must not hang
      secsLiveEnd({ root: root, id: prev.id, prev: null });
    }
    secsPaint(layer);
    held.forEach(function (part) {
      secsArm(layer, part);
    });
  }

  // A handle's number — `now`, `min` or `max` — in the unit the script moves. A created
  // part's bars say, for the screen reader, the SECOND of what was made they sit at
  // (`aria-value*`); what the script moves is how long the part plays, which the same
  // `data-tl-secs` carries (`len`, by edge). Any other handle: its own `aria-value*`.
  function handleNum(h, name) {
    var secs = parseSecs(h.getAttribute("data-tl-secs"));
    var edge = h.getAttribute("data-tl-handle") || "end";
    if (secs && secs.len && secs.len[edge] && typeof secs.len[edge][name] === "number") {
      return secs.len[edge][name];
    }
    return parseFloat(h.getAttribute("aria-value" + name));
  }

  // «→» / «↑» / End move a created part's START bar later in what was made (a shorter
  // part), «←» / «↓» / Home earlier: the keys of the length are the other way round there
  var KEY_BACK = {
    ArrowRight: "ArrowLeft",
    ArrowLeft: "ArrowRight",
    ArrowUp: "ArrowDown",
    ArrowDown: "ArrowUp",
    Home: "End",
    End: "Home",
  };
  function handleKey(key, h, secs) {
    if (secs && secs.made && (h.getAttribute("data-tl-handle") || "") === "start") {
      return KEY_BACK[key] || key;
    }
    return key;
  }

  function parseSecs(text) {
    if (!text) return null;
    try {
      var data = JSON.parse(text);
      return data && typeof data === "object" ? data : null;
    } catch (err) {
      return null;
    }
  }

  function secsHandle(el) {
    var h = el && el.closest ? el.closest("[data-tl-handle]") : null;
    return h && h.getAttribute("data-tl-secs") ? h : null;
  }

  // A start handle the block before does not let move: its reason shows over it a moment
  // (the same bubble a held handle has).
  function secsRefuse(handle) {
    var why = handle.getAttribute("data-tl-off") || "";
    if (!why) return;
    handle.setAttribute("data-tl-time", why);
    window.setTimeout(function () {
      if (handle.getAttribute("data-tl-time") === why) handle.removeAttribute("data-tl-time");
    }, 2400);
  }

  function secsKeys(e) {
    var h = secsHandle(e.target);
    var root = h ? h.closest("[data-q-timeline]") : null;
    if (!root) return;
    var id = h.getAttribute("data-tl-id") || "";
    // D9 P1 = B: the start handle of a part with a block before it moves the border with it
    var secs = parseSecs(h.getAttribute("data-tl-secs")) || {};
    var border = h.getAttribute("data-tl-handle") === "start" && secs.edge ? secs.edge : null;
    if (h.getAttribute("aria-disabled") === "true") {
      if (core().secondsKeyDelta(e.key)) {
        e.preventDefault();
        e.stopPropagation();
        secsRefuse(h);
        // the reason is also said in the live line (the server writes it): not only shown
        report(root, id, "edge-step", handleNum(h, "now") || 0);
      }
      return;
    }
    if (e.key === "Escape") {
      if (border) return; // the border moved in one event: Escape keeps its usual job
      if (!keyed || keyed.id !== id) return; // nothing changed here: Escape is the usual one
      e.preventDefault();
      e.stopPropagation();
      keyed.sent = undefined; // what the keys asked for is gone: the next key starts afresh
      var waiting = keyed.pending;
      if (waiting) {
        // keys the screen was not told about yet: the live guess just goes
        window.clearTimeout(keyed.timer);
        keyed.pending = null;
        secsLiveEnd({ root: root, id: id, prev: waiting.prev });
        if (!keyed.flushed) return; // nothing was ever sent: nothing to give back
      }
      report(root, id, "undo", 0);
      return;
    }
    if (e.key === "Enter" && keyed && keyed.id === id && keyed.pending) {
      e.preventDefault();
      e.stopPropagation();
      keysFlush(keyed);
      return;
    }
    var delta = core().secondsKeyDelta(e.key);
    if (!delta) return;
    e.preventDefault();
    e.stopPropagation();
    var first = !keyed || keyed.id !== id;
    if (first) {
      if (keyed) keysFlush(keyed); // another handle's keys still waiting are told first
      keyed = { id: id, edge: h.getAttribute("data-tl-handle") || "end", root: root, handle: h };
      watchGone(keyed);
    } else {
      keyed.handle = h;
    }
    // The screen is told WHERE to go, not how far to step: a key heard twice, or two keys
    // before the screen answered, can never add up twice. `keyed.sent` (answering `from`)
    // is the value a key already asked for while the handle still shows what it showed.
    var now = handleNum(h, "now") || 0;
    // a created part's START bar: «→» always moves it later in what was made, which is
    // SHORTER for the part — the keys are turned round for the length the script moves
    var key = handleKey(e.key, h, secs);
    var base = keyed.sent !== undefined && keyed.from === now ? keyed.sent : now;
    var target;
    var prev;
    if (border) {
      // limits are the block before's, as of what the handle shows now (`now`)
      var moved = core().secondsEdge({
        value: now,
        want: Math.round(base) + core().secondsKeyDelta(e.key),
        prevLose: border.lose,
        prevGain: border.gain,
      });
      target = moved.value;
      prev = { id: border.id, value: border.len - moved.gain };
      if (moved.hit && moved.value === now && h.setAttribute) {
        h.setAttribute(
          "data-tl-time",
          core().secondsBalloon({
            value: now,
            hit: moved.hit,
            words: parseSecs(root.getAttribute("data-tl-secs-words")) || {},
            why: moved.hit === "prev-min" ? border.whyMin : border.whyMax,
          })
        );
      }
      if (!moved.gain) return; // at a limit the handle stops dead: nothing is asked
    } else {
      var edgeName = h.getAttribute("data-tl-handle") || "end";
      target = core().secondsKeyTarget({
        value: base,
        key: key,
        min: handleNum(h, "min"),
        max: handleNum(h, "max"),
        // PR 2: a part already created trims in half seconds, inside what was made
        step: secs.step,
        cap: secs.cap,
      });
      if (secs.made && target === now && h.setAttribute) {
        // the key asked for more than there is: the bar says where what was made ends
        var max = handleNum(h, "max");
        var stop = target >= secs.made[edgeName] - 1e-6 ? "made" : max <= now ? "room" : "min";
        h.setAttribute(
          "data-tl-time",
          core().secondsBalloon({
            value: now,
            hit: stop,
            made: secs.made.all,
            edge: edgeName,
            words: parseSecs(root.getAttribute("data-tl-secs-words")) || {},
          })
        );
      }
    }
    keyed.from = now;
    keyed.sent = target;
    // the track shows it at once (the live layer, as a held handle); the screen is told ONCE,
    // when the keys pause (`keysFlush`): five arrows in a row are one event with the last value
    keyed.pending = {
      root: root,
      id: id,
      target: target,
      prev: prev,
      border: !!border,
      // a created part's bar (PR 2): the screen needs WHICH bar the key moved
      trim: !!secs.made,
      edge: h.getAttribute("data-tl-handle") || "end",
    };
    secsLive({ root: root, id: id, value: target, prev: prev });
    window.clearTimeout(keyed.timer);
    var k = keyed;
    keyed.timer = window.setTimeout(function () {
      keysFlush(k);
    }, KEYS_QUIET_MS);
  }

  // The keys paused (or Enter, or the focus left): the screen is told the final value, as a
  // release does — «edge-step» / «step» (the joins are judged when the focus leaves).
  var KEYS_QUIET_MS = 300;
  function keysFlush(k) {
    window.clearTimeout(k.timer);
    k.timer = 0;
    var p = k.pending;
    if (!p) return;
    k.pending = null;
    // the timeline may have left the page while the keys waited: the event goes to the one
    // on the page now; with none, the keys are dropped (nothing is left to tell)
    var root = keysRoot(p.root);
    if (!root) return;
    if (root === p.root) secsOptimistic(root, p.id, p.target, [], p.prev);
    report(root, p.id, p.border ? "edge-step" : p.trim ? "trim-" + p.edge : "step", p.target);
    k.flushed = true;
    revealKeyed(root, p.id, k.edge, p.target);
  }

  // the timeline a key's event goes to: its own if it is on the page, else the one that is
  function keysRoot(root) {
    if (root.isConnected !== false) return root;
    return document.querySelector("[data-q-timeline]");
  }

  // A key may lengthen the part past what the tracks show (a phone's tracks slide under
  // the playhead): once the screen answered with the new seconds the handle's edge is seen,
  // as after a release (`revealBlock`).
  function revealKeyed(root, id, edge, target) {
    var tries = 60;
    function look() {
      if (!root.isConnected) return;
      var h = root.querySelector('[data-tl-handle="' + edge + '"][data-tl-id="' + id + '"]');
      if (h && handleNum(h, "now") === target) {
        revealBlock({
          scroller: root.querySelector(".q-tl__scroller"),
          root: root,
          id: id,
          edge: edge,
        });
        return;
      }
      tries -= 1;
      if (tries > 0) window.requestAnimationFrame(look);
    }
    window.requestAnimationFrame(look);
  }

  // The handle's node may leave the page (another block chosen, the screen redrawn) without
  // a `focusout`: the joins are judged then too.
  function settleKeyed() {
    if (!keyed) return;
    var done = keyed;
    keysFlush(done); // keys not told yet go first: the settle judges what the screen has
    keyed = null;
    if (done.watch) done.watch.disconnect();
    var root = keysRoot(done.root);
    if (root) report(root, done.id, "settle-" + done.edge, 0);
  }

  function watchGone(k) {
    k.watch = new MutationObserver(function () {
      // the handle left the page, or the whole timeline did (the pending keys go at once)
      if (keyed === k && (!k.handle.isConnected || !k.root.isConnected)) settleKeyed();
    });
    k.watch.observe(k.root.parentNode || document.body, { childList: true, subtree: true });
  }

  // the bubble of the handle that has the focus (keyboard), from its own attributes
  function secsFocusPaint(h) {
    var root = h.closest("[data-q-timeline]");
    var item = h.closest(".q-tl__item");
    var block = item ? item.querySelector("[data-tl-block]") : null;
    if (!root || !item || !block) return;
    var lane = item.parentElement;
    var value = handleNum(h, "now") || 0;
    var secs = parseSecs(h.getAttribute("data-tl-secs")) || {};
    h.setAttribute(
      "data-tl-time",
      core().secondsBalloon({
        value: value,
        start: parseFloat(block.getAttribute("data-tl-start")) || 0,
        words: parseSecs(root.getAttribute("data-tl-secs-words")) || {},
        made: secs.made ? secs.made.all : undefined,
        edge: h.getAttribute("data-tl-handle") || "end",
      })
    );
    placeBubble({ handle: h, scroller: root.querySelector(".q-tl__scroller"), root: root, lane: lane });
  }

  function secsFocusClear(h) {
    if (focusWatch) focusWatch.disconnect();
    focusWatch = null;
    h.removeAttribute("data-tl-time");
    h.style.removeProperty("--tl-bubble-x");
  }

  function secsFocused(h) {
    try {
      return h.matches(":focus-visible");
    } catch (err) {
      return false;
    }
  }

  document.addEventListener("keydown", secsKeys, true);

  document.addEventListener("focusin", function (e) {
    var h = secsHandle(e.target);
    if (!h || trim || !secsFocused(h)) return;
    secsFocusPaint(h);
    if (focusWatch) focusWatch.disconnect();
    focusWatch = new MutationObserver(function () {
      if (!h.isConnected) {
        focusWatch.disconnect();
        return;
      }
      if (!trim) secsFocusPaint(h);
    });
    focusWatch.observe(h, { attributes: true, attributeFilter: ["aria-valuenow", "aria-valuemax"] });
  });

  document.addEventListener("focusout", function (e) {
    var h = secsHandle(e.target);
    if (!h) return;
    var id = h.getAttribute("data-tl-id") || "";
    var other = secsHandle(e.relatedTarget);
    // the focus moving to the other handle of the same part has not left it yet
    if (other && (other.getAttribute("data-tl-id") || "") === id) return;
    if (!trim) secsFocusClear(h);
    if (keyed && keyed.id === id) settleKeyed();
  });

  // m-25114465 (UX review): a text or an effect just added may land later in the video,
  // out of view: once its block is drawn, the tracks (`.q-tl__scroller`) scroll SIDEWAYS
  // so it is seen — the same `core.revealScroll` as after a trim. Only that axis: up and
  // down is `__qTimeline.reveal`'s (`timeline.js`, with its `scroll-margin`); a desktop's
  // tracks do not overflow, so nothing moves there. Smooth unless the owner asked for
  // reduced motion. Waits up to ~1 s for the re-render. Called by the screen
  // (`CreativeState`) as `window.__qTimelineRevealNew(id)`.
  function reduceMotion() {
    return !!(
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function revealNew(id, tries) {
    var left = tries === undefined ? 60 : tries;
    var block = null;
    var blocks = document.querySelectorAll("[data-q-timeline] [data-tl-block]");
    for (var i = 0; i < blocks.length; i++) {
      if (blocks[i].getAttribute("data-tl-id") === id) block = blocks[i];
    }
    if (!block) {
      if (left > 0) {
        window.requestAnimationFrame(function () {
          revealNew(id, left - 1);
        });
      }
      return;
    }
    var root = block.closest("[data-q-timeline]");
    var scroller = root ? root.querySelector(".q-tl__scroller") : null;
    var max = scroller ? scroller.scrollWidth - scroller.clientWidth : 0;
    if (!scroller || max <= 0) return;
    var box = block.getBoundingClientRect();
    var view = viewBox({ scroller: scroller, root: root });
    var x = core().revealScroll({
      scrollLeft: scroller.scrollLeft,
      maxScroll: max,
      viewLeft: view.left,
      viewRight: view.right,
      blockLeft: box.left,
      blockRight: box.right,
      edge: "start",
      margin: 8,
    });
    if (x === scroller.scrollLeft) return;
    if (scroller.scrollTo) {
      scroller.scrollTo({ left: x, behavior: reduceMotion() ? "auto" : "smooth" });
    } else {
      scroller.scrollLeft = x;
    }
  }

  window.__qTimelineRevealNew = revealNew;
})();
