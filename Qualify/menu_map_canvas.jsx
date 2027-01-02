// The only file that knows React Flow (m-25434828, m-25434829, m-25434831, m-25434838, m-25434835, m-25434836, m-25434837). It reads a picture
// made by `menu_map_layout.py`, with the places a person chose put in by `menu_map_moves.mjs`: no
// routes are computed here, and it keeps no copy of the menu. Its styles are in
// `menu_map_canvas.css`; the `--q-map-*` tokens, in `qualify.css`.
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  ViewportPortal,
  getSmoothStepPath,
  useReactFlow,
  useViewport,
  useViewportStore,
} from "@xyflow/react";
import { Button, DropdownMenu, Select } from "@radix-ui/themes";
import {
  Check,
  CircleAlert,
  CircleDashed,
  CircleX,
  ClipboardList,
  CornerUpLeft,
  CornerDownRight,
  EyeOff,
  Flag,
  Info,
  LayoutGrid,
  List,
  LogIn,
  MapPin,
  Maximize,
  MessageCircleQuestionMark,
  MessageSquareText,
  Minus,
  MousePointerClick,
  Move,
  Pencil,
  Plus,
  Receipt,
  RotateCcw,
  ShoppingBag,
  Trash2,
  TriangleAlert,
  Unlink,
  UserRound,
} from "lucide-react";
// `?inline`: the styles travel in this same file, so there is one download that can fail, not two.
import libraryCss from "@xyflow/react/dist/style.css?inline";
import mapCss from "./menu_map_canvas.css?inline";
import { draw, fits, inLane, placed, settle } from "./menu_map_moves.mjs";

// The measures of `menu_map_layout.py`; a test compares them.
const STEP_W = 240;
const PORT_IN = 26;
const PORT_OUT = 115;
const ROW_H = 30;

const READABLE = 0.78; // under it, the simple card
const GROUPS = 0.3; // under it, groups of steps
const GROUP_W = 150; // on screen, at least
const OPENS_AT = 0.95; // or less, to see the first step: one «Alejar» still shows the texts
const MANY = 15; // over it, only the lines of the entries and of the selected step
const CTRL = ["Meta", "Control"];
const PUSH = 20; // what Shift and an arrow move a step
const MOVING = "Moviendo";
const NO_ROOM = "Aquí no cabe";
const HERE = "Vas por aquí"; // the step of the test conversation
const AIR = 20; // around what the map opens on
const HEAD_H = 52; // the name and the line of the type
const WAYS = {
  ArrowRight: "a la derecha",
  ArrowLeft: "a la izquierda",
  ArrowDown: "hacia abajo",
  ArrowUp: "hacia arriba",
};
const KEYS_HINT = ". Suelta Mayús para dejarlo ahí o presiona Escape para devolverlo.";
const ARROWS = "Usa las flechas para ir de un paso a otro y Entrar para cambiarlo.";
const ARROWS_DOWN = "Elige un paso para cambiarlo. Con teclado, usa las flechas y Entrar.";
const GROUPS_HINT = "Toca un grupo para acercarte y ver sus pasos.";
const EDIT_H = 30; // «Editar» beside a mouse
const FINGER = 44; // the least a finger hits: `--q-tap`
const CLEAR = 12; // on a phone, between the chosen step and the edge of the frame
const MOVE_KEYS = "Shift+ArrowUp Shift+ArrowDown Shift+ArrowLeft Shift+ArrowRight";

// Connecting (m-25434835). It is ours and not React Flow's, which cannot be cancelled with Escape.
const EXIT_KEYS =
  " Con la barra espaciadora entras a las opciones del paso, para cambiar a dónde lleva cada una;" +
  " con Escape la dejas como estaba.";
const STEP_KEYS =
  " Con Mayús y las flechas acomodas el paso en el mapa: tu menú no cambia." +
  " Con Suprimir quitas el paso.";
const SHOWN = 3; // options of a card; the rest, under «y {n} más»
const PULL = 4; // pixels: less is a click
const EDGE = 24; // this near the frame, the map moves while an exit is dragged
const PAN = 6; // pixels of each frame, at the most
const DROP_HERE = "Suelta aquí";
const LEAD_HERE = "Llevar aquí";
const LEADS_HERE = "Ya lleva aquí";
const NOT_HERE = "No se puede";
const NO_ENTRY = "No se puede: por aquí entran tus clientes. Elige un paso.";
const START_HERE = "Empezar por este paso";
const REMOVE = "Quitar este paso";
const HELP =
  "Toca una entrada para cambiarla. En un paso, toca «Editar». Arrastra un paso para acomodar el mapa: tu menú no cambia.";
const CONNECT_HELP =
  "Toca el punto de una opción para agregar un paso ahí o cambiar a dónde lleva. Toca una entrada para cambiarla. Arrastra un paso para acomodar el mapa.";
const WHEEL_HELP = "Mueve el mapa con la rueda o con dos dedos.";
const AWAY = "Tu menú quedó fuera de la vista. Toca «Ver todo el menú».";
const SETTLED = 200; // ms without moving: the map stopped (the wheel never says it did)
const HELD = ".qm-canvas[data-hand=closed], .react-flow__pane.dragging"; // the mouse holds the map
const CONNECT_STEP = "Toca el punto de una opción para cambiar a dónde lleva.";

const KINDS = {
  text: [MessageSquareText, "answers"],
  buttons: [MousePointerClick, "answers"],
  list: [List, "answers"],
  products: [ShoppingBag, "sells"],
  order_summary: [Receipt, "sells"],
  collect: [MessageCircleQuestionMark, "asks"],
  flow: [ClipboardList, "asks"],
  handoff: [UserRound, "person"],
};
const ASKS_H = 46; // what the text of a card takes, and the note of the payment in its place
const NOTICE_ICONS = { error: CircleAlert, warn: CircleDashed };

const ARIA = {
  "node.a11yDescription.default": "Paso de tu menú.",
  "node.a11yDescription.keyboardDisabled": "Paso de tu menú.",
  "node.a11yDescription.ariaLiveMessage": () => "",
  "edge.a11yDescription.default": "Línea entre dos pasos.",
  "controls.ariaLabel": "Controles del mapa",
  "handle.ariaLabel": "Punto de conexión",
};

const far = (zoom) => (zoom < GROUPS ? "groups" : zoom < READABLE ? "simple" : "");
const pendingOf = (text) => text.notice ?? text.said.find((note) => note.tone);
const alertOf = (text) =>
  pendingOf(text) ??
  (text.loose ? { tone: "warn", text: text.loose, icon: TriangleAlert } : null);
// What is read aloud: each part ends once, with its own mark or a full stop.
const sentences = (...parts) =>
  parts
    .filter(Boolean)
    .map((part) => (/[.!?…]$/.test(part) ? part : `${part}.`))
    .join(" ");
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// The exits of a step, in its order, also the ones under «y {n} más». None when only looking. An id
// that two options share is "": that option has no point.
const exitsOf = (text) =>
  text?.more ? [...text.options.filter((o) => o.id !== undefined), ...text.more] : [];
const hasMore = (text) => !!text?.more?.length;
const onCard = (text, note) => !!text?.said.some((n) => n.text === note);
const rowOf = (i) => Math.min(i, SHOWN);

const kindOf = (id) => (id.startsWith("entry:") ? id.split(":")[1] : "");
const entryOf = (picture, kind) => picture.entries.find((e) => kindOf(e.id) === kind)?.id;

let rolled = false; // a person already moved the map: how to do it is not told again
let landed = 0; // the last `place.landing` shown: drawing the map again does not go back there

const Row = ({ icon: Icon, tone = "", height, children }) => (
  <div className={`qm-row qm-tag ${tone}${height ? " qm-said" : ""}`} style={{ height }}>
    <Icon />
    <span>{children}</span>
  </div>
);

// An option and where it leads. `exit`: its place among the exits, when it can be connected. Its
// point is a button for the mouse and for the arrows, not one more tab stop.
const Option = ({ option, exit, spell, from, children }) => (
  <div className={`qm-row${from ? " is-from" : ""}`} data-exit={exit}>
    <span className="qm-option">{option.label}</span>
    {(spell || !option.line) && (
      <span className="qm-to" title={option.to}>
        {option.to}
      </span>
    )}
    {children}
    {exit !== undefined && (
      <button
        type="button"
        className="qm-exit nodrag nopan"
        tabIndex={-1}
        data-exit={exit}
        title={`Cambiar a dónde lleva «${option.label || "Opción sin nombre"}»`}
        aria-label={`Cambiar a dónde lleva «${option.label || "Opción sin nombre"}»`}
        aria-description={option.to}
      />
    )}
  </div>
);

// What the change just asked for did to the step (m-25434965): its word, and an icon.
const Mark = ({ word }) => (
  <span className="qm-made">
    {word === "Nuevo" ? <Plus /> : <Pencil />}
    {word}
  </span>
);

// Customers do not see it as it is here (m-25434833). On the edge of the card and not in its line:
// it hides no other state, is there while the step is edited, and changes no height.
const Unpublished = ({ word }) => (
  <span className="qm-unpublished">
    <EyeOff />
    <span>{word}</span>
  </span>
);

// Its border is the last of all: refused, moving, an error and the chosen or edited step go before.
// The styles draw the others; while the step moves, `Step` leaves out the ring and the filled header.
const bordered = ({ unpublished, broken, notice }) =>
  unpublished && !broken && notice?.tone !== "error" ? " is-unpublished" : "";

// Where the test conversation is (m-25434837). It hides the other marks of its line, which stay in
// the accessible name; only moving and connecting, which ask for an answer now, hide it.
const Here = () => (
  <span className="qm-made is-here">
    <MapPin />
    {HERE}
  </span>
);

const Step = memo(
  function Step({
    data: { text, down, spell, editing, selected, moving, open, from, hint, here, asks },
    isConnectable,
  }) {
    const [Icon, family] = KINDS[text.kind];
    const notice = alertOf(text);
    const NoticeIcon = notice && (notice.icon ?? NOTICE_ICONS[notice.tone]);
    const exits = exitsOf(text);
    const point = (i) => (exits[i]?.id ? i : undefined);
    // The exit being connected, when it is one of the hidden ones, is seen in the last row.
    const plain = !selected && !editing && !moving && !hint;
    const refused = moving === NO_ROOM;
    const state = [
      "qm-step",
      selected && !moving && "is-selected",
      open && "is-open",
      moving && "is-moving",
      refused && "is-no-room",
      editing && !moving && !hint && "is-editing",
      editing && notice?.tone === "error" && "is-broken",
      hint && "is-target",
    ];
    const options =
      from >= SHOWN && hasMore(text)
        ? [...text.options.slice(0, SHOWN), { ...exits[from], line: false }]
        : text.options;
    // Without `isConnectable`, `nodesConnectable={false}` is ignored.
    return (
      <div
        className={state.filter(Boolean).join(" ") + (plain ? bordered(text) : "")}
        style={{ "--q-map-longer": `${(exits.length - SHOWN - 1) * ROW_H}px` }}
      >
        <Handle
          type="target"
          id="in"
          className="qm-port in"
          position={down ? Position.Right : Position.Left}
          isConnectable={isConnectable}
        />
        {text.unpublished && <Unpublished word={text.unpublished} />}
        <div className="qm-head">
          <span className={`qm-tile ${family}`}>
            <Icon />
          </span>
          <div className="qm-names">
            <div className="qm-name" title={text.title}>
              {text.title}
            </div>
            <div className="qm-kind">
              {here && !moving && !hint && <Here />}
              {text.mark && !here && !moving && !hint && !editing && (
                <Mark word={text.mark} />
              )}
              {moving ? (
                <span className={refused ? "qm-refused" : "qm-editing"}>
                  {refused ? <CircleX /> : <Move />}
                  {moving}
                </span>
              ) : hint ? (
                <span className="qm-editing">
                  {hint === LEADS_HERE ? <Check /> : <CornerDownRight />}
                  {hint}
                </span>
              ) : here ? (
                <span>{text.kindLabel}</span>
              ) : editing ? (
                <span className="qm-editing">
                  <Pencil />
                  Editando ahora{text.start && ` · ${text.start}`}
                </span>
              ) : text.loose ? (
                <span className="qm-loose">
                  <TriangleAlert />
                  {text.loose}
                </span>
              ) : (
                <span>
                  {text.kindLabel}
                  {text.start && ` · ${text.start}`}
                </span>
              )}
              {!down && text.notes.length > 0 && <Info />}
            </div>
          </div>
        </div>
        {/* A card has no room for the note when the map holds its height, nor when its step is not
            on the way from «Confirmar»: while it is asked, it takes the place of the text. */}
        {asks && !onCard(text, asks) ? (
          <Row icon={MapPin} tone="is-here qm-asks" height={ASKS_H}>
            {asks}
          </Row>
        ) : (
          <div className="qm-text">{text.text}</div>
        )}
        {options.map((option, i) => (
          <Option
            key={i}
            option={option}
            spell={spell}
            exit={open || (i === SHOWN && hasMore(text)) ? undefined : point(i)}
            from={from !== undefined && rowOf(from) === i}
          >
            <Handle
              type="source"
              id={String(i)}
              className={`qm-port out${option.line || point(i) !== undefined ? "" : " is-off"}`}
              position={Position.Right}
              isConnectable={isConnectable}
              isConnectableStart={false}
            />
          </Option>
        ))}
        {text.returns && !text.more && <Row icon={CornerUpLeft}>{text.returns}</Row>}
        {text.ending && <Row icon={Flag}>{text.ending}</Row>}
        {text.said.map((note) => {
          const asking = note.text === asks;
          return (
            <Row
              key={note.text}
              icon={asking ? MapPin : (NOTICE_ICONS[note.tone] ?? Info)}
              tone={asking ? "is-here" : note.tone}
              height={note.h}
            >
              {note.text}
            </Row>
          );
        })}
        {text.notice && (
          <Row icon={NoticeIcon} tone={text.notice.tone}>
            {text.notice.text}
          </Row>
        )}
        {/* All of them, over what is under the card: choosing a step changes no height. */}
        {open && (
          <div className="qm-all">
            {exits.map((option, i) => (
              <Option key={i} option={option} spell={spell} exit={point(i)}>
                {point(i) !== undefined && <span className="qm-port out react-flow__handle-right" />}
              </Option>
            ))}
            {text.notice && (
              <Row icon={NoticeIcon} tone={text.notice.tone}>
                {text.notice.text}
              </Row>
            )}
          </div>
        )}
        {/* The same box seen from far; the styles choose one. Crossing that zoom redraws only the
            chosen step, which folds its options. */}
        <div className="qm-simple">
          {(moving || hint || here || text.mark || text.start) && (
            <div className="qm-far-start">
              {moving || hint || (here ? <Here /> : text.mark ? <Mark word={text.mark} /> : text.start)}
            </div>
          )}
          <div className="qm-far-name">
            <Icon /> {text.title}
          </div>
          {notice && (
            <span className={`qm-mark ${notice.tone}`}>
              <NoticeIcon />
            </span>
          )}
        </div>
      </div>
    );
  },
  (a, b) =>
    a.data.selected === b.data.selected &&
    a.data.moving === b.data.moving &&
    a.data.open === b.data.open &&
    a.data.from === b.data.from &&
    a.data.hint === b.data.hint &&
    a.data.here === b.data.here &&
    a.data.asks === b.data.asks &&
    a.isConnectable === b.isConnectable &&
    a.data.text === b.data.text &&
    a.data.down === b.data.down &&
    a.data.spell === b.data.spell &&
    a.data.editing === b.data.editing,
);

// How much of `by`, in pixels, the picture may move: the middle of the frame, `at` from where the
// picture starts, stays over it. From outside (a small menu, where the map opened) it comes back.
const within = (by, at, size) =>
  by > 0 ? Math.min(by, Math.max(0, at)) : Math.max(by, Math.min(0, at - size));

// The page is still bringing the map in, on the side this wheel goes to, and can go on. The map whole,
// with the buttons and the help under the drawing, and as seen: what scrolls may end before the window.
function pageTakes(map, deltaY) {
  let [from, to] = [0, window.innerHeight];
  let room = false;
  for (let e = map.parentElement; e; e = e.parentElement) {
    const page = e === document.scrollingElement;
    if (!page && !/auto|scroll/.test(getComputedStyle(e).overflowY)) continue;
    if (!page) {
      const top = e.getBoundingClientRect().top + e.clientTop;
      [from, to] = [Math.max(from, top), Math.min(to, top + e.clientHeight)];
    }
    room ||= (deltaY > 0 ? e.scrollHeight - e.clientHeight - e.scrollTop : e.scrollTop) >= 1;
  }
  const { top, bottom } = map.getBoundingClientRect();
  return room && (deltaY > 0 ? bottom > to + 1 : top < from - 1);
}

// On a computer the wheel is the map's over all the drawing, also over what floats on it and over the
// names of the lanes, which are outside React Flow's frame: every event is handed to the frame.
// `nowheel` keeps it for a box that scrolls (see the styles). `carries`: a step or a line is held.
// `rein`: how much of a movement is allowed. `onRoll`: a person moves the map.
function useWheel(box, flow, down, { carries, rein, onRoll }) {
  const now = useRef({});
  now.current = { carries, rein, onRoll };
  useEffect(() => {
    if (down) return undefined;
    const body = box.current.querySelector(".qm-body");
    let handing = false;
    let frameId = 0;
    let scale = 1; // of the pinch of Safari
    let pinched = -Infinity; // when it last said so
    // The mouse is still and the map is not: what it holds has to come along.
    const chase = ({ target, clientX, clientY, buttons }) => {
      if (!now.current.carries()) return;
      const on = target.isConnected ? target : body;
      const init = { clientX, clientY, buttons, bubbles: true, cancelable: true, view: window };
      on.dispatchEvent(new PointerEvent("pointermove", init));
      on.dispatchEvent(new MouseEvent("mousemove", init));
    };
    const hand = (event, init) => {
      const { clientX, clientY, buttons = 0 } = event;
      handing = true;
      body.querySelector(".react-flow__renderer").dispatchEvent(
        new WheelEvent("wheel", {
          ...{ clientX, clientY, buttons, bubbles: true, cancelable: true, view: window },
          ...init,
        }),
      );
      handing = false;
      chase(event);
      // Again when it is drawn: only then is another step under the mouse.
      cancelAnimationFrame(frameId);
      frameId = requestAnimationFrame(() => chase(event));
    };
    const onWheel = (event) => {
      if (handing) return;
      const { ctrlKey, metaKey, altKey } = event;
      if (event.target.closest(".nowheel")) {
        if (ctrlKey) event.preventDefault(); // a pinch never zooms the page
        return;
      }
      event.stopPropagation();
      // The page was already moving, from the bars, and brought the drawing under the mouse: the
      // gesture is still the page's, and the map does not move as well.
      if (!event.cancelable) return;
      // The deltas before their mode: Firefox then gives them in pixels.
      let { deltaX, deltaY } = event;
      const { deltaMode } = event;
      if (ctrlKey || metaKey) {
        event.preventDefault();
        if (ctrlKey && event.timeStamp - pinched < 200) return; // the same pinch, told twice
        hand(event, { deltaX, deltaY, deltaMode, ctrlKey, metaKey, altKey });
        return;
      }
      // Some systems turn the wheel sideways with Shift and others leave it to the page.
      if (event.shiftKey) [deltaX, deltaY] = [deltaX || deltaY, 0];
      const upright = Math.abs(deltaY) > Math.abs(deltaX);
      if (upright && !now.current.carries() && pageTakes(box.current, deltaY)) return;
      event.preventDefault();
      const unit = [1, 20, body.clientHeight][deltaMode]; // as React Flow: 20 pixels a line
      const [dx, dy] = now.current.rein(flow.getViewport(), -deltaX * unit, -deltaY * unit);
      hand(event, { deltaX: -dx, deltaY: -dy, altKey });
      now.current.onRoll();
    };
    // Safari on a Mac tells a pinch with events of its own, and how much in `scale`. With a touch
    // screen the fingers are already React Flow's.
    const onGesture = (event) => {
      if (navigator.maxTouchPoints > 0) return;
      event.preventDefault();
      if (event.target.closest(".nowheel")) return;
      event.stopPropagation();
      pinched = event.timeStamp;
      if (event.type === "gesturechange" && event.scale > 0) {
        // What React Flow undoes: 2 ** (-deltaY * 0.002), ten times as much on a Mac.
        const step = navigator.userAgent.includes("Mac") ? 0.02 : 0.002;
        hand(event, { deltaY: -Math.log2(event.scale / scale) / step, ctrlKey: true });
      }
      scale = event.type === "gesturechange" ? event.scale || scale : 1;
    };
    const options = { capture: true, passive: false };
    const heard = [
      ["wheel", onWheel],
      ...["gesturestart", "gesturechange", "gestureend"].map((name) => [name, onGesture]),
    ];
    heard.forEach(([name, on]) => body.addEventListener(name, on, options));
    return () => {
      cancelAnimationFrame(frameId);
      heard.forEach(([name, on]) => body.removeEventListener(name, on, options));
    };
  }, [box, flow, down]);
}

// What needs Space for itself, wherever the mouse is.
const KEEPS_SPACE =
  "input, textarea, select, summary, audio, video, [role=listbox], [role=menu], [role=textbox]";

// Space and the left button move the map from anywhere, also from a step. Space already does things
// with the keyboard, so with the mouse over the drawing they wait for the key to go up, and a press
// of the mouse in between calls them off. React Flow has a key for this, but not over a step that
// can be dragged. All on the window, before anyone else, and without drawing the map again.
function useHand(box, flow, down, rein, onRoll) {
  useEffect(() => {
    if (down) return undefined;
    const canvas = box.current.querySelector(".qm-canvas");
    // Space, down over the drawing. `late`: its action was already done, before the mouse came.
    let held = null; // {target, shiftKey, late, used}
    let grip = null; // the mouse that moves the map: {id, x, y}
    let repeating = false;
    let released = false; // the click that the browser adds to the drag
    const show = () => {
      if (grip || held) canvas.dataset.hand = grip ? "closed" : "open";
      else delete canvas.dataset.hand;
    };
    const stop = (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
    };
    const forget = () => {
      held = grip = null;
      show();
    };
    const release = () => {
      const { target, shiftKey, late, used } = held;
      held = null;
      show();
      if (late || used || !target.isConnected) return;
      const init = { key: " ", code: "Space", shiftKey, bubbles: true, cancelable: true };
      repeating = true;
      const free = target.dispatchEvent(new KeyboardEvent("keydown", init));
      repeating = false;
      if (free && target.matches("button")) target.click();
    };
    const onKeyDown = (event) => {
      if (repeating) return undefined;
      if (event.key !== " ") {
        if (!held) return undefined;
        // With Cmd down, macOS never says that Space went up.
        if (event.key === "Meta") held = null;
        else if (!grip && !["Shift", "Control", "Alt"].includes(event.key)) release();
        return show();
      }
      // It went up where nobody told us (another window): this is a new one.
      if (held && !grip && !event.repeat) held = null;
      if (!held) {
        const { target, shiftKey, repeat, ctrlKey, metaKey, altKey } = event;
        if (ctrlKey || metaKey || altKey || !canvas.matches(":hover")) return show();
        if (target.isContentEditable || target.closest(KEEPS_SPACE)) return show();
        held = { target, shiftKey, late: repeat, used: false };
        show();
      }
      return stop(event);
    };
    const onKeyUp = (event) => {
      if (event.key !== " " || !held) return;
      if (!held.late || held.used) stop(event);
      release();
    };
    const onPointerDown = (event) => {
      if (!held || event.button || event.pointerType === "touch") return;
      if (!canvas.contains(event.target)) return;
      held.used = true;
      grip = { id: event.pointerId, x: event.clientX, y: event.clientY };
      canvas.setPointerCapture(event.pointerId);
      show();
      event.stopImmediatePropagation();
    };
    const onPointerUp = ({ pointerId }) => {
      if (pointerId !== grip?.id) return;
      grip = null;
      released = true;
      setTimeout(() => (released = false), 0);
      show();
    };
    const onPointerMove = (event) => {
      if (event.pointerId !== grip?.id) return;
      if (!event.buttons) return onPointerUp(event); // it went up where nobody told us
      const { clientX, clientY } = event;
      const view = flow.getViewport();
      const [dx, dy] = rein(view, clientX - grip.x, clientY - grip.y);
      flow.setViewport({ x: view.x + dx, y: view.y + dy, zoom: view.zoom });
      onRoll();
      Object.assign(grip, { x: clientX, y: clientY });
    };
    const heard = {
      keydown: onKeyDown,
      keyup: onKeyUp,
      pointerdown: onPointerDown,
      mousedown: (event) => grip && stop(event), // no step is taken, and the focus stays
      pointermove: onPointerMove,
      pointerup: onPointerUp,
      click: (event) => released && stop(event),
      pointercancel: forget,
      blur: (event) => event.target === window && forget(),
      visibilitychange: forget,
    };
    const all = Object.entries(heard);
    all.forEach(([name, on]) => window.addEventListener(name, on, true));
    return () => {
      forget();
      all.forEach(([name, on]) => window.removeEventListener(name, on, true));
    };
  }, [box, flow, down, rein, onRoll]);
}

// Several keywords in one way in: a click on one, or on «y {n} más», is told by its row.
const wordsOf = ({ title, rows }) =>
  title
    .split(/(«[^»]*»| y \d+ más$)/)
    .map((part, i) => (i % 2 ? <span key={i} data-row={rows[(i - 1) / 2]}>{part}</span> : part));

// A way in. `empty`: there is none of its kind yet, and here the first one is added.
function Entry({ data: { text, refuses, editing } }) {
  const Icon = editing ? Pencil : text.empty ? Plus : LogIn;
  const tone = `${refuses || editing ? "" : bordered(text)}${refuses ? " is-refused" : ""}${editing ? " is-selected" : ""}`;
  return (
    <div className={`qm-entry${tone}${text.empty ? " is-empty" : ""}`}>
      {text.unpublished && <Unpublished word={text.unpublished} />}
      <Icon />
      <span>
        {text.rows ? wordsOf(text) : text.title}
        {(refuses || text.broken) && <em>{refuses ? NOT_HERE : text.broken}</em>}
      </span>
      <Handle
        type="source"
        id="0"
        className="qm-port out is-off"
        position={Position.Right}
        isConnectable={false}
      />
    </div>
  );
}

function rounded(points) {
  let d = `M${points[0]}`;
  for (let i = 1; i < points.length - 1; i++) {
    const [[ax, ay], [bx, by], [cx, cy]] = points.slice(i - 1, i + 2);
    const before = Math.hypot(bx - ax, by - ay);
    const after = Math.hypot(cx - bx, cy - by);
    const r = Math.min(10, before / 2, after / 2);
    if (r) {
      d += `L${bx - ((bx - ax) / before) * r},${by - ((by - ay) / before) * r}`;
      d += `Q${bx},${by} ${bx + ((cx - bx) / after) * r},${by + ((cy - by) / after) * r}`;
    }
  }
  return `${d}L${points.at(-1)}`;
}

// A line without a path (a loop, or a step that was moved) gets the library's.
const Line = memo(({ data: { points, tone }, ...ends }) => (
  <path
    className={`qm-line ${tone}`}
    markerEnd={`url(#qm-arrow-${tone || "plain"})`}
    d={points.length ? rounded(points) : getSmoothStepPath(ends)[0]}
  />
));

const Arrows = () => (
  <svg className="qm-arrows" aria-hidden="true">
    <defs>
      {["plain", "on", "dim"].map((tone) => (
        <marker
          key={tone}
          id={`qm-arrow-${tone}`}
          viewBox="0 0 8 8"
          refX="6"
          refY="4"
          markerWidth="9"
          markerHeight="9"
          markerUnits="userSpaceOnUse"
          orient="auto"
        >
          <path className={tone} d="M0,0L8,4L0,8z" />
        </marker>
      ))}
    </defs>
  </svg>
);

const NODE_TYPES = { step: Step, entry: Entry };
const EDGE_TYPES = { line: Line };

// The line of the exit being connected. `aim` moves its end without drawing the map again.
function LinkLine({ from, to, refused, aim }) {
  const [at, setAt] = useState(null);
  useLayoutEffect(() => {
    aim.current = setAt;
    return () => (aim.current = () => {});
  }, [aim]);
  const end = to ?? at;
  if (!end) return null;
  const [d] = getSmoothStepPath({
    sourceX: from.x,
    sourceY: from.y,
    sourcePosition: "right",
    targetX: end.x,
    targetY: end.y,
    targetPosition: "left",
  });
  return (
    <ViewportPortal>
      <svg className="qm-link" aria-hidden="true">
        <path className={refused ? "refused" : ""} d={d} />
        <circle cx={end.x} cy={end.y} r="4" className={refused ? "refused" : ""} />
      </svg>
    </ViewportPortal>
  );
}

// Gives the zoom to the styles, so that lines, borders and names do not thin out from far.
function Zoom({ box }) {
  const { zoom } = useViewport();
  const apply = () => {
    if (!box.current) return;
    box.current.style.setProperty("--q-map-z", Math.min(1, zoom));
    box.current.dataset.far = far(zoom);
  };
  useLayoutEffect(apply, [box, zoom]);
  useEffect(apply, []); // on mount the box, which is outside, does not exist yet in the first
  return null;
}

const Lanes = memo(({ lanes, width }) => (
  <ViewportPortal>
    {lanes.map((lane) => (
      <div
        key={lane.label}
        className="qm-lane"
        aria-hidden="true"
        style={{ left: 0, top: lane.y, width, height: lane.h }}
      />
    ))}
  </ViewportPortal>
));

// The names of the lanes, beside the map: they follow it up and down and are always readable.
function Rail({ lanes }) {
  const { y, zoom } = useViewport();
  return (
    <div className="qm-rail">
      {lanes.map((lane) => {
        const top = y + lane.y * zoom;
        const height = lane.h * zoom;
        const hint = height >= 74;
        const inside = Math.max(4, Math.min(Math.max(10, 10 - top), height - (hint ? 64 : 24)));
        return (
          <div key={lane.label} className="qm-rail-lane" style={{ top, height }}>
            {height >= 22 && (
              <p style={{ top: inside }}>
                {lane.label}
                {hint && <small>{lane.hint}</small>}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

// «Editar», over the drawing and outside its zoom, in the free space above the card. Enter does
// the same from the step, so it is not another tab stop. `point` lets the map say where the mouse
// and the keyboard are without drawing itself again. A way in has none, as one
// tap opens it; on a phone it shows on the chosen step only. Nor has the step being edited, which
// says so itself; on a phone the editor covers the map.
function EditButton({ places, texts, selected, editing, point, hidden, down, onEdit }) {
  // The chosen step with all its options is longer than its box.
  const longer = (id) =>
    id === selected && texts[id].options
      ? Math.max(0, exitsOf(texts[id]).length - SHOWN - 1)
      : 0;
  const { x, y, zoom } = useViewport();
  const [at, setAt] = useState({});
  const leaving = useRef();
  useLayoutEffect(() => {
    point.current = (how, id) => {
      clearTimeout(leaving.current);
      const move = () => setAt((now) => ({ ...now, [how]: id }));
      // Time to cross from the card to the button.
      if (how === "mouse" && !id) leaving.current = setTimeout(move, 90);
      else move();
    };
    return () => clearTimeout(leaving.current);
  }, [point]);
  const offers = (id) => id && places.has(id) && (down || id !== editing);
  const pointed = [at.mouse, at.keyboard].find((id) => offers(id) && !kindOf(id));
  const near = down ? undefined : places.get(pointed);
  const step = near ?? (offers(selected) ? places.get(selected) : undefined);
  const tall = down ? FINGER : EDIT_H;
  if (hidden || !step || !texts[step.id] || zoom < READABLE) return null;
  const top = step.y * zoom + y;
  const bottom = (step.y + step.h + (longer(step.id) + !!texts[step.id].notice) * ROW_H) * zoom + y;
  if (bottom < 0) return null;
  return (
    <button
      type="button"
      className="qm-edit"
      tabIndex={-1}
      aria-label={`Editar ${texts[step.id].title}`}
      style={{ left: (step.x + STEP_W) * zoom + x, top: top >= tall ? top - tall : bottom }}
      onMouseEnter={() => point.current("mouse", step.id)}
      onMouseLeave={() => point.current("mouse", "")}
      onClick={() => {
        point.current("mouse", ""); // it goes away under the mouse, which then tells of no leaving
        onEdit(step.id);
      }}
    >
      <Pencil />
      Editar
    </button>
  );
}

// From very far a name does not fit in its step: steps of one lane that are near share a box,
// as tall as the lane. Top to bottom, the near ones of the column. One tab stop, like the steps.
function Groups({ picture, texts, tab, here, onEnter, onStay }) {
  const { zoom } = useViewport();
  const box = useRef(null);
  const open = far(zoom) === "groups";
  const groups = [];
  if (open && picture.direction === "TB") {
    const [middle, half] = [picture.width / 2, 140 / zoom];
    for (const step of picture.steps.filter((s) => texts[s.id])) {
      if (!groups.length || step.y - groups.at(-1).y >= (FINGER + 8) / zoom) {
        groups.push({ x: middle - half, end: middle + half, y: step.y, h: FINGER / zoom, ids: [] });
      }
      groups.at(-1).ids.push(step.id);
    }
  } else if (open) {
    picture.lanes.forEach((lane, n) => {
      let group;
      const inside = picture.steps.filter((s) => s.lane === n && texts[s.id]);
      for (const step of inside.sort((a, b) => a.x - b.x)) {
        if (!group || step.x - group.x >= 160 / zoom) {
          group = { x: step.x, y: lane.y, h: lane.h, ids: [], end: 0 };
          groups.push(group);
        }
        group.ids.push(step.id);
        group.end = step.x + STEP_W;
      }
    });
  }
  const current = Math.max(0, groups.findIndex((g) => g.ids.includes(tab)));
  // Zooming keeps the focus: from the step to its group, to the group that takes its place, and
  // back to the step. So this runs on every render.
  const had = !!box.current?.contains(document.activeElement);
  useLayoutEffect(() => {
    const now = document.activeElement;
    if (!open) {
      if (had) onEnter(tab, false);
    } else if (now?.closest(".react-flow__node") || (had && !box.current?.contains(now))) {
      box.current?.children[current]?.focus({ preventScroll: true });
    }
  });
  const onKeyDown = (event, i) => {
    const next = {
      ArrowRight: i + 1,
      ArrowDown: i + 1,
      ArrowLeft: i - 1,
      ArrowUp: i - 1,
      Home: 0,
      End: groups.length - 1,
    }[event.key];
    if (next === undefined || event.metaKey || event.ctrlKey || event.altKey) return;
    event.preventDefault();
    if (!groups[next]) return;
    onStay(groups[next].ids[0]);
    box.current.children[next].focus({ preventScroll: true });
  };
  return (
    <ViewportPortal>
      <div ref={box}>
        {groups.map((group, i) => {
          const first = texts[group.ids[0]].title;
          const count = group.ids.length;
          const marked = (tone) => group.ids.filter((id) => pendingOf(texts[id])?.tone === tone).length;
          const errors = marked("error");
          const pending = marked("warn");
          return (
            <button
              key={group.ids[0]}
              type="button"
              className="qm-group"
              tabIndex={i === current ? 0 : -1}
              style={{
                left: group.x,
                top: group.y,
                width: Math.max(GROUP_W, (group.end - group.x) * zoom),
                height: group.h * zoom,
              }}
              onKeyDown={(event) => onKeyDown(event, i)}
              onClick={() => onEnter(group.ids[0], true)}
            >
              <b>{count > 1 ? `Desde «${first}»` : first}</b>
              <span>
                {group.ids.includes(here) && (
                  <strong>
                    <MapPin /> {HERE} ·{" "}
                  </strong>
                )}
                {count === 1 ? "1 paso" : `${count} pasos`}
                {errors > 0
                  ? ` · ${errors} por revisar`
                  : pending > 0 && ` · ${pending} por completar`}
              </span>
            </button>
          );
        })}
      </div>
    </ViewportPortal>
  );
}

// Whether the map stopped with no step nor way in inside the frame. It is asked once the map is
// still, whatever moved it, and not while the mouse holds it: nothing changes along the way. Also
// when the frame changes size (the panel opens, the window), which does not move the map.
function useAway(box, places) {
  const { x, y, zoom } = useViewport();
  const [away, setAway] = useState(false);
  const [size, setSize] = useState("");
  useEffect(() => {
    const frame = box.current?.querySelector(".react-flow__renderer");
    if (!frame) return undefined;
    const seen = new ResizeObserver(() => setSize(`${frame.clientWidth}x${frame.clientHeight}`));
    seen.observe(frame);
    return () => seen.disconnect();
  }, [box]);
  useEffect(() => {
    let timer = 0;
    const look = () => {
      const body = box.current;
      if (!body) return;
      if (body.querySelector(HELD)) {
        timer = setTimeout(look, SETTLED);
        return;
      }
      const frame = body.querySelector(".react-flow__renderer").getBoundingClientRect();
      const cards = [...body.querySelectorAll(".react-flow__node :is(.qm-step, .qm-entry)")];
      const seen = cards.some((card) => {
        const { left, right, top, bottom } = card.getBoundingClientRect();
        return (
          right > frame.left && left < frame.right && bottom > frame.top && top < frame.bottom
        );
      });
      setAway(cards.length > 0 && !seen);
    };
    timer = setTimeout(look, SETTLED);
    return () => clearTimeout(timer);
  }, [box, places, x, y, zoom, size]);
  return away;
}

// Why a step went back, that the menu is out of view, what to know of the chosen step, or how to use
// the map and its groups. Always there and always as tall, so that it does not change the height of
// the map. `busy`: a step is being connected or moved, and its help stays.
function Notes({ box, places, text, refused, busy, help }) {
  const groups = far(useViewport().zoom) === "groups";
  const away = useAway(box, places) && !busy && !refused;
  return (
    <div className="qm-notes">
      {away ? (
        <p>{AWAY}</p>
      ) : groups ? (
        <p>{GROUPS_HINT}</p>
      ) : refused ? (
        <p>{refused}</p>
      ) : !text ? (
        <p>{help}</p>
      ) : (
        text.notes?.map((note, i) => (
          <p key={note}>
            {i === 0 && <b>{text.title}: </b>}
            {note}
          </p>
        ))
      )}
    </div>
  );
}

// Under the map, only while there is something to say or a step is chosen: what the last change did,
// what to know before doing it, or how to finish the connection begun; without any, `rest`, about
// the chosen step. It is the live region, so it is there before its text: a screen reader says it
// too, with how much is `left` to do of what was asked by «¿Qué quieres cambiar?».
function Strip({ said, left, prompt, rest, onEscape, children }) {
  const text = prompt || said;
  return (
    <div
      className={`qm-strip${text ? " is-saying" : rest ? "" : " is-idle"}`}
      onKeyDown={onEscape && ((event) => event.key === "Escape" && (event.preventDefault(), onEscape()))}
    >
      <div className="qm-strip-text">
        <p role="status">
          {text}
          {left && !prompt && <span className="qm-spoken"> {left}</span>}
        </p>
        {!text && rest && <p className="qm-strip-help">{rest}</p>}
      </div>
      {children}
    </div>
  );
}

const StripButton = ({ icon: Icon, children, ...props }) => (
  <Button className="qm-tap" size="2" color="gray" variant="outline" {...props}>
    {Icon && <Icon />}
    <span>{children}</span>
  </Button>
);

// «Agregar un paso aquí»: the same kinds as «Agregar paso», with the same words.
function AddHere({ kinds, onAdd }) {
  const added = useRef(false);
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger>
        <Button className="qm-tap" size="2" variant="soft">
          <Plus />
          <span>Agregar un paso aquí</span>
          <DropdownMenu.TriggerIcon />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        onCloseAutoFocus={(event) => added.current && event.preventDefault()} // the new step has it
      >
        {kinds.map(([kind, label]) => (
          <DropdownMenu.Item
            key={kind}
            onSelect={() => {
              added.current = true;
              onAdd(kind);
            }}
          >
            {label}
          </DropdownMenu.Item>
        ))}
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}

// A phone has no notes under the map: how to use the groups is written over the drawing.
function GroupsHint() {
  return far(useViewport().zoom) === "groups" ? <p className="qm-hint">{GROUPS_HINT}</p> : null;
}

function MenuMapView({
  picture: automatic,
  texts: sent,
  patch,
  selected = "",
  editing = "",
  entry = "",
  entryKey = "",
  testing = false,
  moves,
  place: { step: here = "", asks = "", turn = 0, landing = 0 } = {},
  edits = false,
  said: answer,
  kinds = [],
  onSelect,
  onEdit,
  onEntry,
  onMove,
  onTidy,
  onConnect,
  onDisconnect,
  onStart,
  onAdd,
  onRemove,
  onUndo,
}) {
  const flow = useReactFlow();
  // From far no option is read, so the chosen step does not draw all of them out of its card.
  const close = useViewportStore((s) => !far(s.transform[2]));
  const box = useRef(null);
  const point = useRef(() => {});
  const jumped = useRef(false);
  const waiting = useRef([]); // selections the server has not answered yet
  const [current, setCurrent] = useState(selected);
  const [stop, setStop] = useState("");
  const [all, setAll] = useState(false);
  const [lift, setLift] = useState(null); // the step being moved: {id, x, y}, as in `settle`
  const [pending, setPending] = useState([]); // moves the server has not answered: {n, at}
  const [finger, setFinger] = useState(false); // a finger moves the map, never a step
  const [rolls, setRolls] = useState(rolled);
  const [said, say] = useState("");
  const [refused, setRefused] = useState(""); // why the last step went back, on screen
  // The exit being connected: {step, id, i, over, left, how}. `how`: "drag", "point" (chosen with
  // the mouse) or "keys". `over`: what is under the pointer or has the focus; its own step counts
  // only after having `left` it, or a hand that trembles would make a loop.
  const [begun, setBegun] = useState(null);
  // The same, without waiting for the next drawing: a quick hand drops before it.
  const linkNow = useRef(null);
  const setLink = (next) => {
    linkNow.current = typeof next === "function" ? next(linkNow.current) : next;
    setBegun(linkNow.current);
  };
  const aim = useRef(() => {}); // where the line ends, without drawing the map again
  const dragging = useRef(null); // stops listening to the window
  const dropped = useRef(false); // the click that the browser adds to a drag
  const undoing = useRef(0); // the `serial` of the «Deshacer» asked for
  const asked = useRef(false); // a step added or removed from here: its answer moves the focus
  const no = useRef(null); // the button that leaves the menu as it is
  const [declined, setDeclined] = useState(null); // the question that got a no
  const [accepted, setAccepted] = useState(null); // the one that got a yes, not answered yet
  const lastMove = useRef(0);
  const tidying = useRef(0); // the number of the «Ordenar automáticamente» not answered yet

  const texts = useMemo(() => ({ ...sent, ...patch }), [sent, patch]);
  const down = automatic.direction === "TB";

  // Three pictures: the automatic one, with the places a person chose, and with the step that is
  // being moved. While it moves the others stay still: they make room when it is dropped.
  const answered = moves?.answered ?? 0;
  const moved = useMemo(() => placed(moves, pending), [moves, pending]);
  const kept = useMemo(() => settle(automatic, moved), [automatic, moved]);
  const still = useMemo(() => draw(automatic, kept), [automatic, kept]);
  const picture = useMemo(
    () => (lift ? draw(automatic, new Map(kept).set(lift.id, lift)) : still),
    [automatic, kept, still, lift],
  );
  // `held`: drawn over the places of before a connection, which moves no step.
  const anyMoved = automatic.steps.some((s) => Object.hasOwn(moved, s.id));
  const arranged = !down && (!!automatic.held || anyMoved);
  useEffect(() => setPending((all) => all.filter((m) => m.n > answered)), [answered]);
  // A step removed under the mouse: React Flow never says that the drag ended.
  useEffect(() => setLift((up) => (up && kept.has(up.id) ? up : null)), [kept]);
  const steps = useMemo(() => new Map(picture.steps.map((s) => [s.id, s])), [picture]);
  const places = useMemo(
    () => new Map([...picture.entries, ...picture.steps].map((p) => [p.id, p])),
    [picture],
  );
  // The way in being edited: the one tapped or, reached another way, the last one that was. The
  // id has the step it leads to: when that changes and nobody says which one it is, the first of
  // its kind. Only the one tapped is marked, or the only one there is.
  const lastWay = useRef("");
  const isOf = (kind) => (id) => places.has(id) && kindOf(id) === kind;
  const wayIn = entry && ([entryKey, lastWay.current].find(isOf(entry)) ?? entryOf(picture, entry));
  const ofKind = picture.entries.filter((e) => entry && kindOf(e.id) === entry);
  const marked = ofKind.length === 1 ? ofKind[0].id : places.has(entryKey) && entry ? entryKey : "";
  const tab = [stop, wayIn, current, picture.start].find((id) => places.has(id));
  const source = begun && edits ? exitsOf(texts[begun.step])[begun.i] : null;
  const link = source && source.id === begun.id && places.has(begun.step) ? begun : null;
  // «answer» is a question until it is answered, or another step or exit is chosen.
  const question =
    answer?.ask && answer !== declined && !link && steps.has(answer.step) ? answer : null;
  const few = picture.steps.length <= MANY;
  const size = edits ? "2" : "3"; // connecting, the drawing needs the height

  const frame = () => box.current.querySelector(".react-flow__renderer");
  const flight = useRef(Promise.resolve()); // the last time the map went to a step
  // The column from its left edge, or in the middle when all of it fits.
  const columnX = (zoom) => Math.max(0, (frame().clientWidth - picture.width * zoom) / 2);
  const center = useCallback(
    (where, zoom, duration = calm() ? 0 : 200) => {
      const place = typeof where === "string" ? places.get(where) : where;
      if (!place) return Promise.resolve();
      const { clientWidth, clientHeight } = frame();
      if (down) {
        // With room for «Editar» above, from its top when it is taller than the frame.
        return (flight.current = flow.setViewport(
          {
            x: columnX(zoom),
            y: Math.max(FINGER + CLEAR, (clientHeight - place.h * zoom) / 2) - place.y * zoom,
            zoom,
          },
          { duration },
        ));
      }
      // `linear`: the usual flight goes far away and back, and what cannot be read there, hidden,
      // loses the focus.
      // Not `setCenter`: when the panel opens it still has the width from before.
      return (flight.current = flow.setViewport(
        {
          x: clientWidth / 2 - (place.x + STEP_W / 2) * zoom,
          y: clientHeight / 2 - (place.y + place.h / 2) * zoom,
          zoom,
        },
        { duration, interpolate: "linear" },
      ));
    },
    [flow, places, down, picture.width],
  );
  const focus = (id) =>
    box.current
      ?.querySelector(`.react-flow__node[data-id="${CSS.escape(id)}"]`)
      ?.focus({ preventScroll: true });
  const enter = (id, move) => {
    setStop(id);
    const moved = move ? center(id, Math.max(flow.getZoom(), OPENS_AT)) : Promise.resolve();
    // A frame later the styles have shown the step again, and it can take the focus.
    moved.then(() => requestAnimationFrame(() => focus(id)));
  };
  // After a button that goes away. From very far the steps are hidden: nearer.
  const toStep = (id) => enter(id, flow.getZoom() < GROUPS);

  // A selection made elsewhere (a new step) comes into view; the answer to a click
  // here changes nothing, and an old answer does not undo a newer click.
  useEffect(() => {
    const answered = waiting.current.indexOf(selected);
    waiting.current = answered < 0 ? [] : waiting.current.slice(answered + 1);
    if (waiting.current.length || selected === current) return;
    setCurrent(selected);
    setStop(selected);
    center(selected, Math.max(flow.getZoom(), READABLE));
  }, [selected]);
  // Closing the panel gives the focus back to its way in, however it was opened. After the one
  // above, which has no step to stop at.
  useEffect(() => {
    lastWay.current = wayIn || "";
    if (wayIn) setStop(wayIn);
  }, [wayIn]);

  // Each answer of the test conversation brings its step into view, when it is not there: no step is
  // chosen and the focus stays in the chat. The name of the step has to be seen, and the note of
  // the payment while it is asked. A changed menu has no step, and undoing it is no new answer.
  const lastTurn = useRef(turn);
  useEffect(() => {
    if (!turn || turn === lastTurn.current) return;
    lastTurn.current = turn;
    const step = places.get(here);
    if (!step) return;
    const name = { ...step, h: HEAD_H - ROW_H };
    const note = onCard(texts[here], asks)
      ? { ...step, y: step.y + step.h - ROW_H * 3, h: ROW_H * 2 }
      : { ...step, y: step.y + HEAD_H, h: ASKS_H };
    const seen = asks ? [name, note] : [name];
    if (seen.every((part) => inFrame(part))) return;
    const zoom = flow.getZoom();
    center(step.h * zoom <= frame().clientHeight - FINGER ? step : seen.at(-1), zoom);
  }, [turn]);

  const select = (id) => {
    if (id === current) return;
    setDeclined(answer);
    waiting.current.push(id);
    setCurrent(id);
    setRefused("");
    onSelect?.(id);
  };
  const edit = (id) => {
    if (id !== current) waiting.current.push(id);
    setDeclined(answer);
    setCurrent(id);
    setStop(id); // where the focus comes back to
    setRefused("");
    onEdit?.(id);
  };
  const openEntry = (id, row = -1) => {
    if (current) waiting.current.push("");
    setDeclined(answer);
    setCurrent("");
    setStop(id);
    setRefused("");
    onEntry?.(id, row);
  };

  // `way`, only with the keyboard: who does not see the map hears where the step goes.
  const raise = (id, place, way = "") => {
    const stuck = !fits(automatic, kept, id, place);
    const from = lift ?? kept.get(id);
    const ended = way && from.x === place.x && from.y === place.y && `Ya no puede ir más ${way}`;
    if (!lift) {
      const going = ended ? `. ${ended}` : way && ` ${way}`;
      say(`Moviendo «${texts[id].title}»${going}${stuck ? `. ${NO_ROOM}` : way && KEYS_HINT}`);
      setRefused("");
    } else {
      const turned = way && way !== lift.way && way[0].toUpperCase() + way.slice(1);
      const room = stuck !== lift.stuck && (stuck ? NO_ROOM : "Aquí sí cabe");
      const news = sentences(ended || turned, room);
      if (news) say(news);
    }
    setLift({ id, ...place, stuck, way });
  };
  const nextTurn = () => (lastMove.current = Math.max(lastMove.current, answered) + 1);
  // One message per release, with every step that moved: today, always one.
  const drop = (id, place) => {
    setLift(null);
    const from = kept.get(id);
    if (!from || !texts[id]) return; // removed while it was being moved
    const { title } = texts[id];
    if (from.x === place.x && from.y === place.y) say(`«${title}» sigue en su lugar`);
    else if (!fits(automatic, kept, id, place)) {
      const why = `${NO_ROOM}: hay otro paso muy cerca. «${title}» volvió a su lugar.`;
      say(why);
      setRefused(why);
    } else {
      const at = { [id]: [place.x, place.y] };
      const n = nextTurn();
      setPending((all) => [...all, { n, at }]);
      onMove?.(at, n, moves?.menu ?? "");
      say(`Moviste «${title}»`);
    }
  };
  const dragged = ({ id, position: { x, y } }) =>
    inLane(x, y - still.lanes[steps.get(id).lane].y);
  const push = (id, key) => {
    const [dx, dy] = {
      ArrowRight: [PUSH, 0],
      ArrowLeft: [-PUSH, 0],
      ArrowDown: [0, PUSH],
      ArrowUp: [0, -PUSH],
    }[key];
    const from = lift?.id === id ? lift : kept.get(id);
    const place = inLane(from.x + dx, from.y + dy);
    raise(id, place, WAYS[key]);
    reveal({ ...steps.get(id), x: place.x, y: place.y + still.lanes[steps.get(id).lane].y }, 0);
  };
  const letGo = () => lift?.way && drop(lift.id, inLane(lift.x, lift.y));
  const tidy = () => {
    tidying.current = nextTurn();
    onTidy?.(tidying.current, moves?.menu ?? "");
  };
  // The button leaves with the last moved step: the focus it had goes to the map.
  useEffect(() => {
    if (!tidying.current || answered < tidying.current) return;
    tidying.current = 0;
    // The steps went elsewhere: the chosen one comes along or, without one, the map is not left
    // empty.
    if (places.has(current)) reveal(places.get(current));
    else if (![...places.values()].some((place) => inFrame(place, true))) center(tab, flow.getZoom());
    if (!arranged && document.activeElement === document.body) {
      // From very far the tab stop is a group, and the steps are hidden.
      const stops = box.current?.querySelectorAll(".qm-canvas [tabindex='0']") ?? [];
      stops.forEach((stop) => stop.focus({ preventScroll: true }));
    }
  }, [answered]);

  const onNodeClick = (event, node) => {
    if (dropped.current) return;
    if (link) {
      // The same point again, or its own step before going to another: it was not meant.
      if (node.id === link.step && !link.left) cancel();
      else if (node.type !== "entry") connect(node.id);
      return;
    }
    // Any point; on the chosen step, all of the row. Never with a finger.
    const exit = edits && !finger && event.target.closest("[data-exit]");
    if (exit && (node.id === current || exit.matches(".qm-exit"))) {
      begin(node.id, Number(exit.dataset.exit), event.detail === 0 ? "keys" : "point");
      return;
    }
    if (node.type === "entry") {
      openEntry(node.id, Number(event.target.closest?.("[data-row]")?.dataset.row ?? -1));
    }
    else if (event.detail === 0) edit(node.id); // a screen reader, which was told «Editar»
    else {
      select(node.id);
      if (flow.getZoom() < READABLE) center(node.id, OPENS_AT); // to read it, and to «Editar»
      else if (down) reveal(places.get(node.id)); // with its «Editar» in sight
    }
  };

  // -- connecting: nothing is sent until it is dropped or the step is chosen
  const exitAt = (id, i) =>
    box.current?.querySelector(
      `.react-flow__node[data-id="${CSS.escape(id)}"] .qm-exit[data-exit="${i}"]`,
    );
  // To an exit, with its step chosen so that all of them are drawn, and near enough to be read.
  const toExit = (id, i) => {
    select(id);
    setStop(id);
    const near = flow.getZoom() < READABLE ? center(id, OPENS_AT) : Promise.resolve();
    const go = () => (exitAt(id, i) ? exitAt(id, i).focus({ preventScroll: true }) : focus(id));
    near.then(() => requestAnimationFrame(() => requestAnimationFrame(go)));
  };
  const begin = (step, i, how) => {
    const exit = exitsOf(texts[step])[i];
    if (!exit?.id) return;
    setRefused("");
    setDeclined(answer);
    setLink({ step, id: exit.id, i, over: "", left: false, how });
    if (how === "keys") focus(step); // the arrows go on from here
  };
  const hover = (id) =>
    setLink((now) => {
      if (!now) return now;
      const left = now.left || id !== now.step;
      const over = left ? id : "";
      return left === now.left && over === now.over ? now : { ...now, left, over };
    });
  const stopLink = () => {
    dragging.current?.();
    setLink(null);
  };
  const cancel = () => {
    const held = linkNow.current;
    stopLink();
    // «Cancelar» goes away with the focus it has.
    const button = document.activeElement?.closest(".qm-strip");
    if (held && (held.how === "keys" || button)) toExit(held.step, held.i);
  };
  const connect = (to) => {
    const held = linkNow.current;
    stopLink();
    if (!held || !steps.has(to)) return;
    onConnect?.(held.step, held.id, to);
    if (held.how === "keys") toExit(held.step, held.i);
  };
  const disconnect = () => {
    stopLink();
    onDisconnect?.(link.step, link.id);
    toExit(link.step, link.i);
  };
  // To the exit of that answer or, without one, to its step.
  const back = ({ step, exit }) => {
    if (!steps.has(step)) return;
    const i = exitsOf(texts[step]).findIndex((e) => e.id === exit);
    if (i < 0) toStep(step);
    else toExit(step, i);
  };
  const add = (kind, step, exit, sure = false) => {
    asked.current = true;
    onAdd?.(kind, step, exit, sure);
  };
  const remove = (id, sure = false) => {
    select(id); // the question says «este paso»
    asked.current = true;
    onRemove?.(id, sure);
  };
  const sayNo = () => {
    setDeclined(question);
    back(question);
  };
  const sayYes = () => {
    setAccepted(question);
    const { ask, kind, step, exit } = question;
    if (ask === "remove") remove(step, true);
    else add(kind, step, exit, true);
  };
  // The handlers of the window outlive a render: they call the last one.
  const last = useRef({});
  last.current = { cancel, connect, carries: !!lift || !!link, picture };
  const rein = useCallback(({ x, y, zoom }, dx, dy) => {
    const { clientWidth, clientHeight } = frame();
    const { width, height } = last.current.picture;
    return [
      within(dx, clientWidth / 2 - x, width * zoom),
      within(dy, clientHeight / 2 - y, height * zoom),
    ];
  }, []);
  const onRoll = useCallback(() => setRolls((rolled = true)), []);
  useWheel(box, flow, down, {
    carries: () => last.current.carries || !!dragging.current,
    rein,
    onRoll,
  });
  useHand(box, flow, down, rein, onRoll);
  // The background, dragged with the mouse or a finger. React Flow has no such limit: its own
  // (`translateExtent`) would also pull back a map that opened outside.
  const panned = useRef(null);
  const onPan = (event, view) => {
    const was = panned.current;
    panned.current = view;
    if (!event || event.type === "wheel" || was?.zoom !== view.zoom) return;
    onRoll();
    const [dx, dy] = rein(was, view.x - was.x, view.y - was.y);
    const next = { x: was.x + dx, y: was.y + dy, zoom: was.zoom };
    if (Math.hypot(next.x - view.x, next.y - view.y) < 0.01) return;
    panned.current = next;
    flow.setViewport(next);
  };
  useEffect(() => {
    if (!begun) return undefined;
    if (!link) {
      stopLink(); // the step or the exit is gone, or the map only looks now
      return undefined;
    }
    const onEscape = (event) => {
      if (event.key !== "Escape") return;
      if (event.target.closest?.('[role="listbox"], [role="menu"]')) return; // it closes first
      event.preventDefault();
      event.stopPropagation();
      last.current.cancel();
    };
    window.addEventListener("keydown", onEscape, true);
    return () => window.removeEventListener("keydown", onEscape, true);
  }, [begun, !link]);
  useEffect(() => () => dragging.current?.(), []);
  // The second click of a double one on the strip, or on a step the strip came to cover, falls on
  // whatever the first one put there: it does nothing, and takes no focus.
  useEffect(() => {
    let strip = false;
    const onlyOnce = (event) => {
      const here = !!event.target.closest?.(".qm-strip");
      if (event.detail < 2) strip = here;
      else if (strip || here) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    const heard = ["mousedown", "click"];
    heard.forEach((name) => window.addEventListener(name, onlyOnce, true));
    return () => heard.forEach((name) => window.removeEventListener(name, onlyOnce, true));
  }, []);
  useEffect(() => {
    // A «Deshacer» may go unanswered, while a save is on its way: the next message is not its.
    const undone = undoing.current;
    undoing.current = 0;
    // With a mouse, the focus alone does not bring a step into view.
    const show = (id) => flow.getZoom() >= GROUPS && places.has(id) && reveal(places.get(id));
    if (undone && answer?.undone === undone) {
      back(answer);
      if (!answer.exit) show(answer.step);
    }
    if (!asked.current || !answer?.text) return;
    asked.current = false;
    if (answer.ask) no.current?.focus();
    else if (answer.removed) {
      toStep(answer.near);
      show(answer.near);
    } else if (!answer.undo) back(answer); // refused. A new step has the focus in the editor
  }, [answer]);

  const pull = (event, button) => {
    const step = button.closest(".react-flow__node").dataset.id;
    const i = Number(button.dataset.exit);
    const start = [event.clientX, event.clientY];
    let at = start;
    let begunAt = false;
    let left = false;
    let frameId = 0;
    // What was being typed in the editor is sent now, before the connection.
    button.focus({ preventScroll: true });
    const under = () => {
      const node = document.elementFromPoint(...at)?.closest(".react-flow__node");
      const id = node && box.current?.contains(node) ? node.dataset.id : "";
      left ||= id !== step;
      return left ? id : "";
    };
    const look = () => {
      aim.current(flow.screenToFlowPosition({ x: at[0], y: at[1] }));
      hover(under() || (left ? "" : step));
    };
    // Near the frame the map moves, as far as there is something to see.
    const pan = () => {
      frameId = requestAnimationFrame(pan);
      const { left: x0, top: y0, width, height } = frame().getBoundingClientRect();
      const speed = (value, size) =>
        Math.max(-PAN, Math.min(PAN, (Math.max(0, EDGE - value) - Math.max(0, value - size + EDGE)) / 3));
      const dx = speed(at[0] - x0, width);
      const dy = speed(at[1] - y0, height);
      if (!dx && !dy) return;
      const { x, y, zoom } = flow.getViewport();
      const go = (from, by, size, full) => {
        const least = Math.min(from, size - full * zoom - EDGE);
        return by ? Math.max(least, Math.min(Math.max(from, EDGE), from + by)) : from;
      };
      const next = { x: go(x, dx, width, picture.width), y: go(y, dy, height, picture.height), zoom };
      if (next.x === x && next.y === y) return;
      flow.setViewport(next);
      look();
    };
    const onMove = (e) => {
      at = [e.clientX, e.clientY];
      if (!begunAt) {
        if (Math.hypot(at[0] - start[0], at[1] - start[1]) < PULL) return;
        begunAt = true;
        begin(step, i, "drag");
        frameId = requestAnimationFrame(pan);
      }
      look();
    };
    const onUp = (e) => {
      if (!begunAt) return stop();
      at = [e.clientX, e.clientY];
      dropped.current = true;
      setTimeout(() => (dropped.current = false), 0);
      const to = under();
      if (to) last.current.connect(to);
      else last.current.cancel();
      return undefined;
    };
    const onCancel = () => last.current.cancel();
    const stop = () => {
      dragging.current = null;
      cancelAnimationFrame(frameId);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
    };
    dragging.current?.();
    dragging.current = stop;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
  };

  const nearest = (from, key) => {
    const a = places.get(from);
    let best;
    let least = Infinity;
    for (const b of places.values()) {
      const dx = b.x - a.x;
      const dy = b.y + b.h / 2 - a.y - a.h / 2;
      const [ahead, aside] = {
        ArrowRight: [dx, dy],
        ArrowLeft: [-dx, dy],
        ArrowDown: [dy, dx],
        ArrowUp: [-dy, dx],
      }[key];
      const cost = ahead + 2 * Math.abs(aside);
      if (ahead > 0 && cost < least) [best, least] = [b.id, cost];
    }
    return best;
  };
  const onKeyDown = (event) => {
    const id = event.target.closest(".react-flow__node")?.dataset.id;
    if (!id || event.metaKey || event.ctrlKey || event.altKey) return;
    if (lift?.way && event.key === "Escape") {
      event.preventDefault();
      setLift(null);
      say(`«${texts[id]?.title}» volvió a su lugar`);
      return;
    }
    if (link) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (!event.repeat && (id !== link.step || link.left)) connect(id);
        return;
      }
      if (event.shiftKey) return;
    } else if (event.target.matches(".qm-exit")) {
      const all = [...event.target.closest(".react-flow__node").querySelectorAll(".qm-exit")];
      const at = all.indexOf(event.target);
      const next = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[event.key];
      if (next !== undefined) all[next]?.focus({ preventScroll: true });
      else if (event.key === "Enter" || event.key === " ") {
        if (!event.repeat) begin(id, Number(event.target.dataset.exit), "keys");
      } else if (event.key === "Escape" || event.key === "ArrowLeft") focus(id);
      else if (!event.key.startsWith("Arrow")) return;
      event.preventDefault();
      return;
    }
    // Left and right go along the conversation; up and down, to the step drawn there. On a phone
    // both are the same. With Shift they move the step.
    if (event.shiftKey) {
      if (!event.key.startsWith("Arrow") || down || !steps.has(id)) return;
      event.preventDefault();
      push(id, event.key);
      return;
    }
    // Only on the step itself, never on what is inside it.
    if (event.key === "Delete" || event.key === "Backspace") {
      if (down || link || lift || !steps.has(id) || event.target.dataset.id !== id) return;
      event.preventDefault();
      if (!event.repeat) remove(id);
      return;
    }
    const ids = [...places.keys()];
    if (event.key === "Enter" || event.key === " ") {
      if (!steps.has(id)) openEntry(id);
      else if (event.key === "Enter") edit(id);
      else if (exitsOf(texts[id]).some((e) => e.id)) {
        if (!event.repeat) toExit(id, exitsOf(texts[id]).findIndex((e) => e.id));
      } else select(id);
    } else if (event.key.startsWith("Arrow")) {
      const along = { ArrowRight: 1, ArrowLeft: -1, ...(down && { ArrowDown: 1, ArrowUp: -1 }) };
      const next = along[event.key]
        ? ids[ids.indexOf(id) + along[event.key]]
        : nearest(id, event.key);
      if (next) focus(next);
    } else if (event.key === "Home") focus(ids[0]);
    else if (event.key === "End") focus(ids.at(-1));
    else return;
    event.preventDefault();
  };
  // With `partly`, a step stays where it is while any of it is inside the frame.
  const inFrame = (place, partly, clientHeight = frame().clientHeight) => {
    const { x, y, zoom } = flow.getViewport();
    const { clientWidth } = frame();
    const left = place.x * zoom + x;
    const top = place.y * zoom + y;
    const right = left + STEP_W * zoom;
    const bottom = top + (place.h + ROW_H) * zoom;
    return partly
      ? right > 0 && bottom > 0 && left < clientWidth && top < clientHeight
      : left >= 0 &&
        top >= (down ? FINGER : EDIT_H) && // «Editar» too
        right <= clientWidth &&
        bottom <= clientHeight;
  };
  const reveal = (place, duration, partly) => {
    if (inFrame(place, partly)) return;
    // On a phone few steps fit: one that is cut comes in whole, and its neighbours stay.
    if (down && inFrame(place, true)) bringIn(place, duration);
    else center(place, flow.getZoom(), duration);
  };
  // As little as needed, up or down; from its «Editar» when it is taller than the frame.
  const bringIn = (place, duration = calm() ? 0 : 200) => {
    const { x, y, zoom } = flow.getViewport();
    const [above, below] = down ? [FINGER + CLEAR, CLEAR] : [EDIT_H, 0];
    const foot = frame().clientHeight - below - (place.y + place.h + ROW_H) * zoom;
    const to = Math.max(Math.min(y, foot), above - place.y * zoom);
    flight.current = flow.setViewport({ x: down ? columnX(zoom) : x, y: to, zoom }, { duration });
  };
  const target = link && places.get(link.over);
  const intoEntry = !!target && !steps.has(link.over);
  const linkName = source && `«${source.label || "Opción sin nombre"}»`;
  const prompt = !link
    ? ""
    : intoEntry
      ? NO_ENTRY
      : link.how === "drag"
        ? `Suelta ${linkName} sobre el paso al que debe llevar.`
        : link.how === "keys"
          ? `¿A dónde lleva ${linkName}? Ve a un paso con las flechas y presiona Entrar.`
          : `¿A dónde lleva ${linkName}? Toca el paso o búscalo en «Ir a…».`;

  const told = answer?.ask ? question?.text : answer?.text;
  // The strip takes its height from the map: a chosen step near the foot goes up by what it cuts.
  const chosen = !down && steps.has(current);
  const telling = !down && !!(prompt || told || chosen);
  useEffect(() => {
    if (!telling || !chosen || link?.how === "drag") return undefined;
    let waits = true;
    flight.current.then(() => {
      const place = places.get(current);
      if (!waits || !place || !box.current) return;
      const { x, y, zoom } = flow.getViewport();
      const cut = y + (place.y + place.h + ROW_H) * zoom - frame().clientHeight;
      const up = Math.min(cut, y + place.y * zoom - EDIT_H);
      if (up > 0) flow.setViewport({ x, y: y - up, zoom }, { duration: calm() ? 0 : 200 });
    });
    return () => {
      waits = false;
    };
  }, [telling]);
  // A phone that is turned, or the panel that opens or closes beside the map: what it edits, the
  // step of its conversation or, without them, the chosen step stays in sight, as big as it was.
  // When only the height changes (the line above takes one more row, the browser's bars), what was
  // whole stays whole; a step that the person left cut or out of sight stays there, and a hand that
  // is moving the map is not disturbed.
  const hand = useRef(false);
  const turned = useRef(() => {});
  turned.current = (height) => {
    const at = down
      ? (places.get(stop) ?? places.get(current))
      : (places.get(editing || wayIn || (testing && here)) ?? places.get(current));
    if (!at) return;
    const duration = down ? 0 : undefined;
    if (!height) reveal(at, duration);
    else if (!hand.current && link?.how !== "drag" && inFrame(at, false, height) && !inFrame(at)) {
      bringIn(at, duration);
    }
  };
  useEffect(() => {
    let width = 0;
    let height = 0;
    const watch = new ResizeObserver(([{ contentRect }]) => {
      const was = height;
      if (width && contentRect.width && contentRect.width !== width) turned.current();
      // The map may still be on its way to the step.
      else if (was && contentRect.height < was) {
        flight.current.then(() => box.current && turned.current(was));
      }
      width = contentRect.width || width;
      height = contentRect.height;
    });
    watch.observe(frame());
    return () => watch.disconnect();
  }, []);
  // Opened with the panel already there, the width says nothing.
  const opened = useRef("");
  useEffect(() => {
    const what = editing || entry;
    if (opened.current && what && !down) turned.current();
    opened.current = what || "closed";
  }, [editing, entry]);
  // With Tab the browser scrolls the page to where the step is, before telling of the focus: with
  // the step out of the frame, the map would leave the window. Where the page was, to put it back.
  const pageWas = useRef(null);
  useEffect(() => {
    const note = (event) => {
      if (event.key !== "Tab") return;
      pageWas.current = [];
      for (let e = box.current; e; e = e.parentElement) {
        pageWas.current.push([e, { left: e.scrollLeft, top: e.scrollTop, behavior: "instant" }]);
      }
      setTimeout(() => (pageWas.current = null)); // the focus moves before this
    };
    window.addEventListener("keydown", note, true);
    return () => window.removeEventListener("keydown", note, true);
  }, []);
  const onFocus = (event) => {
    const { target } = event;
    const node = target.closest(".react-flow__node");
    if (!node) return;
    const id = node.dataset.id;
    setStop(id);
    const back = node.dataset.back !== undefined;
    // Out of view, or only cut if `!partly`.
    const bring = (place, partly) => {
      if (inFrame(place, partly)) return;
      const was = pageWas.current;
      was?.forEach(([e, at]) => e.scrollTo(at));
      // At once with Tab, and on a phone back from the editor, which covered the map.
      reveal(place, was || (back && down) ? 0 : undefined, partly);
      if (!was) return;
      requestAnimationFrame(() =>
        target.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" }),
      );
    };
    // A click: it is already in sight. Asked to the target: the step does not match for its exit.
    if (!target.matches(":focus-visible")) {
      // On a phone, also what reads the screen or the way back from the editor.
      if (down) bring(places.get(id), true);
      return;
    }
    point.current("keyboard", id);
    if (link && link.how !== "drag") hover(id);
    const exit = target.dataset.exit;
    if (exit !== undefined) {
      const place = places.get(id);
      const y = place.y + PORT_OUT - ROW_H * 1.5 + ROW_H * Number(exit);
      bring({ ...place, y, h: ROW_H * 2 });
      return;
    }
    // Back from the editor (`FOCUS_MAP`) the map stays where the person left it, unless the step is
    // out of view altogether. What was whole, `turned` keeps whole.
    bring(places.get(id), back);
  };

  const nodes = useMemo(() => {
    const port = (type, id, y) => ({
      type,
      id,
      width: 10,
      height: 10,
      // Top to bottom every line runs at the right of the column.
      x: type === "target" && !down ? -6 : STEP_W - 4,
      y,
      position: type === "target" && !down ? "left" : "right",
    });
    // Choosing, each step says what it would do: heard on reaching it, not a moment later.
    const choosing = !!link && link.how !== "drag";
    // Size and ports are given, so the lines do not blink while the browser measures.
    const node = (type, place, ports, data, dom) => ({
      id: place.id,
      type,
      position: { x: place.x, y: place.y },
      width: STEP_W,
      height: place.h,
      measured: { width: STEP_W, height: place.h },
      handles: ports,
      focusable: false, // the tab stop below is ours: one for the whole map
      ariaRole: edits && type === "step" ? "group" : "button", // it has buttons inside
      data: { ...data, down },
      ...dom,
      domAttributes: {
        tabIndex: place.id === tab ? 0 : -1,
        "aria-roledescription": undefined,
        ...dom.domAttributes,
      },
    });
    const entries = still.entries
      .filter((e) => texts[e.id])
      .map((e) => {
        const text = texts[e.id];
        return node(
          "entry",
          e,
          [port("source", "0", PORT_IN - 5)],
          { text, refuses: link?.over === e.id, editing: e.id === marked },
          {
            draggable: false,
            ariaLabel: sentences(
              text.title,
              text.unpublished,
              choosing && NOT_HERE,
              e.id === marked && "Editando ahora",
              text.broken,
            ),
            domAttributes: { "aria-description": sentences(...text.notes) },
          },
        );
      });
    const cards = still.steps
      .filter((s) => texts[s.id])
      .map((s) => {
        const text = texts[s.id];
        const open = close && !link && s.id === current && hasMore(text);
        const hint =
          source?.target === s.id ? LEADS_HERE : link?.how === "drag" ? DROP_HERE : LEAD_HERE;
        const out = (open ? exitsOf(text) : text.options).map((_, i) =>
          port("source", String(i), PORT_OUT - 5 + ROW_H * i),
        );
        return node(
          "step",
          s,
          [port("target", "in", PORT_IN - 5), ...out],
          {
            text,
            spell: down || (!few && !all && s.id !== current),
            editing: s.id === editing,
            // Not React Flow's own `selected`: it takes it off when another step is dragged.
            selected: s.id === current && !link,
            open,
            from: link?.step === s.id ? link.i : undefined,
            hint: link?.over === s.id ? hint : "",
            here: s.id === here,
            asks: s.id === here ? asks : "",
          },
          {
            zIndex: open ? 4 : s.id === current ? 2 : 0,
            ariaLabel: sentences(
              text.title,
              s.id === here && (asks ? `${HERE}: ${asks}` : HERE),
              text.mark ?? text.unpublished,
              choosing && (s.id !== link.step || link.left) && hint,
              s.id === editing && "Editando ahora",
              text.kindLabel !== text.title && text.kindLabel,
              text.start,
              text.leads,
              text.returns,
              text.ending,
              text.loose,
              text.notice?.text,
            ),
            domAttributes: {
              "aria-current": s.id === current,
              "aria-keyshortcuts": down ? undefined : `${MOVE_KEYS} Delete`,
              "aria-description": sentences(
                text.text,
                ...(text.more ? exitsOf(text) : text.options).map((o) =>
                  [o.label, o.to].filter(Boolean).join(": "),
                ),
                ...text.said.filter((note) => !note.cut).map((note) => note.text),
                ...text.notes,
              ),
            },
          },
        );
      });
    return [...entries, ...cards];
  }, [still, texts, current, editing, marked, tab, all, few, down, edits, link, here, asks, close]);
  // While a step moves, only what moves is made again.
  const shown = !lift
    ? nodes
    : nodes.map((node) => {
        const { x, y } = places.get(node.id);
        if (node.id === lift.id) {
          const data = { ...node.data, moving: lift.stuck ? NO_ROOM : MOVING };
          return { ...node, position: { x, y }, zIndex: 5, data };
        }
        return y === node.position.y ? node : { ...node, position: { x, y } };
      });

  const edges = useMemo(() => {
    // While connecting, only the exit and where it would lead stand out.
    const own = (e) =>
      !link &&
      (e.source === current || e.target === current || (!!marked && e.source === marked));
    const some = !!link || still.edges.some(own);
    const entries = new Set(still.entries.map((e) => e.id));
    const near = (e) => [link?.step, answer?.step].includes(e.source) || e.source === current;
    // With all its options drawn, each hidden one has its own line and not the one of «y {n} más».
    const open = close && !link && hasMore(texts[current]);
    const drawn = !open
      ? still.edges
      : [
          ...still.edges.filter((e) => e.source !== current || e.row < SHOWN),
          ...exitsOf(texts[current]).flatMap(({ line, target }, row) =>
            row >= SHOWN && line && places.has(target)
              ? [{ id: `${current}:${row}:${target}`, source: current, row, target, points: [] }]
              : [],
          ),
        ];
    return drawn
      .filter((e) => few || all || own(e) || near(e) || entries.has(e.source))
      .map((e) => ({
        id: e.id,
        type: "line",
        source: e.source,
        target: e.target,
        sourceHandle: String(e.row),
        targetHandle: "in",
        data: { points: e.points, tone: own(e) ? "on" : some ? "dim" : "" },
        zIndex: own(e) ? 1 : 0,
        selectable: false, // a selectable line blocks a finger that starts on it
        interactionWidth: 0,
        domAttributes: { "aria-hidden": true }, // each option says where it leads
      }));
  }, [still, current, marked, all, few, link, answer, texts, places, close]);
  const ways = lift && new Map(picture.edges.map((e) => [e.id, e.points]));
  const lines = !lift
    ? edges
    : edges.map((edge) => {
        const points = ways.get(edge.id);
        return !points || points === edge.data.points ? edge : { ...edge, data: { ...edge.data, points } };
      });

  const onInit = () => {
    if (landing && landing !== landed && places.has(here)) {
      landed = landing;
      center(here, OPENS_AT, 0);
      setStop(here);
      requestAnimationFrame(() => requestAnimationFrame(() => focus(here)));
    } else if (current && current !== picture.start && places.has(current)) {
      center(current, OPENS_AT, 0);
    } else if (places.has(picture.start)) {
      // On how the conversation starts: every way in and the step it leads to, or at least the
      // step's name; else only «Cuando te escriben» with it. When they fit and are read.
      const { clientHeight, clientWidth } = frame();
      const start = places.get(picture.start);
      const { x, y, h } = start;
      const way = picture.entries.find((e) => kindOf(e.id) === "start") ?? start;
      const room = clientHeight - AIR;
      const across = clientWidth / (x + STEP_W + AIR);
      const fit = [picture.entries, [way]]
        .flatMap((ways) =>
          [h, HEAD_H].map((shown) => {
            const top = Math.min(y, ...ways.map((e) => e.y));
            const tall = Math.max(y + shown, ...ways.map((e) => e.y + e.h)) - top;
            return { top, tall, zoom: Math.min(OPENS_AT, room / tall, across) };
          }),
        )
        .find(({ zoom }) => zoom >= READABLE);
      const zoom = fit?.zoom ?? OPENS_AT;
      flow.setViewport({
        x: down ? Math.max(0, (clientWidth - picture.width * zoom) / 2) : 0,
        y: fit ? (clientHeight - fit.tall * zoom) / 2 - fit.top * zoom : AIR - way.y * zoom,
        zoom,
      });
    }
  };
  const duration = calm() ? 0 : 200;
  const showAll = () => {
    const { clientHeight, clientWidth } = frame();
    const fits = Math.min(clientWidth / picture.width, clientHeight / picture.height);
    flow.fitBounds(
      { x: 0, y: 0, width: picture.width, height: picture.height },
      // A group is bigger than the step it starts at: the last one needs room.
      {
        padding: {
          x: 0.04,
          y: 0.04,
          ...(fits < GROUPS && { [down ? "bottom" : "right"]: down ? "52px" : "120px" }),
        },
        duration,
      },
    );
  };

  const closer = ["Acercar", Plus, () => flow.zoomIn({ duration })];
  const away = ["Alejar", Minus, () => flow.zoomOut({ duration })];
  const whole = ["Ver todo el menú", Maximize, showAll];
  // Connecting in a narrow map, `.qm-wide` is hidden: the buttons fit beside the notes.
  const controls = down
    ? [[...closer, ""], [...away, ""], [...whole, "Ver todo"]]
    : [
        [...away, away[0], <span className="qm-wide">Alejar</span>],
        [...closer, closer[0], <span className="qm-wide">Acercar</span>],
        [
          ...whole,
          whole[0],
          <span>
            Ver todo<span className="qm-wide"> el menú</span>
          </span>,
        ],
      ];

  const choice = ({ id }) => (
    <Select.Item key={id} value={id}>
      {texts[id].choice ?? texts[id].title}
      {(texts[id].notice?.text || texts[id].broken) &&
        ` · ${texts[id].notice?.text || texts[id].broken}`}
    </Select.Item>
  );

  // On a phone, over the map; on a computer in the one row of buttons, at its foot.
  const tools = (
    <>
      <Select.Root
        size={size}
        value="" // always empty, so the same step can be chosen twice
        onValueChange={(id) => {
          jumped.current = true;
          if (link) hover(id); // connecting: it is where the exit may lead
          else if (steps.has(id)) select(id);
          enter(id, true);
        }}
      >
        <Select.Trigger className="qm-tap" placeholder="Ir a…" aria-label="Ir a…" />
        <Select.Content
          // A phone on its side is wider than `.q-tap-phone` reaches.
          className={down ? "q-tap-phone qm-list-down" : "q-tap-phone"}
          position="popper"
          onCloseAutoFocus={(event) => {
            if (jumped.current) event.preventDefault(); // the step takes the focus
            jumped.current = false;
          }}
        >
          {!link && (
            <Select.Group>
              <Select.Label>Entrada</Select.Label>
              {picture.entries.filter((e) => texts[e.id]).map(choice)}
            </Select.Group>
          )}
          <Select.Group>
            <Select.Label>Pasos</Select.Label>
            {picture.steps.filter((s) => texts[s.id]).map(choice)}
          </Select.Group>
        </Select.Content>
      </Select.Root>
      {!few && !down && (
        <Button
          className="qm-tap"
          size={size}
          color="gray"
          variant={all ? "soft" : "outline"}
          aria-label="Ver todas las líneas"
          aria-pressed={all}
          onClick={() => setAll(!all)}
        >
          {all && <Check />}
          <span className="qm-wide">Ver todas las líneas</span>
          <span className="qm-narrow">Líneas</span>
        </Button>
      )}
      {arranged && (
        <Button
          className="qm-tap"
          size={size}
          color="gray"
          variant={edits ? "ghost" : "outline"}
          aria-label="Ordenar automáticamente"
          onClick={tidy}
        >
          <LayoutGrid />
          <span>
            Ordenar<span className="qm-wide"> automáticamente</span>
          </span>
        </Button>
      )}
    </>
  );

  return (
    <div className={`qm${down ? " is-down" : ""}${edits ? " is-edit" : ""}`} ref={box}>
      <style>{libraryCss + mapCss}</style>
      {down && <div className="qm-bar">{tools}</div>}
      <p className="qm-spoken" role="status">
        {said}
      </p>
      <div className="qm-body">
        {picture.lanes.length > 0 && <Rail lanes={picture.lanes} />}
        <div
          className={`qm-canvas${link ? " is-linking" : ""}`}
          onKeyDown={onKeyDown}
          onFocus={onFocus}
          onBlur={() => {
            point.current("keyboard", "");
            letGo();
          }}
          onKeyUp={(event) => event.key === "Shift" && letGo()}
          onPointerDownCapture={(event) => {
            setFinger(event.pointerType === "touch");
            const exit = event.target.closest?.(".qm-exit");
            if (exit && edits && !link && event.button === 0 && event.pointerType !== "touch") {
              pull(event, exit);
            }
          }}
          onPointerMove={
            link?.how === "point"
              ? ({ clientX: x, clientY: y }) => aim.current(flow.screenToFlowPosition({ x, y }))
              : undefined
          }
        >
          <ReactFlow
            nodes={shown}
            edges={lines}
            nodeTypes={NODE_TYPES}
            edgeTypes={EDGE_TYPES}
            onInit={onInit}
            onMoveStart={(_, view) => {
              hand.current = true;
              if (!down) panned.current = view;
            }}
            onMoveEnd={() => (hand.current = false)}
            onMove={down ? undefined : onPan}
            onNodeClick={onNodeClick}
            onPaneClick={() => {
              if (dropped.current) return;
              if (link) cancel();
              else if (down) select("");
            }}
            onNodeMouseEnter={(_, node) => {
              point.current("mouse", node.id);
              if (link?.how === "point") hover(node.id);
            }}
            onNodeMouseLeave={() => {
              point.current("mouse", "");
              if (link?.how === "point") hover("");
            }}
            nodesDraggable={!down && !finger && !link}
            nodeDragThreshold={5} // a hand that trembles is still a click
            onNodeDragStart={(_, node) => raise(node.id, dragged(node))}
            onNodeDrag={(_, node) => raise(node.id, dragged(node))}
            onNodeDragStop={(_, node) => drop(node.id, dragged(node))}
            nodesConnectable={false}
            connectOnClick={false}
            nodesFocusable={false}
            edgesFocusable={false}
            elementsSelectable={false}
            disableKeyboardA11y // the arrows are ours
            autoPanOnNodeFocus={false}
            deleteKeyCode={null}
            selectionKeyCode={null}
            multiSelectionKeyCode={null}
            panActivationKeyCode={null}
            // The wheel and two fingers move the map; with Ctrl or Cmd, or a pinch, they zoom.
            zoomOnScroll={false}
            panOnScroll
            panOnScrollSpeed={down ? undefined : 1} // as much as the fingers; the default is half
            zoomActivationKeyCode={CTRL}
            zoomOnDoubleClick={false}
            minZoom={down ? 0.02 : 0.08}
            maxZoom={1.6}
            ariaLabelConfig={ARIA}
            aria-label="Mapa de tu menú"
            aria-description={down ? ARROWS_DOWN : ARROWS + (edits ? EXIT_KEYS : "") + STEP_KEYS}
          >
            <Arrows />
            <Zoom box={box} />
            <Lanes lanes={picture.lanes} width={picture.width} />
            {link && (
              <LinkLine
                aim={aim}
                refused={intoEntry}
                from={{
                  x: places.get(link.step).x + STEP_W,
                  y: places.get(link.step).y + PORT_OUT + ROW_H * rowOf(link.i),
                }}
                to={
                  target && {
                    x: target.x,
                    y: target.y + (intoEntry ? target.h / 2 : PORT_IN),
                  }
                }
              />
            )}
            <Groups
              picture={picture}
              texts={texts}
              tab={tab}
              here={here}
              onEnter={enter}
              onStay={setStop}
            />
          </ReactFlow>
          <EditButton
            places={places}
            texts={texts}
            selected={current}
            editing={editing}
            point={point}
            hidden={!!lift || !!link}
            down={down}
            onEdit={edit}
          />
          {down && <GroupsHint />}
        </div>
      </div>
      {!down && (
        <Strip
          said={told}
          left={answer?.left}
          prompt={prompt}
          rest={chosen && (edits ? CONNECT_STEP : `Paso elegido: «${texts[current]?.title}»`)}
          onEscape={question && question !== accepted ? sayNo : undefined}
        >
          {link && link.how !== "drag" && (
            <>
              <AddHere
                kinds={kinds}
                onAdd={(kind) => {
                  stopLink();
                  add(kind, link.step, link.id);
                }}
              />
              {link.id === "next" && texts[link.step].kind === "text" && source.target && (
                <StripButton icon={Unlink} onClick={disconnect}>
                  Quitar conexión
                </StripButton>
              )}
              <StripButton onClick={cancel}>Cancelar</StripButton>
            </>
          )}
          {question && (
            <>
              <StripButton onClick={sayYes} disabled={question === accepted}>
                {question.ask === "remove" ? "Quitar" : "Agregar"}
              </StripButton>
              <StripButton ref={no} onClick={sayNo} disabled={question === accepted}>
                {question.ask === "remove" ? "No quitar" : "No agregar"}
              </StripButton>
            </>
          )}
          {!link && answer?.undo && (
            <StripButton
              icon={RotateCcw}
              onClick={() => {
                undoing.current = answer.serial;
                onUndo?.(answer.serial);
              }}
            >
              Deshacer
            </StripButton>
          )}
          {edits && !link && !question && chosen && !texts[current]?.start && (
            // Beside a message it may be only its icon: the message is read whole.
            <StripButton
              className="qm-tap qm-start qm-first"
              icon={Flag}
              title={START_HERE}
              aria-label={START_HERE}
              onClick={() => {
                onStart?.(current);
                toStep(current);
              }}
            >
              {START_HERE}
            </StripButton>
          )}
          {!link && !question && chosen && steps.size > 1 && (
            <StripButton
              className="qm-tap qm-start"
              icon={Trash2}
              title={REMOVE}
              aria-label={REMOVE}
              onClick={() => remove(current)}
            >
              {REMOVE}
            </StripButton>
          )}
        </Strip>
      )}
      <div className="qm-bar">
        {!down && tools}
        {controls.map(([name, Icon, onClick, short = name, narrow]) => (
          <Button
            key={name}
            className="qm-tap"
            size={size}
            color="gray"
            variant="outline"
            aria-label={name}
            title={edits ? name : undefined}
            onClick={onClick}
          >
            <Icon />
            {edits ? narrow : short}
          </Button>
        ))}
        {!down && (
          <Notes
            box={box}
            places={places}
            text={chosen ? texts[current] : null}
            refused={refused}
            busy={!!(lift || link)}
            help={!rolls && !lift && !link ? WHEEL_HELP : edits ? CONNECT_HELP : HELP}
          />
        )}
      </div>
    </div>
  );
}

export const MenuCanvas = (props) => (
  <ReactFlowProvider>
    <MenuMapView {...props} />
  </ReactFlowProvider>
);
