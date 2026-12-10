/* Spin-it 3D models for lesson pages (Dec 10, Jian approved "spin-it pages").
   Plain canvas, no library. Drag (or use arrow keys) to turn a model; buttons change what it shows. */
(function () {
  "use strict";
  var COL = { bg: "#0E1A32", line: "#0E1A32", wire: "#cfd5e3", y: "#FFD23F", g: "#5FD3A0", b: "#7FA7FF", c: "#FF8A65", s: "#2B447A" };
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var LIGHT = norm([-0.35, 0.65, 0.68]);

  function norm(v) { var l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; }
  function hex(c, k) {
    var n = parseInt(c.slice(1), 16), r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return "rgb(" + Math.round(r * k) + "," + Math.round(g * k) + "," + Math.round(b * k) + ")";
  }

  /* ---------- models: each returns {cubes:[{p:[x,y,z],c:color,label?}], r:radius} or a sphere model ---------- */
  function painted(n, mode) {
    var out = [], m = n - 1, cols = { 3: "#8F7CF0", 2: "#F28C38", 1: "#2FB59B", 0: "#A7B0C0" };
    for (var x = 0; x < n; x++) for (var y = 0; y < n; y++) for (var z = 0; z < n; z++) {
      var k = (x === 0 || x === m) + (y === 0 || y === m) + (z === 0 || z === m);
      if (mode === "all" || String(k) === mode) out.push({ p: [x, y, z], c: cols[k] });
    }
    return { cubes: out, center: [m / 2, m / 2, m / 2], r: n * 0.9 };
  }
  function columns(h, depthRows) {
    /* h: heights by column (staircase) or grid of heights (rows of columns, labels on top) */
    var out = [], grid = depthRows ? h : [h], rows = grid.length, cols = grid[0].length, maxh = 0;
    for (var r = 0; r < rows; r++) for (var c = 0; c < cols; c++) {
      var H = grid[r][c]; maxh = Math.max(maxh, H);
      for (var y = 0; y < H; y++) out.push({ p: [c, y, r], c: (c + r) % 2 ? COL.y : COL.g, label: depthRows && y === H - 1 ? String(H) : "" });
    }
    return { cubes: out, center: [(cols - 1) / 2, (maxh - 1) / 2, (rows - 1) / 2], r: Math.max(cols, maxh, rows) * 0.85 };
  }

  /* ---------- geometry ---------- */
  var FACES = [ // normal, 4 corners (unit cube from p to p+1)
    [[1, 0, 0], [[1, 0, 0], [1, 1, 0], [1, 1, 1], [1, 0, 1]]], [[-1, 0, 0], [[0, 0, 1], [0, 1, 1], [0, 1, 0], [0, 0, 0]]],
    [[0, 1, 0], [[0, 1, 0], [0, 1, 1], [1, 1, 1], [1, 1, 0]]], [[0, -1, 0], [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]]],
    [[0, 0, 1], [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]], [[0, 0, -1], [[1, 0, 0], [0, 0, 0], [0, 1, 0], [1, 1, 0]]]];

  function Viewer(fig) {
    var cfg = JSON.parse(fig.getAttribute("data-spin"));
    this.fig = fig; this.cfg = cfg; this.cv = fig.querySelector("canvas"); this.ctx = this.cv.getContext("2d");
    this.note = fig.querySelector(".spin-note");
    this.yaw = cfg.yaw != null ? cfg.yaw : -0.6; this.pitch = cfg.pitch != null ? cfg.pitch : 0.45;
    this.auto = !reduce; this.target = null; this.mode = cfg.mode || "all"; this.visible = false; this.running = false;
    this.build(); this.bind(); this.size();
  }
  Viewer.prototype.build = function () {
    var c = this.cfg, m = this.mode;
    if (c.type === "painted") this.model = painted(c.n, m);
    else if (c.type === "stairs") this.model = columns(c.h, false);
    else if (c.type === "stack") this.model = columns(c.h, true);
    else this.model = { sphere: true, a: c.a || 4, r: 3.6 };
    if (this.model.cubes) this.faces = this.cubeFaces(this.model.cubes);
  };
  Viewer.prototype.cubeFaces = function (cubes) {
    var set = {}, out = [], i, j;
    for (i = 0; i < cubes.length; i++) set[cubes[i].p.join()] = 1;
    for (i = 0; i < cubes.length; i++) {
      var q = cubes[i], p = q.p;
      for (j = 0; j < 6; j++) {
        var nrm = FACES[j][0];
        if (set[[p[0] + nrm[0], p[1] + nrm[1], p[2] + nrm[2]].join()]) continue; // hidden by a neighbour
        out.push({ n: nrm, v: FACES[j][1].map(function (k) { return [p[0] + k[0], p[1] + k[1], p[2] + k[2]]; }),
          c: q.c, label: nrm[1] === 1 ? q.label : "" });
      }
    }
    return out;
  };
  Viewer.prototype.rot = function (v) {
    var cy = Math.cos(this.yaw), sy = Math.sin(this.yaw), cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    var x = v[0] * cy + v[2] * sy, z = -v[0] * sy + v[2] * cy, y = v[1];
    return [x, y * cp - z * sp, y * sp + z * cp];
  };
  Viewer.prototype.proj = function (v) {
    var D = this.model.r * 5, f = D / (D - v[2]);
    return [this.cx + this.s * v[0] * f, this.cy - this.s * v[1] * f, v[2]];
  };
  Viewer.prototype.size = function () {
    var dpr = Math.min(window.devicePixelRatio || 1, 2), w = this.cv.clientWidth, h = this.cv.clientHeight;
    this.cv.width = Math.round(w * dpr); this.cv.height = Math.round(h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.w = w; this.h = h; this.cx = w / 2; this.cy = h / 2; this.s = Math.min(w, h) * 0.42 / this.model.r;
    this.draw();
  };
  Viewer.prototype.draw = function () {
    var ctx = this.ctx; ctx.fillStyle = COL.bg; ctx.fillRect(0, 0, this.w, this.h);
    if (this.model.sphere) return this.drawSphere();
    var cen = this.model.center, self = this, list = [];
    this.faces.forEach(function (f) {
      var n = self.rot(f.n); if (n[2] <= 0.001) return;
      var pts = f.v.map(function (v) { return self.proj(self.rot([v[0] - cen[0], v[1] - cen[1], v[2] - cen[2]])); });
      var z = (pts[0][2] + pts[1][2] + pts[2][2] + pts[3][2]) / 4;
      list.push({ pts: pts, z: z, k: 0.5 + 0.5 * Math.max(0, n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]), c: f.c, label: f.label });
    });
    list.sort(function (a, b) { return a.z - b.z; });
    ctx.lineJoin = "round"; ctx.lineWidth = Math.max(1, this.s * 0.04); ctx.strokeStyle = COL.line;
    list.forEach(function (q) {
      ctx.beginPath(); ctx.moveTo(q.pts[0][0], q.pts[0][1]);
      for (var i = 1; i < 4; i++) ctx.lineTo(q.pts[i][0], q.pts[i][1]);
      ctx.closePath(); ctx.fillStyle = hex(q.c, q.k); ctx.fill(); ctx.stroke();
    });
    ctx.fillStyle = COL.bg; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.font = "900 " + Math.round(this.s * 0.5) + "px Inter, system-ui, sans-serif";
    list.forEach(function (q) {
      if (!q.label) return;
      var x = (q.pts[0][0] + q.pts[2][0]) / 2, y = (q.pts[0][1] + q.pts[2][1]) / 2; ctx.fillText(q.label, x, y);
    });
  };
  Viewer.prototype.drawSphere = function () {
    var ctx = this.ctx, a = this.model.a, h = a / 2, self = this, m = this.mode;
    var R = m === "faces" ? h : m === "edges" ? h * Math.SQRT2 : h * Math.sqrt(3);
    var P = function (v) { return self.proj(self.rot(v)); };
    var segs = [], i, j, N = 48;
    for (i = 1; i < 8; i++) { // latitude circles
      var t = -Math.PI / 2 + i * Math.PI / 8, rr = R * Math.cos(t), yy = R * Math.sin(t);
      for (j = 0; j < N; j++) {
        var u0 = j / N * 2 * Math.PI, u1 = (j + 1) / N * 2 * Math.PI;
        segs.push([[rr * Math.cos(u0), yy, rr * Math.sin(u0)], [rr * Math.cos(u1), yy, rr * Math.sin(u1)]]);
      }
    }
    for (i = 0; i < 8; i++) { // longitude circles
      var u = i * Math.PI / 8;
      for (j = 0; j < N; j++) {
        var t0 = j / N * 2 * Math.PI, t1 = (j + 1) / N * 2 * Math.PI;
        segs.push([[R * Math.cos(t0) * Math.cos(u), R * Math.sin(t0), R * Math.cos(t0) * Math.sin(u)],
                   [R * Math.cos(t1) * Math.cos(u), R * Math.sin(t1), R * Math.cos(t1) * Math.sin(u)]]);
      }
    }
    var edges = [], V = [];
    for (i = 0; i < 8; i++) V.push([i & 1 ? h : -h, i & 2 ? h : -h, i & 4 ? h : -h]);
    for (i = 0; i < 8; i++) for (j = i + 1; j < 8; j++) { var d = i ^ j; if (d === 1 || d === 2 || d === 4) edges.push([V[i], V[j]]); }
    var dots = m === "faces" ? [[h, 0, 0], [-h, 0, 0], [0, h, 0], [0, -h, 0], [0, 0, h], [0, 0, -h]]
      : m === "edges" ? edges.map(function (e) { return [(e[0][0] + e[1][0]) / 2, (e[0][1] + e[1][1]) / 2, (e[0][2] + e[1][2]) / 2]; }) : V;
    function line(s, col, w, alpha) {
      var p = P(s[0]), q = P(s[1]); ctx.globalAlpha = alpha; ctx.strokeStyle = col; ctx.lineWidth = w;
      ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
    }
    function front(s) { return self.rot([(s[0][0] + s[1][0]) / 2, (s[0][1] + s[1][1]) / 2, (s[0][2] + s[1][2]) / 2])[2] >= 0; }
    var fill = ctx.createRadialGradient(this.cx - R * this.s * 0.3, this.cy - R * this.s * 0.3, 0, this.cx, this.cy, R * this.s * 1.05);
    fill.addColorStop(0, "rgba(224,69,123,.35)"); fill.addColorStop(1, "rgba(43,68,122,.25)");
    ctx.fillStyle = fill; ctx.beginPath(); ctx.arc(this.cx, this.cy, R * this.s, 0, 7); ctx.fill();
    ctx.lineCap = "round";
    segs.forEach(function (s) { if (!front(s)) line(s, COL.wire, 1, 0.15); });
    edges.forEach(function (s) { if (!front(s)) line(s, COL.b, 2, 0.45); });
    segs.forEach(function (s) { if (front(s)) line(s, COL.wire, 1, 0.55); });
    edges.forEach(function (s) { if (front(s)) line(s, COL.b, 3, 1); });
    line([[0, 0, 0], dots[0]], COL.y, 3, 1);
    ctx.globalAlpha = 1;
    dots.forEach(function (d) {
      var p = P(d), z = self.rot(d)[2];
      ctx.globalAlpha = z >= 0 ? 1 : 0.4; ctx.fillStyle = COL.y;
      ctx.beginPath(); ctx.arc(p[0], p[1], Math.max(3, self.s * 0.12), 0, 7); ctx.fill();
    });
    ctx.globalAlpha = 1;
    var c = P([0, 0, 0]); ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(c[0], c[1], 3, 0, 7); ctx.fill();
  };
  Viewer.prototype.loop = function () {
    var self = this;
    if (this.running) return; this.running = true;
    (function tick() {
      if (!self.visible || (!self.auto && !self.target)) { self.running = false; return; }
      if (self.target) {
        var dy = self.target[0] - self.yaw, dp = self.target[1] - self.pitch;
        self.yaw += dy * 0.15; self.pitch += dp * 0.15;
        if (Math.abs(dy) + Math.abs(dp) < 0.002) { self.yaw = self.target[0]; self.pitch = self.target[1]; self.target = null; }
      } else self.yaw += 0.006;
      self.draw(); requestAnimationFrame(tick);
    })();
  };
  Viewer.prototype.stop = function () { this.auto = false; this.target = null; };
  Viewer.prototype.bind = function () {
    var self = this, cv = this.cv, down = null;
    cv.addEventListener("pointerdown", function (ev) { down = [ev.clientX, ev.clientY]; self.stop(); try { cv.setPointerCapture(ev.pointerId); } catch (x) {} });
    cv.addEventListener("pointermove", function (ev) {
      if (!down) return;
      self.yaw += (ev.clientX - down[0]) * 0.01;
      self.pitch = Math.max(-1.5, Math.min(1.5, self.pitch + (ev.clientY - down[1]) * 0.01));
      down = [ev.clientX, ev.clientY]; self.draw();
    });
    ["pointerup", "pointercancel"].forEach(function (t) { cv.addEventListener(t, function () { down = null; }); });
    cv.addEventListener("keydown", function (ev) {
      var k = { ArrowLeft: [-0.15, 0], ArrowRight: [0.15, 0], ArrowUp: [0, -0.15], ArrowDown: [0, 0.15] }[ev.key];
      if (!k) return; ev.preventDefault(); self.stop();
      self.yaw += k[0]; self.pitch = Math.max(-1.5, Math.min(1.5, self.pitch + k[1])); self.draw();
    });
    this.fig.querySelectorAll(".spin-b").forEach(function (b) {
      b.addEventListener("click", function () {
        self.fig.querySelectorAll(".spin-b").forEach(function (o) { o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
        if (b.dataset.mode) { self.mode = b.dataset.mode; self.build(); }
        if (b.dataset.auto) { self.target = null; self.auto = !reduce; }
        if (b.dataset.view) {
          var v = b.dataset.view.split(","), ty = +v[0], T = 2 * Math.PI;
          ty += T * Math.round((self.yaw - ty) / T); // turn the short way round
          self.auto = false; self.target = [ty, +v[1]];
        }
        if (self.note && b.dataset.note) self.note.textContent = b.dataset.note;
        self.draw(); self.loop();
      });
    });
    window.addEventListener("resize", function () { self.size(); });
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (es) { self.visible = es[0].isIntersecting; if (self.visible) self.loop(); }).observe(this.fig);
    } else { this.visible = true; this.loop(); }
  };
  document.querySelectorAll("figure.spin[data-spin]").forEach(function (f) { new Viewer(f); });
})();
