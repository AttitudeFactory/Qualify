/* The timeline's drag and drop (ED-10 m-25026648), PURE: no DOM, no timers, so `node`
   tests it without a browser (`Qualify/test_timeline_drag_js.py`). The DOM half,
   `assets/timeline-drag.js`, uses it through `window.__qTimelineDragCore`.

   Two drags (Deivid, 2026-11-16: «quiero un drag and drop para mover los componentes»):

   - **move** — a video or a photo of «Fotos y videos» changes places. The blocks have
     different widths (their seconds), so the slot is the one whose LEFT edge is nearest
     the lifted block's left edge (`dropIndex`), and the others make room with the
     lifted block's own width (`layoutShifts`). Positions are px from the track's start,
     measured inside `.q-tl__scroller` (so its scroll never skews them).
   - **time** — a text or an effect slides along its track: px → seconds at the track's
     scale (`scaleOf`), snapped to ½ s, kept inside the video (`shiftedStart`).

   - **trim** (ED-03 m-25026623) — a handle of the chosen block: `trimBounds` (inside
     the video, ≥ the least a piece takes, ≤ A9's minute) and `trimValue` (½ s magnet,
     ¼ s to the playhead and the other blocks' edges).

   Near the scroller's edges the tracks scroll on their own (`autoScrollStep`). A held
   block never leaves its track (`clampShift`), and one dropped outside the tracks
   (`insideTracks`) goes back to its place with nothing changed (`dropVerdict`). An
   effect may also go up or down to another row of «Efectos» (`laneAt`, `laneShift`;
   ED-04), never out of them.

   - **insert** (ED-12 m-25029107) — files of the computer dragged over «Fotos y
     videos»: the gap they land in is the number of blocks whose middle is left of the
     pointer (`insertIndex`); `carriesFiles` tells such a drag from text or a link. */
(function (root) {
  "use strict";

  var STEP = 0.5; // the magnet (§3.3)
  var PHONE_PX = 44; // 1 s on a phone (D-T5)
  // ED-12 (m-25029107): «se mantiene apretado ½ s» — a finger or a pen holds still
  // this long to lift, so a short swipe slides the tracks and moves nothing
  var LONG_PRESS_MS = 500;
  var MOUSE_LIFT_PX = 5; // a mouse lifts once it moves this far while pressed
  var MOVE_CANCEL_PX = 10; // a finger moving this far before the hold: a scroll
  var EDGE_PX = 48; // the band at each edge of the scroller that scrolls it
  var MAX_SCROLL_PX = 14; // per frame, at the very edge

  function num(value) {
    var n = Number(value);
    return isFinite(n) ? n : 0;
  }

  /* The nearest half second. */
  function snap(seconds) {
    return Math.round(num(seconds) / STEP) * STEP;
  }

  /* Seconds a horizontal move of `dx` px is worth at `px` px per second. */
  function pxToSeconds(dx, px) {
    return px > 0 ? num(dx) / px : 0;
  }

  /* px per second of the track: a phone's fixed scale (`px`, 44 by default); on a
     desktop the tracks fill the width, so the canvas `width` over the `total` seconds. */
  function scaleOf(opts) {
    if (!opts) return PHONE_PX;
    if (opts.phone) return num(opts.px) > 0 ? num(opts.px) : PHONE_PX;
    var total = num(opts.total);
    var width = num(opts.width);
    return total > 0 && width > 0 ? width / total : PHONE_PX;
  }

  /* A text or an effect dragged `dx` px: its new start, snapped to ½ s, never before
     0:00 nor ending after the video (`timeline_vm.shift`'s rule, the keyboard's ←/→). */
  function shiftedStart(opts) {
    var start = num(opts.start);
    var length = Math.max(num(opts.length), 0);
    var total = Math.max(num(opts.total), 0);
    var moved = snap(start + pxToSeconds(opts.dx, opts.px));
    return Math.min(Math.max(moved, 0), Math.max(total - length, 0));
  }

  /* Where the lifted block `from` drops: the slot (0…n-1 among the blocks once it is out
     of the row) whose left edge is nearest `left` — the lifted block's left edge now, px
     from the track's start. At rest it is its own slot; dragged right it takes the next
     slot past half of the neighbour's width, whatever the widths. */
  function dropIndex(widths, from, left) {
    var n = (widths || []).length;
    if (n < 2 || from < 0 || from >= n) return from;
    var best = from;
    var bestDist = Infinity;
    var at = 0; // the left edge of slot k: the widths of the first k other blocks
    var k = 0;
    for (var i = 0; i <= n; i++) {
      if (i !== from) {
        var dist = Math.abs(num(left) - at);
        if (dist < bestDist) {
          bestDist = dist;
          best = k;
        }
        if (i < n) {
          at += num(widths[i]);
          k += 1;
        }
      }
    }
    return Math.min(best, n - 1);
  }

  /* m-25114465 (review): the px each «Fotos y videos» block takes on the row while blocks
     are reordered — the STEP to the next block's left edge (`lefts[i+1] - lefts[i]`), and
     the last one its own width. Blocks drawn whole and laid over each other at their
     transitions (Deivid: «bloques enteros, encimados») would make `dropIndex` and
     `layoutShifts` count each overlap twice; their sum is the row's real span. */
  function stepWidths(lefts, widths) {
    var n = (widths || []).length;
    var out = [];
    for (var i = 0; i < n; i++) {
      var next = i + 1 < n ? num(lefts[i + 1]) - num(lefts[i]) : num(widths[i]);
      out.push(Math.max(next, 0));
    }
    return out;
  }

  /* The ruler's label step (m-25205615, Deivid's 3140): the smallest of 1, 2, 5, 10, 15,
     30, 60 s that leaves `minPx` between two numbers at this scale (px a second). The
     marks stay at every second; only the numbers thin out (`timeline.js` writes the step,
     the CSS hides the others). `timeline_vm.TICK_STEPS` is the same list. */
  var TICK_STEPS = [1, 2, 5, 10, 15, 30, 60];
  function tickStep(pxPerSecond, minPx) {
    var px = num(pxPerSecond);
    var need = minPx > 0 ? minPx : 40;
    for (var i = 0; i < TICK_STEPS.length; i++) {
      if (TICK_STEPS[i] * px >= need) return TICK_STEPS[i];
    }
    return TICK_STEPS[TICK_STEPS.length - 1];
  }

  /* The steps that show the number of second `s` (`data-steps` of a mark, as
     `timeline_vm.tick_steps`): 0 shows at every step, 7 only at 1. */
  function tickStepsOf(s) {
    return TICK_STEPS.filter(function (step) {
      return s % step === 0;
    }).join(" ");
  }

  /* The px each block moves when `from` is dropped at `to` (remove-then-insert, like
     `timeline_vm.move_to`): the others make room with the lifted block's width, and the
     lifted block's own entry is where its slot is. */
  function layoutShifts(widths, from, to) {
    var n = (widths || []).length;
    var shifts = [];
    for (var s = 0; s < n; s++) shifts.push(0);
    if (n < 2 || from < 0 || from >= n || to < 0 || to >= n) return shifts;
    var order = [];
    for (var i = 0; i < n; i++) if (i !== from) order.push(i);
    order.splice(to, 0, from);
    var oldLeft = [];
    var x = 0;
    for (var j = 0; j < n; j++) {
      oldLeft.push(x);
      x += num(widths[j]);
    }
    x = 0;
    for (var p = 0; p < n; p++) {
      var idx = order[p];
      shifts[idx] = x - oldLeft[idx];
      x += num(widths[idx]);
    }
    return shifts;
  }

  /* `autoScrollStep({x, left, right})`: px the scroller scrolls this frame while a
     block is held at `x` (the pointer) — negative inside the left band, positive inside
     the right band, faster the closer to (or past) the edge, 0 in between. */
  function autoScrollStep(opts) {
    if (!opts) return 0;
    var x = num(opts.x);
    var left = num(opts.left);
    var right = num(opts.right);
    var edge = num(opts.edge) > 0 ? num(opts.edge) : EDGE_PX;
    var most = num(opts.max) > 0 ? num(opts.max) : MAX_SCROLL_PX;
    if (right - left < edge * 2) edge = Math.max((right - left) / 4, 1);
    if (x < left + edge) {
      var inLeft = Math.min((left + edge - x) / edge, 1);
      return -Math.max(Math.round(most * inLeft), 1);
    }
    if (x > right - edge) {
      var inRight = Math.min((x - (right - edge)) / edge, 1);
      return Math.max(Math.round(most * inRight), 1);
    }
    return 0;
  }

  /* Is the pointer (`x`, `y`, client px) over the tracks' box (`left`/`right`/`top`/
     `bottom`, the scroller's `getBoundingClientRect()`)? A block dropped outside goes
     back to its place (Deivid, 2026-11-17: «puedo sacar los componentes fuera de la
     time line no quiero eso»). The edges count as inside. */
  function insideTracks(opts) {
    if (!opts) return false;
    var x = num(opts.x);
    var y = num(opts.y);
    return (
      x >= num(opts.left) && x <= num(opts.right) && y >= num(opts.top) && y <= num(opts.bottom)
    );
  }

  /* The `dx` a held block may show: its left edge (`left`, px from the track's start)
     plus `dx` stays inside 0…`span` − `width`, so the block never leaves its track (the
     row's other blocks' extent for a move; the video's length for a text or an effect). */
  function clampShift(opts) {
    if (!opts) return 0;
    var left = num(opts.left);
    var lo = -left;
    var hi = Math.max(num(opts.span) - Math.max(num(opts.width), 0) - left, lo);
    return Math.min(Math.max(num(opts.dx), lo), hi);
  }

  /* ED-04 (m-25026627, Deivid 2026-11-20: «moverlos entre pistas»): an effect held
     over the rows of «Efectos» lands on the row under the pointer — `laneAt({y, tops,
     bottoms, from})`: the row whose box (client px) holds `y`, else the nearest one, so
     an effect never leaves the effects' rows (above them it is the first, below the
     last). No rows: it stays on `from`. */
  function laneAt(opts) {
    var tops = (opts && opts.tops) || [];
    var bottoms = (opts && opts.bottoms) || [];
    var n = Math.min(tops.length, bottoms.length);
    if (!n) return num(opts && opts.from);
    var y = num(opts.y);
    var best = 0;
    var bestDist = Infinity;
    for (var i = 0; i < n; i++) {
      var top = num(tops[i]);
      var bottom = num(bottoms[i]);
      if (y >= top && y <= bottom) return i;
      var dist = y < top ? top - y : y - bottom;
      if (dist < bestDist) {
        bestDist = dist;
        best = i;
      }
    }
    return best;
  }

  /* The `dy` that shows a held effect on row `to` instead of its own row `from`: the
     rows' tops apart (it moves a whole row at a time, never between two). */
  function laneShift(opts) {
    var tops = (opts && opts.tops) || [];
    var from = num(opts && opts.from);
    var to = num(opts && opts.to);
    if (from < 0 || to < 0 || from >= tops.length || to >= tops.length) return 0;
    return num(tops[to]) - num(tops[from]);
  }

  /* What the screen hears at the drop of a text or an effect: «time», or — an effect
     put on another row — «time@N» (N its row, 0-based). */
  function timeWhat(opts) {
    var from = num(opts && opts.from);
    var to = opts && opts.to !== undefined && opts.to !== null ? num(opts.to) : from;
    return to !== from ? "time@" + to : "time";
  }

  /* What a release does: «back» (a cancelled pointer, a drop outside the tracks or on
     its own place: nothing changes) or «apply». */
  function dropVerdict(opts) {
    if (!opts || opts.cancelled || opts.outside || opts.same) return "back";
    return "apply";
  }

  /* The scroller's next `scrollLeft` after a `step`, inside 0…`max`. */
  function clampScroll(current, step, max) {
    return Math.min(Math.max(num(current) + num(step), 0), Math.max(num(max), 0));
  }

  /* What a press does so far: «lift» (a mouse moved `MOUSE_LIFT_PX`; a finger held
     `LONG_PRESS_MS`), «cancel» (a finger moved first: it scrolls the tracks) or «wait». */
  function liftDecision(opts) {
    var dist = Math.max(num(opts && opts.dist), 0);
    if (!opts || !opts.touch) return dist >= MOUSE_LIFT_PX ? "lift" : "wait";
    if (dist > MOVE_CANCEL_PX) return "cancel";
    return num(opts.elapsed) >= LONG_PRESS_MS ? "lift" : "wait";
  }

  /* ED-12: the gap a dragged photo or video lands in — 0 before the first block, n
     after the last: how many blocks have their middle left of `x` (client px). */
  function insertIndex(mids, x) {
    var n = 0;
    (mids || []).forEach(function (mid) {
      if (num(mid) < num(x)) n += 1;
    });
    return n;
  }

  /* m-25114465 (ux review): which join points really sit under a chosen block's trim
     handles — in PIXELS, as the browser lays them (a desktop's scale is not a phone's).
     `points` and `handles` are `{ left, right }` boxes (px); a point is under a handle
     when their boxes overlap. One boolean per point. */
  function joinsNear(opts) {
    var handles = (opts && opts.handles) || [];
    return ((opts && opts.points) || []).map(function (p) {
      return handles.some(function (h) {
        return p.left < h.right && h.left < p.right;
      });
    });
  }

  /* ED-12: whether a drag over the timeline carries files of the computer (anything
     else — text, a link — is left alone). */
  function carriesFiles(types) {
    return Array.prototype.slice.call(types || []).indexOf("Files") >= 0;
  }

  /* «0:04», «0:04,5» — the time the bubble shows while a block is dragged
     (`timeline_vm.clock`). */
  function clock(seconds) {
    var s = Math.max(snap(seconds), 0);
    var whole = Math.floor(s);
    var m = Math.floor(whole / 60);
    var sec = whole % 60;
    return m + ":" + (sec < 10 ? "0" : "") + sec + (s - whole >= STEP ? ",5" : "");
  }

  /* ED-03 (m-25026623): the trim handles of a video's piece. Values are seconds of the
     piece's VIDEO (its source); on the track a second of video is 1/`speed` s.

     `trimBounds({edge, start, end, length, speed})`: where a handle of the piece
     [start, end) may go — inside the video's own material (0…`length`: past it is
     «extend», another ticket), never a piece under `trimMinSource(speed)`, never one
     over `SOURCE_MAX_S` of video (A9, `segment_source_too_long`). The same rule as
     `clip_editor_vm.trim_bounds` (a test runs both). */
  var SOURCE_MAX_S = 60; // A9: a stretch takes at most a minute of its video
  var SEGMENT_MIN_S = 1; // a piece takes at least 1 s of its video…
  var CUT_EDGE_S = 0.5; // …and, sped up, at least ½ s of the final video («Cortar»'s)
  var NEAR_S = 0.25; // the second magnet: the playhead and the edges near the handle

  function round2(value) {
    return Math.round(num(value) * 100) / 100;
  }

  function trimMinSource(speed) {
    var s = num(speed) > 0 ? num(speed) : 1;
    return Math.max(SEGMENT_MIN_S, CUT_EDGE_S * s);
  }

  function trimBounds(opts) {
    var least = trimMinSource(opts && opts.speed);
    var start = num(opts && opts.start);
    var end = num(opts && opts.end);
    var length = Math.max(num(opts && opts.length), end);
    if (opts && opts.edge === "start") {
      var low = Math.max(0, end - SOURCE_MAX_S);
      return { min: round2(low), max: round2(Math.max(end - least, low)) };
    }
    var high = Math.min(length, start + SOURCE_MAX_S);
    return { min: round2(Math.min(start + least, high)), max: round2(high) };
  }

  /* A handle dragged `dx` px (`px` px per second of the track): its new value. It starts
     at `value`; the block starts at `at` on the track (seconds of the final video) and
     its start handle's value is `from`, so the handle sits at `at + (v − from) / speed`.
     Two magnets: within `NEAR_S` of one of `targets` (the playhead, the other blocks'
     edges — track seconds) it lands exactly there; else on the ½ s of the video. Kept
     inside `min`…`max` (`trimBounds`, or the handle's `aria-valuemin`/`-max`). Returns
     `{value, at}`: the value (to the hundredth) and where the handle now sits. */
  function trimValue(opts) {
    var speed = num(opts.speed) > 0 ? num(opts.speed) : 1;
    var at = num(opts.at);
    var from = num(opts.from);
    var raw = num(opts.value) + pxToSeconds(opts.dx, opts.px) * speed;
    var here = at + (raw - from) / speed;
    var best = null;
    var bestDist = NEAR_S + 1e-9;
    (opts.targets || []).forEach(function (target) {
      var dist = Math.abs(num(target) - here);
      if (dist <= bestDist) {
        bestDist = dist;
        best = num(target);
      }
    });
    var value = best === null ? snap(raw) : from + (best - at) * speed;
    var low = opts.min === undefined ? -Infinity : num(opts.min);
    var high = opts.max === undefined ? Infinity : num(opts.max);
    value = round2(Math.min(Math.max(value, low), Math.max(high, low)));
    return { value: value, at: at + (value - from) / speed };
  }

  /* ED-14 (Deivid 2026-11-24: «no me gusta que el slider pueda salir de pantalla y de la
     linea del tiempo»; option B, «Crece sin verse»): where a dragged handle is DRAWN.
     Its value follows the pointer as always (`trimValue`, its own bounds only: 5 s for
     a photo, the video's material for a piece, the video for a text or effect), but the
     handle and the box it draws stop at the edge of what is seen of the tracks — past
     it the value keeps growing while the handle waits at the edge, and the bubble says
     the real seconds. `shift`: the px the value asks for; `handleLeft`/`handleWidth`:
     where the handle is at rest (px, the canvas's coordinates — what scrolls with the
     tracks); `viewLeft`/`viewRight`: what is seen of the tracks (the scroller's box
     inside the screen, same coordinates). Returns the px to draw — never further out
     than where it already is (a handle already past the edge stays put). */
  function pinShift(opts) {
    var shift = num(opts.shift);
    var left = num(opts.handleLeft);
    var right = left + Math.max(num(opts.handleWidth), 0);
    var most = Math.max(num(opts.viewRight) - right, 0);
    var least = Math.min(num(opts.viewLeft) - left, 0);
    return Math.min(Math.max(shift, least), most);
  }

  /* ED-14 (Deivid 2026-11-24, «sigue saliéndose»): the edges a drag may draw up to —
     what is seen of the scroller (`viewLeft`/`viewRight`, inside the screen) AND the
     track itself (`trackLeft`/`trackRight`: where its first second starts and its last
     one ends; on a desktop the scroller has room on each side for the handles, which is
     where the drag used to spill). All in the same px (the canvas's, or the viewport's). */
  function dragEdges(opts) {
    var left = Math.max(num(opts.viewLeft), num(opts.trackLeft));
    var right = Math.min(num(opts.viewRight), num(opts.trackRight));
    return { left: left, right: Math.max(right, left) };
  }

  /* What a trim drag draws (ED-14 option B, «Crece sin verse»): the handle and the box
     (the silhouette over the block) stop at `limitLeft`/`limitRight` (`dragEdges`) while
     the value goes on. `shift`: the px the value asks for; `edge` "start"/"end";
     `boxLeft`/`boxWidth`: the box the value asks for (px from the block's left);
     `handleLeft`/`handleWidth`: the handle at rest and `blockEdge`: the dragged edge of
     the block at rest (canvas px). Returns `{handle, boxLeft, boxWidth}`: the handle's
     shift to draw and the box to draw — neither past the limits (never further out than
     at rest either). */
  function trimDrawing(opts) {
    var shift = num(opts.shift);
    var limits = { viewLeft: opts.limitLeft, viewRight: opts.limitRight };
    var handle = pinShift({
      shift: shift,
      handleLeft: opts.handleLeft,
      handleWidth: opts.handleWidth,
      viewLeft: limits.viewLeft,
      viewRight: limits.viewRight,
    });
    var edgeShift = pinShift({
      shift: shift,
      handleLeft: opts.blockEdge,
      handleWidth: 0,
      viewLeft: limits.viewLeft,
      viewRight: limits.viewRight,
    });
    var boxLeft = num(opts.boxLeft);
    var boxWidth = num(opts.boxWidth);
    if (opts.edge === "start") {
      boxLeft += edgeShift - shift;
      boxWidth -= edgeShift - shift;
    } else {
      boxWidth += edgeShift - shift;
    }
    return { handle: handle, boxLeft: boxLeft, boxWidth: Math.max(boxWidth, 0) };
  }

  /* Once a drag ends, the tracks scroll so the block is seen whole if it fits, else its
     dragged edge (`edge` "start"/"end"). `blockLeft`/`blockRight` and `viewLeft`/
     `viewRight`: viewport px; `scrollLeft`/`maxScroll`: the scroller's. Returns the new
     scrollLeft (the same one when nothing needs to move). */
  function revealScroll(opts) {
    var margin = Math.max(num(opts.margin), 0);
    var lo = num(opts.viewLeft) + margin;
    var hi = num(opts.viewRight) - margin;
    var left = num(opts.blockLeft);
    var right = num(opts.blockRight);
    var delta = 0;
    if (right - left <= hi - lo) {
      if (right > hi) delta = right - hi;
      else if (left < lo) delta = left - lo;
    } else if (opts.edge === "start") {
      delta = left - lo;
    } else {
      delta = right - hi;
    }
    var next = num(opts.scrollLeft) + delta;
    return Math.round(Math.min(Math.max(next, 0), Math.max(num(opts.maxScroll), 0)));
  }

  /* A photo's seconds while its handle moves: on the ½ s magnet only (the screen keeps
     them so), inside `min`…`max` — the magnet's nearest step that fits, never past
     them. */
  function stepValue(value, min, max) {
    var low = min === undefined || min === null ? -Infinity : Math.ceil(num(min) / STEP - 1e-6) * STEP;
    var high =
      max === undefined || max === null ? Infinity : Math.floor(num(max) / STEP + 1e-6) * STEP;
    var v = snap(value);
    if (high < low) return round2(Math.min(Math.max(num(value), num(min)), num(max)));
    return round2(Math.min(Math.max(v, low), high));
  }

  /* The bubble over a dragged handle («Se ve 2,5 s», «Hasta 0:09») stays on screen: the
     px it moves sideways from centred over the handle (`center`, `width`: viewport px)
     so it sits inside `viewLeft`…`viewRight` with `margin` px to spare — 0 when it fits
     centred; wider than the view, its start goes at the left edge. */
  function bubbleShift(opts) {
    var margin = Math.max(num(opts.margin), 0);
    var width = Math.max(num(opts.width), 0);
    var lo = num(opts.viewLeft) + margin;
    var hi = num(opts.viewRight) - margin;
    var left = num(opts.center) - width / 2;
    var right = left + width;
    if (width > hi - lo) return Math.round(lo - left);
    if (left < lo) return Math.round(lo - left);
    if (right > hi) return Math.round(hi - right);
    return 0;
  }

  /* «0:04», «0:03,7», «0:03,25»: a video's handle to the hundredth, as
     `timeline_vm.clock_exact` (the bubble says «Desde 0:03,7» — ED-03 UX review). */
  function clockExact(seconds) {
    var s = Math.max(Math.round(num(seconds) * 100) / 100, 0);
    var whole = Math.floor(s + 1e-9);
    var m = Math.floor(whole / 60);
    var sec = whole % 60;
    var rest = Math.round((s - whole) * 100);
    var tail = rest > 0 ? String(rest < 10 ? "0" + rest : rest).replace(/0+$/, "") : "";
    return m + ":" + (sec < 10 ? "0" : "") + sec + (tail ? "," + tail : "");
  }

  /* The px a block is moved by right now: its inline `translateX(…px)` (written by
     `timeline-drag.js`) or its computed `matrix(…)` / `matrix3d(…)` (mid-transition);
     "", "none" or anything else is 0. The lens under the chosen block takes it off to
     find the block's resting place, then wears the same transform (Deivid,
     2026-11-16: the glass moves WITH the block, never behind it). */
  function shiftOf(transform) {
    var text = String(transform || "");
    var m = /translateX\(\s*(-?[\d.]+)px\s*\)/.exec(text);
    var two = /translate\(\s*(-?[\d.]+)px\s*,/.exec(text); // ED-04: an effect's row move
    var v = 0;
    if (m) {
      v = parseFloat(m[1]);
    } else if (two) {
      v = parseFloat(two[1]);
    } else if ((m = /^matrix(3d)?\(([^)]*)\)$/.exec(text.trim()))) {
      var parts = m[2].split(",");
      v = parseFloat(parts[m[1] ? 12 : 4]);
    }
    return isFinite(v) ? v : 0;
  }

  /* ED-04 (Deivid 2026-11-20: «su efecto cristal se separa»): the px a block is moved
     DOWN by right now — an effect held over another row (`translate(x, y)`) or settling
     there (`matrix(…)` / `matrix3d(…)`); a `translateX` or nothing is 0. The lens takes
     it off too, so it rests on the block's own row and then wears its transform. */
  function shiftYOf(transform) {
    var text = String(transform || "");
    var m = /translate\(\s*-?[\d.]+px\s*,\s*(-?[\d.]+)px\s*\)/.exec(text);
    var v = 0;
    if (m) {
      v = parseFloat(m[1]);
    } else if ((m = /^matrix(3d)?\(([^)]*)\)$/.exec(text.trim()))) {
      var parts = m[2].split(",");
      v = parseFloat(parts[m[1] ? 13 : 5]);
    }
    return isFinite(v) ? v : 0;
  }

  /* What a held block does (`data-tl-block`): a video, a photo or — ED-07 (m-25026638) —
     a «parte con IA» («ai») is a block of «Fotos y videos» and changes place («move»);
     a text or an effect slides in time («time»). */
  var MOVE_KINDS = ["video", "photo", "ai"];
  function dragMode(kind) {
    return MOVE_KINDS.indexOf(kind) >= 0 ? "move" : "time";
  }

  /* What a held block that slides in time may also do up or down: an effect changes
     row of «Efectos» (ED-04) and — m-25142725 — a reference changes row of ITS OWN
     track («Fotos / Videos / Audios de referencia»: `.q-tl__lane--refphoto`…), never
     another kind's. Only an effect opens a new row by being dropped under the last one;
     references stack in rows on their own (the screen puts one that overlaps another on
     the first free row). `rowKind(kind)` → {lanes: the rows' class, newLane}, or null. */
  var REF_KINDS = ["refphoto", "refvideo", "refaudio"];
  function rowKind(kind) {
    if (kind === "effect") return { lanes: ".q-tl__lane--effect", newLane: true };
    if (REF_KINDS.indexOf(kind) >= 0) return { lanes: ".q-tl__lane--" + kind, newLane: false };
    return null;
  }

  /* m-25142725: while a block of «Fotos y videos» is dragged, what slides with each block
     under it — a reference whole under an AI part, that part's column across the
     reference tracks (`data-tl-follow` = the part's block id). `ids`: each block's id in
     the row's order; `shifts`: `layoutShifts`' px for the others; `from`: the held one's
     place; `dx`: how far the held one is drawn (on release, its settling shift).
     → {id: px} for every block that moves (0 is left out: nothing to draw). */
  function followShifts(opts) {
    var ids = opts.ids || [];
    var shifts = opts.shifts || [];
    var out = {};
    for (var i = 0; i < ids.length; i++) {
      if (!ids[i]) continue;
      var px = i === opts.from ? num(opts.dx) : num(shifts[i]);
      if (px) out[ids[i]] = px;
    }
    return out;
  }

  /* m-25142725 «plegar» (mockup 05): an AI part dragged with the reference group folded
     carries a balloon «0:07 · sus referencias van con ella» — where it lands. `template`:
     the server's words with «{hora}»; `left`: the px from the row's start to the slot it
     takes (its start before the drag plus its settling shift); `px`: px per second.
     → the balloon's words ("" without a template). */
  function travelBalloon(opts) {
    var o = opts || {};
    var template = String(o.template || "");
    if (!template) return "";
    var px = num(o.px);
    var seconds = px > 0 ? Math.max(num(o.left) / px, 0) : 0;
    return template.replace("{hora}", clock(seconds));
  }

  /* m-25205615 (D9, «antes de crear»; Deivid 2026-12-18): the seconds handles of an AI part
     that is not created yet. Both handles change the part's WHOLE seconds (1 s magnet,
     1…10 and what the 60 s of the video leaves); the part never moves — the start handle
     dragged left makes it longer, as the end handle dragged right. The words they show
     (`words`) come from the screen (`ai_block_vm`), never from here. */
  var SECS_MIN = 1; // a part lasts at least 1 s
  var SECS_MAX = 10; // …and at most 10 s
  var SECS_KEY_FAR = 99; // Home / End: as far as the bounds go

  /* A handle dragged `dx` px (`px` px per second of the track): the part's new whole
     seconds, kept inside `min`…`max` (the handle's `aria-valuemin`/`-max`: the 60 s of the
     video may leave less than 10). The start handle works backwards: left is longer.
     `hit` says why it stopped — "ten" (10 s a part), "room" (the video's 60 s), "min" (1 s)
     — only when the pointer asked for more than the bound; "" otherwise. */
  /* m-25205615 (PR 2, after the part is created): the SAME handles trim it — `step` 0.5 (the
     magnet is a half second, not a whole one), `cap` the most it may play (the video's 60 s;
     the 10 s of a part are its plan's, not its file's) and `made` the longest THIS handle
     reaches inside what was made: a stop at it says «hit» "made" (the screen's «Hasta aquí
     llega lo que se creó», «Aquí empieza lo que se creó»), a stop short of it, "room". */
  function stepOf(opts) {
    return num(opts.step) > 0 ? num(opts.step) : 1;
  }

  function onStep(value, step) {
    return Math.round(Math.round(value / step) * step * 1000) / 1000;
  }

  // «2,5» — seconds as the owner reads them
  function comma(value) {
    return String(Math.round(num(value) * 100) / 100).replace(".", ",");
  }

  function secondsValue(opts) {
    var step = stepOf(opts);
    // m-25112921: an avatar's handle goes up to `cap` s (30), a part's to 10 (`SECS_MAX`)
    var cap = capOf(opts.cap);
    var low = Math.max(opts.min === undefined ? SECS_MIN : num(opts.min), SECS_MIN);
    var high = Math.min(opts.max === undefined ? cap : num(opts.max), cap);
    high = Math.max(high, low);
    var sign = opts.edge === "start" ? -1 : 1;
    var want = onStep(num(opts.value) + sign * pxToSeconds(opts.dx, opts.px), step);
    var hit = "";
    if (want > high) {
      if (opts.made !== undefined) hit = high >= num(opts.made) - 1e-6 ? "made" : "room";
      else hit = high < cap ? "room" : "ten";
    } else if (want < low) hit = "min";
    return { value: Math.min(Math.max(want, low), high), hit: hit };
  }

  /* The most a seconds handle may reach: its own `cap` when the row says one (an avatar:
     30), else a part's 10. */
  function capOf(raw) {
    var cap = num(raw);
    return isFinite(cap) && cap >= SECS_MIN ? Math.round(cap) : SECS_MAX;
  }

  /* The keys of a seconds handle, as a change of seconds: →/↑ one more, ←/↓ one less
     (the same on both handles), Home / End as far as the bounds go; 0 for any other key.
     One key is one `step` (a trim's ½ s) in `secondsKeyTarget`. */
  function secondsKeyDelta(key) {
    if (key === "ArrowRight" || key === "ArrowUp") return 1;
    if (key === "ArrowLeft" || key === "ArrowDown") return -1;
    if (key === "Home") return -SECS_KEY_FAR;
    if (key === "End") return SECS_KEY_FAR;
    return 0;
  }

  /* Where a key takes a seconds handle: `value` (the seconds it shows, or the last one a key
     asked for) moved by `secondsKeyDelta(key)` and kept inside `min`…`max` (the handle's
     `aria-valuemin`/`-max`; 1…10 when it says none). A whole step, always. */
  function secondsKeyTarget(opts) {
    var step = stepOf(opts);
    var cap = capOf(opts.cap);
    var low = Math.max(isFinite(opts.min) ? num(opts.min) : SECS_MIN, SECS_MIN);
    var high = Math.max(Math.min(isFinite(opts.max) ? num(opts.max) : cap, cap), low);
    var want = onStep(num(opts.value), step) + secondsKeyDelta(opts.key) * step;
    return Math.min(Math.max(onStep(want, step), low), high);
  }

  /* The part's stretch slid `dx` px (`px` px a second) later (earlier when negative) — the
     centre of the block of a part already created: `start`…`end` (s of what was made) keep
     their length, move on the half second and stay inside `0`…`made`. */
  function slideValue(opts) {
    var step = stepOf(opts);
    var length = num(opts.end) - num(opts.start);
    var moved = onStep(num(opts.start) + pxToSeconds(opts.dx, opts.px), step);
    moved = Math.min(Math.max(moved, 0), Math.max(num(opts.made) - length, 0));
    return { start: moved, end: Math.round((moved + length) * 1000) / 1000 };
  }

  /* D9 P1 = B (Deivid, 2026-12-19): the START handle of an AI part not created yet moves the
     border between the part and the block BEFORE it, in whole seconds. `value`: the part's
     seconds now; `want`: the seconds it is asked for (a drag to the left asks for more, a key
     the same). The part gains `gain` s and the block before it loses them (negative: the
     other way); what comes after does not move and the total does not change. The part stays
     in 1…10 s; the block before it may lose `prevLose` s and gain `prevGain` s (whole
     seconds, from its own limits: photo 1-5 s, video its material, another part 1-10 s).
     `hit` says why it stopped, only when the ask went past: "ten" / "min" (the part's own),
     "prev-min" (the block before cannot get any shorter) / "prev-max" (nor longer). */
  function secondsEdge(opts) {
    var value = Math.round(num(opts.value));
    var lose = Math.max(Math.floor(num(opts.prevLose) + 1e-6), 0);
    var more = Math.max(Math.floor(num(opts.prevGain) + 1e-6), 0);
    var up = Math.max(Math.min(SECS_MAX - value, lose), 0);
    var down = Math.max(Math.min(value - SECS_MIN, more), 0);
    var ask = Math.round(num(opts.want)) - value;
    var hit = "";
    if (ask > up) hit = SECS_MAX - value <= lose ? "ten" : "prev-min";
    else if (ask < -down) hit = value - SECS_MIN <= more ? "min" : "prev-max";
    var gain = Math.min(Math.max(ask, -down), up);
    return { value: value + gain, gain: gain, hit: hit };
  }

  /* The editor's rule (`room_problems`, Deivid 2026-12-18; the server's own is
     `transition_room_problems`, recipe.py): the transition INTO the part (`before`), the one
     into the next block (`after`) — frames at `fps` — and `free` more frames of its own (the
     editor's blocks ask for 9, 0.3 s) may not pass what the part lasts (`length` s). Two
     fades of 0.5 s need 2 s. It is a change over the signed «equal fits». */
  function joinsFit(opts) {
    var eaten = Math.max(num(opts.before), 0) + Math.max(num(opts.after), 0);
    if (eaten <= 0) return true;
    var frames = Math.round(Math.max(num(opts.length), 0) * (num(opts.fps) > 0 ? num(opts.fps) : 30));
    return eaten + Math.max(num(opts.free), 0) <= frames;
  }

  /* What the joins are for a part of `length` s: the frames each keeps (0 = «Corte») when
     it starts as `before`/`after` frames. While they do not fit the one on the side of the
     handle that moved goes first («start»: the one into the part; «end»: the one into the
     next block), then the other. Always judged from what they were, so a transition comes
     back as soon as it fits again — what counts is what is there at the drop. */
  function joinsKept(opts) {
    var kept = { before: Math.max(num(opts.before), 0), after: Math.max(num(opts.after), 0) };
    var order = opts.side === "start" ? ["before", "after"] : ["after", "before"];
    var cut = [];
    for (var i = 0; i < order.length && !joinsFit({
      before: kept.before, after: kept.after, length: opts.length, fps: opts.fps, free: opts.free,
    }); i++) {
      if (kept[order[i]] > 0) {
        kept[order[i]] = 0;
        cut.push(order[i]);
      }
    }
    return { before: kept.before, after: kept.after, cut: cut };
  }

  /* The bubble over a seconds handle: «{n} s · {desde} a {hasta}» (+ «· se crea de 4 s»
     under `words.below`), or the reason it stopped (`hit`). `start`: where the part starts
     in the video (s). */
  function secondsBalloon(opts) {
    var words = opts.words || {};
    var value = num(opts.value);
    if (opts.made !== undefined) {
      // a part already created (PR 2): «Usas 2,5 s de 4 s», or where what was made ends
      if (opts.hit === "made") {
        var limit = opts.edge === "start" ? words.made_start : words.made_end;
        if (limit) return String(limit);
      }
      if (opts.hit === "room" && words.room) return String(words.room);
      if (opts.hit === "min" && words.min) return String(words.min);
      return String(words.trim || "Usas {n} s de {m} s")
        .replace("{n}", comma(value))
        .replace("{m}", comma(num(opts.made)));
    }
    if (opts.hit === "ten" && words.ten) return String(words.ten);
    if (opts.hit === "room" && words.room) return String(words.room);
    if (opts.hit === "min" && words.min) return String(words.min);
    // the block before has reached ITS limit (`opts.why`: the row's own words, per kind)
    if (String(opts.hit || "").indexOf("prev") === 0 && opts.why) return String(opts.why);
    var text = String(words.bubble || "{n} s · {desde} a {hasta}")
      .replace("{n}", String(value))
      .replace("{desde}", clockExact(opts.start))
      .replace("{hasta}", clockExact(num(opts.start) + value));
    if (words.short && num(words.below) > 0 && value < num(words.below)) text += words.short;
    return text;
  }

  var api = {
    SECS_MIN: SECS_MIN,
    SECS_MAX: SECS_MAX,
    secondsValue: secondsValue,
    slideValue: slideValue,
    onStep: onStep,
    secondsEdge: secondsEdge,
    secondsKeyDelta: secondsKeyDelta,
    secondsKeyTarget: secondsKeyTarget,
    joinsFit: joinsFit,
    joinsKept: joinsKept,
    secondsBalloon: secondsBalloon,
    STEP: STEP,
    followShifts: followShifts,
    travelBalloon: travelBalloon,
    dragMode: dragMode,
    rowKind: rowKind,
    LONG_PRESS_MS: LONG_PRESS_MS,
    MOUSE_LIFT_PX: MOUSE_LIFT_PX,
    MOVE_CANCEL_PX: MOVE_CANCEL_PX,
    snap: snap,
    pxToSeconds: pxToSeconds,
    scaleOf: scaleOf,
    shiftedStart: shiftedStart,
    dropIndex: dropIndex,
    layoutShifts: layoutShifts,
    autoScrollStep: autoScrollStep,
    insideTracks: insideTracks,
    clampShift: clampShift,
    laneAt: laneAt,
    laneShift: laneShift,
    timeWhat: timeWhat,
    dropVerdict: dropVerdict,
    clampScroll: clampScroll,
    liftDecision: liftDecision,
    clock: clock,
    shiftOf: shiftOf,
    shiftYOf: shiftYOf,
    SOURCE_MAX_S: SOURCE_MAX_S,
    NEAR_S: NEAR_S,
    trimMinSource: trimMinSource,
    trimBounds: trimBounds,
    trimValue: trimValue,
    pinShift: pinShift,
    dragEdges: dragEdges,
    trimDrawing: trimDrawing,
    revealScroll: revealScroll,
    stepValue: stepValue,
    bubbleShift: bubbleShift,
    clockExact: clockExact,
    insertIndex: insertIndex,
    carriesFiles: carriesFiles,
    joinsNear: joinsNear,
    stepWidths: stepWidths,
    tickStep: tickStep,
    tickStepsOf: tickStepsOf,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.__qTimelineDragCore = api;
})(typeof window !== "undefined" ? window : null);
