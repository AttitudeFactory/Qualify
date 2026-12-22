"""TCP proxy 8491 -> 8490 standing in for the internet + edge + Caddy.
argv: base_ms close_extra_ms_max ; control file $S/mode: "lost" = a client close never reaches the server."""
import asyncio, random, sys, os
base, extra = float(sys.argv[1]) / 1000, float(sys.argv[2]) / 1000
S = os.environ["S"]; random.seed(3)
def mode():
    try: return open(S + "/mode").read().strip()
    except OSError: return ""
async def pipe(r, w, up, st):
    loop = asyncio.get_running_loop(); q = asyncio.Queue()
    async def rd():
        while True:
            try: d = await r.read(65536)
            except OSError: d = b""
            await q.put((loop.time() + base, d))
            if not d: return
    t = asyncio.create_task(rd())
    try:
        while True:
            at, d = await q.get()
            
            while up and st.get("stall"): await asyncio.sleep(0.05)
            is_close = up and (not d or (st["ws"] and d[0] == 0x88))
            if is_close:
                if mode() == "lost" and st["ws"]: st["zombie"] = True; return
                if st["ws"]: at += random.uniform(0, extra)
            await asyncio.sleep(max(0, at - loop.time()))
            if not d: break
            if up and b"Upgrade: websocket" in d: st["ws"] = True
            w.write(d); await w.drain()
    except OSError: pass
    finally:
        t.cancel()
        if not st.get("zombie"):
            try: w.close()
            except OSError: pass
async def h(r, w):
    r2, w2 = await asyncio.open_connection("127.0.0.1", 8490, limit=2**20); st = {"ws": False, "cw": w}; ST.append(st)
    KEEP.append((r2, w2))
    await asyncio.gather(pipe(r, w2, True, st), pipe(r2, w, False, st))
KEEP = []; ST = []
def thaw():
    for st in ST: st["stall"] = False
def stall():
    for st in ST:
        if st["ws"]: st["stall"] = True
def cut():
    """The phone lost its network path: the browser sees the socket die, the server is told nothing."""
    for st in ST:
        if st["ws"] and not st.get("zombie"):
            st["zombie"] = True; st["cw"].transport.abort()
    ST.clear()
async def main():
    import signal; asyncio.get_running_loop().add_signal_handler(signal.SIGUSR1, cut); asyncio.get_running_loop().add_signal_handler(signal.SIGUSR2, stall); asyncio.get_running_loop().add_signal_handler(signal.SIGHUP, thaw)
    s = await asyncio.start_server(h, "127.0.0.1", int(os.environ.get("PPORT", "8491"))); await s.serve_forever()
asyncio.run(main())
