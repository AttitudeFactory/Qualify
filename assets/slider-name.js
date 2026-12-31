/* m-25460982 (`ui.slider`): Radix Themes passes no props to a slider's thumb, so the
   `aria-label` given to `rx.slider` stays on the root `<span>` (no role) and the element
   with `role="slider"` has no name. This copies it onto the thumb, also after a remount
   (`key`) or when the words change. Sent by `rx.call_script` when a slider mounts; the
   flag keeps one observer, which leaves once the document has no slider, so the next mount
   installs it again. A slider with several thumbs keeps Radix's own names. */
(function () {
  "use strict";
  if (window.__qSliderName) return;
  window.__qSliderName = true;

  var watch = new MutationObserver(name);

  function name() {
    var roots = document.querySelectorAll(".rt-SliderRoot");
    if (!roots.length) {
      watch.disconnect();
      window.__qSliderName = false;
      return;
    }
    for (var i = 0; i < roots.length; i++) {
      var words = roots[i].getAttribute("aria-label");
      var thumbs = roots[i].querySelectorAll('[role="slider"]');
      if (!words || thumbs.length !== 1) continue;
      if (thumbs[0].getAttribute("aria-label") !== words) {
        thumbs[0].setAttribute("aria-label", words);
      }
    }
  }

  watch.observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ["aria-label"],
  });
  name();
})();
