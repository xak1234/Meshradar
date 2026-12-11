// Geographic navigation and craft motion. Distances are in km, angles in radians.
export const EARTH = 6371.0088;
export const DEG = Math.PI / 180;
export const TAU = 2 * Math.PI;
export const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
export const wrap = (value, size) => ((value % size) + size) % size;
const angleDelta = (from, to) => wrap(to - from + Math.PI, TAU) - Math.PI;

export function position(lat, lon) {
  return Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 &&
    (lat !== 0 || lon !== 0) ? {lat, lon} : null;
}

export function course(a, b) {
  const la = a.lat * DEG, lb = b.lat * DEG, dl = (b.lon - a.lon) * DEG;
  const h = Math.sin((lb - la) / 2) ** 2 + Math.cos(la) * Math.cos(lb) * Math.sin(dl / 2) ** 2;
  const bearing = Math.atan2(Math.sin(dl) * Math.cos(lb),
    Math.cos(la) * Math.sin(lb) - Math.sin(la) * Math.cos(lb) * Math.cos(dl));
  return {distance: 2 * EARTH * Math.asin(Math.sqrt(clamp(h, 0, 1))), bearing};
}

export function travel(start, bearing, km) {
  const a = start.lat * DEG, d = km / EARTH;
  const b = Math.asin(clamp(Math.sin(a) * Math.cos(d) + Math.cos(a) * Math.sin(d) * Math.cos(bearing), -1, 1));
  const dl = Math.atan2(Math.sin(bearing) * Math.sin(d) * Math.cos(a), Math.cos(d) - Math.sin(a) * Math.sin(b));
  return {lat: b / DEG, lon: wrap(start.lon + dl / DEG + 180, 360) - 180};
}

// Keep joined characters and modifiers together when an operator uses an emoji in a callsign.
export function stationEmoji(name) {
  return (typeof name === "string" && name.match(/\p{Regional_Indicator}{2}|[0-9#*]\uFE0F?\u20E3|\p{Extended_Pictographic}[\uFE0F\p{Emoji_Modifier}]*(?:\u200D\p{Extended_Pictographic}[\uFE0F\p{Emoji_Modifier}]*)*/u)?.[0]) || "";
}

export function stations(rows) {
  return rows.filter(row => typeof row.node_id === "string").map(row => ({
    id: row.node_id, name: row.long_name || row.short_name || row.node_id,
    short: row.short_name || "", emoji: stationEmoji(row.long_name) || stationEmoji(row.short_name), point: position(row.lat, row.lon),
    locality: row.location || "", role: row.role || "CLIENT", hops: row.hops, heard: row.last_heard
  }));
}

export function stationKind(node, ownId) {
  if (node.id === ownId) return "home";
  if (["ROUTER","ROUTER_LATE","ROUTER_CLIENT","REPEATER"].includes(node.role)) return "relay";
  if (["TRACKER","TAK_TRACKER","LOST_AND_FOUND"].includes(node.role)) return "tracker";
  if (node.role === "SENSOR") return "sensor";
  if (node.role === "CLIENT_BASE") return "base";
  return "radio";
}
export function launchPoint(state, nodes) {
  const base = Array.isArray(state.home) ? position(state.home[0], state.home[1]) : null;
  return base || nodes.find(n => n.id === state.me?.id)?.point || nodes.find(n => n.point)?.point || null;
}

export function launchHeading(base, nodes) {
  const nearby = nodes.filter(n => n.point).map(n => course(base, n.point))
    .filter(c => c.distance > 0.8 && c.distance < 100).sort((a, b) => a.distance - b.distance).slice(0, 6);
  if (!nearby.length) return 0;
  return Math.atan2(nearby.reduce((v, c) => v + Math.sin(c.bearing), 0),
    nearby.reduce((v, c) => v + Math.cos(c.bearing), 0));
}

export function nextTourStop(nodes, ownId, currentId, visited) {
  const recent = nodes.filter(n => n.point && n.id !== ownId && Number.isFinite(n.heard) && n.heard > 0)
    .sort((a, b) => b.heard - a.heard || (a.id < b.id ? -1 : 1)).slice(0, 5);
  if (recent.length < 2) return recent[0] || null;
  const others = recent.filter(n => n.id !== currentId);
  const fresh = others.find(n => !visited.has(n.id));
  if (fresh) return fresh;
  visited.clear();
  if (currentId) visited.add(currentId);
  return others[0];
}

export class Flight {
  constructor(base, heading) {
    this.point = travel(base, heading + Math.PI, 2.8);
    this.heading = heading;
    this.viewHeading = heading;
    this.clearance = 1.05;
    this.speed = 0;
    this.bank = 0;
    this.pitch = 0;
    this.route = null;
    this.orbit = null;
  }

  stop() {
    this.route = null;
    this.orbit = null;
    this.speed = this.bank = this.pitch = 0;
  }

  approach(target, id) {
    this.stop();
    const leg = course(this.point, target);
    const finalHeading = leg.distance > 0.4 ? leg.bearing : this.heading;
    const finish = travel(target, finalHeading + Math.PI, 1.7);
    const track = course(this.point, finish);
    this.route = {id, start: this.point, finish, track, finalHeading: course(finish, target).bearing,
      firstHeading: this.heading, altitude: this.clearance, time: 0,
      duration: clamp(1.6 + Math.log1p(track.distance) * 0.65, 2, 8)};
    this.speed = 0;
  }

  tourTo(target, id) {
    const fromTarget = course(target, this.point);
    const radius = clamp(0.9 + fromTarget.distance * 0.035, 0.95, 2.15);
    const entry = fromTarget.bearing + 0.65;
    const finish = travel(target, entry, radius);
    const track = course(this.point, finish);
    this.orbit = null;
    this.route = {id, start: this.point, finish, track, time: 0, altitude: this.clearance,
      firstHeading: this.heading, finalHeading: entry + Math.PI / 2,
      duration: clamp(4 + Math.sqrt(track.distance) * 0.85, 4.5, 20),
      circle: {id, centre: target, radius, entry, time: 0, period: 14}};
  }

  step(input, seconds) {
    const dt = clamp(seconds, 0, 0.1);
    if (input.turn || input.thrust || input.climb) { this.route = null; this.orbit = null; }
    const old = this.point;
    const turnToward = (a, b, rate) => a + angleDelta(a, b) * (1 - Math.exp(-rate * dt));
    const route = this.route;
    if (route) {
      route.time += dt;
      const t = Math.min(1, route.time / route.duration);
      const eased = t * t * (3 - 2 * t);
      this.point = t === 1 ? route.finish : travel(route.start, route.track.bearing, route.track.distance * eased);
      if (route.circle) {
        // Offset the interior of the geodesic to make a sweeping approach. Both endpoints are exact.
        const side = Math.min(8, route.track.distance * 0.24) * Math.sin(Math.PI * eased);
        if (side > 0.00001) this.point = travel(this.point, route.track.bearing + Math.PI / 2, side);
        const motion = course(old, this.point);
        const approachYaw = motion.distance > 0.00002 ? motion.bearing : route.firstHeading;
        const exitBlend = clamp((t - 0.77) / 0.23, 0, 1);
        const yaw = approachYaw + angleDelta(approachYaw, route.finalHeading) * exitBlend;
        this.heading = turnToward(this.heading, yaw, 3);
        const look = course(this.point, route.circle.centre).bearing;
        this.viewHeading = turnToward(this.viewHeading, this.heading + angleDelta(this.heading, look) * (0.1 + 0.6 * exitBlend), 3);
        this.bank += (clamp(angleDelta(this.heading, yaw), -0.35, 0.35) - this.bank) * (1 - Math.exp(-3 * dt));
        this.clearance = route.altitude * (1 - eased) + 0.65 * eased +
          Math.min(2, route.track.distance * 0.06) * Math.sin(Math.PI * eased);
        this.speed = dt ? motion.distance / dt : 0;
        if (t === 1) { this.orbit = route.circle; this.route = null; }
        return;
      }
      this.heading = route.firstHeading + angleDelta(route.firstHeading, route.finalHeading) * eased;
      this.viewHeading = turnToward(this.viewHeading, this.heading, 4);
      this.clearance = route.altitude * (1 - eased) + 0.62 * eased +
        Math.min(2.4, route.track.distance * 0.065) * Math.sin(Math.PI * eased);
      this.speed = route.track.distance * 6 * t * (1 - t) / route.duration;
      this.bank *= Math.exp(-4 * dt);
      this.pitch *= Math.exp(-4 * dt);
      if (t === 1) this.stop();
      return;
    }
    if (this.orbit) {
      const orbit = this.orbit;
      orbit.time += dt;
      const angle = orbit.entry + TAU * orbit.time / orbit.period;
      this.point = travel(orbit.centre, angle, orbit.radius);
      const toward = course(this.point, orbit.centre).bearing;
      this.heading = turnToward(this.heading, toward - Math.PI / 2, 5);
      this.viewHeading = turnToward(this.viewHeading, toward - 0.34, 4);
      this.bank += (0.31 - this.bank) * (1 - Math.exp(-3 * dt));
      this.speed = TAU * orbit.radius / orbit.period;
      return;
    }
    const blend = 1 - Math.exp(-4.2 * dt);
    const desiredSpeed = input.thrust * (input.thrust < 0 ? 0.18 : input.boost ? 1.35 : 0.46);
    this.speed += (desiredSpeed - this.speed) * blend;
    this.bank += (input.turn * 0.46 - this.bank) * blend;
    this.pitch += (input.climb * 0.22 + input.thrust * 0.035 - this.pitch) * blend;
    this.heading = wrap(this.heading + input.turn * 1.06 * dt, TAU);
    this.viewHeading = turnToward(this.viewHeading, this.heading, 7);
    this.clearance = clamp(this.clearance + input.climb * (input.boost ? 1.05 : 0.50) * dt, 0.10, 7);
    if (Math.abs(this.speed) > 0.0001) this.point = travel(this.point, this.heading, this.speed * dt);
    else this.speed = 0;
  }
}

const HEIGHTS = Float32Array.from({length: 256}, (_, i) => i ? 9 * ((i - 1) / 254) ** 2 : 0);
export function readRelief(buffer) {
  const bytes = new Uint8Array(buffer), header = new DataView(buffer);
  if (bytes.length < 11 || String.fromCharCode(...bytes.slice(0, 4)) !== "MRF1") throw Error("Invalid relief header");
  const size = 256 * 2 ** header.getUint8(4), left = header.getUint16(5) * 256, top = header.getUint16(7) * 256;
  const width = bytes[9] * 256, height = bytes[10] * 256;
  if (!width || !height || left + width > size || top + height > size || bytes.length !== 11 + width * height)
    throw Error("Invalid relief dimensions");
  return {size, left, top, width, height, data: bytes.subarray(11)};
}

function sampleGrid(grid, u, v) {
  const x = u * grid.size - grid.left, y = v * grid.size - grid.top;
  if (x < 0 || y < 0 || x >= grid.width || y >= grid.height) return null;
  const px = x - 0.5, py = clamp(y - 0.5, 0, grid.height - 1);
  const col = Math.floor(px), row = Math.floor(py), t = px - col, s = py - row;
  const full = grid.width === grid.size;
  const a = full ? wrap(col, grid.width) : clamp(col, 0, grid.width - 1);
  const b = full ? (a + 1) % grid.width : clamp(col + 1, 0, grid.width - 1);
  const i = row * grid.width, j = Math.min(row + 1, grid.height - 1) * grid.width;
  const upper = HEIGHTS[grid.data[i + a]] * (1 - t) + HEIGHTS[grid.data[i + b]] * t;
  const lower = HEIGHTS[grid.data[j + a]] * (1 - t) + HEIGHTS[grid.data[j + b]] * t;
  return upper * (1 - s) + lower * s;
}

export function groundReader(grids, origin) {
  // Local east/north offsets in km. Web Mercator relief stops at the polar caps.
  const rad = origin.lat * DEG, u0 = (origin.lon + 180) / 360;
  const eastScale = 1 / (TAU * EARTH * Math.max(0.0001, Math.cos(rad)));
  return (east, north) => {
    const lat = rad + north / EARTH;
    if (Math.abs(lat) >= 85.05113 * DEG) return 0;
    const u = wrap(u0 + east * eastScale, 1), v = 0.5 - Math.asinh(Math.tan(lat)) / TAU;
    for (const grid of grids) {
      const value = sampleGrid(grid, u, v);
      if (value !== null) return value;
    }
    return 0;
  };
}
