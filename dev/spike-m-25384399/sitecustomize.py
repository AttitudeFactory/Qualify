import os, runpy
runpy.run_path(os.environ["W"] + "/tests/e2e/stubs/sitecustomize.py")
if os.environ.get("QTRACE"):
    import time, functools
    import reflex.app as ra
    f = open(os.environ["QTRACE"], "a", buffering=1)
    def w(*a): print(f"{time.time():.3f}", *a, file=f)
    NS = ra.EventNamespace
    oc, od, ol, oe = NS.on_connect, NS.on_disconnect, NS.link_token_to_sid, NS.on_event
    async def on_connect(self, sid, environ, auth=None):
        w("connect", sid[:6]); 
        try: await oc(self, sid, environ, auth)
        finally: w("connect-done", sid[:6])
    def on_disconnect(self, sid):
        w("disconnect", sid[:6], (self.sid_to_token.get(sid) or "-")[:8]); return od(self, sid)
    async def link(self, sid, token, **k):
        old = self._token_manager.token_to_socket.get(token)
        w("link", sid[:6], token[:8], "DUP-of " + old.sid[:6] if old and old.sid != sid else "ok")
        await ol(self, sid, token, **k)
        w("linked", sid[:6], (self.sid_to_token.get(sid) or "-")[:8])
    NS.on_connect, NS.on_disconnect, NS.link_token_to_sid = on_connect, on_disconnect, link
