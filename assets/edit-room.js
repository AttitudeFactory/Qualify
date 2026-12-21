/* «Arma tu video»: what the sticky preview and the timeline's bar need to know about each
   other. The preview does NOT get the height the step leaves any more (Deivid, 2026-12-18,
   m-25362402): it has its own, from the screen's height, in `assets/qualify-creative.css`.

   m-25026638 (second live test): this writes the sticky preview's own height in
   `--q-edit-preview-h` (stacked only; on a wide step the preview scrolls with the page),
   so a panel or a field scrolled into view stops UNDER the preview, never behind it
   (`scroll-margin-top` in `assets/qualify-creative.css`).

   m-25026636 (live test): the timeline's bar (`.q-edit__bar`) pins right under that
   preview while stacked, so `--q-edit-bar-h` (its height) joins the panel's
   `scroll-margin-top`. Measured again when a size changes. */
(function () {
  "use strict";
  // The phone's layout: a step narrower than the container query's 46rem. On a wide
  // step the preview is centred over the timeline and the CSS sizes it (Deivid,
  // 2026-11-16) — one column at every size now, so the width decides, not the boxes.
  var WIDE_REM = 46;

  function stacked(edit) {
    var host = edit.closest(".q-edit-host") || edit.parentElement;
    if (!host || !edit.querySelector(".q-edit__preview")) return false;
    var rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    return host.getBoundingClientRect().width < WIDE_REM * rem;
  }

  function room(edit, name, el) {
    var h = el ? Math.ceil(el.getBoundingClientRect().height) : 0;
    var set = edit.style.getPropertyValue(name);
    if (h > 0) {
      if (set !== h + "px") edit.style.setProperty(name, h + "px");
    } else if (set) edit.style.removeProperty(name);
  }

  // the sticky preview's height — where the bar pins, and the panel's
  // `scroll-margin-top` — and the pinned bar's (m-25026636), "" = none
  function previewRoom(edit, on) {
    room(edit, "--q-edit-preview-h", on ? edit.querySelector(".q-edit__preview") : null);
    room(edit, "--q-edit-bar-h", on ? edit.querySelector(".q-edit__bar") : null);
  }

  function fit(edit) {
    if (!edit.isConnected) return;
    // an older page may have left the removed frame height behind
    edit.style.removeProperty("--q-edit-frame-h");
    previewRoom(edit, stacked(edit));
  }

  function attach(edit) {
    if (edit.__qRoom) {
      fit(edit);
      return;
    }
    var pending = false;
    function later() {
      if (pending) return;
      pending = true;
      window.requestAnimationFrame(function () {
        pending = false;
        if (!edit.isConnected) {
          if (edit.__qRoom) edit.__qRoom.disconnect();
          window.removeEventListener("resize", later);
          return;
        }
        fit(edit);
      });
    }
    edit.__qRoom = window.ResizeObserver ? new ResizeObserver(later) : { disconnect: function () {} };
    if (window.ResizeObserver) {
      var timeline = edit.querySelector(".q-edit__timeline");
      if (timeline) edit.__qRoom.observe(timeline);
      var preview = edit.querySelector(".q-edit__preview");
      if (preview) edit.__qRoom.observe(preview);
      var pinned = edit.querySelector(".q-edit__bar");
      if (pinned) edit.__qRoom.observe(pinned);
      edit.__qRoom.observe(edit);
    }
    window.addEventListener("resize", later);
    later();
  }

  window.__qEditRoom = function () {
    var all = document.querySelectorAll(".q-edit--timeline");
    for (var i = 0; i < all.length; i++) attach(all[i]);
  };
  window.__qEditRoom();
})();
