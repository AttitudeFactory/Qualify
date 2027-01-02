// Simulated people on the local app (Playwright). One JSON line per action to <out>.
//   node simular.cjs <users.json> <count> <seconds> <out.jsonl> [flow: mixto|chat|inicio|crear]
// Many browsers on one machine measure the machine, not the app. So:
//   MEDIR_GRABAR=<dir>  also saves what each person's browser sends to the server
//   MEDIR_CARGA=<dir>   only the first person has a browser; the others repeat a recording
//   MEDIR_PAUSA=<ms>    extra pause between a person's actions (0: the server under stress)
const { chromium } = require("playwright");
const fs = require("fs");
const [users, count, seconds, out, flow = "mixto"] = process.argv.slice(2);
const BASE = process.env.MEDIR_BASE || "http://localhost:3000";
const onlyLocal = (url, name) => {
  if (!["localhost", "127.0.0.1", "[::1]"].includes(new URL(url).hostname))
    throw new Error(`${name} is not local: refusing to run`);
};
onlyLocal(BASE, "MEDIR_BASE");
const everyone = JSON.parse(fs.readFileSync(users, "utf8")).slice(0, Number(count));
const { MEDIR_CARGA: LOAD, MEDIR_GRABAR: RECORD } = process.env;
const PAUSE = Number(process.env.MEDIR_PAUSA || 0);
const people = LOAD ? everyone.slice(0, 1) : everyone;
let received = 0;
const rows = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let measuring = false;

async function timed(who, name, act, ready) {
  const start = performance.now();
  let ok = true, error = "";
  try { await act(); await ready(); } catch (e) { ok = false; error = String(e).slice(0, 160); }
  if (measuring || !ok)
    rows.push({ t: Date.now() / 1000, who, name, ms: Math.round(performance.now() - start), ok, error });
}

// One recorded person: signs in with a new tab id, then repeats what came after signing in.
async function replay(file, until) {
  const tape = JSON.parse(fs.readFileSync(file, "utf8"));
  onlyLocal(tape.url, "the recording");
  const old = new URL(tape.url).searchParams.get("token");
  const fresh = crypto.randomUUID();
  const swap = (text) => (old ? text.replaceAll(old, fresh) : text);
  const socket = new WebSocket(swap(tape.url));
  socket.onmessage = ({ data }) => { if (data === "2") socket.send("3"); else if (measuring) received++; };
  await new Promise((ok, bad) => { socket.onopen = ok; socket.onerror = bad; });
  const play = async (frames) => {
    let last = frames[0]?.t ?? 0;
    for (const frame of frames) {
      if (until.at && Date.now() > until.at) return;
      const gap = Math.min(frame.t - last, 1500);
      await sleep(gap > 400 ? gap + PAUSE : gap);
      last = frame.t;
      if (frame.data !== "3") socket.send(swap(frame.data));
    }
  };
  await play(tape.frames.filter((f) => f.t < tape.signed));
  await until.ready();
  while (Date.now() < until.at) { await play(tape.frames.filter((f) => f.t >= tape.signed)); await sleep(500 + PAUSE); }
  socket.close();
}

async function person(browser, who, { email, password }, index, until) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  await context.route(/\.(woff2?|mp4|webm)(\?|$)/, (r) => r.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(Number(process.env.MEDIR_ESPERA || 15000));
  const tape = { url: "", signed: 0, frames: [] };
  if (RECORD) page.on("websocket", (ws) => {
    tape.url = ws.url();
    ws.on("framesent", ({ payload }) => tape.frames.push({ t: Date.now(), data: String(payload) }));
  });
  await page.addLocatorHandler(page.getByRole("dialog").getByRole("button", { name: "Ahora no" }), (b) => b.click({ timeout: 2000 }).catch(() => {}));
  await page.goto(BASE + "/login");
  await page.locator("#login-email").fill(email);
  await page.locator("#login-password").fill(password);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 20000 });
  await until.ready();
  tape.signed = Date.now();
  // the menu's own links: a click navigates inside the open tab, as a person does
  const go = (path) => () =>
    page.evaluate((p) => {
      const a = [...document.querySelectorAll("a[href]")].find((x) => x.getAttribute("href") === p);
      if (!a) throw new Error("no link " + p);
      a.click();
    }, path);
  // the title of the screen asked for, and nothing still loading in it
  const loaded = (title) => () =>
    page.waitForFunction((t) => {
      const main = document.querySelector("main.q-panel");
      return main && (!t || main.querySelector("h1, h2")?.textContent.includes(t)) &&
        ![...main.querySelectorAll(".rt-Skeleton, [aria-busy=true]")].some((x) => x.offsetParent);
    }, title);
  const see = (selector) => () => page.locator(selector).first().waitFor({ state: "visible" });
  const inicio = async () => {
    await timed(who, "inicio", go("/"), async () => { await see("text=Así te fue esta semana")(); await loaded("")(); });
  };
  const chats = async (n) => {
    await timed(who, "por_responder", go("/responder"), see(".q-conv-row"));
    for (let i = 0; i < n; i++) {
      const row = page.locator(".q-conv-row").nth(2 + ((index + i) % 8));
      const label = await row.getAttribute("aria-label").catch(() => "");
      const name = ((label || "").match(/Cliente \d+/) || [""])[0];
      await timed(who, "abrir_chat", () => row.click(), () =>
        page.waitForFunction(
          (n) => {
            const head = document.querySelector(".q-chat-head");
            return head && (!n || head.textContent.includes(n)) &&
              document.querySelector(".q-chat-thread .q-chat-msg");
          }, name));
      await sleep(400);
    }
  };
  const crear = async () => {
    await timed(who, "crear_entrar", go("/create"), see(".q-step-count"));
    const image = page.locator("main.q-panel").getByText("Imagen", { exact: true }).filter({ visible: true }).first();
    const other = page.locator("main.q-panel").getByText("Carrusel", { exact: true }).filter({ visible: true }).first();
    const next = page.getByRole("button", { name: "Siguiente" });
    const change = page.getByText("Cambiar", { exact: true }).filter({ visible: true }).first();
    await image.or(change).first().waitFor();
    if (!(await image.isVisible())) await change.click();
    await other.click();
    await page.getByRole("heading", { name: "El anuncio" }).waitFor({ state: "hidden" });
    await timed(who, "crear_formato", () => image.click(), see("text=El anuncio"));
    await timed(who, "crear_siguiente", () => next.click(), see("#q-context-field"));
    await page.locator("#q-context-field").fill("");
    await page.locator("#q-context-field").pressSequentially("El almuerzo de hoy", { delay: 40 });
    await page.locator("#q-context-field").blur();
    await sleep(300);
    const step = page.locator(".q-step-count").first();
    const said = await step.innerText();
    await timed(who, "crear_siguiente_2", () => next.click(), () =>
      page.waitForFunction((s) => document.querySelector(".q-step-count")?.innerText !== s, said));
    for (let i = 0; i < 2; i++) {
      const before = await step.innerText();
      await page.getByRole("button", { name: "Atrás", exact: true }).click();
      await page.waitForFunction((s) => document.querySelector(".q-step-count")?.innerText !== s, before);
    }
  };
  const flows = {
    inicio: [inicio, async () => timed(who, "planificador", go("/planner"), async () => { await page.waitForURL("**/planner*"); await loaded("Tu semana")(); })],
    chat: [() => chats(6)],
    crear: [crear, inicio],
    mixto: [inicio, () => chats(3), async () => timed(who, "planificador", go("/planner"), async () => { await page.waitForURL("**/planner*"); await loaded("Tu semana")(); }),
      async () => timed(who, "por_aprobar", go("/drafts"), async () => { await page.waitForURL("**/drafts*"); await loaded("Por aprobar")(); }), crear],
  };
  const todo = flows[flow];
  await sleep(index * 200);
  for (let i = index; Date.now() < until.at; i++) {
    try { await todo[i % todo.length](); }
    catch (e) { rows.push({ t: Date.now() / 1000, who, name: "roto", ms: 0, ok: false, error: String(e).slice(0, 200) }); }
    await sleep(500 + PAUSE);
  }
  if (RECORD) fs.writeFileSync(`${RECORD}/${flow}-${who}.json`, JSON.stringify(tape));
  if (process.env.MEDIR_FOTO && index === 0) await page.screenshot({ path: process.env.MEDIR_FOTO });
  await context.close();
}

(async () => {
  const browser = await chromium.launch();
  let waiting = everyone.length, release;
  const all = new Promise((r) => (release = r));
  const until = { at: 0, ready: async () => {
    if (--waiting === 0) { await sleep(1500); measuring = true; until.start = Date.now() / 1000;
      until.at = Date.now() + seconds * 1000; release(); }
    await all;
  } };
  const others = LOAD ? everyone.slice(1).map((_, i) => replay(`${LOAD}/${flow}-u${i + 1}.json`, until)) : [];
  await Promise.all([...people.map((p, i) => person(browser, `u${i}`, p, i, until)), ...others]);
  await browser.close();
  rows.push({ inicio_medicion: until.start, recibidos: received });
  fs.writeFileSync(out, rows.map((r) => JSON.stringify(r)).join("\n") + "\n");
})().catch((e) => { console.error(e); process.exit(1); });
