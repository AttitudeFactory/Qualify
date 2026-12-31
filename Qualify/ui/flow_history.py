"""Session draft addresses for non-page wizards and drawers (PASOS-3).

`flujo` identifies the form, `paso` its visible 1-based step. Optional `consulta`
and `objeto` are internal UUIDs. A route's restore handler owns validation and never
submits anything. Put one ready marker in the active form after it has restored state.
"""

from __future__ import annotations

import reflex as rx

_FLOW_INSTALL_SCRIPT = r"""
(() => {
 if (!window.__qFlowSync) {
  let pending = false;
  window.__qFlowSync = () => {
   const armed = window.__qFlowRouteNode;
   const visit = armed?.dataset.historyLease;
   if (!armed || document.querySelector('main.q-panel .q-route-pop') !== armed ||
       armed.dataset.historyAck !== visit || pending) return;
   pending = true;
   window.requestAnimationFrame(() => {
    pending = false;
    const route = document.querySelector('main.q-panel .q-route-pop');
    if (!route || window.__qFlowRouteNode !== route || route !== armed ||
        route.dataset.historyLease !== visit || route.dataset.historyAck !== visit) return;
    const mark = document.querySelector('.q-drawer[data-state="open"] .q-flow-sync')
      || document.querySelector('main.q-panel .q-flow-sync');
    // Its own «atrás» has not landed: a write now would be the one it goes back from. Its
    // popstate starts another visit, which writes what is due.
    if (!mark || window.__qFlowBackTarget) return;
    const flow = mark.dataset.flow;
    const n = String(Math.max(1, Number(mark.dataset.step) || 1));
    const u = new URL(window.location.href);
    const path = u.pathname.replace(/\/$/, '');
    const tab = u.searchParams.get('tab') || 'chats';
    const sub = u.searchParams.get('sub') || '';
    // m-25029798: the WhatsApp chat's drawers live where the chat opens, beside the
    // single list of «Por responder» (an old /whatsapp address redirects there).
    const waChat = (path === '/whatsapp' && tab === 'chats') ||
      (path === '/responder' && tab === 'mensajes');
    const parents = {
      producto: path === '/catalog',
      agregar: path === '/creadores',
      tarifa: /^\/creadores\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
        .test(path),
      programar: path === '/planner', reprogramar: path === '/planner',
      consulta: path === '/responder' || path === '/conversations',
      menu: path === '/chats/ajustes/whatsapp',
      mapa: path === '/chats/ajustes/whatsapp',
      formulario: path === '/chats/ajustes/whatsapp',
      promocion: path === '/whatsapp/promociones' && (!sub || sub === 'enviadas'),
      'mensaje-aprobado': path === '/whatsapp/promociones' && sub === 'aprobados',
      'mensaje-chat': waChat,
      enviar: waChat,
      // m-25143229: the «+» panel of an Instagram chat (beside the single list)
      'enviar-ig': path === '/responder' && tab === 'mensajes',
      'sticker-producto': path === '/brand/kit'
    };
    if (!parents[flow]) return;
    const oldFlow = u.searchParams.get('flujo');
    const oldStep = u.searchParams.get('paso');
    const st = window.history.state || {};
    let same = oldFlow === flow;
    u.searchParams.set('flujo', flow); u.searchParams.set('paso', n);
    for (const key of ['consulta', 'objeto']) {
      const value = mark.dataset[key];
      const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
      const id = value && valid.test(value) ? value : '';
      // An id gained or lost on the way is the same draft; another id is another one.
      const old = u.searchParams.get(key);
      if (old && id && old !== id) same = false;
      if (id) u.searchParams.set(key, id); else u.searchParams.delete(key);
    }
    const target = u.pathname + u.search + u.hash;
    const current = window.location.pathname + window.location.search + window.location.hash;
    if (target === current) return;
    if (same && n === oldStep) { window.history.replaceState(st, '', target); return; }
    // m-25434829: another menu while its map is open: «atrás» still leaves the map.
    if (!same && flow === 'mapa' && oldFlow === flow) {
      window.history.replaceState(st, '', target); return;
    }
    if (same && Number(n) < Number(oldStep)) {
      if (st.qFlowPrevStep === n) {
       window.__qFlowBackTarget = target;
       window.__qFlowBackOpening =
         document.querySelector('main.q-panel .q-flow-sync')?.dataset.opening || '';
       window.addEventListener('popstate', () => { window.__qFlowBackTarget = null; }, {once:true});
       window.history.back(); return;
      }
      window.history.replaceState(st, '', target); return;
    }
    window.history.pushState({ ...st, qPrevHref: current,
      qFlowRoot: same ? (st.qFlowRoot || current) : current,
      qFlowDepth: same ? (st.qFlowDepth || 0) + 1 : 1,
      qFlowPrevStep: same ? oldStep : null }, '', target);
   });
  };
  const carriesMarker = node => node?.nodeType === 1 &&
    (node.matches('.q-flow-sync') || node.querySelector('.q-flow-sync'));
  new MutationObserver(records => {
    const changed = records.some(record => record.type === 'attributes'
      ? (record.target.matches('.q-flow-sync') ||
         (record.attributeName === 'data-state' && record.target.matches('.q-drawer')) ||
         (record.attributeName === 'data-history-ack' && record.target.matches('.q-route-pop')))
      : [...record.addedNodes, ...record.removedNodes].some(carriesMarker));
    if (changed) window.__qFlowSync();
  }).observe(document.body, {subtree: true, childList: true, attributes: true,
    attributeFilter: ['data-flow', 'data-step', 'data-consulta', 'data-objeto',
      'data-state', 'data-history-ack']});
 }
})();
"""

# Explicit invocation is useful for tests; production installs before any user-opened marker.
_FLOW_SCRIPT = _FLOW_INSTALL_SCRIPT + "window.__qFlowSync();"


def flow_sync(
    flow: str | rx.Var[str],
    step: int | rx.Var[int],
    *,
    ready: bool | rx.Var[bool] = True,
    opening: str | rx.Var[str] = "",
    **params: str | rx.Var[str],
) -> rx.Component:
    """Write only after route restoration; dynamic values remain data, never JS source.
    `opening` tells one move by a button from the next (`route_history.visit_opening`)."""
    unknown = set(params) - {"consulta", "objeto"}
    if unknown:
        raise ValueError(f"Unknown flow parameters: {sorted(unknown)}")
    marker = rx.box(
        key=f"{flow}:{step}:{params.get('consulta', '')}:{params.get('objeto', '')}",
        custom_attrs={
            "data-flow": flow,
            "data-step": step,
            **({} if isinstance(opening, str) and not opening else {"data-opening": opening}),
            **{f"data-{key}": value for key, value in params.items()},
        },
        class_name="q-flow-sync",
        display="none",
    )
    return rx.cond(ready, marker)
