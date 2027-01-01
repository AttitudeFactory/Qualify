// m-25389196: a screen with changes nobody saved asks before a link of the app takes the
// owner away. The browser's own warning (`close_guard`) only covers closing or reloading.
//
// While a `[data-leave-ask]` button is on the page, a plain tap on a link to another page of
// this app does not follow it: its address waits in `window.__qLeaveTo` and the button is
// pressed, so the screen's state asks. Another tab, a download, another site or the same page
// go on as always, and so does a link marked `data-leave-keep`: the screen keeps the changes
// for the way back.
(function () {
  if (window.__qLeaveLinks) return;
  window.__qLeaveLinks = true;
  document.addEventListener(
    "click",
    function (e) {
      if (e.defaultPrevented || e.button !== 0) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var link = e.target && e.target.closest && e.target.closest("a[href]");
      var ask = link && document.querySelector("[data-leave-ask]");
      if (!ask || link.hasAttribute("download") || link.hasAttribute("data-leave-keep")) return;
      if (link.target && link.target !== "_self") return;
      var to = new URL(link.href, location.href);
      if (to.origin !== location.origin) return;
      if (to.pathname === location.pathname && to.search === location.search) return;
      e.preventDefault();
      e.stopPropagation();
      window.__qLeaveTo = to.pathname + to.search + to.hash;
      ask.click();
    },
    true
  );
})();
