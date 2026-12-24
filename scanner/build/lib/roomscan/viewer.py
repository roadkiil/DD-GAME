"""A single self-contained HTML page that shows the scan on a phone or a PC.

No external scripts and no network: the points are embedded in the file and
drawn with a small hand-written WebGL renderer. One finger or the mouse
orbits, pinch or the wheel zooms.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>roomscan viewer</title>
<style>
  html, body { margin: 0; height: 100%; background: #14161a; overflow: hidden;
    font: 14px/1.4 system-ui, sans-serif; color: #e8e8e8; }
  canvas { display: block; width: 100vw; height: 100vh; touch-action: none; }
  #info { position: fixed; left: 0; right: 0; top: 0; padding: 8px 12px;
    background: rgba(20, 22, 26, 0.75); pointer-events: none; }
  #info b { color: #fff; }
  #warn { color: #ffb454; }
  #legend { position: fixed; left: 0; right: 0; bottom: 0; padding: 8px 12px;
    background: rgba(20, 22, 26, 0.75); pointer-events: none; font-size: 12px; }
  .sw { display: inline-block; width: 10px; height: 10px; border-radius: 5px; margin: 0 4px 0 10px; }
  .label { position: fixed; transform: translate(8px, -50%); font-size: 12px; color: #ffe066;
    text-shadow: 0 0 3px #000; pointer-events: none; white-space: nowrap; }
  #fail { position: fixed; inset: 0; display: none; align-items: center; justify-content: center;
    padding: 24px; text-align: center; }
</style>
</head>
<body>
<canvas id="c"></canvas>
<div id="info"><b>roomscan</b> &middot; __COUNT__ &middot; __UNITS__<span id="warn">__WARN__</span><br>
  drag to orbit &middot; pinch or scroll to zoom</div>
<div id="legend"><span class="sw" style="background:#4fc3f7;margin-left:0"></span>camera path
  <span class="sw" style="background:#ffe066"></span>markers
  <span class="sw" style="background:#7CFC8A"></span>start</div>
<div id="fail">This browser could not start WebGL, so the scan cannot be drawn here.</div>
<script>
"use strict";
const DATA = __DATA__;
function bytes(b64) {
  const s = atob(b64), a = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
  return a;
}
const positions = new Float32Array(bytes(DATA.xyz).buffer);
const colours = bytes(DATA.rgb);
const pathPts = new Float32Array(DATA.path);
const markerIds = Object.keys(DATA.markers);
const markerPts = new Float32Array(markerIds.flatMap(k => DATA.markers[k]));

const canvas = document.getElementById("c");
const gl = canvas.getContext("webgl", { antialias: true });
if (!gl) { document.getElementById("fail").style.display = "flex"; throw new Error("no WebGL"); }

function shader(type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, shader(gl.VERTEX_SHADER,
  "attribute vec3 p; attribute vec3 c; uniform mat4 m; uniform float size; uniform vec3 flat_c;" +
  "uniform float use_flat; varying vec3 v;" +
  "void main() { gl_Position = m * vec4(p, 1.0); gl_PointSize = size; v = mix(c, flat_c, use_flat); }"));
gl.attachShader(prog, shader(gl.FRAGMENT_SHADER,
  "precision mediump float; varying vec3 v; void main() { gl_FragColor = vec4(v, 1.0); }"));
gl.linkProgram(prog);
if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
gl.useProgram(prog);
const loc = { p: gl.getAttribLocation(prog, "p"), c: gl.getAttribLocation(prog, "c"),
  m: gl.getUniformLocation(prog, "m"), size: gl.getUniformLocation(prog, "size"),
  flat: gl.getUniformLocation(prog, "flat_c"), useFlat: gl.getUniformLocation(prog, "use_flat") };

function buffer(data) {
  const b = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  return b;
}
const bufPos = buffer(positions), bufCol = buffer(colours);
const bufPath = buffer(pathPts), bufMark = buffer(markerPts);

// orbit camera: Z is up, looking at the middle of the camera path
// start far enough back that the whole cloud fits, including on a tall, narrow phone screen
let yaw = 0.6, pitch = 0.6;
let dist = DATA.radius * 2.6 / Math.min(1, (canvas.clientWidth || 1) / (canvas.clientHeight || 1));
const target = [0, 0, DATA.focus_z];

function matMul(a, b) {
  const o = new Float32Array(16);
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) {
    let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
    o[c * 4 + r] = s;
  }
  return o;
}
function viewProj() {
  const aspect = canvas.width / canvas.height, f = 1 / Math.tan(0.45);
  const near = Math.max(dist * 0.01, DATA.radius * 0.002), far = dist + DATA.radius * 20;
  const P = new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0,
    0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0]);
  const cp = Math.cos(pitch), sp = Math.sin(pitch), cy = Math.cos(yaw), sy = Math.sin(yaw);
  const eye = [target[0] + dist * cp * cy, target[1] + dist * cp * sy, target[2] + dist * sp];
  const fwd = [-cp * cy, -cp * sy, -sp];
  const right = [-sy, cy, 0];                       // forward x up, normalised
  const up = [right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2],
              right[0] * fwd[1] - right[1] * fwd[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const V = new Float32Array([right[0], up[0], -fwd[0], 0, right[1], up[1], -fwd[1], 0,
    right[2], up[2], -fwd[2], 0, -dot(right, eye), -dot(up, eye), dot(fwd, eye), 1]);
  return matMul(P, V);
}

const labels = markerIds.map(id => {
  const d = document.createElement("div");
  d.className = "label"; d.textContent = "marker " + id;
  document.body.appendChild(d); return d;
});

function attrib(buf, location, size, type, normalised) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.enableVertexAttribArray(location);
  gl.vertexAttribPointer(location, size, type, normalised, 0, 0);
}
function draw() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  gl.viewport(0, 0, w, h);
  gl.clearColor(0.078, 0.086, 0.102, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);
  const m = viewProj();
  gl.uniformMatrix4fv(loc.m, false, m);

  gl.uniform1f(loc.useFlat, 0); gl.uniform1f(loc.size, 2.2 * dpr);
  attrib(bufPos, loc.p, 3, gl.FLOAT, false);
  attrib(bufCol, loc.c, 3, gl.UNSIGNED_BYTE, true);
  gl.drawArrays(gl.POINTS, 0, positions.length / 3);

  gl.disableVertexAttribArray(loc.c); gl.vertexAttrib3f(loc.c, 0, 0, 0);
  gl.uniform1f(loc.useFlat, 1);
  if (pathPts.length >= 6) {
    attrib(bufPath, loc.p, 3, gl.FLOAT, false);
    gl.uniform3f(loc.flat, 0.31, 0.76, 0.97);
    gl.drawArrays(gl.LINE_STRIP, 0, pathPts.length / 3);
    gl.uniform3f(loc.flat, 0.49, 0.99, 0.54); gl.uniform1f(loc.size, 9 * dpr);
    gl.drawArrays(gl.POINTS, 0, 1);
  }
  if (markerPts.length) {
    attrib(bufMark, loc.p, 3, gl.FLOAT, false);
    gl.uniform3f(loc.flat, 1.0, 0.88, 0.4); gl.uniform1f(loc.size, 9 * dpr);
    gl.disable(gl.DEPTH_TEST);
    gl.drawArrays(gl.POINTS, 0, markerPts.length / 3);
  }
  labels.forEach((el, i) => {
    const x = markerPts[i * 3], y = markerPts[i * 3 + 1], z = markerPts[i * 3 + 2];
    const cw = m[3] * x + m[7] * y + m[11] * z + m[15];
    if (cw <= 0) { el.style.display = "none"; return; }
    const cx = (m[0] * x + m[4] * y + m[8] * z + m[12]) / cw;
    const cy = (m[1] * x + m[5] * y + m[9] * z + m[13]) / cw;
    el.style.display = "block";
    el.style.left = ((cx * 0.5 + 0.5) * canvas.clientWidth) + "px";
    el.style.top = ((1 - (cy * 0.5 + 0.5)) * canvas.clientHeight) + "px";
  });
}
let queued = false;
function redraw() { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; draw(); }); } }

const pointers = new Map();
let pinch = 0;
canvas.addEventListener("pointerdown", e => { canvas.setPointerCapture(e.pointerId); pointers.set(e.pointerId, [e.clientX, e.clientY]); pinch = 0; });
canvas.addEventListener("pointerup", e => { pointers.delete(e.pointerId); pinch = 0; });
canvas.addEventListener("pointercancel", e => { pointers.delete(e.pointerId); pinch = 0; });
canvas.addEventListener("pointermove", e => {
  if (!pointers.has(e.pointerId)) return;
  const prev = pointers.get(e.pointerId);
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
  if (pointers.size === 1) {
    yaw -= (e.clientX - prev[0]) * 0.008;
    pitch = Math.max(-1.55, Math.min(1.55, pitch + (e.clientY - prev[1]) * 0.008));
  } else if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (pinch > 0 && d > 0) dist *= pinch / d;
    pinch = d;
  }
  dist = Math.max(DATA.radius * 0.02, Math.min(DATA.radius * 30, dist));
  redraw();
});
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  dist = Math.max(DATA.radius * 0.02, Math.min(DATA.radius * 30, dist * Math.exp(e.deltaY * 0.001)));
  redraw();
}, { passive: false });
window.addEventListener("resize", redraw);
draw();
</script>
</body>
</html>
"""


def write_viewer(
    path: Path,
    xyz: np.ndarray,
    rgb: np.ndarray,
    camera_path: np.ndarray,
    markers: dict[int, np.ndarray],
    units: str,
    max_points: int = 300_000,
) -> None:
    """Write the viewer page. `units` is "cm" or "arbitrary"."""
    xyz = np.asarray(xyz, dtype=np.float32).reshape(-1, 3)
    rgb = np.asarray(rgb, dtype=np.uint8).reshape(-1, 3)
    total = len(xyz)
    if total > max_points:
        keep = np.sort(np.random.default_rng(0).choice(total, max_points, replace=False))
        xyz, rgb = xyz[keep], rgb[keep]
        count = f"showing {len(xyz):,} of {total:,} points"
    else:
        count = f"{total:,} points"

    camera_path = np.asarray(camera_path, dtype=np.float32).reshape(-1, 3)
    # frame the view on the bulk of the cloud, ignoring a few far-flung points
    if len(xyz):
        radius = float(np.percentile(np.linalg.norm(xyz, axis=1), 95))
    else:
        radius = float(np.abs(camera_path).max()) if len(camera_path) else 1.0
    radius = max(radius, 1e-6)

    data = {
        "xyz": base64.b64encode(np.ascontiguousarray(xyz).tobytes()).decode("ascii"),
        "rgb": base64.b64encode(np.ascontiguousarray(rgb).tobytes()).decode("ascii"),
        "path": [round(float(v), 3) for v in camera_path.ravel()],
        "markers": {str(i): [round(float(v), 3) for v in np.asarray(c).ravel()] for i, c in sorted(markers.items())},
        "radius": radius,
        "focus_z": float(np.median(xyz[:, 2])) if len(xyz) else 0.0,
    }
    if units == "cm":
        units_text, warn = "units: cm, Z up", ""
    else:
        units_text, warn = "units: arbitrary", " &middot; SCALE UNKNOWN: sizes are not real"
    page = (
        _PAGE.replace("__DATA__", json.dumps(data))
        .replace("__COUNT__", count)
        .replace("__UNITS__", units_text)
        .replace("__WARN__", warn)
    )
    Path(path).write_text(page, encoding="utf-8")
