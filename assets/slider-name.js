/* m-25460982 (`ui.slider`): Radix Themes passes no props to a slider's thumb, so the
   `aria-label` given to `rx.slider` stays on the root `<span>` (no role) and the element
   with `role="slider"` has no name. This copies it onto the thumb, also after a remount
   (`key`) or when the words change. Sent by `rx.call_script` when a slider mounts; the
   guard keeps one observer. */
(function () {
  "use strict";
  if (window.__qSliderName) return;
  window.__qSliderName = true;

  function name() {
    var thumbs = document.querySelectorAll('.rt-SliderRoot[aria-label] [role="slider"]');
    for (var i = 0; i < thumbs.length; i++) {
      var words = thumbs[i].closest(".rt-SliderRoot").getAttribute("aria-label");
      if (thumbs[i].getAttribute("aria-label") !== words) {
        thumbs[i].setAttribute("aria-label", words);
      }
    }
  }

  new MutationObserver(name).observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ["aria-label"],
  });
  name();
})();
