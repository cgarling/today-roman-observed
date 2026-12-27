import { cornersOnSky, tangentPlane, touches, unit } from "./geometry.js";

const FILTERS = ["F062", "F087", "F106", "F129", "F146", "F158", "F184", "F213", "GRISM", "PRISM"];
const PRODUCT = "https://mast.stsci.edu/search/roman/api/v0.1/retrieve_product?product_name=";
const main = document.querySelector("#main");
let index, programs, fields, corners, catalog;

async function getJSON(path) {
  const reply = await fetch(path, { cache: "no-cache" });
  if (!reply.ok) throw new Error(`${path}: ${reply.status}`);
  return reply.json();
}

// element("a", {href: "#"}, "text", child, ...); null children are skipped
function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children.flat().filter(child => child !== null));
  return node;
}

function shape(tag, attributes, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

const table = (heads, rows, numbers = []) => element("div", { class: "table" }, element("table", {},
  element("thead", {}, element("tr", {}, heads.map((h, i) => element("th", numbers.includes(i) ? { class: "number" } : {}, h)))),
  element("tbody", {}, rows.map(row => element("tr", {}, row.map((cell, i) => element("td", numbers.includes(i) ? { class: "number" } : {}, cell)))))));

const plural = (n, word) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;
const clock = time => time.slice(11, 16);
const hasL2 = exposure => /\b2\b/.test(exposure.levels ?? "");
const total = exposures => exposures.reduce((sum, e) => sum + (e.exptime ?? 0), 0);
const duration = seconds => seconds >= 3600 ? `${(seconds / 3600).toFixed(1)} h` : seconds >= 60 ? `${(seconds / 60).toFixed(1)} min` : `${seconds.toFixed(0)} s`;
const typeName = type => ({ WFI_IMAGE: "imaging", WFI_SPECTRAL: "spectroscopy", WFI_WFSC: "wavefront sensing" })[type] ?? type;
const filterRank = filter => (FILTERS.indexOf(filter) + 100) % 100;

function sexagesimal(value, digits) {
  const units = Math.round(Math.abs(value) * 3600 * 10 ** digits), seconds = units / 10 ** digits;
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60].map(x => String(x).padStart(2, "0")).join(":")
    + ":" + (seconds % 60).toFixed(digits).padStart(digits ? digits + 3 : 2, "0");
}
const hms = ra => sexagesimal(ra / 15, 1), dms = dec => (dec < 0 ? "-" : "+") + sexagesimal(dec, 0);

function groupBy(items, key) {
  const groups = new Map();
  for (const item of items) {
    const k = key(item);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(item);
  }
  return groups;
}

async function loadDay(date) {
  const { columns, rows } = await getJSON(`data/${date}.json`);
  return rows.map(row => ({ date, ...Object.fromEntries(columns.map((column, i) => [column, row[i]])) }));
}

// --- footprint plot ---

// Exposures at one pointing (within about 1 arcsec and 0.01 deg of roll) share an outline.
function pointings(exposures, plane) {
  const groups = groupBy(exposures, e => [e.ra_v1.toFixed(3), e.dec_v1.toFixed(3), e.pa_v3.toFixed(2)].join());
  return [...groups.values()].map(members => ({
    members, detectors: cornersOnSky(corners, members[0].ra_v1, members[0].dec_v1, members[0].pa_v3).map(d => d.map(plane)) }));
}

function objectsNear(field, plane, outlines, box) {
  const polygons = outlines.flatMap(outline => outline.detectors);
  const found = [];
  for (const [name, other, common, type, ra, dec, size] of catalog) {
    const radius = size / 120;
    if (Math.abs(dec - field.dec) > field.size + radius) continue;
    const point = plane(unit(ra, dec));
    if (!point || point[0] < box.x - radius || point[0] > box.x + box.width + radius || point[1] < box.y - radius || point[1] > box.y + box.width + radius) continue;
    found.push({ name, other, common, type, size, point, observed: polygons.some(polygon => touches(point, radius, polygon)) });
  }
  const rank = o => (o.name.startsWith("M ") ? 1e6 : 0) + (o.observed ? 1e4 : 0) + o.size;
  return found.sort((a, b) => rank(b) - rank(a));
}

// Draws RA and Dec lines; returns the boxes of their labels.
function grid(svg, field, plane, box, px) {
  const labels = [];
  const spacing = [10, 5, 2, 1, 0.5, 0.2, 0.1].find(s => box.width / s >= 3) ?? 0.1;
  const cosine = Math.max(Math.cos(field.dec * Math.PI / 180), 0.02);
  const raSpacing = [90, 45, 30, 15, 10, 5, 2, 1, 0.5, 0.2, 0.1].find(s => box.width / cosine / s >= 3) ?? 0.1;
  const decimals = s => s < 1 ? 1 : 0;
  const draw = (points, label, along) => {
    const path = points.map(plane).filter(Boolean);
    svg.append(shape("polyline", { points: path.map(p => p.join()).join(" "), fill: "none", stroke: "#fff", "stroke-opacity": .22, "stroke-width": px }));
    // Label where the line meets the bottom (RA) or left (Dec) edge.
    const edge = along ? box.x : box.y + box.width, k = along ? 0 : 1;
    const i = path.findIndex((p, n) => n && (p[k] - edge) * (path[n - 1][k] - edge) <= 0 && p[k] !== path[n - 1][k]);
    if (i < 0) return;
    const [a, b] = [path[i - 1], path[i]], t = (edge - a[k]) / (b[k] - a[k]), other = a[1 - k] + t * (b[1 - k] - a[1 - k]);
    const at = along ? [box.x + 6 * px, other - 4 * px] : [other + 4 * px, edge - 7 * px];
    if (at[0] > box.x + box.width - 45 * px || at[1] < box.y + 15 * px || (along && at[1] > box.y + box.width - 25 * px) || at[0] < box.x) return;
    svg.append(shape("text", { x: at[0], y: at[1], fill: "#d6d6d6", "font-size": 12 * px }, label));
    labels.push({ x: at[0], y: at[1] - 11 * px, w: 45 * px, h: 14 * px });
  };
  const steps = n => Array.from({ length: n + 1 }, (_, i) => i / n);
  const reach = box.width * 1.5, raReach = Math.min(reach / cosine, 180);
  for (let d = Math.ceil((field.dec - reach) / spacing) * spacing; d <= field.dec + reach; d += spacing)
    if (Math.abs(d) < 90) draw(steps(120).map(t => unit(field.ra + raReach * (2 * t - 1), d)), `${d < -1e-9 ? "" : "+"}${d.toFixed(decimals(spacing))}°`, true);
  for (let r = Math.ceil((field.ra - raReach) / raSpacing) * raSpacing; r < field.ra + raReach; r += raSpacing)
    draw(steps(120).map(t => unit(r, Math.max(-90, Math.min(90, field.dec + reach * (2 * t - 1))))), `${((r + 360) % 360).toFixed(decimals(raSpacing))}°`, false);
  return labels;
}

function plotField(field, exposures) {
  const plane = tangentPlane(field.ra, field.dec), outlines = pointings(exposures, plane);
  const all = outlines.flatMap(o => o.detectors).flat();
  const low = k => Math.min(...all.map(p => p[k])), high = k => Math.max(...all.map(p => p[k]));
  const width = 1.12 * Math.max(high(0) - low(0), high(1) - low(1));
  const box = { x: (low(0) + high(0) - width) / 2, y: (low(1) + high(1) - width) / 2, width };
  const px = width / 560;     // one screen pixel, about, in degrees
  const near = objectsNear(field, plane, outlines, box);
  const svg = shape("svg", { viewBox: `${box.x} ${box.y} ${width} ${width}`, role: "img",
    "aria-label": `Sky map: ${plural(outlines.length, "pointing")} of Roman's 18 detectors around RA ${field.ra}, Dec ${field.dec}` });
  if (field.image) {
    const s = field.image_size, half = Math.tan(s / 2 * Math.PI / 180) * 180 / Math.PI;
    svg.append(shape("image", { href: `data/sky/${field.image}`, x: -half, y: -half, width: 2 * half, height: 2 * half, preserveAspectRatio: "none", opacity: .75 }));
  }
  const labels = grid(svg, field, plane, box, px);
  for (const { members, detectors } of outlines) {
    const path = shape("path", { d: detectors.map(d => `M${d.map(p => p.join()).join("L")}Z`).join(""), fill: "#c98500",
      "fill-opacity": Math.max(.02, .16 / outlines.length), stroke: "#eda100",
      "stroke-width": (outlines.length > 10 ? .8 : 1.5) * px, "stroke-opacity": Math.max(.3, 1 / Math.cbrt(outlines.length)) });
    const filters = [...groupBy(members, e => e.filter)].map(([f, m]) => `${f} x ${m.length}`).join(", ");
    path.append(shape("title", {}, `${filters}\nfirst ${members[0].start.replace("T", " ")} UTC`));
    svg.append(path);
  }
  if (outlines.length === 1) outlines[0].detectors.forEach((d, i) => svg.append(shape("text", { x: (d[0][0] + d[2][0]) / 2, y: (d[0][1] + d[2][1]) / 2,
    fill: "#fff", "fill-opacity": .7, "font-size": 11 * px, "text-anchor": "middle", "dominant-baseline": "middle" }, i + 1)));
  for (const { name, common, size, point: [x, y], observed } of near.slice(0, 150)) {
    const r = Math.max(size / 120, 4 * px), circle = shape("circle", { cx: x, cy: y, r, fill: "transparent", stroke: "#86b6ef", "stroke-width": 1.3 * px, "stroke-opacity": observed ? 1 : .55 });
    circle.append(shape("title", {}, common ? `${name} (${common})` : name));
    svg.append(circle);
    const label = { x: x + r + 3 * px, y: y - 7 * px, w: name.length * 7 * px, h: 14 * px };
    if (label.x + label.w > box.x + width || labels.some(o => label.x < o.x + o.w && o.x < label.x + label.w && label.y < o.y + o.h && o.y < label.y + label.h)) continue;
    labels.push(label);
    svg.append(shape("text", { x: label.x, y: y + 4 * px, fill: "#cde2fb", "font-size": 12 * px, stroke: "#0d0d0d", "stroke-width": 2.5 * px, "paint-order": "stroke" }, name));
  }
  return { svg, observed: near.filter(o => o.observed), pointings: outlines.length };
}

// --- pages ---

function exposureTable(exposures) {
  return table(["Start (UTC)", "Filter", "Type", "Exposure", "MA table", "Dither", "Visit", "L2 files by detector"], exposures.map(e => [
    e.start.replace("T", " "), e.filter, typeName(e.type), e.exptime === null ? "-" : `${e.exptime.toFixed(0)} s`, e.ma_table ?? "-", e.dither ?? "-", e.id.slice(0, 19),
    hasL2(e) ? Array.from({ length: 18 }, (_, i) => String(i + 1).padStart(2, "0")).flatMap(n =>
      [element("a", { href: `${PRODUCT}r${e.id}_wfi${n}_${e.filter.toLowerCase()}_cal.asdf`, title: `Download WFI${n} L2` }, n), " "]) : "none on MAST yet"]), [3]);
}

function fieldCard(key, exposures) {
  const field = fields[key], dates = [...new Set(exposures.map(e => e.date))];
  const targets = [...new Set(exposures.map(e => e.target).filter(Boolean))];
  const guess = !targets.length && field?.target;
  const heading = targets.length ? targets.slice(0, 4).join(", ") + (targets.length > 4 ? `, and ${targets.length - 4} more` : "")
    : guess || (field ? `${hms(field.ra)} ${dms(field.dec)}` : "No pointing on MAST");
  const byFilter = [...groupBy(exposures, e => `${e.filter} ${e.type}`).values()].sort((a, b) => filterRank(a[0].filter) - filterRank(b[0].filter));
  const ready = exposures.filter(hasL2).length, last = exposures.at(-1);
  const objects = element("p", { class: "soft" }), plot = element("div", { class: "plot" });
  const details = element("details", { class: "exposures" }, element("summary", {}, `All ${plural(exposures.length, "exposure")} and L2 files`));
  details.addEventListener("toggle", () => details.children.length === 1 && details.append(exposureTable(exposures)));
  if (field) {
    // Drawn when scrolled near: a long program page can hold hundreds of plots.
    new IntersectionObserver((entries, observer) => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      const { svg, observed, pointings } = plotField(field, exposures);
      plot.replaceChildren(svg);
      const names = observed.slice(0, 15).map(o => o.common ? `${o.name} (${o.common.split(",")[0]})` : o.name);
      objects.textContent = `${plural(pointings, "pointing")}. ` + (names.length ? `On the detectors: ${names.join(", ")}${observed.length > 15 ? `, and ${observed.length - 15} more` : ""}.` : "No Messier, NGC, or IC objects on the detectors.");
    }, { rootMargin: "600px" }).observe(plot);
  }
  return element("article", { class: "field" }, field ? plot : null, element("div", {},
    element("h3", {}, heading),
    guess ? element("p", { class: "soft" }, `Best guess: the nearest target in the proposal, ${field.target_deg}° from the field center`) : null,
    field ? element("p", {}, `Field center: RA ${field.ra.toFixed(3)}, Dec ${field.dec.toFixed(3)} (${hms(field.ra)} ${dms(field.dec)}) `,
      element("a", { href: `https://sky.esa.int/esasky/?target=${field.ra}%20${field.dec}&hips=DSS2+color&fov=${field.size}&cooframe=J2000&sci=true&lang=en` }, "ESASky")) : null,
    element("p", {}, dates.length === 1 ? `${dates[0]}, ${clock(exposures[0].start)} to ${clock(last.end ?? last.start)} UTC` : ["Observed on ", dates.flatMap((d, i) => [i ? ", " : "", element("a", { href: `#date=${d}` }, d)])]),
    table(["Filter", "Type", "Exposures", "Total time"], byFilter.map(g => [g[0].filter, typeName(g[0].type), String(g.length), duration(total(g))]), [2, 3]),
    element("p", {}, ready === exposures.length ? "L2 images are on MAST for every exposure." : `L2 images are on MAST for ${ready} of ${plural(exposures.length, "exposure")}.`),
    objects), details);
}

const fieldCards = exposures => [...groupBy(exposures, e => e.field)].map(([key, members]) => fieldCard(key, members));
const CATEGORIES = { COM: "commissioning", CCS: "core community survey" };
const programLine = id => [programs[id].pi && `PI: ${programs[id].pi}`, CATEGORIES[programs[id].category] ?? programs[id].category].filter(Boolean).join(" · ");
const programLinks = id => element("p", { class: "links" },
  element("a", { href: `https://www.stsci.edu/roman-program-info/program/?program=${id}` }, "STScI program page"),
  element("a", { href: `https://www.stsci.edu/roman/phase2-public/${id}.pdf` }, "Proposal (PDF)"),
  element("a", { href: `https://www.stsci.edu/roman-program-info/segments/?program=${id}` }, "Status and schedule"));

const observedDates = () => index.days.filter(d => Object.keys(d.programs).length).map(d => d.date);
const minute = time => `${time.slice(0, 16).replace("T", " ")} UTC`;

async function showDay(date) {
  const day = index.days.find(d => d.date === date), dates = observedDates();
  const picker = element("input", { type: "date", "aria-label": "Day", value: date, min: index.days[0].date, max: index.days.at(-1).date });
  picker.addEventListener("change", () => { if (picker.value) location.hash = `date=${picker.value}`; });
  const link = (to, text) => to ? element("a", { href: `#date=${to}` }, text) : null;
  const top = [
    element("nav", { class: "days", "aria-label": "Days" }, link(dates.findLast(d => d < date), "← Previous"), picker, link(dates.find(d => d > date), "Next →")),
    element("h1", {}, new Date(`${date}T00:00Z`).toLocaleDateString("en-US", { timeZone: "UTC", weekday: "long", year: "numeric", month: "long", day: "numeric" }))];
  if (!day) return main.replaceChildren(...top, element("p", {}, "This day has not been loaded from MAST yet."));
  const checked = element("p", { class: "soft" }, `Last checked on MAST: ${minute(day.checked)}`);
  if (!dates.includes(date)) return main.replaceChildren(...top, element("p", {}, "MAST listed no on-sky exposures for this day at the last check."), checked);
  const exposures = await loadDay(date), byProgram = groupBy(exposures, e => e.program);
  return main.replaceChildren(...top,
    element("p", { class: "soft" }, `${plural(exposures.length, "exposure")}, ${duration(total(exposures))} of exposure time, ${plural(byProgram.size, "program")}`), checked,
    ...[...byProgram].flatMap(([id, members]) => [
      element("h2", {}, element("a", { href: `#program=${id}` }, id), ` ${programs[id].title}`),
      element("p", { class: "soft" }, `${programLine(id)} · ${plural(members.length, "exposure")}, ${duration(total(members))}`), programLinks(id), ...fieldCards(members)]));
}

async function showProgram(id) {
  const dates = index.days.filter(d => d.programs[id]).map(d => d.date);
  if (!dates.length) return main.replaceChildren(element("h1", {}, `Program ${id}`), element("p", {}, "No on-sky observations of this program are recorded."));
  const exposures = (await Promise.all(dates.map(loadDay))).flat().filter(e => e.program === id);
  return main.replaceChildren(element("h1", {}, `${id} ${programs[id].title}`),
    element("p", { class: "soft" }, programLine(id)), programLinks(id),
    element("p", {}, `${plural(exposures.length, "exposure")}, ${duration(total(exposures))}, on ${plural(dates.length, "day")}: `, dates.flatMap((d, i) => [i ? ", " : "", element("a", { href: `#date=${d}` }, d)])),
    ...fieldCards(exposures));
}

function footprintNote(match, program) {
  const days = match.days(program).reverse();
  return days.length ? element("div", { class: "soft" }, `${match.label} in the footprint: `, days.slice(0, 3).flatMap((d, i) => [i ? ", " : "", element("a", { href: `#date=${d}` }, d)]),
    days.length > 3 ? `, and ${days.length - 3} earlier` : "") : null;
}

// Table of every observed program; clicking a header sorts it, the box and the menu narrow it.
async function showPrograms(text) {
  const objects = await getJSON("data/objects.json");
  const all = Object.entries(programs).map(([id, p]) => {
    const days = index.days.filter(d => d.programs[id]), sum = key => days.reduce((n, d) => n + d[key][id], 0);
    return { id, title: p.title ?? "", pi: p.pi ?? "", category: CATEGORIES[p.category] ?? p.category ?? "", exposures: sum("programs"), seconds: sum("seconds"), days: days.length, last: days.at(-1)?.date ?? "",
      words: [id, p.title, p.pi, ...(p.targets ?? []).map(t => t[0])].join(" ").toLowerCase() };
  });
  // "NGC 895", "ngc895", "M31", or "Messier 31": programs with that object on the detectors, or named in the title or targets.
  const matcher = query => {
    const [, kind, number] = query.match(/^(m|messier|ngc|ic)\s*0*(\d+)$/) ?? [];
    if (!kind) {
      const words = query.split(/\s+/);
      return { test: p => words.every(word => p.words.includes(word)), days: () => [] };
    }
    const label = `${kind === "messier" ? "M" : kind.toUpperCase()} ${number}`, name = catalog.find(o => o[0] === label || o[1] === label)?.[0];
    const named = new RegExp(`(^|[^a-z0-9])${kind === "messier" ? "m" : kind}[\\s_-]*0*${number}(?!\\d)`);
    const days = p => Object.keys(objects).filter(d => objects[d][p.id]?.includes(name));
    return { test: p => days(p).length > 0 || named.test(p.words), days, label, known: Boolean(name) };
  };
  const columns = [["Program", "id"], ["Title", "title"], ["PI", "pi"], ["Category", "category"], ["Exposures", "exposures"], ["Time", "seconds"], ["Days", "days"], ["Last observed", "last"]];
  const biggestFirst = ["exposures", "seconds", "days", "last"];
  let key = "last", descending = true;
  const box = element("input", { type: "search", "aria-label": "Filter by ID, title, PI, target, or NGC/Messier object", placeholder: "ID, title, PI, target, or NGC/Messier object", value: text });
  const menu = element("select", { "aria-label": "Category" }, element("option", { value: "" }, "All categories"),
    [...new Set(all.map(p => p.category))].filter(Boolean).sort().map(c => element("option", {}, c)));
  const count = element("p", { class: "soft" }), results = element("div", { class: "programs", "aria-live": "off" });
  const draw = () => {
    const match = matcher(box.value.trim().toLowerCase());
    const found = all.filter(p => (!menu.value || p.category === menu.value) && match.test(p));
    const order = (p, q, k) => typeof p[k] === "number" ? p[k] - q[k] : p[k].localeCompare(q[k], "en", { numeric: true });
    found.sort((p, q) => (descending ? -1 : 1) * order(p, q, key) || order(p, q, "id"));
    count.textContent = found.length === all.length ? `${plural(all.length, "program")} observed on the sky so far` : `${found.length} of ${plural(all.length, "program")}`;
    const heads = columns.map(([name, k]) => {
      const button = element("button", {}, name);
      button.addEventListener("click", () => {
        descending = k === key ? !descending : biggestFirst.includes(k);
        key = k;
        draw();
        results.querySelector("[aria-sort] button")?.focus();
      });
      return button;
    });
    if (!found.length) return results.replaceChildren(element("p", {}, match.known && !menu.value ? `${match.label} has not been on the detectors in any exposure recorded here.` : "No observed program matches."));
    results.replaceChildren(table(heads, found.map(p => [element("a", { href: `#program=${p.id}` }, p.id), [p.title, footprintNote(match, p)], p.pi, p.category, p.exposures.toLocaleString("en-US"),
      `${(p.seconds / 3600).toFixed(1)} h`, String(p.days), element("a", { href: `#date=${p.last}` }, p.last)]), [4, 5, 6]));
    results.querySelectorAll("th")[columns.findIndex(c => c[1] === key)].setAttribute("aria-sort", descending ? "descending" : "ascending");
  };
  box.addEventListener("input", draw);
  menu.addEventListener("change", draw);
  main.replaceChildren(element("h1", {}, "Programs"), count, element("div", { class: "filters" }, box, menu), results);
  draw();
}

async function route() {
  const hash = new URLSearchParams(location.hash.slice(1));
  const page = ["program", "programs", "search"].some(key => hash.has(key)) ? "#programs" : "#";
  for (const link of document.querySelectorAll(".pages a")) link.setAttribute("aria-current", link.getAttribute("href") === page);
  try {
    if (hash.has("program")) await showProgram(hash.get("program"));
    else if (hash.has("search") || hash.has("programs")) await showPrograms(hash.get("search") ?? "");
    else await showDay(hash.get("date") ?? observedDates().at(-1));
    scrollTo(0, 0);
  } catch (error) {
    console.error(error);
    main.replaceChildren(element("p", {}, `This page could not be loaded (${error.message}).`));
  }
}

document.querySelector("#search").addEventListener("submit", event => {
  event.preventDefault();
  const text = document.querySelector("#query").value.trim();
  if (text) location.hash = String(new URLSearchParams(programs[text] ? { program: text } : { search: text }));
});

try {
  [index, programs, fields, corners, catalog] = await Promise.all(["data/index.json", "data/programs.json", "data/fields.json", "corners.json", "catalog.json"].map(getJSON));
  document.querySelector("#program-ids").append(...Object.entries(programs).map(([id, p]) => element("option", { value: id }, p.title ?? "")));
  document.querySelector("#status").textContent = `Whole site: last updated ${minute(index.updated)}. Newest exposure found on MAST ended ${index.current_through.replace("T", " ")} UTC.`;
  addEventListener("hashchange", route);
  await route();
} catch (error) {
  console.error(error);
  main.textContent = `The observations could not be loaded (${error.message}).`;
}
