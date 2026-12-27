// The Sky page: every Roman pointing on an all-sky map, drawn by Aladin Lite (aladin/, LGPL-3.0, unmodified).
import { cornersOnSky, inside, lonlat, tangentPlane, unit } from "./geometry.js";

// Gaia for the wide view, fading into DSS2 between these widths, in degrees.
const FADE = [15, 7];
// Our own copy, no finer than the fade needs: https://github.com/cgarling/today-roman-observed-gaia-tiles
const GAIA = { url: "https://cgarling.github.io/today-roman-observed-gaia-tiles/gaia-dr4", format: "webp", order: 4, frame: "galactic" };
const DSS = { url: "https://skies.esac.esa.int/DSSColor", format: "jpeg", order: 9, frame: "ICRS" };
const DSS_BACKUP = "https://alasky.cds.unistra.fr/DSS/DSSColor";
const OUTLINES = 30, DETECTORS = 2.5;       // narrower than this: an outline per pointing; all 18 detectors
const COLOR = "#ffb02e", CHOSEN = "#fff";
const faint = (color, shown) => `rgba(${color}, ${Math.max(0.25, Math.min(1, 6 / Math.sqrt(shown)))})`;     // so that crowded fields do not hide the sky
const LANDMARKS = ["LMC", "SMC", "M 31", "M 33", "M 42", "M 45", "M 8", "NGC 3372", "NGC 7000", "NGC 5139"];
// The [detector, corner] around the outside of the 18 detectors in corners.json.
const OUTSIDE = [...[6, 3, 0, 9, 12, 15].flatMap(d => [[d, 2], [d, 3]]), ...[17, 14, 11, 2, 5, 8].flatMap(d => [[d, 0], [d, 1]])];

let map;        // one viewer for the whole visit; browsers limit how many can exist

const answers = async layer => {
  try {
    return (await fetch(`${layer.url}/Norder0/Dir0/Npix0.${layer.format === "jpeg" ? "jpg" : layer.format}`, { signal: AbortSignal.timeout(20000) })).ok;
  } catch {
    return false;
  }
};

async function createMap({ element, plural, programs, fields, corners, catalog, hms, dms }, pointings) {
  const { default: A } = await import("./aladin/aladin.js");
  await A.init;
  const holder = element("div", { class: "sky" }), info = element("div", { class: "sky-info", "aria-live": "polite" });
  const views = element("p", { class: "sky-views" }), page = element("div", {}, views, holder, info);
  document.querySelector("#main").append(page);        // the viewer needs its size
  const hips = layer => A.imageHiPS(layer.url, { name: layer.url, imgFormat: layer.format, maxOrder: layer.order, cooFrame: layer.frame });
  const view = A.aladin(holder, { survey: hips(GAIA), fov: 360, target: "0 0", projection: "AIT", cooFrame: "galactic", backgroundColor: "rgb(13, 13, 13)", log: false, hipsList: [],
    showReticle: false, showFrame: false, showCooLocation: false, showProjectionControl: false, showLayersControl: false, showFullscreenControl: true });
  view.setFoVRange(0.05, 360);

  let settle;
  const go = (ra, dec, width) => {
    view.gotoRaDec(ra, dec);
    view.setFoV(width);
    clearTimeout(settle);
    settle = setTimeout(() => view.setFoV(width), 100);        // the viewer gets the height wrong until it has redrawn
  };

  // Back to the whole sky, with the Galactic plane or the celestial equator level across the middle.
  const turn = element("button", {});        // the same place and width, with the other north up
  const face = frame => {
    view.setFrame(frame);
    turn.textContent = frame === "ICRS" ? "Turn Galactic north up" : "Turn celestial north up";
    turn.onclick = () => { const [ra, dec] = view.getRaDec(), width = view.getFov()[0]; face(frame === "ICRS" ? "galactic" : "ICRS"); go(ra, dec, width); };
  };
  for (const [label, frame, ra, dec] of [["Galactic view", "galactic", 266.405, -28.936], ["Equatorial view", "ICRS", 0, 0]]) {
    const button = element("button", {}, label);
    button.addEventListener("click", () => { face(frame); go(ra, dec, 360); });
    views.append(button, " ");
  }
  views.append(turn);

  // DSS2 is added on the first close look. Without Gaia it is the background at every width.
  let dss, gaia = true;
  const fade = () => {
    const width = view.getFov()[0], opacity = gaia ? Math.min(1, Math.max(0, Math.log(FADE[0] / width) / Math.log(FADE[0] / FADE[1]))) : 1;
    if (!dss && opacity > 0) view.setOverlayImageLayer(dss = hips(DSS), "dss");
    dss?.setOpacity(opacity);
  };
  answers(GAIA).then(ok => { gaia = ok; fade(); });
  answers(DSS).then(ok => {
    if (ok) return;
    DSS.url = DSS_BACKUP;
    if (dss) view.setOverlayImageLayer(dss = hips(DSS), "dss");
    fade();
  });

  const marks = catalog.filter(([name, other]) => LANDMARKS.includes(name) || LANDMARKS.includes(other));
  const ellipses = A.graphicOverlay({ color: "#8fb8ff", lineWidth: 1 }), names = A.catalog({ shape: "circle", sourceSize: 4, color: "#8fb8ff", displayLabel: true, labelColumn: "name", labelColor: "#b9d3ff", labelFont: "13px system-ui, sans-serif" });
  view.addOverlay(ellipses);
  view.addCatalog(names);
  for (const [name, other, common, type, ra, dec, major, minor, pa] of marks) {
    if (type === "G") ellipses.add(A.ellipse(ra, dec, major / 120, minor / 120, pa));
    names.addSources(A.source(ra, dec, { name: /^[LS]MC$/.test(name) ? name : common.split(",")[0] }));
  }

  // Footprints. Only what the current width needs is given to the viewer.
  const shapes = A.graphicOverlay({ color: COLOR, lineWidth: 1 }), chosen = A.graphicOverlay({ color: CHOSEN, lineWidth: 2 });
  const dots = A.catalog({ shape: "circle", sourceSize: 9, color: COLOR });
  view.addCatalog(dots);
  view.addOverlay(shapes);
  view.addOverlay(chosen);
  dots.addSources(Object.values(fields).filter(f => f.ra !== undefined).map(f => A.source(f.ra, f.dec, {})));
  const all = pointings.map(([program, field, ra, dec, pa, exposures, first, last]) => {
    const detectors = cornersOnSky(corners, ra, dec, pa);
    return { program, field, exposures, first, last, detectors, outline: OUTSIDE.map(([d, c]) => detectors[d][c]), center: detectors[1][0] };
  });
  const polygon = vectors => A.polygon(vectors.map(lonlat));
  let drawn, timer;
  const draw = () => {
    const width = Math.max(...view.getFov()), middle = unit(...view.getRaDec()), near = Math.cos(Math.min(180, width * 0.6 + 0.6) * Math.PI / 180);
    const inView = all.filter(p => p.center.reduce((sum, x, i) => sum + x * middle[i], 0) > near), level = width > OUTLINES ? "dots" : width > DETECTORS ? "outlines" : "detectors";
    if (level === "detectors") {
      shapes.removeAll();
      shapes.addFootprints(inView.flatMap(p => p.detectors.map(polygon)));
    } else if (level !== drawn) {
      shapes.removeAll();
      if (level === "outlines") shapes.addFootprints(all.map(p => polygon(p.outline)));
    }
    shapes.setColor(faint("255, 176, 46", inView.length));
    if (level === "dots") dots.show(); else dots.hide();
    drawn = level;
  };
  // Where the cursor is, or the center of the view when there is no cursor on the map. In the holder, so that it stays in full screen.
  const place = element("div", { class: "sky-place", "aria-live": "off" });
  holder.append(place);
  let cursor = null;
  const locate = () => {
    let at = null;
    try { at = cursor && view.pix2world(...cursor, "icrs"); } catch { /* the viewer throws where there is no sky */ }
    const [ra, dec] = at ?? view.getRaDec();
    place.replaceChildren(element("b", {}, at ? "Cursor" : "Center"), ` RA ${ra.toFixed(4)}, Dec ${dec.toFixed(4)}`, element("br"), `${hms(ra)} ${dms(dec)}`);
  };
  holder.addEventListener("pointermove", event => {
    if (event.pointerType !== "mouse") return;        // a finger leaves nothing to point at
    const box = holder.getBoundingClientRect();
    cursor = [event.clientX - box.left, event.clientY - box.top];
    locate();
  }, true);
  holder.addEventListener("pointerleave", () => { cursor = null; locate(); });

  const last = {};        // where the visitor was; the viewer forgets it when the page is left
  const changed = () => {
    if (!holder.clientWidth) return;
    [last.ra, last.dec] = view.getRaDec();
    last.width = view.getFov()[0];
    locate();
    fade();
    clearTimeout(timer);
    timer = setTimeout(draw, 120);
  };
  view.on("zoomChanged", changed);
  view.on("positionChanged", changed);

  // What is under a click: the nearest field when zoomed out, else every pointing whose outline holds the point.
  const choose = ({ ra, dec, x, y, isDragging }) => {
    if (isDragging || !Number.isFinite(ra)) return;        // no position off the edge of the sky
    ra = (ra + 360) % 360;
    if (cursor) { cursor = [x, y]; locate(); }        // clicks are in whole pixels; show the same place in both readouts
    const width = view.getFov()[0], plane = tangentPlane(ra, dec);
    let found;
    if (drawn === "dots") {
      const reach = 14 * width / holder.clientWidth;
      const near = Object.entries(fields).map(([key, f]) => [key, f.ra === undefined ? null : plane(unit(f.ra, f.dec))]).filter(([, at]) => at && Math.hypot(...at) < reach);
      const keys = near.map(([key]) => key);
      found = all.filter(p => keys.includes(p.field));
    } else {
      found = all.filter(p => {
        const outline = p.outline.map(plane);
        return !outline.includes(null) && inside([0, 0], outline);
      });
    }
    chosen.removeAll();
    chosen.setColor(faint("255, 255, 255", found.length));
    chosen.setLineWidth(found.length > 30 ? 1 : 2);
    if (found.length) chosen.addFootprints(found.map(p => polygon(p.outline)));
    const byProgram = Map.groupBy(found, p => p.program);
    info.replaceChildren(element("p", { class: "sky-clicked" }, element("b", {}, "Clicked"), ` RA ${ra.toFixed(4)}, Dec ${dec.toFixed(4)} (${hms(ra)} ${dms(dec)})`), ...found.length ? [
      element("h2", {}, `${plural(byProgram.size, "program")} here`),
      element("ul", {}, [...byProgram].sort(([, a], [, b]) => a.map(p => p.last).sort().at(-1) < b.map(p => p.last).sort().at(-1) ? 1 : -1).map(([id, list]) => {
        const first = list.map(p => p.first).sort()[0], last = list.map(p => p.last).sort().at(-1);
        return element("li", {}, element("a", { href: `#program=${id}` }, `${id} ${programs[id]?.title ?? ""}`),
          `: ${plural(list.reduce((n, p) => n + p.exposures, 0), "exposure")} at ${plural(list.length, "pointing")}, `, element("a", { href: `#date=${first}` }, first), ...last === first ? [] : [" to ", element("a", { href: `#date=${last}` }, last)]);
      })),
    ] : [element("p", { class: "soft" }, "No Roman pointings here.")]);
    if (found.length && width > 5) {
      const zoom = element("button", {}, "Zoom in here");
      const { ra: fieldRa, dec: fieldDec, size } = fields[found[0].field];
      zoom.addEventListener("click", () => go(fieldRa, fieldDec, Math.max(size, 2)));
      info.append(zoom);
    }
  };
  view.on("click", choose);
  info.append(HINT(element));
  views.querySelector("button").click();        // open with the Galactic view
  fade();
  draw();
  locate();
  return { page, go, last };
}

const HINT = element => element("p", { class: "soft" }, "Click a marker or a footprint to see its programs. Scroll or pinch to zoom, and drag to move.");

export async function showSky(tools, pointings, hash) {
  const { element, plural } = tools, main = document.querySelector("#main");
  main.replaceChildren(element("h1", {}, "Sky"),
    element("p", { class: "soft" }, `${plural(pointings.length, "pointing")} by the Wide Field Instrument, with repeats counted once. Zoomed out, each marker is one field.`));
  const back = map && { ...map.last };
  if (map) main.append(map.page); else map = await createMap(tools, pointings);
  main.append(element("p", { class: "soft" }, "Wide view: Gaia DR4 star map, ", element("a", { href: "https://www.cosmos.esa.int/gaia" }, "ESA/Gaia/DPAC"), ", by Sandro Moreira and André Moitinho, CC BY-SA 3.0 IGO, recompressed for this site. It is drawn from the star catalog and is not an image, so galaxies and nebulae are faint or missing. Closer: DSS2, ",
    element("a", { href: "https://archive.stsci.edu/dss/copyright.html" }, "Digitized Sky Survey, STScI/NASA"), ", colored by CDS, CC BY-NC-SA 4.0. Map: ", element("a", { href: "https://github.com/cds-astro/aladin-lite" }, "Aladin Lite"), " (CDS, LGPL-3.0). Your browser loads DSS2 from ESA, or from CDS if ESA does not answer."));
  const to = hash.has("ra") ? { ra: Number(hash.get("ra")), dec: Number(hash.get("dec")), width: Number(hash.get("width") ?? 5) } : back;
  if (back) await new Promise(resolve => setTimeout(resolve, 200));        // until the viewer has its size again
  if (to?.width) map.go(to.ra, to.dec, to.width);
}
