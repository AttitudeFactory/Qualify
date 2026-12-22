import os, re, sys, time
sys.path.insert(0, os.environ["W"])
from playwright.sync_api import sync_playwright, expect
from tests.e2e import conftest as c
BASE = "http://localhost:8490"
CH = "/Users/herwin/Library/Caches/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-mac-arm64/chrome-headless-shell"
TOK = "()=>sessionStorage.getItem('token')"
def where(p, ms=6000):
    p.wait_for_timeout(ms); return p.url.replace(BASE, "")
def cut(): os.kill(int(open(os.environ["S"] + "/proxy.pid").read()), 30)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CH, headless=True, args=["--host-resolver-rules=MAP localhost:8490 127.0.0.1:8491"], ignore_default_args=["--disable-back-forward-cache"])
    ctx = b.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
    p1 = c._open_business(BASE, ctx, None); email = p1._qualify_e2e_email
    def login(p):
        p.goto(f"{BASE}/login"); p.wait_for_timeout(2500)
        if "/login" not in p.url: return
        p.locator("#login-email").fill(email); p.locator("#login-password").fill("e2e-clave-segura")
        p.get_by_role("button", name="Entrar", exact=True).click(); expect(p).not_to_have_url(re.compile("/login"), timeout=30000)
    def clone(tok):
        p = ctx.new_page(); p.add_init_script(f"if(!sessionStorage.getItem('cloned')){{sessionStorage.setItem('cloned','1');sessionStorage.setItem('token','{tok}')}}"); return p
    p1.goto(f"{BASE}/planner"); w = where(p1, 3000); t1 = p1.evaluate(TOK)
    p2 = clone(t1); t = time.time(); p2.goto(f"{BASE}/planner"); w2 = where(p2)
    print("G1 live duplicate: original", w, "clone", w2, "| tokens differ", p2.evaluate(TOK) != p1.evaluate(TOK), "| original keeps its token", p1.evaluate(TOK) == t1, flush=True)
    p1.goto(f"{BASE}/connections"); print("G1b original after a full load:", where(p1, 3000), flush=True); p2.close()
    # frozen original, then a clone
    t1 = p1.evaluate(TOK); cdp = ctx.new_cdp_session(p1); cdp.send("Page.setWebLifecycleState", {"state": "frozen"})
    p3 = clone(t1); p3.goto(f"{BASE}/planner"); w3 = where(p3, 8000); t3 = p3.evaluate(TOK)
    cdp.send("Page.setWebLifecycleState", {"state": "active"}); w1 = where(p1, 8000)
    print("G2 frozen original: clone", w3, "| original on waking", w1, "| share a token:", p1.evaluate(TOK) == t3, flush=True)
    p3.close()
    # sign out, then lose the connection / go back / reload: must stay out
    login(p1); p1.goto(f"{BASE}/planner"); where(p1, 2500)
    p4 = ctx.new_page(); login(p4); p4.goto(f"{BASE}/planner"); where(p4, 2500); t4 = p4.evaluate(TOK)
    p1.locator(".q-bottom-more").click(); p1.locator("#q-sidebar").get_by_role("button", name="Salir", exact=True).click()
    expect(p1).to_have_url(re.compile("/brand/start"), timeout=20000); cut(); a = where(p1, 6000)
    p1.go_back(wait_until="commit"); bk = where(p1, 4000); p1.goto(f"{BASE}/planner"); rl = where(p1, 4000)
    print("G3 after sign-out: lost connection", a, "| back", bk, "| open /planner", rl, flush=True)
    print("G3b other signed-in tab after the cut:", where(p4, 1000), "| same token", p4.evaluate(TOK) == t4, flush=True)
    if "expire" in sys.argv:
        open(os.environ["S"] + "/ready", "w").write("1"); print("G4 waiting for the server restart with empty states", flush=True)
        while os.path.exists(os.environ["S"] + "/ready"): p4.wait_for_timeout(200)
        p4.reload(); print("G4 expired session:", where(p4, 5000), flush=True)
    b.close()
