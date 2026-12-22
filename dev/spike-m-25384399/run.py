"""usage: run.py scenario n [bfcache] [channel]"""
import sys, os, re, time, uuid, random, importlib, statistics
sys.path.insert(0, os.environ["W"])
from playwright.sync_api import sync_playwright, expect
from tests.e2e import conftest as c
BASE = os.environ.get("BASE", "http://localhost:8490")
scen, n = sys.argv[1], int(sys.argv[2]); bf = "bfcache" in sys.argv
CH = "/Users/herwin/Library/Caches/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-mac-arm64/chrome-headless-shell"
if "full" in sys.argv: CH = [str(p) for p in __import__("pathlib").Path("/Users/herwin/Library/Caches/ms-playwright/chromium-1234").rglob("*") if p.name in ("Google Chrome for Testing","Chromium") and p.is_file()][0]
random.seed(7)
with sync_playwright() as p:
    kw = dict(executable_path=CH, headless=True)
    if "full" in sys.argv: kw["args"] = ["--headless=new"]
    if bf: kw["ignore_default_args"] = ["--disable-back-forward-cache"]
    if "proxy" in sys.argv: kw.setdefault("args", []).append("--host-resolver-rules=MAP localhost:8490 127.0.0.1:8491")
    b = p.chromium.launch(**kw)
    ctx = b.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
    page = c._open_business(BASE, ctx, None)
    email = page._qualify_e2e_email
    if "slow" in sys.argv:
        cdp = ctx.new_cdp_session(page); cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
        cdp.send("Network.enable"); cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 150, "downloadThroughput": 200000, "uploadThroughput": 90000})
    newtok = []
    connect_sent = [0]
    def on_ws(ws):
        def sent(f):
            f = f if isinstance(f, str) else f.decode("utf8", "ignore")
            if f.startswith("40"): connect_sent[0] += 1
        ws.on("framesent", sent)
        ws.on("framereceived", lambda f: newtok.append(1) if "new_token" in str(f)[:60] else None)
    page.on("websocket", on_ws)
    def login():
        page.goto(f"{BASE}/login"); page.locator("#login-email").fill(email); page.locator("#login-password").fill("e2e-clave-segura")
        page.get_by_role("button", name="Entrar", exact=True).click(); expect(page).not_to_have_url(re.compile("/login"), timeout=30000)
    bar = page.locator('nav[aria-label="Accesos rápidos"]')
    def settle():
        """wait until the landing page is decided: hydrated planner or login"""
        t = time.time()
        while time.time() - t < 25:
            u = page.url
            if "/login" in u or "/brand/start" in u: return "out"
            try:
                if page.locator('.q-bottom-cell[data-active="true"]').count() and page.evaluate("()=>document.readyState")=="complete":
                    page.wait_for_timeout(int(os.environ.get("SETTLE","1200")) if "slow" not in sys.argv else 4000)
                    return "out" if ("/login" in page.url or "/brand/start" in page.url) else "in"
            except Exception: pass
            page.wait_for_timeout(50)
        return "timeout " + page.url
    out = {"in": 0, "out": 0, "other": 0}; dup = 0; delays = []
    for i in range(n):
        page.goto(f"{BASE}/planner"); 
        if settle() != "in": login(); page.goto(f"{BASE}/planner"); settle()
        newtok.clear(); connect_sent[0] = 0; d = 0
        if scen == "bar":      # the bottom-bar test: wait for the cell, then back
            page.goto(f"{BASE}/brand/kit"); expect(bar.locator('.q-bottom-cell[data-active="true"]')).to_have_count(1); page.go_back(wait_until="commit")
        elif scen == "connect":  # back the instant the CONNECT packet leaves
            page.goto(f"{BASE}/brand/kit", wait_until="commit")
            t = time.time()
            while not connect_sent[0] and time.time() - t < 20: page.wait_for_timeout(2)
            page.go_back(wait_until="commit")
        elif scen == "random":
            d = random.uniform(0, 1500 if "slow" not in sys.argv else 6000)
            page.goto(f"{BASE}/brand/kit", wait_until="commit"); page.wait_for_timeout(d); page.go_back(wait_until="commit")
        elif scen == "settled":
            page.goto(f"{BASE}/brand/kit"); settle(); page.go_back(wait_until="commit")
        elif scen == "reload":
            page.goto(f"{BASE}/brand/kit", wait_until="commit")
            t = time.time()
            while not connect_sent[0] and time.time() - t < 20: page.wait_for_timeout(2)
            page.reload(wait_until="commit")
        elif scen == "netswitch":   # the phone changes network: the old socket's close never arrives
            settle(); newtok.clear(); os.kill(int(open(os.environ["S"]+"/proxy.pid").read()), 30)  # SIGUSR1
            page.wait_for_timeout(int(os.environ.get("NS_WAIT", "4000")))
        r = settle(); out[r if r in out else "other"] += 1
        if r not in out: print(i, r)
        dup += bool(newtok)
        if r == "out": delays.append(round(d))
    print(scen, sys.argv[3:], out, "new_token:", dup, "delays_out:", sorted(delays), flush=True)
    b.close()
