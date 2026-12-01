/* The «new message» sound (m-25192045, épica m-25192035 nivel 1).
 *
 * One global helper, `window.qualifyChime`, loaded once per document by the app shell
 * (`Qualify/message_sound_ui.py`). The sound is synthesised with WebAudio (two short
 * sine notes) — no audio file, no library.
 *
 * - `ring({t, at, now})` — called by the server (`PendingState` heartbeat) when a
 *   customer wrote. Ignored when muted, when the message is older than this page
 *   (a reload never replays), or when another tab of this browser already sounded
 *   that instant for that business (localStorage, namespaced by tenant).
 * - `enable()` / `mute()` / `test()` — the buttons of the notice and of
 *   «Ajustes de chats»; `later()` — the notice's «Ahora no»: hides the notice for this
 *   tab (sessionStorage), the sound stays on.
 *
 * Browsers start audio «suspended» until the person touches the page (autoplay policy;
 * iPhone Safari is the strictest). Every tap or key anywhere tries to unlock it, so the
 * first ordinary tap is enough; until then <html data-chime-audio="locked"> shows the
 * notice. A browser that cannot create the audio player at all is `none` (no notice). The preference is per browser (`qualify:chime-muted`, no business data).
 * Every storage access is wrapped: a private window or blocked storage only loses the
 * preference, never breaks the page.
 */
(function () {
  "use strict";
  if (window.qualifyChime) return;

  var PREF_KEY = "qualify:chime-muted";
  var LATER_KEY = "qualify:chime-later";
  var HEARD_PREFIX = "qualify:";
  var HEARD_SUFFIX = ":chime-heard";
  var loadedAt = Date.now();
  var ctx = null;
  var broken = false; // the browser refused to create the audio player
  var laterHere = false; // «Ahora no» when sessionStorage is blocked
  var AudioCtor = window.AudioContext || window.webkitAudioContext;

  function storage(fn, fallback) {
    try {
      return fn(window.localStorage);
    } catch (e) {
      return fallback;
    }
  }

  function isMuted() {
    return storage(function (s) { return s.getItem(PREF_KEY) === "1"; }, false);
  }

  function audioState() {
    if (!AudioCtor || broken) return "none";
    return ctx && ctx.state === "running" ? "ready" : "locked";
  }

  function sync() {
    var root = document.documentElement;
    root.setAttribute("data-chime-pref", isMuted() ? "off" : "on");
    root.setAttribute("data-chime-audio", audioState());
    var later = false;
    try { later = window.sessionStorage.getItem(LATER_KEY) === "1"; } catch (e) { /* none */ }
    if (later || laterHere) root.setAttribute("data-chime-later", "1");
    else root.removeAttribute("data-chime-later");
  }

  function context() {
    if (ctx || !AudioCtor || broken) return ctx;
    try {
      ctx = new AudioCtor();
      ctx.onstatechange = sync;
    } catch (e) {
      ctx = null;
      broken = true;
    }
    return ctx;
  }

  // Returns a promise that settles once the browser answered (running or not).
  function unlock() {
    var c = context();
    if (!c || c.state === "running") { sync(); return Promise.resolve(); }
    var answer = Promise.resolve();
    try {
      var p = c.resume();
      if (p && p.then) answer = p.then(sync, sync);
    } catch (e) { /* stays locked */ }
    // iPhone Safari also wants a sound started inside the gesture: one silent frame.
    try {
      var src = c.createBufferSource();
      src.buffer = c.createBuffer(1, 1, 22050);
      src.connect(c.destination);
      src.start(0);
    } catch (e) { /* ignore */ }
    sync();
    return answer;
  }

  function note(c, freq, start, length, peak) {
    var osc = c.createOscillator();
    var gain = c.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(freq, start);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(peak, start + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + length);
    osc.connect(gain);
    gain.connect(c.destination);
    osc.start(start);
    osc.stop(start + length + 0.03);
  }

  function play() {
    if (audioState() !== "ready") { sync(); return false; }
    try {
      var t = ctx.currentTime + 0.01;
      note(ctx, 880, t, 0.2, 0.2);          // A5
      note(ctx, 1318.51, t + 0.13, 0.32, 0.16); // E6
      window.__qualifyChimeCount = (window.__qualifyChimeCount || 0) + 1;
      return true;
    } catch (e) {
      return false;
    }
  }

  function ring(info) {
    if (!info || isMuted()) return;
    var at = Number(info.at);
    if (!isFinite(at)) return;
    // The server's clock against this page's: a message the page already found on load
    // (a reload, a reopened tab) is not new.
    var offset = isFinite(Number(info.now)) ? Number(info.now) - Date.now() : 0;
    if (at <= loadedAt + offset) return;
    var key = HEARD_PREFIX + String(info.t || "") + HEARD_SUFFIX;
    var heard = storage(function (s) { return Number(s.getItem(key) || 0); }, 0);
    if (heard >= at) return; // another tab of this browser already sounded it
    storage(function (s) { s.setItem(key, String(at)); }, null);
    if (!play()) document.documentElement.setAttribute("data-chime-missed", "1");
  }

  function setMuted(muted) {
    storage(function (s) {
      if (muted) s.setItem(PREF_KEY, "1");
      else s.removeItem(PREF_KEY);
    }, null);
    sync();
  }

  window.qualifyChime = {
    ring: ring,
    enable: function () { setMuted(false); unlock().then(play); },
    mute: function () { setMuted(true); },
    later: function () {
      laterHere = true;
      try { window.sessionStorage.setItem(LATER_KEY, "1"); } catch (e) { /* this page only */ }
      sync();
    },
    test: function () { unlock().then(play); },
    state: function () { return { pref: isMuted() ? "off" : "on", audio: audioState() }; },
  };

  ["pointerdown", "touchend", "click", "keydown"].forEach(function (type) {
    document.addEventListener(type, function () { unlock(); }, { capture: true, passive: true });
  });
  window.addEventListener("storage", function (event) {
    if (event.key === PREF_KEY) sync();
  });
  // Some browsers allow audio without a tap (a site the person uses often).
  if (!isMuted()) context();
  sync();
})();
