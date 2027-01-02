"""m-25463539 (WCAG 2.4.11): `assets/step-focus.js` moves the panel only when the keyboard
leaves the focus under the step's head or foot, and both feet bring the script."""

from __future__ import annotations

import json
from pathlib import Path

import reflex as rx

from .test_route_history import _node
from .ui import steps

_SCRIPT = (Path(__file__).parents[1] / "assets" / "step-focus.js").read_text(encoding="utf-8")

# A panel from 0 to 800, its head pinned down to 100 and the foot's island from 700.
_HARNESS = r"""
const heard={}, frames=[];
const window={requestAnimationFrame(fn){frames.push(fn);}};
const document={activeElement:null, addEventListener(type,fn){heard[type]=fn;}};
function node(top,bottom,shown=true){return {
 getClientRects(){return shown?[{}]:[];},
 getBoundingClientRect(){return {top,bottom,height:bottom-top};}};}
function run(at){
 const moved=[];
 const slot=(shown,top)=>({firstElementChild:node(top,790,shown)});
 const panel=Object.assign(node(0,at.end||800),{
  querySelectorAll(selector){
   if(selector==='.q-step-slot') return [slot(!at.hidden,700), slot(false,300)];
   return [at.bar ? Object.assign(node(0,0,false),{querySelector(){return node(0,100);}})
     : node(0,100)];
  },
  scrollBy(to){moved.push(to.top);}});
 const el=Object.assign(node(at.top,at.bottom),{
  closest(selector){if(selector==='main.q-panel') return panel; return at.own?this:null;}});
 heard[at.by||'keydown']();
 document.activeElement=el;
 heard.focusin({target:el});
 while(frames.length) frames.shift()();
 return moved;
}
"""


def test_the_panel_moves_only_as_far_as_the_focus_needs() -> None:
    cases = {
        "under_the_foot": {"top": 680, "bottom": 724},
        "under_the_head": {"top": 80, "bottom": 124},
        "under_the_phone_bar": {"top": 80, "bottom": 124, "bar": True},
        "panel_ends_above_the_foot": {"top": 580, "bottom": 624, "end": 600},
        "clear": {"top": 300, "bottom": 344},
        "taller_keeps_its_top": {"top": 400, "bottom": 1300},
        "fills_the_free_area": {"top": 50, "bottom": 950},
        "after_a_pointer": {"top": 680, "bottom": 724, "by": "pointerdown"},
        "in_the_foot": {"top": 720, "bottom": 764, "own": True},
        "hidden_foot": {"top": 730, "bottom": 774, "hidden": True},
        "out_of_the_panel": {"top": 900, "bottom": 944},
    }
    moved = _node(
        _HARNESS
        + _SCRIPT
        + f"\nconst cases={json.dumps(cases)};"
        + "console.log(JSON.stringify(Object.fromEntries("
        + "Object.entries(cases).map(([name,at])=>[name,run(at)]))));"
    )
    assert moved == {
        "under_the_foot": [36],
        "under_the_head": [-32],
        "under_the_phone_bar": [-32],
        "panel_ends_above_the_foot": [36],
        "clear": [],
        "taller_keeps_its_top": [288],
        "fills_the_free_area": [],
        "after_a_pointer": [],
        "in_the_foot": [],
        "hidden_foot": [],
        "out_of_the_panel": [],
    }


def test_both_page_feet_bring_the_script_and_keep_the_island_first() -> None:
    step = steps.step_foot("Siguiente", step=2, on_primary=rx.console_log("next"))
    decision = steps.decision_foot(rx.button("Aprobar"))
    for foot in (step, decision):
        island, script = foot.children
        assert "q-step-foot" in str(island.render())
        assert 'src:"/step-focus.js"' in str(script.render())
    drawer = steps.step_foot("Siguiente", step=2, on_primary=rx.console_log("x"), in_drawer=True)
    assert "step-focus" not in str(drawer.render())
