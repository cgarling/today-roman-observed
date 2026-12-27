import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { cornersOnSky, inside, touches, lonlat, tangentPlane, unit } from "../site/geometry.js";

const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url)));

test("footprints match MAST's outlines within 1 arcsec", () => {
  const corners = read("../site/corners.json");
  for (const { id, v1, polygons } of read("footprints.json")) {
    cornersOnSky(corners, ...v1).forEach((detector, i) => detector.forEach((corner, j) => {
      const saved = unit(...polygons[i][j]);
      const error = Math.hypot(...corner.map((x, k) => x - saved[k])) * 180 / Math.PI * 3600;
      assert.ok(error < 1, `${id} WFI${i + 1}: ${error} arcsec`);
    }));
  }
});

test("the tangent plane has north up and east left", () => {
  const plane = tangentPlane(359.9, 60);
  assert.deepEqual(plane(unit(359.9, 60)).map(x => Math.abs(Math.round(x * 1e9))), [0, 0]);
  assert.ok(plane(unit(0.5, 60))[0] < 0);
  assert.ok(plane(unit(359.9, 61))[1] < 0);
  assert.equal(plane(unit(179.9, -60)), null);
  const [ra, dec] = lonlat(unit(359.9, 60));
  assert.ok(Math.abs(ra - 359.9) < 1e-9 && Math.abs(dec - 60) < 1e-9);
});

test("a point is inside or outside a polygon", () => {
  const square = [[0, 0], [2, 0], [2, 2], [0, 2]];
  assert.ok(inside([1, 1], square));
  assert.ok(!inside([3, 1], square));
});

test("an ellipse touches a polygon it overlaps, contains, or lies in", () => {
  const square = [[0, 0], [1, 0], [1, 1], [0, 1]];
  assert.ok(touches([0.5, 0.5], [0, 0, 0], square));
  assert.ok(touches([1.2, 0.5], [36, 36, 0], square));
  assert.ok(touches([5, 5], [2400, 2400, 0], square));
  assert.ok(!touches([1.2, 0.5], [12, 12, 0], square));
  // Long east-west (PA 90) it reaches the square; long north-south it does not.
  assert.ok(touches([1.4, 0.5], [60, 12, 90], square));
  assert.ok(!touches([1.4, 0.5], [60, 12, 0], square));
  // PA 45 runs from northeast (up left) to southwest (down right).
  assert.ok(touches([1.3, 1.3], [60, 6, 45], square));
  assert.ok(!touches([1.3, -0.3], [60, 6, 45], square));
});
