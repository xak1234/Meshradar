// Locally served Sentinel-2 imagery. The overview covers 3° by 3°, with
// quarter-degree detail tiles around Yorkshire. World distances are kilometres.
import {clamp, DEG, EARTH} from "./flight.mjs";

export function inCoverage(point) {
  return point.lat >= 52 && point.lat <= 55 && point.lon >= -3 && point.lon <= 0;
}

export function nearbyTiles(point) {
  const x = (point.lon + 2.25) * 4, y = (54.25 - point.lat) * 4;
  const left = Math.floor(x - 0.5), top = Math.floor(y - 0.5);
  const tiles = [];
  for (let row = top; row <= top + 1; row++) {
    for (let col = left; col <= left + 1; col++) {
      if (col < 0 || row < 0 || col >= 6 || row >= 4) continue;
      // Neighbouring tiles always have distinct slots, including across a boundary.
      tiles.push({col, row, id: row * 6 + col, slot: (row % 2) * 2 + col % 2});
    }
  }
  return tiles;
}

const vertexSource = `#version 300 es
layout(location=0) in vec4 vertex;
uniform vec4 camera;        // camera height, setback, sine and cosine of tilt
uniform vec4 axes;          // sine and cosine of heading, focal scales
uniform vec4 transformMap;  // overview origin in degrees, degrees per local km
out vec2 mapPoint;
out float distanceKm;
out float light;
void main() {
  float dy = vertex.y - camera.x;
  float dz = vertex.z + camera.y;
  float depth = dz * camera.w - dy * camera.z;
  float height = dy * camera.w + dz * camera.z;
  gl_Position = vec4(vertex.x * axes.z, 0.05 * depth + height * axes.w, depth - 0.04, depth);
  vec2 eastNorth = vec2(vertex.x * axes.y + vertex.z * axes.x,
                        vertex.z * axes.y - vertex.x * axes.x);
  mapPoint = transformMap.xy + eastNorth * transformMap.zw;
  distanceKm = length(vec3(vertex.x, dy, dz));
  light = vertex.w;
}`;

const fragmentSource = `#version 300 es
precision highp float;
uniform sampler2D overview;
uniform sampler2D photo0, photo1, photo2, photo3;
uniform ivec4 tileIds;
uniform vec4 transformMap;
in vec2 mapPoint;
in float distanceKm;
in float light;
out vec4 colour;
void main() {
  vec2 grid = (mapPoint - 0.75) * 4.0;
  vec2 uv = fract(grid);
  vec2 dx = dFdx(grid), dy = dFdy(grid);
  vec3 ground = texture(overview, mapPoint / 3.0).rgb;
  vec2 edge = min(mapPoint, 3.0 - mapPoint);
  float border = smoothstep(0.0, 0.07, min(edge.x,edge.y));
  ground = mix(vec3(0.23,0.36,0.31), ground, border);
  vec2 offset = abs(mapPoint - transformMap.xy);
  float reach = max(offset.x, offset.y);
  if (reach < 0.125 && all(greaterThanEqual(grid, vec2(0.0))) && all(lessThan(grid, vec2(6.0,4.0)))) {
    ivec2 cell = ivec2(floor(grid));
    int id = cell.y * 6 + cell.x;
    vec3 fine = ground;
    if (id == tileIds.x) fine = textureGrad(photo0,uv,dx,dy).rgb;
    else if (id == tileIds.y) fine = textureGrad(photo1,uv,dx,dy).rgb;
    else if (id == tileIds.z) fine = textureGrad(photo2,uv,dx,dy).rgb;
    else if (id == tileIds.w) fine = textureGrad(photo3,uv,dx,dy).rgb;
    vec2 margin = min(grid, vec2(6.0,4.0) - grid);
    float detail = smoothstep(0.0,0.09,min(margin.x,margin.y)) * (1.0 - smoothstep(0.085,0.125,reach));
    ground = mix(ground, fine, detail);
  }
  vec3 sunlit = (ground * vec3(1.18,1.15,1.09) - 0.025) * light;
  float haze = 1.0 - exp(-0.029 * distanceKm - 0.00018 * distanceKm * distanceKm);
  colour = vec4(mix(sunlit, vec3(0.77,0.83,0.86), haze),1.0);
}`;

function programFor(gl) {
  const program = gl.createProgram();
  for (const [type, code] of [[gl.VERTEX_SHADER, vertexSource], [gl.FRAGMENT_SHADER, fragmentSource]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, code);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const message = gl.getProgramInfoLog(program);
    gl.deleteProgram(program);
    throw Error("Satellite renderer could not start. " + message);
  }
  return program;
}

// Sample the same height function as beacons and the orbit line. Narrow rows
// near the camera preserve ridgelines without tessellating the entire horizon.
const COLS = 128, ROWS = 124;
const STRIDE = (COLS + 1) * 4;
function meshIndices() {
  const indices = new Uint16Array(COLS * ROWS * 6);
  let offset = 0;
  for (let j = 0; j < ROWS; j++) {
    for (let i = 0; i < COLS; i++) {
      const a = j * (COLS + 1) + i, b = a + COLS + 1;
      indices[offset++] = a;
      indices[offset++] = b;
      indices[offset++] = a + 1;
      indices[offset++] = b;
      indices[offset++] = a + 1;
      indices[offset++] = b + 1;
    }
  }
  return indices;
}

function fillMesh(buffer, sample, sin, cos, back, aspect, relief) {
  for (let row = 0; row <= ROWS; row++) {
    const depth = 0.04 + 0.48 * (Math.exp(5.32 * row / ROWS) - 1);
    const z = depth - back, half = (depth * 1.12 + 1.1) * aspect;
    for (let col = 0; col <= COLS; col++) {
      const index = row * STRIDE + col * 4;
      const x = half * (col * 2 / COLS - 1);
      buffer[index] = x;
      buffer[index + 1] = sample(x * cos + z * sin, z * cos - x * sin) * relief;
      buffer[index + 2] = z;
    }
  }
  const sunX = -0.87 * cos - 0.49 * sin, sunZ = -0.87 * sin + 0.49 * cos;
  for (let row = 0; row <= ROWS; row++) {
    for (let col = 0; col <= COLS; col++) {
      const i = row * STRIDE + col * 4;
      const left = col ? i - 4 : i, right = col < COLS ? i + 4 : i;
      const front = row < ROWS ? i + STRIDE : i, rear = row ? i - STRIDE : i;
      const dx = (buffer[right + 1] - buffer[left + 1]) / (buffer[right] - buffer[left]);
      const dz = (buffer[front + 1] - buffer[rear + 1] - dx * (buffer[front] - buffer[rear])) /
        (buffer[front + 2] - buffer[rear + 2]);
      buffer[i + 3] = clamp(1 - (dx * sunX + dz * sunZ) * 0.92, 0.56, 1.36);
    }
  }
}

export class SatelliteMap {
  constructor() {
    this.canvas = document.createElement("canvas");
    this.vertices = new Float32Array(STRIDE * (ROWS + 1));
    this.tileIds = new Int32Array(4).fill(-1);
    this.photos = new Map();
    this.retryAfter = 0;
    this.state = "loading";
    this.canvas.addEventListener("webglcontextlost", event => {
      event.preventDefault();
      this.state = "offline";
    });
    this.canvas.addEventListener("webglcontextrestored", () => {
      this.photos.clear();
      this.tileIds.fill(-1);
      this.gl = null;
      this.retryAfter = 0;
    });
  }

  initialise() {
    const gl = this.canvas.getContext("webgl2", {antialias: false, alpha: true});
    if (!gl) throw Error("WebGL 2 is unavailable");
    const program = programFor(gl);
    gl.useProgram(program);
    gl.enable(gl.DEPTH_TEST);
    const location = name => gl.getUniformLocation(program, name);
    this.uniforms = {camera: location("camera"), axes: location("axes"),
      map: location("transformMap"), ids: location("tileIds")};
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, this.vertices.byteLength, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);
    const indices = meshIndices();
    this.count = indices.length;
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
    const filtering = gl.getExtension("EXT_texture_filter_anisotropic");
    const anisotropy = filtering ? Math.min(4, gl.getParameter(filtering.MAX_TEXTURE_MAX_ANISOTROPY_EXT)) : 1;
    for (let i = 0; i < 5; i++) {
      gl.uniform1i(location(i === 0 ? "overview" : "photo" + (i - 1)), i);
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      if (filtering) gl.texParameterf(gl.TEXTURE_2D, filtering.TEXTURE_MAX_ANISOTROPY_EXT, anisotropy);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    }
    this.gl = gl;
  }

  load(slot, name, id) {
    const previous = this.photos.get(slot);
    if (previous?.name === name && (!previous.retry || performance.now() < previous.retry)) return;
    if (previous?.image) previous.image.src = "";
    const image = new Image();
    const photo = {name, image, retry: 0, ready: false};
    this.photos.set(slot, photo);
    image.onerror = () => {
      photo.retry = performance.now() + 30000;
      photo.image = null;
    };
    image.onload = () => {
      const gl = this.gl;
      if (this.photos.get(slot) !== photo || !gl || gl.isContextLost()) return;
      gl.activeTexture(gl.TEXTURE0 + slot);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      gl.generateMipmap(gl.TEXTURE_2D);
      if (gl.getError() !== gl.NO_ERROR) {
        photo.retry = performance.now() + 30000;
      } else {
        photo.ready = true;
        if (slot > 0) this.tileIds[slot - 1] = id;
      }
      if (slot > 0) photo.image = null;
    };
    image.src = "/explorer/satellite/" + name + ".webp";
  }

  prepare(origin) {
    if (!inCoverage(origin)) return this.state = "outside";
    if (!this.gl && performance.now() >= this.retryAfter) {
      try {
        this.initialise();
      } catch (error) {
        console.warn(error.message);
        this.retryAfter = performance.now() + 60000;
      }
    }
    if (!this.gl || this.gl.isContextLost()) return this.state = "offline";
    this.load(0, "north", -1);
    const overview = this.photos.get(0);
    if (!overview.ready) return this.state = overview.retry ? "offline" : "loading";
    for (const tile of nearbyTiles(origin)) this.load(tile.slot + 1, tile.col + "-" + tile.row, tile.id);
    return this.state = "ready";
  }

  drawScope(ctx, origin, scale) {
    const image = this.photos.get(0).image;
    const horizontal = scale * Math.cos(origin.lat * DEG);
    ctx.save();
    ctx.clip();
    ctx.globalAlpha = 0.66;
    ctx.drawImage(image, (-3 - origin.lon) * horizontal, (origin.lat - 55) * scale, 3 * horizontal, 3 * scale);
    ctx.restore();
  }

  draw(ctx, w, h, ratio, origin, sample, sin, cos, focal, back, cameraY, st, ct, relief) {
    const gl = this.gl;
    const scale = Math.min(ratio, 1920 / w, 1280 / h);
    const width = Math.round(w * scale), height = Math.round(h * scale);
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width;
      this.canvas.height = height;
      gl.viewport(0, 0, width, height);
    }
    fillMesh(this.vertices, sample, sin, cos, back, w / (2 * focal), relief);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.vertices);
    gl.uniform4f(this.uniforms.camera, cameraY, back, st, ct);
    gl.uniform4f(this.uniforms.axes, sin, cos, 2 * focal / w, 2 * focal / h);
    const degrees = 1 / (DEG * EARTH);
    gl.uniform4f(this.uniforms.map, origin.lon + 3, 55 - origin.lat, degrees / Math.cos(origin.lat * DEG), -degrees);
    gl.uniform4iv(this.uniforms.ids, this.tileIds);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.drawElements(gl.TRIANGLES, this.count, gl.UNSIGNED_SHORT, 0);
    ctx.drawImage(this.canvas, 0, 0, w, h);
  }
}
