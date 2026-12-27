// Sky geometry, the same as in update.py. Angles are in degrees; vectors are unit vectors.
const RAD = Math.PI / 180;

export function unit(lon, lat) {
  const c = Math.cos(lat * RAD);
  return [c * Math.cos(lon * RAD), c * Math.sin(lon * RAD), Math.sin(lat * RAD)];
}

export const lonlat = ([x, y, z]) => [(Math.atan2(y, x) / RAD + 360) % 360, Math.atan2(z, Math.hypot(x, y)) / RAD];

// Corner offsets around V1 -> unit vectors on the sky. pa is the angle of the V3 axis, east of north.
export function cornersOnSky(corners, ra, dec, pa) {
  const a = ra * RAD, d = dec * RAD, p = pa * RAD;
  const north = [-Math.sin(d) * Math.cos(a), -Math.sin(d) * Math.sin(a), Math.cos(d)];
  const east = [-Math.sin(a), Math.cos(a), 0];
  const v1 = unit(ra, dec), v3 = north.map((n, i) => Math.cos(p) * n + Math.sin(p) * east[i]);
  const v2 = [v3[1] * v1[2] - v3[2] * v1[1], v3[2] * v1[0] - v3[0] * v1[2], v3[0] * v1[1] - v3[1] * v1[0]];
  return corners.map(detector => detector.map(([lon, lat]) => {
    const u = unit(lon, lat);
    return v1.map((_, i) => u[0] * v1[i] + u[1] * v2[i] + u[2] * v3[i]);
  }));
}

// Tangent plane around (ra, dec): vector -> [x, y] in degrees, x to the right (west) and y down (south),
// or null on the far side of the sky.
export function tangentPlane(ra, dec) {
  const c = unit(ra, dec), east = [-Math.sin(ra * RAD), Math.cos(ra * RAD), 0];
  const north = [c[1] * east[2] - c[2] * east[1], c[2] * east[0] - c[0] * east[2], c[0] * east[1] - c[1] * east[0]];
  const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  return v => {
    const depth = dot(v, c);
    return depth > 0.1 ? [-dot(v, east) / depth / RAD, -dot(v, north) / depth / RAD] : null;
  };
}

export function inside([x, y], polygon) {
  let odd = false;
  polygon.forEach(([x1, y1], i) => {
    const [x2, y2] = polygon[(i + 1) % polygon.length];
    if (y1 > y !== y2 > y && x < (x2 - x1) * (y - y1) / (y2 - y1) + x1) odd = !odd;
  });
  return odd;
}

// Whether any part of a circle is on a polygon, also when either lies within the other.
export function touches([x, y], radius, polygon) {
  return inside([x, y], polygon) || polygon.some(([x1, y1], i) => {
    const [x2, y2] = polygon[(i + 1) % polygon.length], dx = x2 - x1, dy = y2 - y1;
    const t = Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)));
    return Math.hypot(x - x1 - t * dx, y - y1 - t * dy) <= radius;
  });
}
