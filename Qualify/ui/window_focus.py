"""Where the keyboard focus goes when a window closes and when a chat opens (m-25434920).

Windows here (`drawer`, `rx.dialog`, `rx.alert_dialog`) are opened by state, with no Radix
trigger, and Radix only knows how to give the focus back to a trigger: without one it fell
to the top of the page. One script in the <head> covers every window, whoever draws it, so
no screen has to ask for it:

* it remembers the last control used outside each window (focus or press: Safari does not
  focus a button on click). A control inside a menu counts as the menu's button;
* when a window leaves the page and nobody took the focus, it goes back to the control that
  opened it. Radix's own return and a screen's `on_close_auto_focus` always win;
* an opener that is gone (a discarded card) hands over to its neighbour: the same control
  of the next item, or of the last one; without neighbours, the heading above where it was.
  It keeps watching for a few seconds, because the item leaves when the server answers.

Chats: a control marked with `opens_chat(id)` sends the focus to the heading marked with
`chat_heading(id)` once that chat is on screen. Only a press arms it and only once, so a
refresh never moves the focus; and a heading never opens the phone's keyboard.
"""

from __future__ import annotations

import reflex as rx

_OPENS = "data-opens-chat"
_HEADING = "data-chat-heading"


def opens_chat(chat_id: rx.Var[str]) -> dict[str, rx.Var[str]]:
    """`custom_attrs` of the control that opens that chat."""
    return {_OPENS: chat_id}


def chat_heading(chat_id: rx.Var[str]) -> dict[str, rx.Var[str]]:
    """`custom_attrs` of the text that names the open chat (add `tab_index=-1`)."""
    return {_HEADING: chat_id}


#: In the <head> (`Qualify.py`), so it hears the first press of the page.
WINDOW_FOCUS = r"""
if (!window.__qWindowFocus) (function () {
  window.__qWindowFocus = true;
  var WINDOWS = '[role="dialog"], [role="alertdialog"]';
  var LISTS = '[role="menu"], [role="listbox"]';
  var CONTROLS = 'a[href], button, input, select, textarea, summary, [role="button"], ' +
                 '[tabindex]:not([tabindex="-1"])';
  var HEADINGS = 'h1, h2, h3, h4, [role="heading"]';
  var FIELDS = 'textarea, select, [contenteditable="true"], ' +
               'input:not([type="checkbox"]):not([type="radio"]):not([type="button"])';
  var used = [];      // the last controls used, newest at the end
  var open = [];      // windows on screen: {el, from}
  var closed = new WeakMap();  // window that left -> the control that opened it
  var task = null;    // the focus we owe: {rec, path, until, wait, given, gone}
  var chat = null;    // the chat asked for: {id, from, until}
  var timer = 0;
  var keys = false;   // the last thing used was the keyboard

  var all = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };
  var name = function (el) {
    return (el.getAttribute('aria-label') || el.textContent || '').trim();
  };
  var shown = function (el) {
    return el.isConnected && el.getClientRects().length > 0 &&
      getComputedStyle(el).visibility !== 'hidden' && !el.closest('[inert]');
  };
  var ready = function (el) { return shown(el) && !el.matches(':disabled'); };
  // Production serves «/catalog/» and the app itself goes to «/catalog»: the same page.
  var here = function () { return window.location.pathname.replace(/\/+$/, ''); };
  var nowhere = function () {
    var at = document.activeElement;
    return !at || at === document.body || at === document.documentElement;
  };
  var peers = function (rec) {
    return all(rec.tag, document).filter(function (el) {
      return el.closest(WINDOWS) === rec.win && name(el) === rec.name && shown(el);
    });
  };
  // Who a control is and where it sits, read while it is still on the page.
  var record = function (el) {
    var rec = {el: el, id: el.id, tag: el.tagName, name: name(el), win: el.closest(WINDOWS)};
    rec.at = peers(rec).indexOf(el);
    rec.up = [];
    for (var at = el; at.parentElement && at !== rec.win; at = at.parentElement) {
      if (at.tagName === 'MAIN' || at === document.body) break;
      rec.up.push({el: at, parent: at.parentElement, cls: at.className,
                   n: Array.prototype.indexOf.call(at.parentElement.children, at)});
    }
    return rec;
  };
  // A menu closes before its window opens: its button is the opener.
  var owner = function (el) {
    for (var list = el.closest(LISTS); list; list = el.closest(LISTS)) {
      var by = document.getElementById(list.getAttribute('aria-labelledby') || '') ||
               (list.id && document.querySelector('[aria-controls="' + CSS.escape(list.id) + '"]'));
      if (!by || by === el) return null;
      el = by;
    }
    return el;
  };
  var note = function (target) {
    if (!target || !target.closest) return;
    var el = target.closest(CONTROLS);
    el = el && owner(el);
    if (!el) return;
    used = used.filter(function (rec) { return rec.el !== el; }).slice(-7);
    used.push(record(el));
  };

  // The item left: the same control of the item now in its place, or the heading above.
  var near = function (rec) {
    var same = peers(rec).filter(ready);
    if (same.length) return same[Math.min(Math.max(rec.at, 0), same.length - 1)];
    for (var i = 0; i < rec.up.length; i++) {
      var lost = rec.up[i];
      if (!lost.parent.isConnected) continue;
      var like = lost.el.isConnected || !lost.cls ? [] :
        Array.prototype.filter.call(lost.parent.children, function (el) {
          return el.className === lost.cls && all(CONTROLS, el).some(ready);
        });
      if (like.length) {
        return all(CONTROLS, like[Math.min(lost.n, like.length - 1)]).filter(ready)[0];
      }
      var titles = all(HEADINGS, rec.win || document.querySelector('main')).filter(shown);
      var above = titles.filter(function (el) {
        return lost.parent.contains(el) ||
          (lost.parent.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_PRECEDING);
      });
      return above.pop() || titles[0] || null;
    }
    return all('main h1').filter(shown)[0] || null;
  };
  var give = function (el, still) {
    if (!el.matches(CONTROLS) && !el.hasAttribute('tabindex')) el.setAttribute('tabindex', '-1');
    // Who is not on the keyboard sees nothing move.
    el.focus({preventScroll: still || !keys});
    return document.activeElement === el;
  };

  // Gives back what is owed. `now`: do not wait for a busy opener.
  var settle = function (now) {
    if (here() !== task.path) { task = null; return; }
    if (!nowhere()) { task.given = true; return; }
    // Given back and lost again (its item left meanwhile): from the last control used.
    var rec = task.given && used.length ? used[used.length - 1] : task.rec;
    // It was in a window that is gone too: whoever opened that one.
    while (rec && rec.win && !rec.win.isConnected) rec = closed.get(rec.win);
    if (!rec) { task = null; return; }
    // Never behind a window that is still open.
    var top = open[open.length - 1];
    if (top && rec.win !== top.el) return;
    var el = rec.el.isConnected ? rec.el : (rec.id && document.getElementById(rec.id)) || rec.el;
    if (!ready(el)) {
      if (!now && shown(el) && Date.now() < task.wait) return;
      el = near(rec);
      // A list that is being drawn again has no items for a moment: the heading waits.
      if (el && !now && !el.matches(CONTROLS)) {
        task.gone = task.gone || Date.now();
        if (Date.now() - task.gone < 1500) return;
      }
    }
    // A field would open the keyboard of a phone.
    if (!el || (el.matches(FIELDS) && window.matchMedia('(pointer: coarse)').matches)) {
      task = null;
      return;
    }
    task.given = give(el);
  };
  var enter = function () {
    var at = document.activeElement;
    // The owner is already somewhere else.
    if (!nowhere() && at !== chat.from && at.isConnected) { chat = null; return; }
    var title = all('[data-chat-heading="' + CSS.escape(chat.id) + '"]').filter(shown)[0];
    if (!title) return;
    chat = null;
    give(title, true);
  };
  var tick = function () {
    var now = Date.now();
    if (task) settle(false);
    if (task && now > task.until) task = null;
    if (chat) enter();
    if (chat && now > chat.until) chat = null;
    if (!task && !chat) { clearInterval(timer); timer = 0; }
  };
  var watch = function () { if (!timer) timer = setInterval(tick, 80); };

  // Radix hangs each window from <body>; what it does with the focus comes right after.
  var look = function () {
    open = open.filter(function (win) {
      if (win.el.isConnected) return true;
      closed.set(win.el, win.from);
      task = {rec: win.from, path: win.path, until: Date.now() + 10000,
              wait: Date.now() + 3000, given: false};
      watch();
      return false;
    });
    all(WINDOWS).forEach(function (el) {
      if (open.some(function (win) { return win.el === el; })) return;
      var from = used.filter(function (rec) { return !el.contains(rec.el); }).pop();
      open.push({el: el, from: from, path: here()});
      chat = null;
    });
  };
  var start = function () {
    new MutationObserver(look).observe(document.body, {childList: true});
    look();
  };
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);

  document.addEventListener('focusin', function (e) { note(e.target); }, true);
  document.addEventListener('pointerdown', function (e) {
    keys = false;
    task = null;
    note(e.target);
  }, true);
  document.addEventListener('keydown', function (e) {
    keys = true;
    // Tab with the focus still owed: it starts from there, not from the top.
    if (e.key === 'Tab' && task && nowhere()) settle(true);
  }, true);
  document.addEventListener('click', function (e) {
    note(e.target);
    var row = e.target.closest && e.target.closest('[data-opens-chat]');
    if (!row) return;
    chat = {id: row.getAttribute('data-opens-chat'), from: document.activeElement,
            until: Date.now() + 20000};
    watch();
  }, true);
})();
"""
