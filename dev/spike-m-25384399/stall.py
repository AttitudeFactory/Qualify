import os, re, sys, time
sys.path.insert(0, os.environ["W"])
from playwright.sync_api import sync_playwright, expect
from tests.e2e import conftest as c
BASE = "http://localhost:8490"
CH = "/Users/herwin/Library/Caches/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-mac-arm64/chrome-headless-shell"
TOK = "()=>sessionStorage.getItem('token')"
def where(p, ms=6000):
    p.wait_for_timeout(ms); return p.url.replace(BASE, "")
def cut(): os.kill(int(open(os.environ["S"] + "/proxy2.pid").read()), 30)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CH, headless=True, args=["--host-resolver-rules=MAP localhost:8490 127.0.0.1:8492"], ignore_default_args=["--disable-back-forward-cache"])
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
    os.kill(int(open(os.environ["S"] + "/proxy2.pid").read()), 31)
    p3 = clone(t1); p3.goto(f"{BASE}/planner"); w3 = where(p3, 9000)
    print("G5a while silent: clone", w3, "| original", where(p1, 500), flush=True)
    os.kill(int(open(os.environ["S"] + "/proxy2.pid").read()), 1)
    print("G5 silent original: clone", w3, "| original", where(p1, 6000), "| share a token:", p1.evaluate(TOK) == p3.evaluate(TOK), flush=True)
    b.close()
