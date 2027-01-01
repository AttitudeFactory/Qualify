"""PASOS-10: real scroll-scope measurements and visible, named ways back."""

from __future__ import annotations

import json
from pathlib import Path

from .conversations_page import _back_button as messages_back
from .creative_pages import draft_detail_index
from .responder_page import responder_header
from .test_route_history import _node
from .ui import tokens as T
from .whatsapp_page import (
    back_to_chat_settings,
    back_to_connections,
    whatsapp_settings_index,
)
from .whatsapp_tab_chats import _back_button as chats_back
from .whatsapp_tab_menu import _advanced

_ASSET = Path(__file__).parents[1] / "assets" / "glass-nav.js"
_SCRIPT = _ASSET.read_text().split("/* PASOS-10:", 1)[1]
_SCRIPT = "/* PASOS-10:" + _SCRIPT

_HARNESS = r"""
let resizeCallback, mutations, observerOptions, resizeInstalls=0, mutationInstalls=0;
let pending=[];const watched=new Set(),removed=[];
class ResizeObserver {constructor(callback){resizeCallback=callback;resizeInstalls++;}
 observe(node){watched.add(node);} unobserve(node){watched.delete(node);removed.push(node);}}
class MutationObserver {constructor(callback){mutations=callback;mutationInstalls++;}
 observe(root,options){observerOptions=options;}}
function scope(){const values={};return {nodeType:1,headers:[],style:{
 setProperty(key,value){values[key]=value;}, removeProperty(key){delete values[key];}},values,
 querySelectorAll(){return this.headers;}};}
function header(owner,height){return {nodeType:1,height,
 getClientRects(){return this.height>0?[{}]:[];},
 getBoundingClientRect(){return {height:this.height};},
 closest(selector){return selector==='main.q-panel, .q-drawer'?owner:this;},
 matches(){return true;}, querySelector(){return null;}};}
const panel=scope(),drawer=scope();
let pageHead=header(panel,117.4),drawerHead=header(drawer,81);
panel.headers=[pageHead];drawer.headers=[drawerHead];
const window={ResizeObserver,requestAnimationFrame(fn){pending.push(fn);},addEventListener(){}};
const document={documentElement:{},readyState:'complete',
 querySelectorAll(){return [panel,drawer];},addEventListener(){}};
function flush(){while(pending.length)pending.shift()();}
"""


def test_resize_measures_each_scope_and_releases_removed_headers() -> None:
    result = _node(
        _HARNESS
        + _SCRIPT
        + r"""
flush();const first={panel:panel.values['--q-sticky-header-height'],
 drawer:drawer.values['--q-sticky-header-height']};
pageHead.height=181;resizeCallback();flush();
const resized=panel.values['--q-sticky-header-height'];
const old=pageHead;pageHead=header(panel,96);panel.headers=[pageHead];
mutations([{type:'childList',target:{nodeType:0},addedNodes:[pageHead],removedNodes:[old]}]);flush();
drawerHead.height=0;resizeCallback();flush();
console.log(JSON.stringify({first,resized,replaced:panel.values['--q-sticky-header-height'],
 released:removed.includes(old),drawerFallback:!('--q-sticky-header-height' in drawer.values)}));
"""
    )
    assert result == {
        "first": {"panel": "118px", "drawer": "81px"},
        "resized": "181px",
        "replaced": "96px",
        "released": True,
        "drawerFallback": True,
    }


def test_unrelated_mutations_do_not_rescan_headers_or_create_style_feedback() -> None:
    result = _node(
        _HARNESS
        + _SCRIPT
        + r"""
flush();
const unrelated={nodeType:1,matches(){return false;},
 querySelector(){return null;},closest(){return null;}};
mutations([{type:'childList',target:unrelated,addedNodes:[unrelated],removedNodes:[]}]);
const queued=pending.length;
"""
        + _SCRIPT
        + r"""
console.log(JSON.stringify({queued,resizeInstalls,mutationInstalls,
 filters:observerOptions.attributeFilter}));
"""
    )
    assert result["queued"] == 0
    assert result["resizeInstalls"] == 1 and result["mutationInstalls"] == 1
    assert "style" not in result["filters"]
    assert T.SCROLL_MARGIN_TOP == "var(--q-sticky-header-height, 8rem)"


def _shown(rendered: str, text: str) -> bool:
    return text in rendered or json.dumps(text)[1:-1] in rendered


def test_phone_back_buttons_name_the_list_and_live_in_existing_sticky_headers() -> None:
    assert _shown(str(messages_back()), "Por responder")
    # m-25029798: a WhatsApp chat opens only in «Por responder»: its back says so, and
    # the WhatsApp screen's header has no back of its own.
    assert _shown(str(chats_back()), "Por responder")
    assert _shown(str(responder_header()), "Por responder")
    # m-25027373: «Tu número»'s pages hang from «Ajustes de chats», not from the chats.
    # (Actividad, from «Tus redes»).
    assert _shown(str(back_to_chat_settings()), "Ajustes de chats")
    assert _shown(str(back_to_connections()), "Tus redes")
    # m-25017861: the menu's long editor lives on «Ajustes de chats › WhatsApp».
    settings = str(whatsapp_settings_index())
    assert _shown(settings, "Volver a los 4 pasos") and _shown(settings, "Ajustes de chats")
    # The map covers that header on a phone, so there, and only there, it has its own.
    assert str(_advanced()).count("Volver a los 4 pasos") == 1
    detail = str(draft_detail_index())
    assert "q-page-header" in detail
    assert _shown(detail, "Por aprobar")
    assert "44px" in detail


def test_the_wide_open_chat_fills_the_pane_instead_of_pinning() -> None:
    """m-25029798: on a wide screen the open chat is a column that fills the window
    below the tabs (the messages take the rest, never under 12rem; the reply box at the
    pane's foot), so the page does not scroll and nothing pins under its header any more;
    the header is one compact grid whose «‹ Por responder» row hides (the list is beside
    it). Phones keep their own rules."""
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / "assets" / "qualify-inbox.css").read_text()
    wide = css[
        css.index("── The open chat on a wide screen") : css.index("── The open chat on a phone")
    ]
    assert "@media (min-width: 1024px)" in wide
    # the height comes down from the page body, never from a measured header (it drifted)
    chat = r":is\(\.q-chat-thread, \.q-chat-opening\)"  # the open chat, or the next one loading
    assert re.search(rf"\.q-page-body :has\(\.q-wa-chats--open {chat}\)", wide)
    assert "--q-chat-pane-top" not in css and "100dvh" not in wide
    # a long list takes the chat's height; it never pushes the reply box off the window
    assert re.search(r"> \.q-wa-chats__list \{\s+height: 0;\s+min-height: 100%;", wide)
    assert "min-height: 12rem;" in wide and "max-height: none;" in wide and "14rem" not in wide
    assert ".q-chat-head__back {\n    display: none;" in wide
    # m-25453527: «Botones» open (WhatsApp: pressed; Instagram: expanded) lowers that floor
    # at every height, so the rule lives beside it; a popover trigger («Mensajes guardados»)
    # does not count
    general = wide[
        wide.index("@media (min-width: 1024px) {") : wide.index(
            "@media (min-width: 1024px) and (max-height: 850px) {"
        )
    ]
    assert re.search(
        r"min-height: 12rem;.*?\.q-chat-talk:has\(\s*\.q-reply-tools\s*"
        r":is\(\[aria-pressed=\"true\"\], "
        r"\[aria-expanded=\"true\"\]:not\(\[aria-haspopup=\"dialog\"\]\)\)\s*\)\s*"
        r"> \.q-chat-scroll\.q-wa-scroll--messages \{\s+min-height: 5\.5rem;\s+\}",
        general,
        re.S,
    )
    assert css.count("min-height: 5.5rem;") == 1
    # no pin under the page header any more: the one pin is the reply box on the shortest
    # windows (below)
    assert wide.count("position: sticky") == 1
    assert "42.5rem" not in css and "5.875rem" not in css and "8.85rem" not in css
    # a short window: the page header gives up its subtitle too
    short = wide[wide.index("@media (min-width: 1024px) and (max-height: 850px) {") :]
    assert re.match(
        rf"[^{{]+\{{\s+\.q-panel:has\(\.q-wa-chats--open {chat}\) \.q-page-head-desc \{{"
        r"\s+display: none;\s+\}\s+\}",
        short,
    )


def test_a_short_wide_window_tightens_an_open_chat_and_rows_the_reply_tools() -> None:
    """m-25453527: where the page still scrolled with a chat open, the air above it tightens
    and the tools take one sideways row with a fade; at 660 px or less the reply box pins at
    the foot. Every rule is for an open chat, and the browser tests do not run in CI."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    css = (root / "assets" / "qualify-inbox.css").read_text(encoding="utf-8")
    start = css.index("@media (min-width: 1024px) and (max-height: 760px),")
    pinned = css.index("@media (min-width: 1024px) and (max-height: 660px) {")
    short = css[start:pinned]
    conditions, rules = short.split("{", 1)
    assert "(min-width: 1440px) and (max-height: 860px)" in conditions
    assert "(min-width: 1024px) and (max-width: 1279px) and (max-height: 930px)" in conditions
    selectors = re.findall(r"^  ([^\s/][^{};]*)\{", rules, re.M)
    assert selectors and all("q-wa-chats--open" in selector for selector in selectors)
    tools = re.search(r"\.q-wa-chats--open \.q-reply-tools \{([^}]*)\}", rules)
    assert tools is not None
    for rule in ("flex-wrap: nowrap;", "overflow-x: auto;", "scroll-padding-inline: 0 2rem;"):
        assert rule in tools[1]
    assert "mask-image: linear-gradient(to right" in tools[1]
    assert "outline-offset: -2px;" in rules  # the row would clip an outer focus ring
    assert re.search(r"#responder-tab \{\s+flex: 1 1 0;\s+min-width: 0;", rules)
    assert re.search(r"align-items: center;\s+gap: 0\.5rem;", rules)  # label beside its list
    assert all(
        ".q-chat-opening" in selector for selector in selectors if "responder-tab" in selector
    )
    assert re.match(
        r"[^{]+\{\s+\.q-wa-chats--open \.q-chat-talk > \.q-wa-composer \{\s+position: sticky;"
        r"\s+bottom: 0;\s+z-index: 2;\s+background: var\(--color-panel-solid\);\s+\}\s+\}",
        css[pinned:],
    )
    # the list's foot fades while `inbox-chat.js` says there are more chats
    assert re.search(r"\.q-wa-scroll--list\[data-more\] \{[^}]*mask-image: linear-gradient", css)
    app = (root / "Qualify" / "Qualify.py").read_text(encoding="utf-8")
    assert 'rx.script(src="/inbox-chat.js")' in app
