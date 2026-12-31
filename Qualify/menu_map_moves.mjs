// Where the steps of the menu map go once a person has moved some (m-25434838). Pure: the
// automatic picture of `menu_map_layout.py` and the places a person chose go in, a picture comes
// out. It runs in the browser so that dragging asks the server for nothing.
//
// A place is `[x, y]`, with `y` from the top of the step's lane: it stays right when a lane above
// grows. The entries do not move.
const STEP_W = 240;
const NOTICE_H = 30;
const SIDE = 28;
const LANE_TOP = 42;
const LANE_BOTTOM = 22;
// Less than the air of the automatic order, which therefore never collides with itself.
const AIR_X = 20;
const AIR_Y = 24;
const MOST = 100000; // the server's limit
const NONE = [];

const within = (n, least) => Math.min(MOST, Math.max(least, Math.round(n)));
export const inLane = (x, y) => ({ x: within(x, SIDE), y: within(y, LANE_TOP) });

// What the server keeps, with the moves it has not answered yet on top. An answer without the
// move is how a step goes back.
export const placed = (moves, pending) =>
  Object.assign(
    {},
    moves?.at,
    ...pending.filter((m) => m.n > (moves?.answered ?? 0)).map((m) => m.at),
  );

const boxOf = (step, { x, y }) => ({ id: step.id, lane: step.lane, x, y, h: step.h + NOTICE_H });
const clash = (a, b) =>
  a.lane === b.lane &&
  Math.abs(a.x - b.x) < STEP_W + AIR_X &&
  a.y < b.y + b.h + AIR_Y &&
  b.y < a.y + a.h + AIR_Y;
const entriesOf = ({ entries }) => entries.map(({ x, y, h }) => ({ lane: 0, x, y, h }));
const autoOf = ({ lanes }, step) => ({ x: step.x, y: step.y - lanes[step.lane].y });

// The place of every step: the moved ones where they were left, the others where the automatic
// order puts them, and whoever finds the place taken goes down until it fits. The ones `added`
// since that order go last: they move nobody.
export function settle(picture, moved) {
  const places = new Map();
  if (picture.direction === "TB") return places;
  const taken = entriesOf(picture);
  const put = (step, place) => {
    const box = boxOf(step, place);
    for (let hit; (hit = taken.find((other) => clash(box, other))); ) box.y = hit.y + hit.h + AIR_Y;
    taken.push(box);
    places.set(step.id, { x: box.x, y: box.y });
  };
  const chosen = (step) => Object.hasOwn(moved, step.id);
  for (const step of picture.steps.filter(chosen)) put(step, inLane(...moved[step.id]));
  picture.steps
    .filter((s) => !chosen(s))
    .sort((a, b) => !!a.added - !!b.added || a.y - b.y || a.x - b.x)
    .forEach((step) => put(step, autoOf(picture, step)));
  return places;
}

export function fits(picture, places, id, place) {
  const step = picture.steps.find((s) => s.id === id);
  const others = picture.steps.filter((s) => s.id !== id).map((s) => boxOf(s, places.get(s.id)));
  return ![...entriesOf(picture), ...others].some((other) => clash(boxOf(step, place), other));
}

// The picture with those places: the lanes grow with their steps and the lines follow them.
// shortcut: a line with a moved end is drawn by React Flow, which may pass it under another card;
// give it a way of its own if people get lost following them.
export function draw(picture, places) {
  if (picture.direction === "TB") return picture;
  let down = 0;
  const shifts = [];
  const lanes = picture.lanes.map((lane, n) => {
    const low = picture.steps
      .filter((s) => s.lane === n)
      .map((s) => places.get(s.id).y + s.h + NOTICE_H + LANE_BOTTOM);
    const h = Math.max(lane.h, ...low);
    shifts.push(down);
    const grown = { ...lane, y: lane.y + down, h };
    down += h - lane.h;
    return grown;
  });
  const away = new Set();
  const steps = picture.steps.map((step) => {
    const { x, y } = places.get(step.id);
    const auto = autoOf(picture, step);
    if (x !== auto.x || y !== auto.y) away.add(step.id);
    return { ...step, x, y: lanes[step.lane].y + y };
  });
  const shift = (y) => shifts[picture.lanes.findLastIndex((lane) => lane.y <= y)] ?? 0;
  const edges = picture.edges.map((edge) => {
    if (away.has(edge.source) || away.has(edge.target)) return { ...edge, points: NONE };
    if (edge.points.every(([, y]) => !shift(y))) return edge;
    return { ...edge, points: edge.points.map(([x, y]) => [x, y + shift(y)]) };
  });
  const right = Math.max(...steps.map((s) => s.x + STEP_W + SIDE));
  return {
    ...picture,
    steps,
    lanes,
    edges,
    width: Math.max(picture.width, right),
    height: picture.height + down,
  };
}
