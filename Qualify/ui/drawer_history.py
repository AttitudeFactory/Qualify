"""The phone's «Más» drawer in the browser (m-25434921): its history entry and its keys.

Same rule as the «Sugerencias» sheet (`layout._ASSIST_KEYS`): the open drawer adds one
entry on the same address, the browser's «atrás» takes it and closes the drawer, and any
other way of closing gives it back. Those pops are ours and no other `popstate` listener
sees them (`layout.ASSIST_POP_HOOK`): the router would rerun the page's on_load, and a
step flow would answer them as its own «atrás».

Unlike the sheet, the drawer is where the owner leaves the page from, so the app often
writes the address while our entry is on top or on its way out. The answer to the server
(closed) and the router's push arrive in either order:

* push first: it takes the place of our entry, `[screen, new]` (if the app also rewrote
  the address under the open drawer, our entry leaves first, as in the next case);
* close first, push before the pop lands: the write is kept and made again on landing;
* the pop landed already: an ordinary push.

A full navigation (`location.replace`) cannot be repeated like that: it goes through
`window.__qAfterMenu`, which runs it once our entry is gone.
"""

from __future__ import annotations

#: In the <head>, next to `ASSIST_POP_HOOK`: it wraps `history` before the router uses it.
DRAWER_HISTORY = r"""
if (!window.__qMenuPop) (function () {
  var h = window.history;
  var go = h.go.bind(h), push = h.pushState.bind(h), replace = h.replaceState.bind(h);
  var phone = window.matchMedia('(max-width: 640px)');
  var ours = null;      // the entry under ours (address, router's idx), until we land on it
  var leaving = false;  // our own «back» is on its way
  var away = 0;         // a screen's own «back» is on its way, and skips ours (its timer)
  var reopen = false;   // opened again before our «back» landed
  var after = [];       // what waits for our entry to be gone
  var writes = [];      // what the app wrote on top of ours, to repeat on the entry under it
  var shown = window.location.href;  // the address the app is showing
  var onOurs = function () { return !!(h.state && h.state.qMenu); };
  var clean = function (st) {
    if (!st || !st.qMenu) return st;
    st = Object.assign({}, st);
    delete st.qMenu;
    return st;
  };
  var isOpen = function () {
    var nav = document.getElementById('q-sidebar');
    return !!nav && nav.getAttribute('data-mobile-open') === 'true';
  };
  var press = function (sel) { var b = document.querySelector(sel); if (b) b.click(); };
  var takeBack = function () { leaving = true; go(-1); };
  var enter = function () {
    if (leaving) { reopen = true; return; }
    var st = h.state || {};
    ours = {href: window.location.href, idx: st.idx};
    if (onOurs()) return;
    // Without the sheet's mark: folding it must not take this entry for its own.
    push(Object.assign({}, st, {qMenu: true, qAssistSheet: undefined}), '');
  };
  var leave = function () {
    reopen = false;
    if (ours && onOurs() && !leaving && !away) takeBack();
  };

  h.pushState = function (st, title, url) {
    st = clean(st);
    // Something was written under the open drawer: the entry below must get it first.
    if (onOurs() && !leaving && !away && writes.length) {
      takeBack();
      press('.q-nav-backdrop');
    }
    if (!onOurs()) {
      push(st, title, url);
    } else if (leaving) {
      replace(Object.assign({}, st, {qMenu: true}), title, url);
      writes.push([push, st, window.location.href]);
    } else {
      replace(st, title, url);
      ours = null;
      writes = [];
      press('.q-nav-backdrop');  // the app moved on: the drawer never stays over it
    }
    shown = window.location.href;
  };
  h.replaceState = function (st, title, url) {
    st = clean(st);
    if (onOurs()) {
      replace(Object.assign({}, st, {qMenu: true}), title, url);
      writes.push([replace, st, window.location.href]);
    } else {
      replace(st, title, url);
    }
    shown = window.location.href;
  };
  // A screen that goes back by itself means the entry under ours. With nothing that far
  // below, the browser does nothing and no pop ever lands: stop waiting for it.
  h.go = function (n) {
    if (!(n < 0 && ours && onOurs() && !leaving)) { go(n); return; }
    clearTimeout(away);
    away = setTimeout(function () { away = 0; if (!isOpen()) leave(); }, 1000);
    go(n - 1);
  };
  h.back = function () { h.go(-1); };

  // Runs `fn` with our entry gone: now if it is not there, else when our «back» lands.
  // It always runs, once: a pop that never lands does not hold it.
  window.__qAfterMenu = function (fn) {
    if (!ours || !onOurs()) { fn(); return; }
    var done = false;
    var run = function () { if (!done) { done = true; fn(); } };
    after.push(run);
    setTimeout(run, 1000);
    if (!leaving && !away) takeBack();
  };

  // Called first on every pop; true = ours, nobody else may see it.
  window.__qMenuPop = function () {
    var under = ours, mine = leaving, skipped = away, st = h.state || {};
    clearTimeout(away);
    leaving = false;
    away = 0;
    if (onOurs()) {
      // «Adelante» onto an entry whose drawer is closed: step off it.
      ours = {href: shown, idx: st.idx};
      takeBack();
      return true;
    }
    ours = null;
    var again = reopen, todo = writes, waiting = after;
    reopen = false;
    writes = [];
    after = [];
    // `skipped`: under an open «Sugerencias» the entry it lands on looks like `under`.
    var ownPop = !skipped && !!under && window.location.href === under.href &&
                 st.idx === under.idx;
    if (ownPop) todo.forEach(function (w) { w[0](w[1], '', w[2]); });
    shown = window.location.href;
    if (waiting.length) {
      // The page is going away: no press and no router, which would talk to the server.
      waiting.forEach(function (run) { run(); });
      return true;
    }
    if (!ownPop) press('.q-nav-backdrop');
    else if (!mine) press('#q-sidebar .q-rail-close');  // the phone's «atrás»
    else if (again) enter();
    return ownPop;
  };

  // A page loaded on our entry (a reload with the drawer open) starts with it closed.
  window.addEventListener('load', function () {
    setTimeout(function () {
      if (!onOurs() || ours) return;
      ours = {href: shown, idx: h.state.idx};
      takeBack();
    }, 0);
  });
  new MutationObserver(function () {
    if (!document.getElementById('q-sidebar')) return;
    if (!isOpen()) leave();
    else if (phone.matches && (leaving || !ours)) enter();
  }).observe(document.documentElement,
             {subtree: true, attributes: true, attributeFilter: ['data-mobile-open']});
  // Wider than a phone there is no drawer to close: its entry leaves with it.
  phone.addEventListener('change', function () {
    if (!phone.matches) press('.q-nav-backdrop');
  });

  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || (e.key !== 'Escape' && e.key !== 'Tab')) return;
    var nav = phone.matches && document.querySelector('#q-sidebar[data-mobile-open="true"]');
    if (!nav) return;
    var at = document.activeElement;
    // «Cambiar de negocio» opens its list over the drawer: those keys are the list's.
    if (at && at.closest('[role="menu"], [role="dialog"], [role="alertdialog"]')) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      press('#q-sidebar .q-rail-close');
      return;
    }
    var items = Array.from(nav.querySelectorAll('a[href], button, [tabindex]'))
      .filter(function (el) {
        return !el.disabled && el.tabIndex >= 0 && el.getClientRects().length > 0;
      });
    if (!items.length) return;
    var i = items.indexOf(at), end = e.shiftKey ? 0 : items.length - 1;
    if (i >= 0 && i !== end) return;
    e.preventDefault();
    items[e.shiftKey ? items.length - 1 : 0].focus();
  });
})();
"""
