"""Execute the browser's flow history protocol, including Radix portals, offline."""

from __future__ import annotations

import json

import pytest

from .nav_url import close_flow_script, hand_over_flow_script
from .test_route_history import _node
from .ui.flow_history import _FLOW_INSTALL_SCRIPT, _FLOW_SCRIPT
from .ui.route_history import _LEASE_SCRIPT, _POP_SCRIPT

_HARNESS = r"""
let observer;
class MutationObserver {constructor(callback){observer=callback;} observe(){}}
const entries=[{href:'/catalog?volver=%2Fcreate', state:{key:'router', idx:2}}];
let pos=0, page=null, drawer=null;
const routeNode={dataset:{historyLease:'1',historyAck:'1'},
 matches:selector=>selector==='.q-route-pop'};
let onceBack=[];  // as a browser does: whoever waits for one «atrás» hears it
const window={requestAnimationFrame(fn){fn();},
 addEventListener(_, fn, options){if(options?.once) onceBack.push(fn);}};
const landed=()=>{const due=onceBack;onceBack=[];due.forEach(fn=>fn());};
function apply(){
 const url=new URL(entries[pos].href, 'https://qualify.test');
 window.location={href:url.href, pathname:url.pathname, search:url.search, hash:url.hash};
}
window.history={get state(){return entries[pos].state;},
 pushState(state, _, href){entries.splice(pos+1);entries.push({state,href});pos++;apply();},
 replaceState(state, _, href){entries[pos]={state,href};apply();},
 back(){pos--;apply();landed();}, go(delta){pos+=delta;apply();landed();}
};
window.__qFlowRouteNode=routeNode;
const document={querySelector(selector){
 if(selector === 'main.q-panel .q-route-pop') return routeNode;
 if(selector === '.q-drawer[data-state="open"] .q-flow-sync') return drawer;
 if(selector === 'main.q-panel .q-flow-sync') return page;
 throw Error('Unexpected selector: '+selector);
}};
apply();
"""


def test_portal_form_steps_back_and_close_restore_the_place_that_opened_it() -> None:
    script = (
        _HARNESS
        + f"""
const sync={json.dumps(_FLOW_SCRIPT)};
drawer={{dataset:{{flow:'producto',step:'1'}}}};
eval(sync);
const first={{pos,href:entries[pos].href,depth:window.history.state.qFlowDepth}};
eval(sync); const repeated=pos;
drawer.dataset.step='2'; eval(sync);
const second={{pos,depth:window.history.state.qFlowDepth}};
drawer.dataset.step='1'; eval(sync); const back=pos;
drawer.dataset.step='2'; eval(sync);
{close_flow_script("producto")}
console.log(JSON.stringify({{first,repeated,second,back,pos,href:entries[pos].href}}));
"""
    )
    result = _node(script)
    assert result["first"] == {
        "pos": 1,
        "href": "/catalog?volver=%2Fcreate&flujo=producto&paso=1",
        "depth": 1,
    }
    assert result["repeated"] == 1
    assert result["second"] == {"pos": 2, "depth": 2}
    assert result["back"] == 1
    assert result["pos"] == 0
    assert result["href"] == "/catalog?volver=%2Fcreate"


def test_open_portal_takes_priority_over_a_page_marker_and_rejects_non_uuid_ids() -> None:
    script = (
        _HARNESS
        + f"""
entries[0].href='/whatsapp?tab=chats';apply();
page={{dataset:{{flow:'menu',step:'3'}}}};
drawer={{dataset:{{flow:'mensaje-chat',step:'1',objeto:'not-a-uuid'}}}};
{_FLOW_SCRIPT}
console.log(JSON.stringify({{href:entries[pos].href,root:window.history.state.qFlowRoot}}));
"""
    )
    result = _node(script)
    assert "flujo=mensaje-chat&paso=1" in result["href"]
    assert "objeto=" not in result["href"]
    assert "menu" not in result["href"]
    assert result["root"] == "/whatsapp?tab=chats"


@pytest.mark.parametrize(
    ("start", "flow", "writes"),
    [
        ("/responder?tab=mensajes&cuenta=a&chat=b", "mensaje-chat", True),
        ("/responder?tab=mensajes&cuenta=a&chat=b", "enviar", True),
        ("/responder?tab=comentarios", "mensaje-chat", False),
        # m-25143229 (U2): the Instagram chat's «+» panel, only beside the single list
        ("/responder?tab=mensajes&cuenta=a&chat=b", "enviar-ig", True),
        ("/responder?tab=comentarios", "enviar-ig", False),
        ("/whatsapp?tab=chats", "enviar-ig", False),
    ],
)
def test_the_whatsapp_chat_drawers_write_their_step_in_por_responder(
    start: str, flow: str, writes: bool
) -> None:
    """m-25029798: the chat opens beside the single list of «Por responder», so its
    drawers' steps are written there (only on the «Mensajes» tab)."""
    script = (
        _HARNESS
        + f"""
entries[0].href={json.dumps(start)};apply();
drawer={{dataset:{{flow:{json.dumps(flow)},step:'1'}}}};
{_FLOW_SCRIPT}
console.log(JSON.stringify({{href:entries[pos].href}}));
"""
    )
    result = _node(script)
    assert (f"flujo={flow}&paso=1" in result["href"]) is writes


def test_guarded_direct_link_replaces_the_invalid_step_without_stacking_history() -> None:
    script = (
        _HARNESS
        + f"""
entries[0].href='/catalog?flujo=producto&paso=3'; apply();
drawer={{dataset:{{flow:'producto',step:'2'}}}};
{_FLOW_SCRIPT}
const guarded=entries[pos].href;
{close_flow_script("producto")}
console.log(JSON.stringify({{guarded,pos,href:entries[pos].href,length:entries.length}}));
"""
    )
    assert _node(script) == {
        "guarded": "/catalog?flujo=producto&paso=2",
        "pos": 0,
        "href": "/catalog",
        "length": 1,
    }


def test_marker_attribute_changes_resync_without_mounting_the_effect_again() -> None:
    script = (
        _HARNESS
        + f"""
drawer={{dataset:{{flow:'producto',step:'1'}}, matches: selector => selector === '.q-flow-sync'}};
{_FLOW_SCRIPT}
const first=entries[pos].href;
drawer.dataset.step='2';
observer([{{type:'attributes', attributeName:'data-step', target:drawer}}]);
const second=entries[pos].href;
drawer.dataset.step='1';
observer([{{type:'attributes', attributeName:'data-step', target:drawer}}]);
console.log(JSON.stringify({{first,second,pos,href:entries[pos].href}}));
"""
    )
    result = _node(script)
    assert result["first"].endswith("paso=1")
    assert result["second"].endswith("paso=2")
    assert result["pos"] == 1 and result["href"].endswith("paso=1")


def test_switching_query_identity_cannot_consume_a_previous_querys_step() -> None:
    a = "a0000000-0000-4000-8000-000000000001"
    b = "b0000000-0000-4000-8000-000000000001"
    script = (
        _HARNESS
        + f"""
entries[0].href='/responder?tab=compran';apply();
drawer={{dataset:{{flow:'consulta',step:'2',consulta:{json.dumps(a)}}},
 matches: selector => selector === '.q-flow-sync'}};
{_FLOW_SCRIPT}
drawer.dataset.step='3'; observer([{{type:'attributes', target:drawer}}]);
drawer.dataset.consulta={json.dumps(b)}; drawer.dataset.step='2';
observer([{{type:'attributes', target:drawer}}]);
console.log(JSON.stringify({{pos,href:entries[pos].href,depth:window.history.state.qFlowDepth}}));
"""
    )
    result = _node(script)
    assert result["pos"] == 3
    assert result["depth"] == 1
    assert "consulta=" + b in result["href"]


def test_page_step_marker_lifecycle_preserves_cold_deep_link_then_updates_on_attributes() -> None:
    from .ui.steps import _STEP_SYNC_DOM_JS

    script = (
        _HARNESS
        + f"""
entries[0].href='/brand?paso=4'; apply();
window.addEventListener=()=>{{}}; window.setTimeout=fn=>fn();
let mark={{dataset:{{step:'1',direction:'next'}},nodeType:1,
 matches:s=>s==='.q-step-sync',querySelector:()=>null}};
document.querySelector=selector=>selector==='main.q-panel .q-step-sync' ? mark : null;
{_STEP_SYNC_DOM_JS}
const cold=entries[pos].href;
const previous=mark; mark=null;
observer([{{type:'childList',addedNodes:[],removedNodes:[previous]}}]);
mark={{...previous,dataset:{{step:'4',direction:'next'}}}};
observer([{{type:'childList',addedNodes:[mark],removedNodes:[]}}]);
mark.dataset.step='5'; observer([{{type:'attributes',target:mark}}]);
const next=entries[pos].href;
window.history.back();
observer([{{type:'attributes',target:{{matches:()=>false}}}}]);
const waiting=entries[pos].href;
mark.dataset.step='4';mark.dataset.direction='back';
observer([{{type:'attributes',target:mark}}]);
console.log(JSON.stringify({{cold,next,waiting,final:entries[pos].href,pos}}));
"""
    )
    assert _node(script) == {
        "cold": "/brand?paso=4",
        "next": "/brand?paso=5",
        "waiting": "/brand?paso=4",
        "final": "/brand?paso=4",
        "pos": 0,
    }


def test_installing_on_a_cold_document_never_writes_inherited_markup_but_user_open_does() -> None:
    from .ui.flow_history import _FLOW_INSTALL_SCRIPT

    script = (
        _HARNESS
        + f"""
drawer={{dataset:{{flow:'producto',step:'2'}},nodeType:1,
 matches:s=>s==='.q-flow-sync', querySelector:()=>null}};
{_FLOW_INSTALL_SCRIPT}
const cold=entries[pos].href;
const old=drawer;drawer=null;
observer([{{type:'childList',addedNodes:[],removedNodes:[old]}}]);
const clean=entries[pos].href;
drawer={{...old,dataset:{{flow:'producto',step:'1'}}}};
observer([{{type:'childList',addedNodes:[drawer],removedNodes:[]}}]);
console.log(JSON.stringify({{cold,clean,opened:entries[pos].href,pos}}));
"""
    )
    result = _node(script)
    assert result["cold"] == result["clean"] == "/catalog?volver=%2Fcreate"
    assert result["opened"].endswith("flujo=producto&paso=1")
    assert result["pos"] == 1


def test_a_stale_menu_marker_cannot_write_into_another_whatsapp_tab() -> None:
    script = (
        _HARNESS
        + f"""
entries[0].href='/whatsapp?tab=plantillas';apply();
page={{dataset:{{flow:'menu',step:'2'}}}};
{_FLOW_SCRIPT}
console.log(JSON.stringify({{href:entries[pos].href,pos}}));
"""
    )
    assert _node(script) == {"href": "/whatsapp?tab=plantillas", "pos": 0}


def test_handler_and_marker_cannot_go_back_twice_before_the_pop_arrives() -> None:
    from .ui.steps import step_address_script

    back = step_address_script(json.dumps("/create?paso=3"), back=True)
    script = (
        """
let calls=0, onPop;
const window={location:{href:'https://qualify.test/create?paso=4',
 pathname:'/create',search:'?paso=4',hash:''},
 addEventListener(type, fn){onPop=fn;},
 history:{state:{qPrevPaso:'3'},back(){calls++;}}
};
"""
        + back
        + back
        + "console.log(JSON.stringify({calls}));"
    )
    assert _node(script) == {"calls": 1}


def test_late_inherited_portal_waits_for_this_visits_backend_ack() -> None:
    from .ui.flow_history import _FLOW_INSTALL_SCRIPT
    from .ui.route_history import route_history_ready

    ack = str(
        route_history_ready("/catalog", {"visit": "2", "href": "https://qualify.test/catalog"})
        .args[0][1]
        ._js_expr
    )
    # EventSpec wraps the script as a literal string; decode it before executing.
    ack = json.loads(ack)
    script = (
        _HARNESS
        + f"""
entries[0].href='/catalog';apply();
routeNode.dataset.historyLease='2';window.__qFlowRouteNode=null;
{_FLOW_INSTALL_SCRIPT}
drawer={{dataset:{{flow:'producto',step:'2'}},nodeType:1,
 matches:s=>s==='.q-flow-sync',querySelector:()=>null}};
observer([{{type:'childList',addedNodes:[drawer],removedNodes:[]}}]);
const inherited=entries[pos].href;
const old=drawer;drawer=null;
observer([{{type:'childList',addedNodes:[],removedNodes:[old]}}]);
routeNode.dataset.historyAck='2';
{ack}
drawer={{...old,dataset:{{flow:'producto',step:'1'}}}};
observer([{{type:'childList',addedNodes:[drawer],removedNodes:[]}}]);
drawer.dataset.step='2';observer([{{type:'attributes',target:drawer}}]);
console.log(JSON.stringify({{inherited,final:entries[pos].href,pos}}));
"""
    )
    result = _node(script)
    assert result["inherited"] == "/catalog"
    assert result["final"] == "/catalog?flujo=producto&paso=2"
    assert result["pos"] == 2


def test_only_the_ack_for_the_current_visit_and_address_can_arm_history_writes() -> None:
    from .ui.route_history import route_history_ready

    def script(visit, href):
        spec = route_history_ready("/catalog", {"visit": visit, "href": href})
        return json.loads(str(spec.args[0][1]._js_expr))

    old = script("old-document:1", "https://qualify.test/catalog")
    departed = script("new-document:2", "https://qualify.test/catalog?flujo=producto&paso=2")
    valid = script("new-document:2", "https://qualify.test/catalog")
    program = (
        _HARNESS
        + f"""
entries[0].href='/catalog';apply();
routeNode.dataset.historyLease='new-document:2';window.__qFlowRouteNode=null;
{old}
const oldArmed=window.__qFlowRouteNode===routeNode;
{departed}
const departedArmed=window.__qFlowRouteNode===routeNode;
{valid}
console.log(JSON.stringify({{oldArmed,departedArmed,validArmed:window.__qFlowRouteNode===routeNode}}));
"""
    )
    assert _node(program) == {"oldArmed": False, "departedArmed": False, "validArmed": True}


@pytest.mark.parametrize("ack_first", [True, False])
def test_backend_ack_cannot_sync_the_old_portal_before_react_paints_its_delta(ack_first) -> None:
    from .ui.flow_history import _FLOW_INSTALL_SCRIPT
    from .ui.route_history import route_history_ready

    spec = route_history_ready("/catalog", {"visit": "2", "href": "https://qualify.test/catalog"})
    ack = json.loads(str(spec.args[0][1]._js_expr))
    render = """
const old=drawer;drawer=null;
routeNode.dataset.historyAck='2';
observer([{type:'attributes',attributeName:'data-history-ack',target:routeNode},
 {type:'childList',addedNodes:[],removedNodes:[old]}]);
"""
    order = (
        ack + "const beforePaint=entries[pos].href;" + render
        if ack_first
        else (render + "const beforePaint=entries[pos].href;" + ack)
    )
    script = (
        _HARNESS
        + f"""
entries[0].href='/catalog';apply();
routeNode.dataset.historyLease='2';window.__qFlowRouteNode=null;
{_FLOW_INSTALL_SCRIPT}
drawer={{dataset:{{flow:'producto',step:'2'}},nodeType:1,
 matches:s=>s==='.q-flow-sync',querySelector:()=>null}};
observer([{{type:'childList',addedNodes:[drawer],removedNodes:[]}}]);
{order}
const afterPaint=entries[pos].href;
drawer={{dataset:{{flow:'producto',step:'1'}},nodeType:1,
 matches:s=>s==='.q-flow-sync',querySelector:()=>null}};
observer([{{type:'childList',addedNodes:[drawer],removedNodes:[]}}]);
drawer.dataset.step='2';observer([{{type:'attributes',target:drawer}}]);
console.log(JSON.stringify({{beforePaint,afterPaint,final:entries[pos].href,pos}}));
"""
    )
    assert _node(script) == {
        "beforePaint": "/catalog",
        "afterPaint": "/catalog",
        "final": "/catalog?flujo=producto&paso=2",
        "pos": 2,
    }


@pytest.mark.parametrize(
    ("path", "requested", "guarded"), [("/brand/manual", 6, 2), ("/brand/connect", 7, 1)]
)
def test_ready_epoch_canonicalizes_a_guarded_entry_even_when_the_step_did_not_change(
    path, requested, guarded
) -> None:
    from .ui.steps import _STEP_SYNC_DOM_JS

    script = (
        _HARNESS
        + f"""
entries[0].href={json.dumps(path + "?paso=" + str(requested))};apply();
window.addEventListener=()=>{{}}; window.setTimeout=fn=>fn();
let mark={{dataset:{{step:{json.dumps(str(guarded))},direction:'next',entry:'0'}},nodeType:1,
 matches:s=>s==='.q-step-sync',querySelector:()=>null}};
document.querySelector=selector=>selector==='main.q-panel .q-step-sync' ? mark : null;
{_STEP_SYNC_DOM_JS}
const waiting=entries[pos].href;
mark.dataset.entry='1';observer([{{type:'attributes',attributeName:'data-entry',target:mark}}]);
console.log(JSON.stringify({{waiting,final:entries[pos].href,pos}}));
"""
    )
    assert _node(script) == {
        "waiting": path + "?paso=" + str(requested),
        "final": path + "?paso=" + str(guarded),
        "pos": 0,
    }


@pytest.mark.parametrize("paint_first", [False, True])
def test_explicit_entry_ack_canonicalizes_only_matching_painted_epoch(paint_first) -> None:
    from .ui.steps import _STEP_SYNC_DOM_JS, step_entry_script

    ack = step_entry_script("/brand/manual", 2, 4, "6")
    script = (
        _HARNESS
        + f"""
entries[0].href='/brand/manual?paso=6';apply();
window.addEventListener=()=>{{}};window.setTimeout=fn=>fn();
let mark={{dataset:{{step:'1',entry:'3',direction:'next'}},nodeType:1,
 matches:s=>s==='.q-step-sync',querySelector:()=>null}};
document.querySelector=s=>s==='main.q-panel .q-step-sync'?mark:null;
{_STEP_SYNC_DOM_JS}
const paint=()=>{{mark.dataset.step='2';mark.dataset.entry='4';
 observer([{{type:'attributes',target:mark}}]);}};
if ({str(paint_first).lower()}) paint();
{ack}
if (!{str(paint_first).lower()}) paint();
console.log(JSON.stringify({{href:entries[pos].href,pos}}));
"""
    )
    assert _node(script) == {"href": "/brand/manual?paso=2", "pos": 0}


@pytest.mark.parametrize("first,second", [("/create/", "/create"), ("/create", "/create/")])
def test_page_step_two_writers_with_slash_difference_make_one_entry(first, second) -> None:
    from .ui.steps import step_address_script

    script = (
        _HARNESS
        + """
entries[0].href='/create/?paso=1';apply();
"""
        + step_address_script(json.dumps(first + "?paso=2"))
        + step_address_script(json.dumps(second + "?paso=2"))
        + step_address_script("'/create?paso=3'")
        + step_address_script("'/create?paso=2'", back=True)
        + """
const count=entries.length;
window.history.back();
console.log(JSON.stringify({count,href:entries[pos].href}));
"""
    )
    assert _node(script) == {"count": 3, "href": "/create/?paso=1"}


@pytest.mark.parametrize(
    "path,requested",
    [
        ("/brand", "5"),
        ("/brand/manual", "6"),
        ("/brand/connect", "7"),
        ("/create", "99"),
        ("/publish", "99"),
    ],
)
def test_entry_ack_finishes_first_marker_already_at_guarded_step_without_another_mutation(
    path, requested
) -> None:
    from .ui.steps import _STEP_SYNC_DOM_JS, step_entry_script

    script = (
        _HARNESS
        + f"entries[0].href={json.dumps(path + '?paso=' + requested)};apply();"
        + """
window.addEventListener=()=>{};window.setTimeout=fn=>fn();
const mark={dataset:{step:'1',entry:'4',direction:'next'},nodeType:1,
 matches:s=>s==='.q-step-sync',querySelector:()=>null};
document.querySelector=s=>s==='main.q-panel .q-step-sync'?mark:null;
"""
        + _STEP_SYNC_DOM_JS
        + step_entry_script(path, 1, 4, requested)
        + "console.log(JSON.stringify({href:entries[pos].href,pos}));"
    )
    assert _node(script) == {"href": path + "?paso=1", "pos": 0}


@pytest.mark.parametrize("path", ["/create", "/publish"])
@pytest.mark.parametrize("slash_first", [False, True])
def test_two_back_writers_share_one_pending_target_across_trailing_slash(path, slash_first):
    from .ui.steps import step_address_script

    first = path + ("/" if slash_first else "") + "?paso=1"
    second = path + ("" if slash_first else "/") + "?paso=1"
    script = (
        f"""
let calls=0;
const window={{location:{{href:'https://qualify.test{path}/?paso=2',
 pathname:'{path}/',search:'?paso=2',hash:''}},addEventListener(){{}},
 history:{{state:{{qPrevPaso:'1'}},back(){{calls++;}}}}}};
"""
        + step_address_script(json.dumps(first), back=True)
        + step_address_script(json.dumps(second), back=True)
        + "console.log(JSON.stringify({calls}));"
    )
    assert _node(script) == {"calls": 1}


def test_product_sticker_steps_live_on_brand_kit_and_back_consumes_them() -> None:
    """m-25019604: «Tu producto en sticker» writes `?flujo=sticker-producto&paso=N` on
    /brand/kit only; going back a step consumes the browser's entry; closing restores
    Tu marca's own address."""
    script = (
        _HARNESS
        + f"""
entries[0].href='/brand/kit';apply();
const sync={json.dumps(_FLOW_SCRIPT)};
drawer={{dataset:{{flow:'sticker-producto',step:'1'}}}};
eval(sync); const first=entries[pos].href;
drawer.dataset.step='2'; eval(sync); const second=pos;
drawer.dataset.step='1'; eval(sync); const back=pos;
{close_flow_script("sticker-producto")}
const closed=entries[pos].href;
entries.splice(0, entries.length, {{href:'/catalog', state:{{}}}}); pos=0; apply();
drawer.dataset.step='1'; eval(sync);
console.log(JSON.stringify({{first,second,back,closed,elsewhere:entries[pos].href}}));
"""
    )
    assert _node(script) == {
        "first": "/brand/kit?flujo=sticker-producto&paso=1",
        "second": 2,
        "back": 1,
        "closed": "/brand/kit",
        "elsewhere": "/catalog",
    }


@pytest.mark.parametrize(
    ("href", "flow", "synced"),
    [
        # m-25017862: the two promotions forms live on «Promociones por WhatsApp».
        ("/whatsapp/promociones?sub=enviadas", "promocion", True),
        ("/whatsapp/promociones", "promocion", True),  # «Enviadas» is the default sub
        ("/whatsapp/promociones?sub=aprobados", "mensaje-aprobado", True),
        # Each form only on its own sub-tab, and never on the old addresses any more
        # (they redirect before anything can be written).
        ("/whatsapp/promociones?sub=aprobados", "promocion", False),
        ("/whatsapp/promociones?sub=clientes", "mensaje-aprobado", False),
        ("/whatsapp?tab=promociones&sub=enviadas", "promocion", False),
        ("/whatsapp?tab=plantillas", "mensaje-aprobado", False),
        # m-25379649: the order-form editor, over the menu.
        ("/chats/ajustes/whatsapp?cuenta=x", "formulario", True),
        ("/chats/ajustes/whatsapp/perfil", "formulario", False),
    ],
)
def test_promotions_forms_write_their_step_on_their_own_page(
    href: str, flow: str, synced: bool
) -> None:
    script = (
        _HARNESS
        + f"""
entries[0].href={json.dumps(href)}; apply();
drawer={{dataset:{{flow:{json.dumps(flow)},step:'2'}}}};
{_FLOW_SCRIPT}
console.log(JSON.stringify({{pos,href:entries[pos].href}}));
"""
    )
    result = _node(script)
    if synced:
        assert result["pos"] == 1
        assert result["href"].startswith(href) and f"flujo={flow}&paso=2" in result["href"]
    else:
        assert result == {"pos": 0, "href": href}


_OBJ_A = "a0000000-0000-4000-8000-000000000001"
_OBJ_B = "b0000000-0000-4000-8000-000000000001"
_CHAT = "/responder?tab=mensajes&cuenta=a&chat=b"


def _walk(flow: str, steps: str) -> dict:
    """The chat's drawer through `steps` (JS over `drawer.dataset`, `sync()`, `seen()`)."""
    script = (
        _HARNESS
        + f"""
entries[0].href={json.dumps(_CHAT)};apply();
const code={json.dumps(_FLOW_SCRIPT)};
const sync=()=>eval(code);
const seen=()=>({{pos,length:entries.length,href:entries[pos].href,
 depth:window.history.state.qFlowDepth}});
const out={{}};
drawer={{dataset:{{flow:{json.dumps(flow)},step:'1'}}}};sync();
const A={json.dumps(_OBJ_A)}, B={json.dumps(_OBJ_B)};
{steps}
console.log(JSON.stringify(out));
"""
    )
    return _node(script)


@pytest.mark.parametrize("flow", ["mensaje-chat", "enviar"])
def test_an_id_gained_on_the_way_is_the_same_flow_and_closes_in_one_go(flow: str) -> None:
    """The panel that reopened after ✕: step 2 carries `objeto`, step 1 does not."""
    out = _walk(
        flow,
        "drawer.dataset.step='2';drawer.dataset.objeto=A;sync();out.two=seen();"
        + close_flow_script(flow)
        + "out.closed=seen();",
    )
    assert out["two"]["depth"] == 2 and out["two"]["pos"] == 2
    assert out["closed"] == {"pos": 0, "length": 3, "href": _CHAT}


@pytest.mark.parametrize("kept", [True, False])
def test_back_from_the_second_step_leaves_one_press_per_step(kept: bool) -> None:
    """Step 1 again, with the choice still marked or not: nothing new is written over it."""
    out = _walk(
        "mensaje-chat",
        "drawer.dataset.step='2';drawer.dataset.objeto=A;sync();"
        "window.history.back();"
        + ("" if kept else "delete drawer.dataset.objeto;")
        + "drawer.dataset.step='1';sync();out.one=seen();"
        "window.history.back();out.chat=seen();",
    )
    assert out["one"]["pos"] == 1 and out["one"]["length"] == 3
    assert out["one"]["depth"] == 1
    assert out["chat"]["pos"] == 0 and out["chat"]["href"] == _CHAT


def test_two_different_ids_still_start_a_separate_flow() -> None:
    out = _walk(
        "mensaje-chat",
        "drawer.dataset.step='2';drawer.dataset.objeto=A;sync();"
        "drawer.dataset.objeto=B;sync();out.other=seen();",
    )
    assert out["other"]["depth"] == 1 and out["other"]["pos"] == 3


@pytest.mark.parametrize("steps", [1, 2, 3])
def test_a_hand_over_renames_the_step_and_closing_still_leaves_in_one_press(steps: int) -> None:
    script = (
        _HARNESS
        + f"""
const sync={json.dumps(_FLOW_SCRIPT)};
entries[0].href='/responder?tab=mensajes&chat=c';apply();
for(let n=1;n<={steps};n++){{drawer={{dataset:{{flow:'enviar',step:String(n),
 objeto:'00000000-0000-0000-0000-000000000001'}}}};eval(sync);}}
{hand_over_flow_script("enviar", "mensaje-chat")}
const handed={{pos,href:entries[pos].href,state:window.history.state}};
drawer={{dataset:{{flow:'mensaje-chat',step:'1'}}}};eval(sync);
const synced={{pos,length:entries.length}};
{close_flow_script("mensaje-chat")}
console.log(JSON.stringify({{handed,synced,pos,href:entries[pos].href}}));
"""
    )
    result = _node(script)
    assert result["handed"]["pos"] == steps
    assert result["handed"]["href"] == ("/responder?tab=mensajes&chat=c&flujo=mensaje-chat&paso=1")
    state = result["handed"]["state"]
    assert (state["key"], state["idx"], state["qFlowDepth"]) == ("router", 2, steps)
    assert state["qFlowRoot"] == "/responder?tab=mensajes&chat=c"
    assert state["qFlowPrevStep"] is None
    assert result["synced"] == {"pos": steps, "length": steps + 1}
    assert (result["pos"], result["href"]) == (0, "/responder?tab=mensajes&chat=c")


def test_a_hand_over_leaves_another_address_alone() -> None:
    script = (
        _HARNESS
        + f"""
entries[0].href='/responder?tab=mensajes&chat=c';apply();
{hand_over_flow_script("enviar", "mensaje-chat")}
console.log(JSON.stringify({{href:entries[pos].href}}));
"""
    )
    assert _node(script) == {"href": "/responder?tab=mensajes&chat=c"}


def test_the_menu_map_goes_back_editor_map_origin_even_after_another_menu() -> None:
    a = "a0000000-0000-4000-8000-000000000001"
    b = "b0000000-0000-4000-8000-000000000001"
    script = (
        _HARNESS
        + f"""
entries[0].href='/chats/ajustes/whatsapp?flujo=menu&paso=4&objeto={a}';apply();
page={{dataset:{{flow:'mapa',step:'1',objeto:{json.dumps(a)}}}}};
const sync={json.dumps(_FLOW_SCRIPT)};
eval(sync); page.dataset.step='2'; eval(sync);
const editor={{pos,href:entries[pos].href}};
window.history.back(); page.dataset.step='1'; eval(sync); const map=pos;
page.dataset.objeto={json.dumps(b)}; eval(sync);
const other={{pos,href:entries[pos].href}};
window.history.back();
console.log(JSON.stringify({{editor,map,other,origin:entries[pos].href}}));
"""
    )
    result = _node(script)
    assert result["editor"]["pos"] == 2 and "flujo=mapa&paso=2" in result["editor"]["href"]
    assert result["map"] == 1
    assert result["other"]["pos"] == 1 and b in result["other"]["href"]
    assert "flujo=menu&paso=4" in result["origin"]


@pytest.mark.parametrize("painted", ["before", "after"])
def test_an_atras_says_the_flow_it_was_asked_from_and_not_the_one_on_screen(painted: str) -> None:
    """«Cerrar panel» goes back in the history; «Listo, ir a publicar» is painted before or after
    the browser gets there."""
    script = (
        _HARNESS
        + f"""
const listeners=[], tasks=[];
window.addEventListener=(_, fn, options)=>listeners.push({{fn, once:options?.once}});
window.setTimeout=fn=>tasks.push(fn);
window.history.back=()=>tasks.push(()=>{{
 pos--;apply();
 for(const one of [...listeners]) {{
  one.fn(); if(one.once) listeners.splice(listeners.indexOf(one),1);
 }}
}});
const performance={{timeOrigin:1, now:()=>1}};
const leases=[];
routeNode.click=()=>leases.push({_LEASE_SCRIPT});
const land=()=>{{while(tasks.length) tasks.shift()();}};
const ack=()=>{{
 routeNode.dataset.historyAck=routeNode.dataset.historyLease;
 window.__qFlowLeft=null; window.__qFlowRouteNode=routeNode; window.__qFlowSync();
}};
const publish=()=>{{page={{dataset:{{flow:'menu',step:'4',opening:'6'}}}}; window.__qFlowSync();}};
entries[0].href='/chats/ajustes/whatsapp?flujo=menu&paso=3';apply();
{_POP_SCRIPT}{_FLOW_INSTALL_SCRIPT}
page={{dataset:{{flow:'mapa',step:'1',opening:'4'}}}}; window.__qFlowSync();
page={{dataset:{{flow:'mapa',step:'2',opening:'4'}}}}; window.__qFlowSync();
page={{dataset:{{flow:'mapa',step:'1',opening:'5'}}}}; window.__qFlowSync();
if({json.dumps(painted)}==='before') publish();
const pushed=entries.length;
land();
if({json.dumps(painted)}==='after') publish();
ack();
const href=entries[pos].href;
window.history.back(); land();
console.log(JSON.stringify({{pushed,href,openings:leases.map(one=>one.opening)}}));
"""
    )
    result = _node(script)
    assert result["openings"] == ["5", "6"]  # the second is the browser's own arrow
    assert result["pushed"] == 3 and "flujo=menu&paso=4" in result["href"]


@pytest.mark.parametrize("steps", [2, 3])
def test_a_close_asked_with_an_atras_on_its_way_goes_back_once_more_and_no_further(
    steps: int,
) -> None:
    """«Cerrar panel» and at once «Listo, ir a publicar», on a map opened from step 4: only the
    place it was opened from is restored, and never the entry before it."""
    script = (
        _HARNESS
        + f"""
const listeners=[], tasks=[];
window.addEventListener=(_, fn, options)=>listeners.push({{fn, once:options?.once}});
window.setTimeout=fn=>tasks.push(fn);
const travel=delta=>tasks.push(()=>{{
 pos=Math.max(0,pos+delta);apply();
 for(const one of [...listeners]) {{
  one.fn(); if(one.once) listeners.splice(listeners.indexOf(one),1);
 }}
}});
window.history.back=()=>travel(-1); window.history.go=travel;
const performance={{timeOrigin:1, now:()=>1}};
const restored=[];
routeNode.click=()=>{{
 const {{opening}}={_LEASE_SCRIPT};restored.push([entries[pos].href,opening]);
}};
const land=()=>{{while(tasks.length) tasks.shift()();}};
entries.unshift({{href:'/chats/ajustes/whatsapp?flujo=menu&paso=3',state:{{}}}});pos=1;
entries[1].href='/chats/ajustes/whatsapp?flujo=menu&paso=4';apply();
{_POP_SCRIPT}{_FLOW_INSTALL_SCRIPT}
for(let n=1;n<={steps};n++) {{
 page={{dataset:{{flow:'mapa',step:String(n),opening:'4'}}}}; window.__qFlowSync();
}}
page={{dataset:{{flow:'mapa',step:'{steps - 1}',opening:'4'}}}}; window.__qFlowSync();
{close_flow_script("mapa")}
page=null;
land();
console.log(JSON.stringify({{pos,restored,waits:!!window.__qFlowBackThen,
 target:window.__qFlowBackTarget}}));
"""
    )
    assert _node(script) == {
        "pos": 1,
        "restored": [["/chats/ajustes/whatsapp?flujo=menu&paso=4", "4"]],
        "waits": False,
        "target": None,
    }


def test_a_close_that_waited_and_finds_its_flow_gone_still_restores_the_address() -> None:
    script = (
        _HARNESS
        + f"""
const listeners=[], clicks=[];
window.addEventListener=(_, fn)=>listeners.push(fn); window.setTimeout=fn=>fn();
routeNode.click=()=>clicks.push(entries[pos].href);
{_POP_SCRIPT}
window.__qFlowBackTarget='/x';
{close_flow_script("mapa")}
listeners.forEach(fn=>fn());
console.log(JSON.stringify({{pos,clicks}}));
"""
    )
    assert _node(script) == {"pos": 0, "clicks": ["/catalog?volver=%2Fcreate"]}
