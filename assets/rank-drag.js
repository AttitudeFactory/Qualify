/* Brand Kit, Resultados e insights: the influence ranking (§ requests 2026-09-29).

   The referente / competencia cards (`.q-rank-card`) sit in a grid read left to right
   and top to bottom — that reading order is the influence order. Same two gestures and
   the same motion as the deck (`deck-drag.js`, "Referente, competencia o detractor"):
     - press and release quickly, without moving → CLICK: opens the profile
       (`data-profile-url`) in a new tab.
     - press and HOLD STILL for `LONG_PRESS_MS` → ARMS the drag: the card grows to 105%
       (`.q-armed`), then to 110% the moment it moves (`.q-moving`) and follows the
       pointer (`.q-dragging`) — scale only, no tilt.
     - moving more than `MOVE_CANCEL_PX` before the hold armed it → neither: most likely
       a scroll, so the page keeps it.
   An armed press never ends in a click (m-25463198): the one the browser sends after its
   release is swallowed, so it cannot flip a `<label>`'s control under the pointer.

   The list makes room LIVE (§ request 2026-10-05, "hay un pequeño delay al momento de
   cambiar de posición, muy feo"). It used to wait: the card flew onto its target, the
   drop went to the server, and only once React had re-rendered the new order did the
   rest slide — so the card sat on top of another one for a whole round trip. Now, while
   the card is held, the cards of the SAME grid and group (`data-rank-group`: bucket +
   pinned/rest) slide out of the way of the slot under the pointer (`.q-shifting`), the
   way a sortable list does. Released, the card settles into the free slot, and only
   then does the target receive the synthetic `drop` (`rank_drop` moves it server-side).
   When React re-renders, the screen already shows that order, so every transform is
   cleared in the same task — before a paint — and nothing visibly moves. Released
   outside the grid, or back on its own slot, everything springs back
   (`.q-drag-return`). Cards of another group never react, so an account added by hand
   (pinned) only moves among the pinned, a searched one only among the searched.

   The ordering stays server-side: arming dispatches `dragstart` on the card (Reflex
   `on_drag_start` → `rank_pick`) and the target's `on_drop` (`rank_drop`) moves it.
   Loaded once for every page and delegated at the document level, so it survives React
   re-rendering the grid after each move. Styled in `qualify.css` ("Influence ranking").

   ACROSS COLUMNS (the Brand Kit editor's board, § request 2026-11-03): when the cards
   sit in columns (`[data-rank-column]` — Te inspira / Compite contigo / No va contigo,
   `md` up only), a held card carried over ANOTHER column re-classifies the account
   there. That column lights up (`data-over`), the card's own list closes back (no
   reorder while it is over another list), and on release the card fades where it is
   — or, with `rank-flip.js` loaded, travels from where it was released to its new slot
   — and the column receives a synthetic `drop` (`drop_on_column` — the account lands
   LAST in that list, server-side, as `rank_pick` already said which one it is). Every
   transform is cleared once the card shows up inside that column.
   Touch: the same long press arms it; the card's `touch-action: pan-y` lets the page
   scroll until then, and once armed `touchmove` is cancelled so the finger drags the
   card, sideways to another column included. On a phone the board shows one list at a
   time (no columns), so a card there only reorders.

   Sent by `rx.call_script` when the ranking mounts (`_ranking_panel`, the editor's
   board), since the app's head scripts were measured not to load (2026-10-01) — hence
   the guard: one set of document listeners, however many times it is sent. */
(function () {
  "use strict";
  if (window.__qRankDrag) return;
  window.__qRankDrag = true;

  var CARD = ".q-rank-card";
  var HANDLE = "[data-rank-handle]";
  var COLUMN = "[data-rank-column]";
  var LONG_PRESS_MS = 320; // same hold as the deck
  var MOVE_CANCEL_PX = 10;
  var SETTLE_MS = 180; // must match `.q-rank-release`'s transform transition
  var RETURN_MS = 420; // must outlast `.q-drag-return`'s transition
  var OUTSIDE_PX = 32; // this far outside the grid, a release puts everything back
  var GIVE_UP_MS = 2500; // no new order came back (a failed move): put everything back
  var CLICK_WAIT_MS = 300; // the click of a release comes right after it, or never

  var drag = null;
  var clickTimer = 0;

  /* One click, right after an armed press is released. `detail` 0 is the keyboard (or a
     script), never that click. Capture on the document: before React and the label. */
  function swallowClick(e) {
    if (e.detail === 0) return;
    e.preventDefault();
    e.stopPropagation();
    stopSwallowing();
  }

  function stopSwallowing() {
    window.clearTimeout(clickTimer);
    document.removeEventListener("click", swallowClick, true);
  }

  function swallowNextClick() {
    stopSwallowing();
    document.addEventListener("click", swallowClick, true);
    clickTimer = window.setTimeout(stopSwallowing, CLICK_WAIT_MS);
  }

  // a new press means that click is not coming: what follows is a genuine one
  document.addEventListener("pointerdown", stopSwallowing, true);

  function sameGroup(card) {
    var group = card.getAttribute("data-rank-group");
    return Array.prototype.filter.call(document.querySelectorAll(CARD), function (c) {
      return c.getAttribute("data-rank-group") === group;
    });
  }

  function keyOf(card) {
    return card.getAttribute("data-rank-key");
  }

  /* Each peer's slot as drawn when the drag armed, in page coordinates — the slots do
     not move while the cards in them slide, so they are measured once. */
  function measure(peers) {
    var sx = window.scrollX;
    var sy = window.scrollY;
    return peers.map(function (peer) {
      var r = peer.getBoundingClientRect();
      return { left: r.left + sx, top: r.top + sy, right: r.right + sx, bottom: r.bottom + sy };
    });
  }

  /* The slot under the pointer; between slots, the one it was over last; well outside
     the grid, its own (the drag would put nothing anywhere). */
  function slotAt(d, x, y) {
    var px = x + window.scrollX;
    var py = y + window.scrollY;
    var box = d.box;
    if (
      px < box.left - OUTSIDE_PX ||
      px > box.right + OUTSIDE_PX ||
      py < box.top - OUTSIDE_PX ||
      py > box.bottom + OUTSIDE_PX
    ) {
      return d.from;
    }
    for (var i = 0; i < d.slots.length; i++) {
      var s = d.slots[i];
      if (px >= s.left && px <= s.right && py >= s.top && py <= s.bottom) return i;
    }
    return d.to;
  }

  /* Where the card in slot `i` goes once the held card moves from `from` to `to` —
     `_move_in_ranking`'s remove-then-insert, the same move `rank_drop` makes. */
  function shiftedIndex(i, from, to) {
    if (from < to && i > from && i <= to) return i - 1;
    if (to < from && i >= to && i < from) return i + 1;
    return i;
  }

  function offset(d, fromSlot, toSlot) {
    var a = d.slots[fromSlot];
    var b = d.slots[toSlot];
    return "translate(" + (b.left - a.left) + "px, " + (b.top - a.top) + "px)";
  }

  /* Slide the other cards out of the held card's way. */
  function makeRoom(d) {
    d.peers.forEach(function (peer, i) {
      if (peer === d.card) return;
      var j = shiftedIndex(i, d.from, d.to);
      peer.style.transform = j === i ? "" : offset(d, i, j);
    });
  }

  /* The column (another one than the card's own) under the pointer, or null. The held
     card has `pointer-events: none` (`.q-dragging`), so what is under it is found. */
  function otherColumnAt(d, x, y) {
    if (!d.column) return null;
    var el = document.elementFromPoint(x, y);
    var column = el && el.closest ? el.closest(COLUMN) : null;
    return column && column !== d.column ? column : null;
  }

  function setTarget(d, column) {
    if (d.target === column) return;
    if (d.target) d.target.removeAttribute("data-over");
    if (column) column.setAttribute("data-over", "true");
    d.target = column;
  }

  /* Released over another column: the column takes the `drop`. With `rank-flip.js`
     loaded (the editor's board), the card stays where it was released and, once React
     shows it inside that column, travels from there to its new slot. Without it, it
     fades and everything is reset once it lands (or after `GIVE_UP_MS`, a move the
     server never confirmed). */
  function dropOnColumn(d) {
    var column = d.target;
    var key = keyOf(d.card);
    column.removeAttribute("data-over");
    d.peers.forEach(function (peer) {
      if (peer !== d.card) reset(peer);
    });
    if (window.__qRankFlip) {
      window.__qRankFlip.drop(
        key,
        column.getAttribute("data-rank-column"),
        d.card.getBoundingClientRect()
      );
      drag = null;
      column.dispatchEvent(new Event("drop", { bubbles: true, cancelable: true }));
      return;
    }
    d.card.classList.add("q-rank-leaving");
    var done = false;
    function landed() {
      return Array.prototype.some.call(column.querySelectorAll(CARD), function (c) {
        return keyOf(c) === key;
      });
    }
    function finish() {
      if (done) return;
      done = true;
      observer.disconnect();
      document.querySelectorAll(CARD).forEach(function (card) {
        card.classList.remove("q-rank-leaving");
        reset(card);
      });
    }
    var observer = new MutationObserver(function () {
      if (landed()) finish();
    });
    observer.observe(document.body, { childList: true, subtree: true });
    window.setTimeout(finish, GIVE_UP_MS);
    drag = null;
    column.dispatchEvent(new Event("drop", { bubbles: true, cancelable: true }));
  }

  function openProfile(card) {
    var url = card.getAttribute("data-profile-url");
    if (url) window.open(url, "_blank", "noopener,noreferrer");
  }

  function arm() {
    if (!drag) return;
    var d = drag;
    d.armed = true;
    d.peers = sameGroup(d.card);
    d.slots = measure(d.peers); // before the card scales up
    d.box = d.slots.reduce(
      function (acc, s) {
        return {
          left: Math.min(acc.left, s.left),
          top: Math.min(acc.top, s.top),
          right: Math.max(acc.right, s.right),
          bottom: Math.max(acc.bottom, s.bottom),
        };
      },
      { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity }
    );
    d.from = d.to = d.peers.indexOf(d.card);
    d.column = d.card.closest(COLUMN); // null outside the editor's board
    d.target = null;
    d.peers.forEach(function (peer) {
      if (peer !== d.card) peer.classList.add("q-shifting");
    });
    d.card.classList.add("q-dragging", "q-armed");
    document.body.setAttribute("data-rank-dragging", "true");
    d.card.dispatchEvent(new Event("dragstart", { bubbles: true, cancelable: true }));
    if (window.navigator && window.navigator.vibrate) window.navigator.vibrate(12);
  }

  /* Back to a plain card, with no transition — the screen already shows where it is. */
  function reset(card) {
    card.classList.remove(
      "q-dragging",
      "q-armed",
      "q-moving",
      "q-rank-release",
      "q-drag-return",
      "q-shifting"
    );
    card.style.transition = "none";
    card.style.transform = "";
    void card.offsetWidth; // flush, so the next change animates again
    card.style.transition = "";
  }

  /* Everything springs back to where it was (released outside, on its own slot, or a
     move the server never confirmed). */
  function putBack(cards) {
    cards.forEach(function (card) {
      card.classList.remove("q-armed", "q-moving", "q-rank-release", "q-shifting");
      card.classList.add("q-drag-return");
      card.style.transform = "";
    });
    window.setTimeout(function () {
      cards.forEach(reset);
    }, RETURN_MS);
  }

  /* The group's keys in the order the screen shows once the move lands. */
  function expectedOrder(d) {
    var keys = d.peers.map(keyOf);
    var moved = keys.splice(d.from, 1)[0];
    keys.splice(d.to, 0, moved);
    return keys;
  }

  /* Once React has put the new order in the DOM — checked on every mutation, so an
     unrelated re-render is not mistaken for it — clear every transform at once. The
     observer runs before the browser paints, so the cleared frame is never drawn wrong. */
  function clearWhenReordered(d) {
    var group = d.card.getAttribute("data-rank-group");
    var want = expectedOrder(d).join("|");
    var done = false;
    var observer = new MutationObserver(check);
    function current() {
      return Array.prototype.filter
        .call(document.querySelectorAll(CARD), function (c) {
          return c.getAttribute("data-rank-group") === group;
        })
        .map(keyOf)
        .join("|");
    }
    function check() {
      if (done || current() !== want) return;
      done = true;
      observer.disconnect();
      document.querySelectorAll(CARD).forEach(reset);
    }
    // the whole page: a row may land in another container (the WhatsApp menu's
    // answers cross the line into «Más preguntas», m-24955644)
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["data-rank-key"],
      characterData: true,
    });
    window.setTimeout(function () {
      if (done) return;
      done = true;
      observer.disconnect();
      putBack(d.peers);
    }, GIVE_UP_MS);
  }

  document.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    var card = e.target.closest(CARD);
    var control = e.target.closest("a, button, input, textarea");
    // a control never drags — except a row's handle (`ui.sort_handle`), a button too
    if (!card || (control && !control.matches(HANDLE))) return;
    if (drag) return; // a drop still settling
    drag = {
      card: card,
      id: e.pointerId,
      x0: e.clientX,
      y0: e.clientY,
      armed: false,
      moving: false,
      aborted: false,
      peers: [],
      slots: [],
      box: null,
      from: -1,
      to: -1,
      // a row's handle (`data-rank-handle`, «Ordenar tu menú») lifts at once: it is
      // nothing else, and its `touch-action: none` already keeps the page still
      timer: window.setTimeout(arm, e.target.closest(HANDLE) ? 0 : LONG_PRESS_MS),
    };
  });

  document.addEventListener(
    "pointermove",
    function (e) {
      if (!drag || e.pointerId !== drag.id || drag.aborted || drag.released) return;
      var dx = e.clientX - drag.x0;
      var dy = e.clientY - drag.y0;
      if (!drag.armed) {
        if (Math.hypot(dx, dy) > MOVE_CANCEL_PX) {
          window.clearTimeout(drag.timer);
          drag.aborted = true;
        }
        return;
      }
      e.preventDefault();
      if (!drag.moving) {
        drag.moving = true;
        drag.card.classList.add("q-moving"); // 105% → 110%, eased by CSS
      }
      // no tilt (§ request 2026-09-29, "solo quiero el scale"): the card only follows
      drag.card.style.transform = "translate(" + dx + "px, " + dy + "px)";
      var column = otherColumnAt(drag, e.clientX, e.clientY);
      setTarget(drag, column);
      // over another list: the card's own list closes back, nothing reorders
      var to = column ? drag.from : slotAt(drag, e.clientX, e.clientY);
      if (to !== drag.to) {
        drag.to = to;
        makeRoom(drag);
      }
    },
    { passive: false }
  );

  /* Once armed, a touch must not scroll the page under the card. */
  document.addEventListener(
    "touchmove",
    function (e) {
      if (drag && drag.armed) e.preventDefault();
    },
    { passive: false }
  );

  /* Keyboard: the card is focusable (`tabindex=0`) and Enter opens the profile, like
     the click does. */
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || !e.target.matches || !e.target.matches(CARD)) return;
    e.preventDefault();
    openProfile(e.target);
  });

  /* A focused handle (`ui.sort_handle`) takes Espacio, ↑/↓ and Escape — the screen's
     state lifts, moves and puts the row back: the page must not scroll (nor the button
     click) under those keys as well. */
  document.addEventListener("keydown", function (e) {
    if (!e.target.matches || !e.target.matches(HANDLE)) return;
    if ([" ", "Spacebar", "Enter", "ArrowUp", "ArrowDown", "Escape"].indexOf(e.key) !== -1) {
      e.preventDefault();
    }
  });

  /* A long press on a phone must not open the browser's own menu on the card. */
  document.addEventListener("contextmenu", function (e) {
    if (e.target.closest && e.target.closest(CARD)) e.preventDefault();
  });

  function release(e) {
    if (!drag || e.pointerId !== drag.id || drag.released) return;
    var d = drag;
    window.clearTimeout(d.timer);

    if (!d.armed) {
      drag = null;
      // a quick press-release with no meaningful movement: a click, not a drag
      if (!d.aborted && e.type !== "pointercancel") openProfile(d.card);
      return;
    }

    // before every way out below; a cancelled pointer sends no click
    if (e.type === "pointerup") swallowNextClick();
    document.body.removeAttribute("data-rank-dragging");
    d.card.classList.remove("q-armed", "q-moving");

    if (d.target && e.type !== "pointercancel") {
      dropOnColumn(d);
      return;
    }
    setTarget(d, null);

    if (e.type === "pointercancel" || d.to === d.from) {
      drag = null;
      putBack(d.peers);
      return;
    }

    // settle into the free slot — the rest already made room — and only then tell the
    // server, so the re-render lands under a screen that already shows it
    d.released = true;
    var target = d.peers[d.to];
    d.card.classList.add("q-rank-release");
    d.card.style.transform = offset(d, d.from, d.to);
    window.setTimeout(function () {
      drag = null;
      clearWhenReordered(d);
      target.dispatchEvent(new Event("drop", { bubbles: true, cancelable: true }));
    }, SETTLE_MS);
  }

  document.addEventListener("pointerup", release);
  document.addEventListener("pointercancel", release);
})();
