/* m-25463539 (WCAG 2.4.11): on a step screen the sticky head and the sticky or fixed foot
   must not cover the control the keyboard lands on; the browser counts it as in view.
   Loaded with the foot itself (`ui.steps`), so the screens without the sidebar have it.
   Not CSS: a `scroll-margin` on the control is used up by any `overflow: hidden` card
   around it, and a `scroll-padding` on the panel would add to the scroll margins other
   jumps already use. */
(function () {
  if (window.__qStepFocusClear) return;
  window.__qStepFocusClear = true;

  var air = 12;
  var keys = false; // the last thing used was the keyboard

  function clear(el) {
    // a tap or a click on a field is `:focus-visible` too: only the keyboard moves the panel
    if (!keys || document.activeElement !== el) return;
    var panel = el.closest('main.q-panel');
    var slots = panel ? panel.querySelectorAll('.q-step-slot') : [];
    if (!slots.length || el.closest('.q-step-slot, .q-page-header')) return;
    var box = el.getBoundingClientRect();
    var view = panel.getBoundingClientRect();
    // No box, or out of the panel altogether (`preventScroll`): nothing covers it.
    if (!box.height || box.bottom <= view.top || box.top >= view.bottom) return;

    var top = view.top;
    panel.querySelectorAll('.q-page-header').forEach(function (head) {
      // on a phone the page header's sheet may have no box: its bar is what is pinned
      var pinned = head.getClientRects().length ? head : head.querySelector('.q-page-head-bar');
      if (pinned && pinned.getClientRects().length) {
        top = Math.max(top, pinned.getBoundingClientRect().bottom);
      }
    });
    var bottom = view.bottom;
    slots.forEach(function (slot) {
      // a frame kept mounted but hidden has a slot too, without a box
      var island = slot.firstElementChild;
      // on a phone the panel can end above the foot (the suggestions strip sits in between)
      if (island && island.getClientRects().length) {
        bottom = Math.min(bottom, island.getBoundingClientRect().top);
      }
    });

    // a control that already fills the free area has nothing to gain
    if (box.top < top && box.bottom > bottom) return;
    var by = 0;
    // the second term keeps the top of a control taller than the free area in sight
    if (box.bottom > bottom) by = Math.min(box.bottom + air - bottom, box.top - air - top);
    else if (box.top < top) by = box.top - air - top;
    if (by) panel.scrollBy({ top: by, behavior: 'instant' });
  }

  document.addEventListener('pointerdown', function () { keys = false; }, true);
  document.addEventListener('keydown', function () { keys = true; }, true);
  document.addEventListener('focusin', function (event) {
    var el = event.target;
    // a frame later: the browser's own scroll comes after the event
    window.requestAnimationFrame(function () { clear(el); });
  });
})();
