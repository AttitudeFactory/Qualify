/* m-25453527: two things CSS alone cannot do around an open chat (≥ 1024 px).

   The list (`#q-inbox-list`) takes the chat's height and scrolls inside, so the open chat's
   row can be out of sight.

   * The list alone is scrolled (`scrollTop`, never `scrollIntoView`, which would move the
     page's panel too), as `block: "nearest"`. Once per chat opened (tap, keyboard or
     address), the first time the list is drawn beside it: a row that only shows up later
     («Ver más», the 15 s refresh, another filter) never pulls the list. Until the owner
     scrolls it, a change in the list's height keeps that row in sight.
   * `data-more` while there are chats below: the CSS fades the foot of the list.

   The reply tools (`.q-reply-tools`) take one sideways row on a short window. Chromium does
   not scroll to a focused control that is partly in sight (32 px count as seen), so the one
   reached by keyboard is brought whole, clear of the fade. A press moves nothing: the
   control would slide from under the pointer.

   One set of observers for the life of the page; client navigation only swaps the list. */
(function () {
  "use strict";
  if (window.__qInboxChat) return;
  window.__qInboxChat = true;

  var FADE = 32; // px, the 2rem of the CSS fade
  var wide = window.matchMedia("(min-width: 1024px)");
  var list = null;
  var chat = ""; // the open chat already dealt with: its row is brought into sight once
  var follow = false; // it was, and the owner has not scrolled since: keep it there
  var height = 0; // the list's height the ResizeObserver has dealt with
  var wrote = null; // the scrollTop set here, until its `scroll` event arrives
  var frame = 0;

  function row() {
    return list.querySelector('[aria-current="true"]');
  }

  function fade() {
    list.toggleAttribute("data-more", list.scrollHeight - list.clientHeight - list.scrollTop > 1);
  }

  function reveal(current) {
    if (!wide.matches) return;
    var box = list.getBoundingClientRect();
    var item = current.getBoundingClientRect();
    var above = item.top - box.top;
    var below = item.bottom - box.bottom + (current.nextElementSibling ? FADE : 0);
    var from = list.scrollTop;
    if (above < 0) list.scrollTop += above;
    else if (below > 0) list.scrollTop += Math.min(below, above);
    if (list.scrollTop !== from) wrote = list.scrollTop;
    follow = true;
  }

  var sizes = new ResizeObserver(function () {
    if (!list) return;
    height = list.clientHeight;
    var current = follow && row();
    if (current) reveal(current);
    fade();
  });

  function sync() {
    frame = 0;
    var found = document.getElementById("q-inbox-list");
    if (found !== list) {
      if (list) sizes.unobserve(list);
      list = found;
      follow = false;
      wrote = null;
      if (list) {
        height = list.clientHeight;
        sizes.observe(list);
      }
    }
    var open = document.querySelector(".q-wa-chats--open");
    if (!open) {
      chat = "";
      follow = false;
    }
    if (!list) return;
    // the chat's header names it, whether or not its row is among those loaded
    var heading = open && open.querySelector("[data-chat-heading]");
    var id = heading ? heading.getAttribute("data-chat-heading") : "";
    if (id && id !== chat) {
      chat = id;
      follow = false;
      var current = row();
      if (current) reveal(current);
    }
    fade();
  }

  new MutationObserver(function () {
    if (!frame) frame = window.requestAnimationFrame(sync);
  }).observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ["aria-current", "class", "data-chat-heading"],
  });

  // `scroll` does not bubble: heard on its way down
  document.addEventListener(
    "scroll",
    function (event) {
      if (!list || event.target !== list) return;
      // not the owner's: the write made here, or the browser fitting a new height that the
      // ResizeObserver (which comes after `scroll`) has yet to deal with
      if (list.scrollTop !== wrote && list.clientHeight === height) follow = false;
      wrote = null;
      fade();
    },
    true,
  );

  document.addEventListener("focusin", function (event) {
    var tool = event.target;
    var tools = wide.matches && tool.closest(".q-wa-chats--open .q-reply-tools");
    if (!tools || !tool.matches(":focus-visible")) return;
    var box = tools.getBoundingClientRect();
    var item = tool.getBoundingClientRect();
    var before = item.left - box.left;
    var after = item.right - box.right + FADE;
    if (before < 0) tools.scrollLeft += before;
    else if (after > 0) tools.scrollLeft += Math.min(after, before);
  });
})();
