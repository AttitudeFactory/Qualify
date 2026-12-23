// The measured layout of `brand_still` (m-25382003) against a RUNNING render service:
//
//   node scripts/brand-still-layout.mjs [BASE_URL] [PART/PARTS]   (exit 1 when a rule does not hold)
//
// It is long: `1/20` … `20/20` draw a part each, about a minute, and together the same as no part.
//
// It draws every layout of the current recipe library with invented data and asserts what the
// report measured on the page, with the library's own limits: nothing on the logo or the product,
// stories inside the safe zone, no text under the minimum. Then it breaks a layout on purpose and
// asserts that the report says so. Facts of the page, not pixels: it also holds on a Mac.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import {fileURLToPath} from 'node:url';
import {decodePng} from './png-compare.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const pictures = path.join(here, '..', 'regression', 'brand_still');
const python = path.join(here, '..', '..', 'creative');
const readJson = (...parts) => JSON.parse(fs.readFileSync(path.join(...parts), 'utf8'));
const LIBRARY = 3;
const library = readJson(python, 'src', 'qualify_creative', 'brand_system', `recipe_library.v${LIBRARY}.json`);
const {document} = readJson(python, 'tests', 'fixtures', `brand_style_compiled.library_v${LIBRARY}.json`);
const base = process.argv[2] ?? 'http://127.0.0.1:3200';
const [part, parts] = (process.argv[3] ?? '1/1').split('/').map(Number);
if (!(part >= 1 && part <= parts)) throw new Error(`bad part ${process.argv[3]}`);
let turn = 0;
/** Whether the next group of drawings belongs to this part. */
const mine = () => turn++ % parts === part - 1;
/** What a proposal chooses and what comes with it. */
const layouts = [...library.variants, ...library.companions];
const isProduct = (v) => v.recipe.blocks.some((b) => b.type === 'product');
const HEIGHT = {'4:5': 1350, '1:1': 1080, '9:16': 1920};
const PORTS = {'4:5': 'feed', '1:1': 'square', '9:16': 'story'};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clone = (v) => JSON.parse(JSON.stringify(v));

const call = async (url, init) => {
  const res = await fetch(`${base}${url}`, init);
  if (!res.ok) throw new Error(`${url}: ${res.status} ${(await res.text()).slice(0, 800)}`);
  return res;
};
for (let i = 0; ; i++) {
  const health = await fetch(`${base}/health`).then((r) => r.json()).catch(() => null);
  if (health?.bundleReady) break;
  if (i === 60) throw new Error(`the render service at ${base} is not ready`);
  await sleep(1000);
}

const upload = async (image, type = 'image/svg+xml') => {
  const res = await call('/assets', {method: 'POST', headers: {'content-type': type}, body: image});
  return `asset://${(await res.json()).assetId}`;
};
const [logo, plant, place] = await Promise.all(['logo', 'planta', 'invernadero'].map((n) => upload(fs.readFileSync(path.join(pictures, `${n}.svg`), 'utf8'))));
const shape = (w, h) => upload(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><rect width="${w}" height="${h}" fill="#e5484d"/></svg>`);
const logos = {'2:3': await shape(400, 600), '1:2': await shape(300, 600), '8:1': await shape(1200, 150)};
const long = {wide: logos['8:1'], tall: (logos['1:3'] = await shape(200, 600))};
const lightLogo = await upload('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100"><circle cx="50" cy="50" r="40" fill="#fff"/><rect x="100" y="20" width="90" height="60" fill="#fff"/></svg>');

const draw = async (system, recipe, content) => {
  const port = PORTS[system.recipes[recipe].format];
  const jobId = crypto.randomUUID();
  await call('/render', {
    method: 'POST',
    headers: {'content-type': 'application/json'},
    body: JSON.stringify({jobId, templateId: 'brand_still', version: 1, outputs: [port], props: {system, recipe, content}}),
  });
  let job;
  do {
    await sleep(300);
    job = await (await call(`/jobs/${jobId}`)).json();
  } while (!['completed', 'failed', 'cancelled'].includes(job.status));
  if (job.status !== 'completed') throw new Error(`${recipe}: ${JSON.stringify(job)}`);
  return {report: job.outputs[port].report, png: async () => Buffer.from(await (await call(`/jobs/${jobId}/outputs/${port}`)).arrayBuffer())};
};

const ticker = ['Plantas de interior', 'Macetas de barro', 'Domicilios'];
const content = {
  brand: {logo},
  product: {
    kicker: 'Para la sala',
    photo: place,
    title: 'Helecho de Boston en maceta',
    description: 'Riego cada ocho días, sombra y tierra fresca',
    price: {amount: '48.000', symbol: '$', code: 'COP'},
    price_ref: 'US$ 12,50',
    stamp: {big: '40', small: 'cm'},
  },
  ticker,
  hours: {days: 'Lunes a sábado', title: 'Horario del vivero', range: '8 AM <<a>> 5 PM', address: '**Calle Inventada 12**\nAl lado del parque', ticker},
  idea: {photo: place, kicker: 'Consejo', title: 'Riega temprano|y no de noche', text: 'Con el sol de la mañana la tierra seca pronto y la raíz no se pudre.', note: 'Cuéntanos cómo las riegas tú'},
  story: {photo: place, title: '¡Llegaron los helechos!', kicker: 'Recién llegados', place: '@vivero.inventado', hours: '8 AM <<a>> 5 PM', ticker},
};
const withRecipe = (piece, recipe, change = () => {}) => {
  const system = clone(document);
  system.recipes = {[piece]: JSON.parse(JSON.stringify(recipe).replaceAll('{{tag}}', 'Recién regados'))};
  change(system, system.recipes[piece].blocks);
  return system;
};

const failures = [];
const expect = (ok, what, got) => {
  console.log(`${ok ? 'ok  ' : 'FAIL'}  ${what}`);
  if (!ok) failures.push(`${what}: ${JSON.stringify(got)}`);
};

/** No ink of a text on another, and no ornament drawn against a text or the logo. */
const apart = (layout) => layout.overlaps?.length === 0 && layout.ornaments?.every((o) => o.touches.length === 0) === true;

const titled = (layout) => layout.texts.every((t) => t.item !== 'headline' || t.px >= library.legibility.min_title_px);

/** Descriptions and currency codes that read smaller than the library allows. */
const {min_body_px: leastBody, min_code_px: leastCode} = library.legibility;
const hardToRead = (layout) => (layout.reading ?? []).filter((r) => r.px < {text: leastBody, code: leastCode}[r.item]);
/** Whether how large they read was measured at all. */
const wasRead = (layout, ...items) => items.every((item) => layout.reading?.some((r) => r.item === item) === true);

const recipeOf = (id) => layouts.find((v) => v.id === id).recipe;

// every layout of the library, with a framed photo and, for the product, with a cut-out too
const limits = library.layout;
const [top, bottom] = limits.story_safe_y;
for (const variant of layouts) {
  if (!mine()) continue;
  for (const cutout of isProduct(variant) ? [false, true] : [false]) {
    const system = withRecipe(variant.piece, variant.recipe, (s) => {
      s.components.product_frame.variant = cutout ? 'cutout_glow' : 'rounded'; // the card tilts: the widest frame
    });
    const data = cutout ? {...content, product: {...content.product, photo: plant, cutout: true}} : content;
    const {report} = await draw(system, variant.piece, data);
    const {layout} = report;
    const name = `${variant.id}${cutout ? ' (cut-out)' : ''}`;
    expect(layout && layout.logo && layout.texts.length > 1, `${name}: measured`, report);
    if (!layout) continue;
    if (/^(story|idea)/.test(variant.piece)) expect(layout.texts.every((t) => t.item !== 'tag'), `${name}: no tag, it names no product`, layout.texts);
    expect(apart(layout), `${name}: no text on another and no ornament on a text`, {overlaps: layout.overlaps, ornaments: layout.ornaments});
    const crossing = layout.texts.filter((t) => t.on_logo > limits.text_on_logo || (t.item === 'stamp' ? t.on_product > limits.stamp_on_product : t.on_product > limits.text_on_product || t.crossed > limits.crossed_text));
    expect(crossing.length === 0, `${name}: nothing on the logo or the product`, crossing);
    expect(layout.smallest_text_px >= library.legibility.min_text_px, `${name}: no text under ${library.legibility.min_text_px} px`, layout.texts);
    expect(titled(layout), `${name}: no title under ${library.legibility.min_title_px} px`, layout.texts);
    expect(hardToRead(layout).length === 0 && (!isProduct(variant) || wasRead(layout, 'text', 'code')), `${name}: description and currency read well at phone size`, layout.reading);
    expect(report.smallest_text_scale >= library.min_text_scale, `${name}: no text block shrank too much`, report.smallest_text_scale);
    expect(!isProduct(variant) || report.price_drawn, `${name}: the price is there`, report.warnings);
    if (variant.format === '9:16') {
      const out = [layout.logo, ...layout.texts.map((t) => t.box)].filter((b) => b[1] < top || b[1] + b[3] > bottom);
      expect(out.length === 0, `${name}: logo and texts inside ${top}-${bottom}`, out);
    }
    if (variant.recipe.blocks.some((b) => b.text_over)) {
      expect(layout.photo?.clear >= limits.clear_photo, `${name}: the photo is in sight`, layout.photo);
      const large = ['headline', 'price', 'flag'];
      const low = layout.texts.filter((t) => t.contrast !== null && t.contrast < (large.includes(t.item) ? limits.title_contrast : limits.text_contrast));
      expect(low.length === 0, `${name}: texts readable over any photo`, low);
    }
  }
}

// every set of slots a real piece may lack: the product, the photo and the range of the hours are
// always there; the business may have no price, seal datum or logo, and a text or a title that broke
// a rule is left out. The price is a circle, the tallest one, and the name has thirty characters.
// Every style of price is drawn after this: a circle that does not fit becomes a straight banner,
// so it says nothing of the tilted ones
const ALWAYS = ['product', 'product.title', 'idea.title', 'idea.photo', 'story.title', 'story.photo', 'hours.title', 'hours.range'];
const subsets = (list) => list.reduce((all, x) => [...all, ...all.map((s) => [...s, x])], [[]]);
const without = (paths) => {
  const data = clone({...content, product: {...content.product, title: 'Helecho de Boston en su maceta'}});
  for (const dotted of paths) {
    const keys = dotted.split('.');
    delete keys.slice(0, -1).reduce((node, key) => node?.[key] ?? {}, data)[keys.at(-1)];
  }
  return data;
};
/** What the render gate of a proposal (`render_gate.py`) would refuse in a drawn piece. */
const refused = ({layout, ...report}, variant, priced) => [
  priced && !report.price_drawn && 'no price',
  report.smallest_text_scale < library.min_text_scale && `shrank to ${report.smallest_text_scale}`,
  layout.smallest_text_px !== null && layout.smallest_text_px < library.legibility.min_text_px && `a text of ${layout.smallest_text_px} px`,
  !titled(layout) && 'a small title',
  hardToRead(layout).length > 0 && `hard to read: ${JSON.stringify(hardToRead(layout))}`,
  !apart(layout) && [layout.overlaps, layout.ornaments],
  ...layout.texts.map((t) => [
    t.on_logo > limits.text_on_logo && 'on the logo',
    t.on_product > (t.item === 'stamp' ? limits.stamp_on_product : limits.text_on_product) && 'on the product',
    t.item !== 'stamp' && t.crossed > limits.crossed_text && 'crossed',
    t.cut > 0 && 'cut',
    variant.format === '9:16' && (t.box[1] < top || t.box[1] + t.box[3] > bottom) && 'out of the safe zone',
  ].filter(Boolean).map((why) => `${t.item}: ${why} ${t.box}`)).flat(),
].filter(Boolean);
for (const variant of layouts) {
  const slots = [...new Set([...JSON.stringify(variant.recipe).matchAll(/"slot":"([^"]+)"/g)].map((m) => m[1]))];
  const said = slots.filter((s) => !ALWAYS.includes(s) && s !== 'product.price_ref' && !/^brand\.|ticker$/.test(s));
  const around = slots.filter((s) => /^brand\.|ticker$|\.title$/.test(s));
  // the logo, the ribbon and the title change nothing else: without them, only the fullest and the
  // barest piece
  const cases = [...subsets(said), ...around.flatMap((s) => [[s], [...said, s]])];
  // a second price is only drawn next to the first one
  if (isProduct(variant)) cases.push(...cases.filter((c) => !c.includes('product.price')).map((c) => [...c, 'product.price_ref']));
  for (const missing of cases) {
    if (!mine()) continue;
    const system = withRecipe(variant.piece, variant.recipe, (s) => (s.components.price.variant = 'circle'));
    const {report} = await draw(system, variant.piece, without(missing));
    const why = refused(report, variant, isProduct(variant) && !missing.includes('product.price'));
    expect(why.length === 0, `${variant.id}: ${missing.length ? `without ${missing.join(', ')}` : 'with a round price'}`, why);
  }
}

// every style of price over its ribbon, with and without a description, short and as long as the
// recipe takes, in the widest and the tallest faces: a flag and a ticket tilt past their box, here
// as much as a style may ask (`shapes.tilt_deg`), one to each side
const loudFaces = [['Unbounded', 900], ['Dela Gothic One', 400], ['Shrikhand', 400]];
for (const variant of layouts.filter(isProduct)) {
  const most = variant.recipe.blocks.flatMap((b) => b.items ?? []).find((i) => i.type === 'price').max_chars;
  for (const [family, weight] of loudFaces)
    for (const style of ['flag', 'ticket', 'badge', 'circle', 'plain']) {
      if (!mine()) continue;
      const system = withRecipe(variant.piece, variant.recipe, (s) => {
        for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight});
        s.components.price.variant = style;
        s.shapes.tilt_deg = style === 'flag' ? -6 : 6;
      });
      const wrong = [];
      for (const missing of [['product.price_ref'], ['product.price_ref', 'product.description']])
        for (const amount of ['48.000', most === 16 ? '9.999.999.999,99' : '9.999.999']) {
          const data = without(missing);
          data.product.price.amount = amount;
          const why = refused((await draw(system, variant.piece, data)).report, variant, true);
          if (why.length) wrong.push({missing, amount, why});
        }
      expect(wrong.length === 0, `${variant.id}: a ${style} price in ${family}, with and without a description`, wrong);
    }
}

// a description and a currency read as large as in a plain face in every other one: the narrowest
// and the smallest ones, the style's capitals included, with every style of price
const smallFaces = [['Barlow Condensed', 500], ['Bebas Neue', 400], ['Oswald', 500], ['Caveat', 700]];
for (const variant of layouts.filter(isProduct))
  for (const [family, weight] of smallFaces) {
    if (!mine()) continue;
    const wrong = [];
    for (const style of ['flag', 'ticket', 'badge', 'circle', 'plain']) {
      const system = withRecipe(variant.piece, variant.recipe, (s) => {
        for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight});
        s.components.price.variant = style;
      });
      const {report} = await draw(system, variant.piece, without(['product.price_ref']));
      const why = refused(report, variant, true);
      if (why.length || !wasRead(report.layout, 'text', 'code')) wrong.push({style, why, reading: report.layout.reading});
    }
    expect(wrong.length === 0, `${variant.id}: description and currency read well in ${family}`, wrong);
  }

// the figures of a price never touch, whatever the air of their face
for (const [family, weight] of [['Fredoka', 700], ['Shrikhand', 400], ['Chewy', 400], ['Lobster', 400]])
  for (const style of ['badge', 'plain', 'circle']) {
    if (!mine()) continue;
    const system = withRecipe('product_hero', recipeOf('product_hero.center'), (s) => {
      Object.assign(s.typography.display, {family, weight, uppercase: false});
      s.components.price.variant = style;
      s.background.layers = [];
      s.shapes.tilt_deg = 0;
    });
    const drawn = await draw(system, 'product_hero', {...without(['product.description', 'product.price_ref', 'product.stamp']), product: {photo: place, title: 'Helecho', price: {amount: '00.000', symbol: '', code: null}}});
    const {width, bpp, pixels} = decodePng(await drawn.png());
    const {box: [x, y, w, h], px} = drawn.report.layout.texts.find((t) => t.item === 'price');
    const at = (cx, row) => [0, 1, 2].map((c) => pixels[(row * width + cx) * bpp + c]);
    // across the middle of the figures: two strokes a nought, and the air between them
    const row = Math.round(y + h / 2);
    const ground = at(x + 1, row);
    let [run, runs, seenInk] = [0, [], false];
    for (let cx = x; cx < x + w; cx++) {
      const ink = at(cx, row).some((v, c) => Math.abs(v - ground[c]) > 90);
      if (ink) {
        if (seenInk && run) runs.push(run);
        [run, seenInk] = [0, true];
      } else run++;
    }
    expect(runs.length >= 8 && Math.min(...runs) >= Math.floor(library.legibility.digit_air * px * 0.8), `the figures of a ${style} price in ${family} do not touch`, {px, runs});
  }

// a photo takes the room of a missing price or text, a short price stands out over a long
// one, and a long name takes more lines before it shrinks
const areaOf = ([, , w, h]) => w * h;
for (const variant of layouts.filter(isProduct)) {
  if (!mine()) continue;
  const {kicker, photo} = content.product;
  const of = async (product) => (await draw(withRecipe(variant.piece, variant.recipe), variant.piece, {...content, product: {photo, ...product}})).report;
  const clean = (report) => titled(report.layout) && apart(report.layout) && report.smallest_text_scale >= library.min_text_scale && report.layout.texts.every((t) => t.on_product <= (t.item === 'stamp' ? limits.stamp_on_product : limits.text_on_product));
  const title = 'Helecho|de Boston';
  const price = (amount) => ({title, price: {amount, symbol: '$', code: 'COP'}});
  const plain = [await of({title}), await of(price('45.000')), await of(price('9.999.999')), await of({title: 'Torta de chocolate con arequipe y nueces para doce personas', kicker})];
  expect(plain.every(clean), `${variant.id}: a title alone, a short price and a long name are clean`, plain.map(({layout}) => layout));
  // the room of what is missing goes to the photo: a 3:4 one, and what is left empty at the bottom
  const {description} = content.product;
  const upright = await shape(900, 1200);
  const least = {'4:5': {side: 0.45, center: 0.5, title_top: 0.48}, '1:1': {side: 0.38, center: 0.38, title_top: 0.38}}[variant.format];
  const rooms = [];
  for (const missing of least ? [{description}, price('45.000'), {}] : []) {
    const report = await of({title, kicker, photo: upright, ...missing});
    const [, y, w, h] = report.layout.product;
    const low = Math.max(y + h, ...report.layout.texts.filter((t) => t.item !== 'ticker').map((t) => t.box[1] + t.box[3]));
    rooms.push({says: Object.keys(missing), photo: w / 1080, empty: 1 - low / HEIGHT[variant.format], clean: clean(report)});
  }
  if (least) expect(rooms.every((r) => r.clean && r.photo >= least[variant.id.split('.')[1]] && r.empty <= 0.15), `${variant.id}: the photo takes the room of a missing price or text`, rooms);
  const [foot, ribbon] = [variant.recipe.blocks.some((b) => b.fill) && variant.recipe.blocks.some((b) => b.type === 'text_stack' && b.valign === 'center' && b.no_text_box), variant.recipe.blocks.some((b) => b.type === 'ticker')];
  if (foot && ribbon) {
    const [under, bare] = [ticker, []].map((phrases) => draw(withRecipe(variant.piece, variant.recipe), variant.piece, {...content, ticker: phrases, product: {...price('45.000'), description, kicker, photo: upright}}));
    const [a, b] = [(await under).report, (await bare).report];
    const low = Math.max(...b.layout.texts.map((t) => t.box[1] + t.box[3]));
    expect(clean(a) && clean(b) && areaOf(b.layout.product) > 1.05 * areaOf(a.layout.product) && low <= HEIGHT[variant.format] - 60, `${variant.id}: without a ribbon the photo takes its room too`, [a.layout.product, b.layout.product, low]);
  }
  if (!least && variant.recipe.blocks.some((b) => b.alone_box)) {
    const [lone, sold] = [await of({title, photo: upright}), await of({...price('45.000'), photo: upright})].map(({layout}) => layout.product);
    expect(areaOf(lone) > 1.15 * areaOf(sold) && Math.abs(lone[0] + lone[2] / 2 - 540) < 30, `${variant.id}: a product alone is large and in the middle`, [lone, sold]);
  }
  const amount = async (said) => (await of({...price(said), description})).layout.texts.find((t) => t.item === 'price').box[3];
  if (variant.recipe.blocks.some((b) => b.items?.some((i) => i.grow_to))) {
    const heights = [await amount('45.000'), await amount('9.999.999.999,99')];
    expect(heights[0] >= 1.2 * heights[1], `${variant.id}: a short price stands out`, heights);
  }
}

// a logo of any shape stays in its box, plain and on its badge
const inside = ([x, y, w, h], [bx, by, bw, bh], H) => x >= bx * 1080 - 1 && y >= by * H - 1 && x + w <= (bx + bw) * 1080 + 1 && y + h <= (by + bh) * H + 1;
for (const variant of layouts) {
  if (!mine()) continue;
  const block = variant.recipe.blocks.find((b) => b.type === 'logo');
  for (const [name, image] of Object.entries(logos))
    for (const badge of variant.format === '4:5' && ['1:2', '8:1'].includes(name) ? ['plain', 'on_badge'] : ['plain']) {
      const system = withRecipe(variant.piece, variant.recipe, (s, blocks) => {
        s.components.logo.variant = badge;
        blocks.find((b) => b.type === 'logo').rotate_deg = 0; // the box of a turned logo is wider than the logo
      });
      const {layout} = (await draw(system, variant.piece, {...content, brand: {logo: image}})).report;
      const box = {box: (image === long.wide && block.wide_logo_box) || (image === long.tall && block.tall_logo_box) || block.box};
      const covered = layout.texts.filter((t) => t.on_logo > limits.text_on_logo);
      expect(inside(layout.logo, box.box, HEIGHT[variant.format]) && !covered.length, `${variant.id}: a ${name} logo (${badge}) stays in its box`, {logo: layout.logo, box: box.box, covered});
      if (Object.values(long).includes(image)) expect(Math.min(layout.logo[2], layout.logo[3]) >= 58 && apart(layout), `${variant.id}: a ${name} logo (${badge}) is big enough to read`, layout);
    }
}

// the longest values the library says a recipe takes, in its widest faces
for (const variant of layouts.filter(isProduct)) {
  const price = variant.recipe.blocks.flatMap((b) => b.items ?? []).find((i) => i.type === 'price');
  for (const [family, weight] of [['Syne', 800], ['Unbounded', 900]])
    for (const style of ['flag', 'badge', 'circle', 'ticket', 'plain']) {
      if (!mine()) continue;
      const system = withRecipe(variant.piece, variant.recipe, (s) => {
        for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight});
        s.components.price.variant = style;
        s.components.product_frame.variant = 'disc';
      });
      const amount = price.max_chars === 16 ? '9.999.999.999,99' : '9.999.999';
      const second = price.max_ref_chars === 14 ? 'US$ 999.999,99' : 'US$ 999,99';
      const stamp = {big: '300 ml', small: 'mermeladas'};
      const {report} = await draw(system, variant.piece, {...content, product: {...content.product, price: {amount, symbol: 'Bs.', code: 'VES'}, price_ref: second, stamp}});
      const crossing = report.layout.texts.filter((t) => (t.item === 'stamp' ? t.on_product > limits.stamp_on_product : t.on_product > limits.text_on_product || t.crossed > limits.crossed_text));
      const whole = amount.length === price.max_chars && second.length === price.max_ref_chars;
      expect(whole && report.price_drawn && report.smallest_text_scale >= library.min_text_scale && report.layout.smallest_text_px >= library.legibility.min_text_px && !crossing.length && apart(report.layout), `${variant.id}: the longest price and stamp fit in ${family} (${style})`, {scale: report.smallest_text_scale, price: report.price_drawn, warnings: report.warnings, crossing, overlaps: report.layout.overlaps, ornaments: report.layout.ornaments});
    }
}

// a pennant never cuts its text: prices of 6 to 16 characters and long hours in the widest faces
const wideFaces = [['Syne', 800], ['Unbounded', 900], ['Dela Gothic One', 400]];
const inFace = ([family, weight], uppercase, shape) => (s, blocks) => {
  for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight, uppercase});
  s.components.price.variant = 'flag';
  for (const item of blocks.flatMap((b) => b.items ?? [])) if (['price', 'flag'].includes(item.type)) item.shape = shape;
};
const uncut = (report) => report.layout.texts.every((t) => t.cut === 0) && apart(report.layout) && report.smallest_text_scale >= library.min_text_scale && report.layout.smallest_text_px >= library.legibility.min_text_px;
const seen = (report) => ({scale: report.smallest_text_scale, texts: report.layout.texts.map(({item, px, cut}) => ({item, px, cut})), overlaps: report.layout.overlaps});
const amounts = ['48.000', '148.000', '1.148.000', '99.148.000', '999.148.000', '9.999.148.000', '9.999.999.999,99'];
const week = ['24 horas', '9 AM <<a>> 12:30 PM', 'Lunes 7:30 AM <<a>> 6 PM', '10:30 AM <<a>> 11:30 PM', '11:30 AM <<a>> 10:30 PM', '6:00 AM <<a>> 12:00 PM', 'Cerrado los domingos'];
for (const face of wideFaces)
  for (const shape of ['pennant', 'double', 'arrow'])
    for (const variant of layouts.filter((v) => v.recipe.blocks.some((b) => b.items?.some((i) => ['price', 'flag'].includes(i.type))))) {
      if (!mine()) continue;
      const system = withRecipe(variant.piece, variant.recipe, inFace(face, shape === 'double', shape));
      const most = variant.recipe.blocks.flatMap((b) => b.items ?? []).find((i) => i.type === 'price')?.max_chars;
      const all = isProduct(variant) ? amounts.filter((a) => a.length <= most) : week;
      const values = shape === 'pennant' && library.variants.includes(variant) ? all : all.slice(-2); // the notch is the deep one
      const cuts = [];
      for (const value of values) {
        const {report} = await draw(system, variant.piece, {
          ...content,
          product: {...content.product, price: {amount: value, symbol: '$', code: 'COP'}},
          hours: {...content.hours, range: value},
          story: {...content.story, hours: value},
        });
        if (!uncut(report)) cuts.push({value, ...seen(report)});
      }
      expect(cuts.length === 0, `${variant.id}: ${values.length} texts whole in a ${shape} of ${face[0]}`, cuts);
    }

// the owner's tip of an idea is copied whole into a story, in the narrowest and the widest faces;
// a story without one is laid out as if there was no room for it
const tips = [
  'Riega el helecho en la mañana, con la tierra fresca, y deja que el agua escurra antes de moverlo',
  'Riega el helecho por la mañana, con la tierra todavía fresca, y deja que el agua escurra bien antes de volver a la mesa.',
];
const RIBBON_AIR = 44; // between the last line of a story and its ribbon, in any face
for (const variant of layouts.filter((v) => v.piece === 'story'))
  for (const [family, weight] of [[null], ['Barlow Condensed', 500], ['Poppins', 500], ['Nunito', 700], ...wideFaces]) {
    if (!mine()) continue;
    const system = withRecipe(variant.piece, variant.recipe, (s) => {
      if (family) for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight});
    });
    const wrong = [];
    for (const text of tips)
      for (const extra of [{hours: null, place: null}, {hours: null}]) {
        const {report} = await draw(system, variant.piece, {...content, story: {...content.story, title: 'Riego|sin apuro', ...extra, text}});
        const why = refused(report, variant, false);
        const body = report.layout.texts.find((t) => t.item === 'body');
        if (report.layout.texts.some((t) => t.item === 'tag')) why.push('a tag over a tip');
        const ribbon = report.layout.texts.find((t) => t.item === 'ticker');
        const air = ribbon ? ribbon.box[1] - Math.max(...report.layout.texts.filter((t) => t !== ribbon).map((t) => t.box[1] + t.box[3])) : RIBBON_AIR;
        if (air < RIBBON_AIR) why.push(`${air} px over the ribbon`);
        const low = report.layout.texts.filter((t) => t.contrast !== null && t.contrast < (t.item === 'headline' ? limits.title_contrast : limits.text_contrast));
        if (low.length) why.push(...low.map((t) => `${t.item}: contrast ${t.contrast}`));
        if (why.length || !body || !wasRead(report.layout, 'text')) wrong.push({long: text.length, extra, why, scale: report.smallest_text_scale, body});
      }
    expect(wrong.length === 0, `${variant.id}: a tip of ${tips.map((t) => t.length).join(' and of ')} characters, whole in ${family ?? 'its faces'}`, wrong);
  }

// a cut-out is seen whole in every recipe with a window, whatever its shape and that of its frame,
// and a ribbon of one phrase goes from edge to edge
const cutouts = {
  tall: '<path d="M110 0H190V300H300V360H270V700H230V360H70V700H30V360H0V300H110Z" fill="#c96a3d"/>|300|700',
  wide: '<path d="M0 100H60V0H640V100H700V260H0Z" fill="#c96a3d"/>|700|260',
  square: '<path d="M0 0H400V400H0Z" fill="#c96a3d"/>|400|400',
};
const margin = 80; // empty border of the image: it is not the product
for (const [name, drawing] of Object.entries(cutouts)) {
  const [d, w, h] = drawing.split('|');
  cutouts[name] = await upload(`<svg xmlns="http://www.w3.org/2000/svg" width="${+w + 2 * margin}" height="${+h + 2 * margin}" viewBox="${-margin} ${-margin} ${+w + 2 * margin} ${+h + 2 * margin}">${d}</svg>`);
}
const onePhrase = {ticker: ['Hecho a mano']};
for (const variant of layouts.filter(isProduct))
  for (const frame of library.variants.includes(variant) ? ['disc', 'arch', 'rounded', 'blob', 'cutout_glow', 'cutout_sun'] : ['disc', 'arch', 'cutout_glow'])
    for (const [name, photo] of Object.entries(cutouts)) {
      if (!mine()) continue;
      const system = withRecipe(variant.piece, variant.recipe, (s) => {
        s.components.product_frame.variant = frame;
        s.components.stamp.variant = {tall: 'circle_ring', wide: 'starburst', square: 'scallop'}[name];
      });
      const {report} = await draw(system, variant.piece, {...content, ...onePhrase, product: {...content.product, photo, cutout: true, stamp: {big: '300 ml', small: 'artesanal'}}});
      const {cutout, texts: drawn} = report.layout;
      expect(cutout?.hidden === 0 && cutout.box[2] * cutout.box[3] > 60_000 && drawn.every((t) => t.cut === 0), `${variant.id}: a ${name} cut-out is whole in a ${frame}`, {cutout, ...seen(report)});
    }
// and a photo with its background too: its frame has its shape, on the canvas, whatever the style's
const photos = {'9:16': 9 / 16, '4:5': 4 / 5, '16:9': 16 / 9};
for (const variant of layouts.filter(isProduct))
  for (const frame of ['disc', 'arch', 'rounded', 'blob', 'cutout_glow']) {
    if (!mine()) continue;
    for (const [name, aspect] of Object.entries(photos)) {
      const photo = await shape(Math.round(900 * aspect), 900);
      const system = withRecipe(variant.piece, variant.recipe, (s) => {
        s.components.product_frame.variant = frame;
        s.shapes.tilt_deg = 0; // the box of a turned frame is wider than the frame
      });
      const {report} = await draw(system, variant.piece, {...content, product: {...content.product, photo}});
      const [x, y, w, h] = report.layout.product;
      const box = variant.recipe.blocks.find((b) => b.type === 'product').box;
      const border = Math.round(Math.min(Math.min(1080 - 32, (box[0] + box[2]) * 1080) - box[0] * 1080, box[3] * HEIGHT[variant.format]) * 0.024);
      const crossing = report.layout.texts.filter((t) => t.item !== 'stamp' && (t.on_product > limits.text_on_product || t.crossed > limits.crossed_text));
      const ok = Math.abs((w - 2 * border) / (h - 2 * border) / aspect - 1) < 0.02 && x >= 24 && x + w <= 1056 && y >= 0 && y + h <= HEIGHT[variant.format] && !crossing.length;
      expect(ok, `${variant.id}: a ${name} photo is seen whole in a ${frame}`, {box: [x, y, w, h], border, crossing});
    }
  }
if (mine()) {
  const old = readJson(python, 'tests', 'fixtures', 'brand_style_compiled.library_v2.json').document;
  const {report} = await draw(old, 'product_hero', {...content, product: {...content.product, photo: await shape(1600, 900)}});
  expect(report.layout.product[2] === report.layout.product[3], 'a style saved with library v2 keeps filling its round frame', report.layout.product);
}
// a script face goes past its own width: its last stroke stays inside the points of the seal
for (const seal of ['starburst', 'scallop']) {
  if (!mine()) continue;
  const system = withRecipe('product_hero', recipeOf('product_hero.center'), (s) => {
    Object.assign(s.typography.display, {family: 'Lobster', weight: 400, uppercase: true});
    s.components.stamp.variant = seal;
  });
  const {report} = await draw(system, 'product_hero', {...content, product: {...content.product, stamp: {big: '300 ml', small: 'mermeladas'}}});
  expect(uncut(report), `the last stroke of a script face stays inside a ${seal}`, seen(report));
}
const ribbon = async (system, piece) => {
  const {width, bpp: channels, pixels: data} = decodePng(await (await draw(system, piece, {...content, ...onePhrase, hours: {...content.hours, ...onePhrase}, story: {...content.story, ...onePhrase}})).png());
  const [, y, , h] = system.recipes[piece].blocks.find((b) => b.type === 'ticker').box;
  const H = HEIGHT[system.recipes[piece].format];
  const at = (x, row) => [0, 1, 2].map((c) => data[(row * width + x) * channels + c]);
  // the last column with a letter on the band
  let last = 0;
  for (let row = Math.round((y + h * 0.3) * H); row < (y + h * 0.7) * H; row++)
    for (let x = 0; x < width; x++) if (at(x, row).some((v, c) => Math.abs(v - at(0, Math.round((y + h * 0.08) * H))[c]) > 60)) last = Math.max(last, x);
  return last;
};
for (const variant of layouts.filter((v) => v.recipe.blocks.some((b) => b.type === 'ticker'))) {
  if (!mine()) continue;
  const last = await ribbon(withRecipe(variant.piece, variant.recipe), variant.piece);
  expect(last > 1080 - 60, `${variant.id}: a ribbon of one phrase reaches the edge`, last);
}

// an outlined line is drawn only when it can be read, and measured as what it is
const outlined = async (piece, id, title, second, [family, weight] = ['Archivo Black', 400]) =>
  (await draw(withRecipe(piece, recipeOf(id), (s) => {
    s.components.headline.variant = 'outline_second';
    s.components.headline.second_color = 'accent';
    s.colors.accent = second;
    Object.assign(s.typography.display, {family, weight});
  }), piece, {...content, hours: {...content.hours, title}, story: {...content.story, title}})).report.layout.texts.find((t) => t.item === 'headline');
if (mine()) {
  const {outline_min_px: minPx, outline_min_contrast: minContrast} = library.legibility;
  const strong = await outlined('hours', 'hours.icon_corner', 'Horario|nuevo', '#ffffff');
  expect(strong.outline?.px >= minPx && strong.outline.contrast >= minContrast, 'a large outline in full contrast stays an outline', strong);
  const small = await outlined('hours', 'hours.icon_corner', 'Horario|interdepartamental', '#ffffff');
  expect(small.outline === null, `an outline under ${minPx} px is drawn filled`, small);
  const faint = await outlined('hours', 'hours.icon_corner', 'Horario|nuevo', '#4f7fc4');
  expect(faint.outline === null, `an outline under ${minContrast}:1 is drawn filled`, faint);
}

// every face of the list: accents, tildes and tails of a title clear the tag, the band and each
// other, and an outlined title has no lines inside its letters
const faces = Object.entries(readJson(python, 'src', 'qualify_creative', 'brand_system', 'fonts.v1.json').families);
/** Px of the contour that lie deep inside the filled letters of the same title. */
const seams = (outline, filled) => {
  const [a, b] = [decodePng(outline), decodePng(filled)];
  const white = (png, x, y) => png.pixels[(y * png.width + x) * png.bpp] > 200;
  let inside = 0;
  for (let y = 300; y < 950; y++)
    for (let x = 60; x < 1020; x++) {
      if (!white(a, x, y)) continue;
      let deep = true;
      for (let dy = -9; deep && dy <= 9; dy += 3) for (let dx = -9; deep && dx <= 9; dx += 3) deep = white(b, x + dx, y + dy);
      if (deep) inside++;
    }
  return inside;
};
const filled = [];
for (const [family, {weights}] of faces) {
  if (!mine()) continue;
  const style = (change) => (s) => {
    for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight: Math.max(...weights)});
    s.components.headline.second_color = 'accent';
    change(s);
  };
  const title = 'Ñoquis y ají|¡Ágil Ídolo gypqj!';
  const band = withRecipe('hours', recipeOf('hours.icon_corner'), style((s) => (s.components.headline.variant = 'highlight_second')));
  const {report} = await draw(band, 'hours', {...content, hours: {...content.hours, title}});
  expect(apart(report.layout) && report.smallest_text_scale >= library.min_text_scale, `${family}: accents and tails clear of the tag and the band`, report.layout.overlaps);
  // a title alone, its first line in the colour of the ground: only the second one is seen
  const alone = {format: '4:5', blocks: [{type: 'text_stack', box: [0.07, 0.25, 0.86, 0.4], items: [{type: 'headline', slot: 'hours.title', size: 170}]}]};
  const plainTitle = (variant) => draw(withRecipe('hours', alone, style((s) => {
    Object.assign(s.components.headline, {variant, first_color: 'background'});
    Object.assign(s.colors, {accent: '#ffffff', background: '#101010', background_alt: '#101010', background_edge: '#101010', shadow: '#101010'});
    Object.assign(s.background, {base: 'solid', layers: []});
    s.shapes.shadow = 'none';
  })), 'hours', {...content, hours: {...content.hours, title: 'Hoy|Tabaké'}});
  const drawn = await plainTitle('outline_second');
  const contour = drawn.report.layout.texts.find((t) => t.item === 'headline').outline;
  if (!contour) filled.push(family);
  const lines = contour ? seams(await drawn.png(), await (await plainTitle('two_tone_stacked')).png()) : 0;
  expect(lines < 24, `${family}: no lines inside an outlined title`, lines);
}
console.log(`      ${filled.length} of ${faces.length} faces are filled instead of outlined: ${filled.join(', ')}`);

if (mine()) {
  const seamed = await outlined('hours', 'hours.icon_corner', 'Horario|nuevo', '#ffffff', ['Unbounded', 900]);
  expect(seamed.outline === null, 'a face with seams inside its letters is drawn filled', seamed);
}

// the same layouts broken on purpose: the measure has to notice
if (mine()) {
  const headline = (layout) => layout.texts.find((t) => t.item === 'headline');
  // the photo here is landscape: the box moved on purpose has to be the one that is drawn
  const ownBoxes = (blocks) => blocks.forEach((b) => (b.wide_photo_box = null));
  const onLogo = await draw(withRecipe('product_hero', recipeOf('product_hero.title_top'), (_, blocks) => (blocks.find((b) => b.type === 'logo').box = [0.25, 0.1, 0.14, 0.112])), 'product_hero', content);
  expect(headline(onLogo.report.layout).on_logo > 0.05, 'a title over the logo is measured', onLogo.report.layout);
  const onProduct = await draw(withRecipe('product_hero', recipeOf('product_hero.side'), (s, blocks) => {
    s.components.product_frame.variant = 'disc';
    ownBoxes(blocks);
    blocks.find((b) => b.type === 'product').box = [0.3, 0.1, 0.6, 0.48];
  }), 'product_hero', content);
  expect(headline(onProduct.report.layout).crossed > 0.1, 'a title over the product is measured', onProduct.report.layout);
  const texts = (drawn, item) => drawn.report.layout.texts.find((t) => t.item === item);
  // a tag, a seal and a sparkle put on a text on purpose
  const nearTag = await draw(withRecipe('hours', recipeOf('hours.icon_corner'), (_, blocks) => blocks.push({type: 'text_stack', box: [0.07, 0.3, 0.5, 0.1], z: 9, items: [{type: 'tag', text: 'Encima', size: 36}]})), 'hours', content);
  expect(nearTag.report.layout.overlaps?.some((o) => o.text === 'headline line 1' && o.over === 'tag'), 'a tag over the first line of a title is measured', nearTag.report.layout.overlaps);
  const onTitle = await draw(withRecipe('product_hero', recipeOf('product_hero.side'), (_, blocks) => {
    ownBoxes(blocks);
    blocks.find((b) => b.type === 'stamp').box = [0.3, 0.1, 0.19, 0.152];
  }), 'product_hero', content);
  expect(onTitle.report.layout.overlaps?.some((o) => o.text.startsWith('headline') && o.over === 'stamp'), 'a seal over a title is measured', onTitle.report.layout.overlaps);
  // a text over the notch, a star cut short, a product half out of the canvas or under the seal
  const overNotch = await draw(withRecipe('product_hero', recipeOf('product_hero.center'), (s, blocks) => {
    inFace(wideFaces[0], false, 'pennant')(s, blocks);
    blocks.push({type: 'text_stack', box: [0.75, 0.05, 0.4, 0.06], z: 9, items: [{type: 'flag', slot: 'hours.range', size: 60}]});
  }), 'product_hero', content);
  expect(texts(overNotch, 'flag').cut > 0.05, 'a text off the canvas is measured as cut', texts(overNotch, 'flag'));
  const sealed = await draw(withRecipe('product_hero', recipeOf('product_hero.center'), (s, blocks) => {
    s.components.product_frame.variant = 'disc';
    blocks.push({type: 'stamp', slot: 'late.stamp', box: [0.4, 0.3, 0.19, 0.152], z: 9});
  }), 'product_hero', {...content, product: {...content.product, photo: cutouts.square, cutout: true}, late: {stamp: {big: '40', small: 'cm'}}});
  expect(sealed.report.layout.cutout.hidden === 0, 'a seal in the middle of the window moves the product', sealed.report.layout.cutout);
  const sparkles = async (box) => (await draw(withRecipe('product_hero', recipeOf('product_hero.side'), (_, blocks) => {
    ownBoxes(blocks);
    blocks.splice(0, blocks.length, ...blocks.filter((b) => b.type !== 'sparkle'), {type: 'sparkle', box, z: 5});
  }), 'product_hero', content)).report.layout;
  const [free, crowded] = [await sparkles([0.02, 0.86, 0.04, 0.03]), await sparkles([0.1, 0.62, 0.06, 0.048])];
  expect(free.ornaments?.length === 1 && crowded.ornaments?.length === 0, 'an ornament against a price is not drawn', {free: free.ornaments, crowded: crowded.ornaments});
  // what counts of a price or a tag is its whole banner, not only its letters
  const bannerRecipe = (item, box) => (s, blocks) => {
    s.components.product_frame.variant = 'rounded';
    s.shapes.tilt_deg = 0;
    s.components.price.variant = 'badge';
    s.components.tag.variant = 'pill';
    // no description in this recipe: the box asked for here, not the one of its missing texts
    Object.assign(blocks.find((b) => b.type === 'product'), {box: [0.5, 0.4, 0.4, 0.3], fill: false, no_price_box: null, no_text_box: null, alone_box: null});
    blocks.splice(0, blocks.length, ...blocks.filter((b) => b.type === 'product' || b.type === 'logo'), {type: 'text_stack', box, z: 9, items: [item]});
  };
  for (const [name, item] of [['price', {type: 'price', slot: 'product.price', size: 90}], ['tag', {type: 'tag', text: 'Recién regados', size: 60}]]) {
    const at = async (x) => texts(await draw(withRecipe('product_hero', recipeOf('product_hero.center'), bannerRecipe(item, [x, 0.5, 0.5, 0.2])), 'product_hero', {...content, product: {...content.product, price_ref: null}}), name);
    const away = await at(0.02);
    const width = away.box[2] / 1080;
    const edge = await at(0.5 - width + 0.015); // only the padding of the banner is over the photo
    expect(away.crossed === 0 && edge.crossed > 0.01 && edge.crossed < 0.1, `the padding of a ${name} over the product is measured`, {away, edge});
  }
  // the size of a text is the one it is drawn at, with the shrink of its stack
  const tight = await draw(withRecipe('product_hero', recipeOf('product_hero.center'), (_, blocks) => (blocks.find((b) => b.type === 'text_stack').box[3] = 0.15)), 'product_hero', content);
  const body = texts(tight, 'body');
  expect(tight.report.smallest_text_scale < 0.8 && Math.abs(body.px - 40 * tight.report.smallest_text_scale) < 1, 'the size of a text counts the shrink of its block', {body, scale: tight.report.smallest_text_scale});
  // a cut-out counts only where it is opaque: this one is empty but for its right half and its foot
  const halfPlant = await upload('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="0 0 600 600"><path d="M300 0H600V600H0V570H300Z" fill="#2f9e6e"/></svg>');
  const overHalf = async (x) => texts(await draw(withRecipe('product_hero', recipeOf('product_hero.center'), (s, blocks) => {
    bannerRecipe({type: 'body', slot: 'product.description', size: 40}, [x, 0.45, 0.18, 0.2])(s, blocks);
    s.components.product_frame.variant = 'cutout_glow';
    blocks.find((b) => b.type === 'product').box = [0.1, 0.3, 0.8, 0.5];
  }), 'product_hero', {...content, product: {...content.product, photo: halfPlant, cutout: true}}), 'body');
  const [empty, solid] = [await overHalf(0.2), await overHalf(0.6)];
  expect(empty.crossed === 0 && solid.crossed > 0.9, 'a cut-out counts only where it has something', {empty, solid});
  const hidden = await draw(withRecipe('story', recipeOf('story.full_photo'), (_, blocks) => (blocks.find((b) => b.type === 'photo').veil = [{color: 'background', alpha: 0.6, at: 0}])), 'story', content);
  expect(hidden.report.layout.photo.clear === 0 && headline(hidden.report.layout).contrast < 4.5, 'a photo behind a flat veil: hidden, and its texts not safe', hidden.report.layout);
}

// a list of payment methods: drawn as ever without the rules, readable with them
if (mine()) {
  const ported = readJson(pictures, 'style.json');
  const payments = {payments_title: 'Formas de pago', payments: [{title: 'En el local', items: [{label: 'Marca clara', logo: lightLogo, sub: 'débito y crédito'}]}], ticker};
  /** Share of the white shapes whose left edge has contrast 3 with what is behind them. */
  const readable = (png) => {
    const {width, height, bpp: channels, pixels: data} = decodePng(png);
    const lum = (i) => [0.2126, 0.7152, 0.0722].reduce((sum, k, c) => {
      const v = data[i + c] / 255;
      return sum + k * (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    }, 0);
    const white = (i) => data[i] === 255 && data[i + 1] === 255 && data[i + 2] === 255;
    let [edges, clear] = [0, 0];
    for (let y = 0; y < height; y++)
      for (let x = 4; x < width; x++) {
        const i = (y * width + x) * channels;
        if (!white(i) || white(i - channels)) continue;
        edges++;
        if (1.05 / (lum(i - 4 * channels) + 0.05) >= 3) clear++;
      }
    return edges ? clear / edges : 0;
  };
  const plain = await draw(ported, 'payments', payments);
  expect(plain.report.layout === null, 'a style without the rules is not measured', plain.report.layout);
  expect(readable(await plain.png()) < 0.5, 'a style without the rules keeps the light logo as it was', null);
  const ruled = await draw({...ported, legibility: library.legibility}, 'payments', payments);
  const list = ruled.report.layout.texts.find((t) => t.item === 'list');
  expect(list.px >= 30, 'the small line of a payment method reaches 30 px', list);
  expect(readable(await ruled.png()) > 0.9, 'a light payment logo gets a ground it is seen on', null);
}

// what a logo draws fills its badge without touching the edge, whatever the margin of its file
if (mine()) {
  const near = (hex) => {
    const rgb = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
    return (data, i) => rgb.every((v, c) => Math.abs(v - data[i + c]) < 40);
  };
  const red = '<rect x="Xpx" y="Ypx" width="300" height="200" fill="#e5484d"/>';
  const files = {
    'with a see-through margin': `<svg xmlns="http://www.w3.org/2000/svg" width="900" height="700" viewBox="0 0 900 700">${red.replace('X', 150).replace('Y', 400)}</svg>`,
    'opaque with a flat ground': `<svg xmlns="http://www.w3.org/2000/svg" width="900" height="700" viewBox="0 0 900 700"><rect width="900" height="700" fill="#d9f2e3"/>${red.replace('X', 420).replace('Y', 60)}</svg>`,
  };
  for (const [name, svg] of Object.entries(files)) {
    const image = await upload(svg.replaceAll('px"', '"'));
    const drawn = await draw(withRecipe('product_hero', recipeOf('product_hero.center'), (s) => Object.assign(s.components.logo, {variant: 'on_badge', badge: 'surface'})), 'product_hero', {...content, brand: {logo: image}});
    const {width, bpp, pixels} = decodePng(await drawn.png());
    const [x, y, w, h] = drawn.report.layout.logo;
    const isRed = near('#e5484d');
    let far = 0;
    for (let py = y; py < y + h; py++) for (let px = x; px < x + w; px++) if (isRed(pixels, (py * width + px) * bpp)) far = Math.max(far, Math.hypot(px + 0.5 - x - w / 2, py + 0.5 - y - h / 2) / (w / 2));
    expect(far > 0.82 && far < 0.93, `a logo ${name} fills its badge and leaves its edge free`, {far, logo: drawn.report.layout.logo});
    const plain = await draw(withRecipe('product_hero', recipeOf('product_hero.center'), (s) => (s.components.logo.variant = 'plain')), 'product_hero', {...content, brand: {logo: image}});
    if (name.includes('see-through')) expect(Math.abs(plain.report.layout.logo[2] / plain.report.layout.logo[3] - 1.5) < 0.03 && plain.report.layout.logo[2] >= 150, `a plain logo ${name} takes its box`, plain.report.layout.logo);
  }
}

// a logo made of few pixels is not drawn at more than twice its size
if (mine()) {
  const chunk = (name, data) => {
    const said = Buffer.concat([Buffer.from(name), data]);
    const [size, sum] = [Buffer.alloc(4), Buffer.alloc(4)];
    size.writeUInt32BE(data.length);
    sum.writeUInt32BE(zlib.crc32(said));
    return Buffer.concat([size, said, sum]);
  };
  const png = (side) => {
    const head = Buffer.from([0, 0, 0, side, 0, 0, 0, side, 8, 2, 0, 0, 0]);
    const line = Buffer.from([0, ...Array(side).fill([0xe5, 0x48, 0x4d]).flat()]);
    return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', head), chunk('IDAT', zlib.deflateSync(Buffer.concat(Array(side).fill(line)))), chunk('IEND', Buffer.alloc(0))]);
  };
  for (const [side, least, most, onBadge] of [[30, 58, 61, 56], [200, 100, 400, 80]]) {
    const image = await upload(png(side), 'image/png');
    const of = (variant) => draw(withRecipe('product_hero', recipeOf('product_hero.center'), (s) => Object.assign(s.components.logo, {variant, badge: 'surface'})), 'product_hero', {...content, brand: {logo: image}});
    const {logo: plain} = (await of('plain')).report.layout;
    expect(plain[2] >= least && plain[2] <= most, `a logo of ${side} px is not enlarged more than twice`, plain);
    const badged = await of('on_badge');
    const {width, bpp, pixels} = decodePng(await badged.png());
    const [x, y, w, h] = badged.report.layout.logo;
    const reds = [];
    for (let py = y; py < y + h; py++) for (let px = x; px < x + w; px++) if ([0xe5, 0x48, 0x4d].every((v, c) => Math.abs(v - pixels[(py * width + px) * bpp + c]) < 20)) reds.push(px);
    const [from, to] = reds.reduce(([a, b], px) => [Math.min(a, px), Math.max(b, px)], [Infinity, 0]);
    expect(to - from >= onBadge && to - from <= Math.min(most, w) && Math.abs((from + to) / 2 - x - w / 2) < 3, `nor on its badge, where it stays in the middle (${side} px)`, {from, to, badge: badged.report.layout.logo});
  }
}

// a tilted ticket has nothing under its corners; the amount of a circle keeps air to its edge
for (const [family, weight] of [['Poppins', 900], ['Unbounded', 900], ['Barlow Condensed', 700], ['Shrikhand', 400]]) {
  if (!mine()) continue;
  const priced = (variant, amount, change = () => {}) => draw(withRecipe('product_hero', recipeOf('product_hero.side'), (s, blocks) => {
    Object.assign(s.typography.display, {family, weight, uppercase: false});
    Object.assign(s.components.price, {variant, fill: 'accent', ink: 'on_accent'});
    Object.assign(s.colors, {accent: '#ffe14d', on_accent: '#0000ff'});
    s.shapes.tilt_deg = -4;
    change(s, blocks);
  }), 'product_hero', {...without(['product.description', 'product.price_ref', 'product.stamp']), product: {photo: plant, cutout: true, title: 'Helecho', price: {amount, symbol: '$', code: 'COP'}}});
  /** How far the blue of the price goes from its middle, in widths, or how much there is at its corners. */
  const blues = async (drawn, atCorners) => {
    const {width, bpp, pixels} = decodePng(await drawn.png());
    const [x, y, w, h] = drawn.report.layout.texts.find((t) => t.item === 'price').box;
    let [most, there] = [0, 0];
    for (let py = y; py < y + h; py++)
      for (let px = x; px < x + w; px++) {
        const i = (py * width + px) * bpp;
        if (!(pixels[i + 2] > 170 && pixels[i] < 90 && pixels[i + 1] < 90)) continue;
        most = Math.max(most, Math.hypot(px + 0.5 - x - w / 2, py + 0.5 - y - h / 2) / w);
        if (Math.min(px - x, x + w - px) < 40 && Math.min(py - y, y + h - py) < 40) there++;
      }
    return atCorners ? there : most;
  };
  const [clean, before] = [await blues(await priced('ticket', '48.000'), true), await blues(await priced('ticket', '48.000', (s) => (s.legibility.clean_price = false)), true)];
  // a figure may reach a corner too: what counts is what the dashes added
  expect(before - clean > (family === 'Barlow Condensed' ? -1 : 15), `a tilted ticket of ${family} shows no dashes at its corners`, {clean, before});
  for (const amount of ['7', '14,00', '48.000']) {
    const drawn = await priced('circle', amount);
    const {box} = drawn.report.layout.texts.find((t) => t.item === 'price');
    const round = Math.abs(box[2] - box[3]) <= 2;
    const far = round ? await blues(drawn, false) : 0;
    expect(drawn.report.price_drawn !== false && far < 0.46, `a price of ${amount} in a circle of ${family} keeps its air`, {far, box});
    if (amount === '7') expect(round, `a short price of ${family} is drawn in its circle`, box);
  }
}

// a landscape photo takes the room of its piece, and no star is drawn on its frame
for (const [name, photo] of Object.entries({'3:2': await shape(1200, 800), '16:9': await shape(1600, 900), '4:3': await shape(1200, 900)})) {
  if (!mine()) continue;
  const variant = layouts.find((v) => v.id === 'product_hero.side');
  const {description, kicker, price} = content.product;
  for (const [says, product] of Object.entries({all: {description, kicker, price}, 'no price': {description}, 'no text': {price}, 'two prices': {description, price, price_ref: 'US$ 12,50'}, 'a seal': {description, price, stamp: content.product.stamp}}))
    for (const phrases of [ticker, []]) {
      const {report} = await draw(withRecipe('product_hero', variant.recipe, (s) => (s.shapes.tilt_deg = 0)), 'product_hero', {...content, ticker: phrases, product: {title: 'Helecho|de Boston', photo, ...product}});
      const {layout} = report;
      const [x, y, w, h] = layout.product;
      const why = refused(report, variant, Boolean(product.price));
      expect(!why.length && w * h >= 1.2 * 572 * (572 / (photo && Number(name.split(':')[0]) / Number(name.split(':')[1]))) && 1350 - y - h <= 0.19 * 1350, `a ${name} photo with ${says}${phrases.length ? '' : ' and no ribbon'} takes its room`, {why, product: layout.product, texts: layout.texts.map((t) => [t.item, t.box])});
      const on = layout.ornaments.filter(({box: [a, b, c, d]}) => a < x + w && x < a + c && b < y + h && y < b + d);
      expect(on.length === 0, `no star on the frame of a ${name} photo with ${says}`, on);
    }
}

// the texts that go up to a title stay clear of its tails: the ones of Pacifico hang far under its line
if (mine()) {
  for (const id of ['product_hero.side', 'product_story.side', 'product_story.title_top']) {
    const variant = layouts.find((v) => v.id === id);
    const system = withRecipe(variant.piece, variant.recipe, (s) => Object.assign(s.typography.display, {family: 'Pacifico', weight: 400, uppercase: false}));
    const {layout} = (await draw(system, variant.piece, {...content, product: {title: 'Cuida a|tu perro', photo: place, description: 'Cámbiale el agua a tu perro varias veces al día', price: content.product.price}})).report;
    expect(apart(layout), `${id}: a description goes up to a title of Pacifico and does not touch it`, {overlaps: layout.overlaps, texts: layout.texts.map((t) => [t.item, t.box])});
  }
}

// around such a photo, the longest seal, price and text of the widest faces fit as beside any other
for (const [family, weight] of [['Syne', 800], ['Unbounded', 900]])
  for (const [name, photo] of Object.entries({'3:2': await shape(1200, 800), '16:9': await shape(1600, 900), '5:2': await shape(1500, 600)})) {
    if (!mine()) continue;
    const variant = layouts.find((v) => v.id === 'product_hero.side');
    const system = withRecipe('product_hero', variant.recipe, (s) => {
      for (const role of ['display', 'body', 'label']) Object.assign(s.typography[role], {family, weight});
      s.components.price.variant = 'badge';
    });
    const said = {title: 'Helecho', photo, description: 'Riego cada ocho días, sombra y tierra fresca, con su maceta', price: {amount: '9.999.999', symbol: 'Bs. ', code: 'VES'}, price_ref: 'US$ 999,99'};
    for (const [says, stamp] of Object.entries({'a long seal': {big: '300 ml', small: 'mermeladas'}, 'no seal': undefined})) {
      const {report} = await draw(system, 'product_hero', {...content, product: {...said, stamp}});
      const why = refused(report, variant, true);
      expect(!why.length, `a ${name} photo with the longest texts of ${family} and ${says} passes`, {why, scale: report.smallest_text_scale, texts: report.layout.texts});
    }
  }

if (failures.length) {
  console.error(`\n${failures.join('\n')}`);
  process.exit(1);
}
