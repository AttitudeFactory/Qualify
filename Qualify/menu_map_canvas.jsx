// The only file that knows React Flow (m-25434828, m-25434829, m-25434831, m-25434838). It reads a picture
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
  useKeyPress,
  useReactFlow,
  useViewport,
} from "@xyflow/react";
import { Button, Select } from "@radix-ui/themes";
import {
  Check,
  CircleAlert,
  CircleDashed,
  ClipboardList,
  CornerUpLeft,
  FilePenLine,
  Flag,
  Info,
  LayoutGrid,
  List,
  LogIn,
  Maximize,
  MessageCircleQuestionMark,
  MessageSquareText,
  Minus,
  MousePointerClick,
  Move,
  Pencil,
  Plus,
  Receipt,
  ShoppingBag,
  TriangleAlert,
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
const OPENS_AT = 0.95; // one «Alejar» still shows the texts
const MANY = 15; // over it, only the lines of the entries and of the selected step
const CTRL = ["Meta", "Control"];
const PUSH = 20; // what Shift and an arrow move a step
const MOVING = "Moviendo";
const NO_ROOM = "Aquí no cabe";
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
const MOVE_KEYS = "Shift+ArrowUp Shift+ArrowDown Shift+ArrowLeft Shift+ArrowRight";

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

const Row = ({ icon: Icon, tone = "", height, children }) => (
  <div className={`qm-row qm-tag ${tone}${height ? " qm-said" : ""}`} style={{ height }}>
    <Icon />
    <span>{children}</span>
  </div>
);

const Step = memo(
  function Step({ data: { text, down, spell, editing, selected, moving }, isConnectable }) {
    const [Icon, family] = KINDS[text.kind];
    const notice = alertOf(text);
    const NoticeIcon = notice && (notice.icon ?? NOTICE_ICONS[notice.tone]);
    // Without `isConnectable`, `nodesConnectable={false}` is ignored.
    return (
      <div className={`qm-step${selected ? " is-selected" : ""}`}>
        <Handle
          type="target"
          id="in"
          className="qm-port in"
          position={down ? Position.Right : Position.Left}
          isConnectable={isConnectable}
        />
        <div className="qm-head">
          <span className={`qm-tile ${family}`}>
            <Icon />
          </span>
          <div className="qm-names">
            <div className="qm-name" title={text.title}>
              {text.title}
            </div>
            <div className="qm-kind">
              {moving ? (
                <span className={moving === NO_ROOM ? "qm-loose" : "qm-editing"}>
                  {moving === NO_ROOM ? <TriangleAlert /> : <Move />}
                  {moving}
                </span>
              ) : editing ? (
                <span className="qm-editing">
                  <FilePenLine />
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
        <div className="qm-text">{text.text}</div>
        {text.options.map((option, i) => (
          <div className="qm-row" key={i}>
            <span className="qm-option">{option.label}</span>
            {(spell || !option.line) && (
              <span className="qm-to" title={option.to}>
                {option.to}
              </span>
            )}
            <Handle
              type="source"
              id={String(i)}
              className={`qm-port out${option.line ? "" : " is-off"}`}
              position={Position.Right}
              isConnectable={isConnectable}
            />
          </div>
        ))}
        {text.returns && <Row icon={CornerUpLeft}>{text.returns}</Row>}
        {text.ending && <Row icon={Flag}>{text.ending}</Row>}
        {text.said.map((note) => (
          <Row
            key={note.text}
            icon={NOTICE_ICONS[note.tone] ?? Info}
            tone={note.tone}
            height={note.h}
          >
            {note.text}
          </Row>
        ))}
        {text.notice && (
          <Row icon={NoticeIcon} tone={text.notice.tone}>
            {text.notice.text}
          </Row>
        )}
        {/* The same box seen from far; the styles choose one, so zooming redraws no step. */}
        <div className="qm-simple">
          {(moving || text.start) && <div className="qm-far-start">{moving || text.start}</div>}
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
    a.isConnectable === b.isConnectable &&
    a.data.text === b.data.text &&
    a.data.down === b.data.down &&
    a.data.spell === b.data.spell &&
    a.data.editing === b.data.editing,
);

function Entry({ data: { text } }) {
  return (
    <div className="qm-entry">
      <LogIn />
      <span>
        {text.title}
        {text.broken && <em>{text.broken}</em>}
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
// and the keyboard are without drawing itself again. On a phone it shows on the chosen step only.
function EditButton({ steps, texts, selected, point, hidden, down, onEdit }) {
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
  const near = down ? undefined : (steps.get(at.mouse) ?? steps.get(at.keyboard));
  const step = near ?? steps.get(selected);
  const tall = down ? FINGER : EDIT_H;
  if (hidden || !step || !texts[step.id] || zoom < READABLE) return null;
  const top = step.y * zoom + y;
  const bottom = (step.y + step.h + (texts[step.id].notice ? ROW_H : 0)) * zoom + y;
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
      onClick={() => onEdit(step.id)}
    >
      <Pencil />
      Editar
    </button>
  );
}

// From very far a name does not fit in its step: steps of one lane that are near share a box,
// as tall as the lane. Top to bottom, the near ones of the column. One tab stop, like the steps.
function Groups({ picture, texts, tab, onEnter, onStay }) {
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

// Why a step went back, what to know of the chosen one, or how to use the groups. Always there and
// always as tall, so that choosing a step does not change the height of the map.
function Notes({ text, refused }) {
  const groups = far(useViewport().zoom) === "groups";
  return (
    <div className="qm-notes">
      {groups ? (
        <p>{GROUPS_HINT}</p>
      ) : refused ? (
        <p>{refused}</p>
      ) : (
        text?.notes?.map((note, i) => (
          <p key={note}>
            {i === 0 && <b>{text.title}: </b>}
            {note}
          </p>
        ))
      )}
    </div>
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
  moves,
  onSelect,
  onEdit,
  onEntry,
  onMove,
  onTidy,
}) {
  const flow = useReactFlow();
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
  const [said, say] = useState("");
  const [refused, setRefused] = useState(""); // why the last step went back, on screen
  const lastMove = useRef(0);
  const tidying = useRef(0); // the number of the «Ordenar automáticamente» not answered yet
  const zooming = useKeyPress(CTRL);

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
  const arranged = !down && automatic.steps.some((s) => Object.hasOwn(moved, s.id));
  useEffect(() => setPending((all) => all.filter((m) => m.n > answered)), [answered]);
  // A step removed under the mouse: React Flow never says that the drag ended.
  useEffect(() => setLift((up) => (up && kept.has(up.id) ? up : null)), [kept]);
  const steps = useMemo(() => new Map(picture.steps.map((s) => [s.id, s])), [picture]);
  const places = useMemo(
    () => new Map([...picture.entries, ...picture.steps].map((p) => [p.id, p])),
    [picture],
  );
  const tab = [stop, current, picture.start].find((id) => places.has(id));
  const few = picture.steps.length <= MANY;

  const frame = () => box.current.querySelector(".react-flow__renderer");
  const center = useCallback(
    (where, zoom, duration = calm() ? 0 : 200) => {
      const place = typeof where === "string" ? places.get(where) : where;
      if (!place) return Promise.resolve();
      if (down) {
        // The column from its left edge, or in the middle when all of it fits; the step with
        // room for «Editar» above, from its top when it is taller than the frame.
        const { clientWidth, clientHeight } = frame();
        return flow.setViewport(
          {
            x: Math.max(0, (clientWidth - picture.width * zoom) / 2),
            y: Math.max(FINGER + 12, (clientHeight - place.h * zoom) / 2) - place.y * zoom,
            zoom,
          },
          { duration },
        );
      }
      return flow.setCenter(place.x + STEP_W / 2, place.y + place.h / 2, { zoom, duration });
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

  // A selection made elsewhere (the list, a new step) comes into view; the answer to a click
  // here changes nothing, and an old answer does not undo a newer click.
  useEffect(() => {
    const answered = waiting.current.indexOf(selected);
    waiting.current = answered < 0 ? [] : waiting.current.slice(answered + 1);
    if (waiting.current.length || selected === current) return;
    setCurrent(selected);
    setStop(selected);
    center(selected, Math.max(flow.getZoom(), READABLE));
  }, [selected]);

  const select = (id) => {
    if (id === current) return;
    waiting.current.push(id);
    setCurrent(id);
    setRefused("");
    onSelect?.(id);
  };
  const edit = (id) => {
    if (id !== current) waiting.current.push(id);
    setCurrent(id);
    setStop(id); // where the focus comes back to
    setRefused("");
    onEdit?.(id);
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
    if (!arranged && document.activeElement === document.body) {
      // From very far the tab stop is a group, and the steps are hidden.
      const stops = box.current?.querySelectorAll(".qm-canvas [tabindex='0']") ?? [];
      stops.forEach((stop) => stop.focus({ preventScroll: true }));
    }
  }, [answered]);

  const onNodeClick = (event, node) => {
    if (node.type === "entry") onEntry?.(node.id);
    else if (event.detail === 0) edit(node.id); // a screen reader, which was told «Editar»
    else {
      select(node.id);
      if (flow.getZoom() < READABLE) center(node.id, OPENS_AT); // to read it, and to «Editar»
      else if (down) reveal(places.get(node.id)); // with its «Editar» in sight
    }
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
    // Left and right go along the conversation; up and down, to the step drawn there. On a phone
    // both are the same. With Shift they move the step.
    if (event.shiftKey) {
      if (!event.key.startsWith("Arrow") || down || !steps.has(id)) return;
      event.preventDefault();
      push(id, event.key);
      return;
    }
    const ids = [...places.keys()];
    if (event.key === "Enter" || event.key === " ") {
      if (!steps.has(id)) onEntry?.(id);
      else if (event.key === "Enter") edit(id);
      else select(id);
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
  const reveal = (place, duration, partly) => {
    const { x, y, zoom } = flow.getViewport();
    const { clientWidth, clientHeight } = frame();
    const left = place.x * zoom + x;
    const top = place.y * zoom + y;
    const right = left + STEP_W * zoom;
    const bottom = top + (place.h + ROW_H) * zoom;
    const seen = partly
      ? right > 0 && bottom > 0 && left < clientWidth && top < clientHeight
      : left >= 0 &&
        top >= (down ? FINGER : EDIT_H) && // «Editar» too
        right <= clientWidth &&
        bottom <= clientHeight;
    if (!seen) center(place, zoom, duration);
  };
  // A phone that is turned: the chosen step stays in sight. Only the width says it: the browser's
  // bars and the keyboard change the height.
  const turned = useRef(() => {});
  turned.current = () => down && places.has(current) && reveal(places.get(current), 0);
  useEffect(() => {
    let width = 0;
    const watch = new ResizeObserver(([{ contentRect }]) => {
      if (width && contentRect.width && contentRect.width !== width) turned.current();
      width = contentRect.width || width;
    });
    watch.observe(frame());
    return () => watch.disconnect();
  }, []);
  const onFocus = (event) => {
    const node = event.target.closest(".react-flow__node");
    if (!node) return;
    const id = node.dataset.id;
    setStop(id);
    if (!node.matches(":focus-visible")) return; // a click: it is already in sight
    point.current("keyboard", id);
    // Back from the editor (`FOCUS_MAP`): the map stays where the person left it, unless the
    // step is out of view altogether.
    reveal(places.get(id), undefined, node.dataset.back !== undefined);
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
      ariaRole: "button",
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
          { text },
          {
            draggable: false,
            ariaLabel: sentences(text.title, text.broken),
            domAttributes: { "aria-description": sentences(...text.notes) },
          },
        );
      });
    const cards = still.steps
      .filter((s) => texts[s.id])
      .map((s) => {
        const text = texts[s.id];
        const out = text.options.map((_, i) =>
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
            selected: s.id === current,
          },
          {
            zIndex: s.id === current ? 2 : 0,
            ariaLabel: sentences(
              text.title,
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
              "aria-keyshortcuts": down ? undefined : MOVE_KEYS,
              "aria-description": sentences(
                text.text,
                ...text.options.map((o) => [o.label, o.to].filter(Boolean).join(": ")),
                ...text.said.filter((note) => !note.cut).map((note) => note.text),
                ...text.notes,
              ),
            },
          },
        );
      });
    return [...entries, ...cards];
  }, [still, texts, current, editing, tab, all, few, down]);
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
    const own = (e) => e.source === current || e.target === current;
    const some = still.edges.some(own);
    const entries = new Set(still.entries.map((e) => e.id));
    return still.edges
      .filter((e) => few || all || own(e) || entries.has(e.source))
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
  }, [still, current, all, few]);
  const ways = lift && new Map(picture.edges.map((e) => [e.id, e.points]));
  const lines = !lift
    ? edges
    : edges.map((edge) => {
        const points = ways.get(edge.id);
        return points === edge.data.points ? edge : { ...edge, data: { ...edge.data, points } };
      });

  const onInit = () => {
    if (down) center(places.has(current) ? current : picture.start, OPENS_AT, 0);
    else if (current && current !== picture.start && places.has(current)) {
      center(current, OPENS_AT, 0);
    } else if (places.has(picture.start)) {
      const { clientHeight, clientWidth } = frame();
      const { x, y, h } = places.get(picture.start);
      flow.setViewport({
        // The entries are at the left end. A frame too narrow for them and the step gives them up,
        // so that the next steps show at the right.
        x: (x + STEP_W) * OPENS_AT + 24 > clientWidth ? 20 - x * OPENS_AT : 0,
        y: clientHeight / 2 - (y + h / 2) * OPENS_AT,
        zoom: OPENS_AT,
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
  const controls = down
    ? [[...closer, ""], [...away, ""], [...whole, "Ver todo"]]
    : [away, closer, whole];

  return (
    <div className={`qm${down ? " is-down" : ""}`} ref={box}>
      <style>{libraryCss + mapCss}</style>
      <div className="qm-bar">
        <Select.Root
          size="3"
          value="" // always empty, so the same step can be chosen twice
          onValueChange={(id) => {
            jumped.current = true;
            select(id);
            enter(id, true);
          }}
        >
          <Select.Trigger className="qm-tap" placeholder="Ir a un paso" aria-label="Ir a un paso" />
          <Select.Content
            // A phone on its side is wider than `.q-tap-phone` reaches.
            className={down ? "q-tap-phone qm-list-down" : "q-tap-phone"}
            position="popper"
            onCloseAutoFocus={(event) => {
              if (jumped.current) event.preventDefault(); // the step takes the focus
              jumped.current = false;
            }}
          >
            {picture.steps
              .filter((s) => texts[s.id])
              .map((s) => (
                <Select.Item key={s.id} value={s.id}>
                  {texts[s.id].title}
                  {texts[s.id].notice && ` · ${texts[s.id].notice.text}`}
                </Select.Item>
              ))}
          </Select.Content>
        </Select.Root>
        {!few && !down && (
          <Button
            className="qm-tap"
            size="3"
            color="gray"
            variant={all ? "soft" : "outline"}
            aria-pressed={all}
            onClick={() => setAll(!all)}
          >
            {all && <Check />}
            Ver todas las líneas
          </Button>
        )}
        {arranged && (
          <Button className="qm-tap" size="3" color="gray" variant="outline" onClick={tidy}>
            <LayoutGrid />
            Ordenar automáticamente
          </Button>
        )}
        <p className="qm-spoken" role="status">
          {said}
        </p>
      </div>
      <div className="qm-body">
        {picture.lanes.length > 0 && <Rail lanes={picture.lanes} />}
        <div
          className="qm-canvas"
          onKeyDown={onKeyDown}
          onFocus={onFocus}
          onBlur={() => {
            point.current("keyboard", "");
            letGo();
          }}
          onKeyUp={(event) => event.key === "Shift" && letGo()}
          onPointerDownCapture={(event) => setFinger(event.pointerType === "touch")}
        >
          <ReactFlow
            nodes={shown}
            edges={lines}
            nodeTypes={NODE_TYPES}
            edgeTypes={EDGE_TYPES}
            onInit={onInit}
            onNodeClick={onNodeClick}
            onPaneClick={() => down && select("")}
            onNodeMouseEnter={(_, node) => point.current("mouse", node.id)}
            onNodeMouseLeave={() => point.current("mouse", "")}
            nodesDraggable={!down && !finger}
            nodeDragThreshold={5} // a hand that trembles is still a click
            onNodeDragStart={(_, node) => raise(node.id, dragged(node))}
            onNodeDrag={(_, node) => raise(node.id, dragged(node))}
            onNodeDragStop={(_, node) => drop(node.id, dragged(node))}
            nodesConnectable={false}
            nodesFocusable={false}
            edgesFocusable={false}
            elementsSelectable={false}
            disableKeyboardA11y // the arrows are ours
            autoPanOnNodeFocus={false}
            deleteKeyCode={null}
            selectionKeyCode={null}
            multiSelectionKeyCode={null}
            panActivationKeyCode={null}
            // The wheel moves the page, or the map when it takes the whole view; with Ctrl or Cmd
            // it zooms.
            zoomOnScroll={false}
            panOnScroll={down}
            preventScrolling={down || zooming}
            zoomActivationKeyCode={CTRL}
            zoomOnDoubleClick={false}
            minZoom={down ? 0.02 : 0.08}
            maxZoom={1.6}
            ariaLabelConfig={ARIA}
            aria-label="Mapa de tu menú"
            aria-description={down ? ARROWS_DOWN : ARROWS}
          >
            <Arrows />
            <Zoom box={box} />
            <Lanes lanes={picture.lanes} width={picture.width} />
            <Groups
              picture={picture}
              texts={texts}
              tab={tab}
              onEnter={enter}
              onStay={setStop}
            />
          </ReactFlow>
          <EditButton
            steps={steps}
            texts={texts}
            selected={current}
            point={point}
            hidden={!!lift}
            down={down}
            onEdit={edit}
          />
          {down && <GroupsHint />}
        </div>
      </div>
      <div className="qm-bar">
        {controls.map(([name, Icon, onClick, short = name]) => (
          <Button
            key={name}
            className="qm-tap"
            size="3"
            color="gray"
            variant="outline"
            aria-label={name}
            onClick={onClick}
          >
            <Icon />
            {short}
          </Button>
        ))}
        {!down && <Notes text={steps.has(current) ? texts[current] : null} refused={refused} />}
      </div>
    </div>
  );
}

export const MenuCanvas = (props) => (
  <ReactFlowProvider>
    <MenuMapView {...props} />
  </ReactFlowProvider>
);
