// Canvas coordinates run down the screen. All API positions stay in metres, Y north.
const tau = Math.PI * 2;
const white = '#e4f2f6';
const mint = '#5ffee1';
const laser = '#80c7ff';
const amber = '#ffbd65';

function surface(canvas) {
  const w = canvas.clientWidth,
    h = canvas.clientHeight;
  const ratio = Math.min(2, devicePixelRatio || 1);
  if (!w || !h) return null;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
  }
  const g = canvas.getContext('2d');
  g.setTransform(ratio, 0, 0, ratio, 0, 0);
  g.clearRect(0, 0, w, h);
  g.lineCap = 'round';
  g.lineJoin = 'round';
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  const field = g.createRadialGradient(w * 0.45, h * 0.45, 10, w * 0.5, h * 0.5, w * 0.72);
  field.addColorStop(0, '#1a3540');
  field.addColorStop(1, '#0c1d27');
  g.fillStyle = field;
  g.fillRect(0, 0, w, h);
  return { g, w, h };
}

function box(g, x, y, w, h, r, fill, stroke, width = 1) {
  g.beginPath();
  g.roundRect(x, y, w, h, r);
  if (fill) {
    g.fillStyle = fill;
    g.fill();
  }
  if (stroke) {
    g.strokeStyle = stroke;
    g.lineWidth = width;
    g.stroke();
  }
}
function dot(g, x, y, r, fill, stroke, width = 1) {
  g.beginPath();
  g.arc(x, y, r, 0, tau);
  if (fill) {
    g.fillStyle = fill;
    g.fill();
  }
  if (stroke) {
    g.strokeStyle = stroke;
    g.lineWidth = width;
    g.stroke();
  }
}
function path(g, points, color, width = 1, dash = []) {
  if (points.length < 2) return;
  g.beginPath();
  g.moveTo(...points[0]);
  for (const p of points.slice(1)) g.lineTo(...p);
  g.lineWidth = width;
  g.strokeStyle = color;
  g.setLineDash(dash);
  g.stroke();
  g.setLineDash([]);
}
function text(g, label, x, y, color, size = 11, bold = 500) {
  g.fillStyle = color;
  g.font = bold + ' ' + size + 'px Inter, Arial, "Noto Sans CJK SC", sans-serif';
  g.fillText(label, x, y);
}

function transform(canvas, cfg) {
  const w = canvas.clientWidth,
    h = canvas.clientHeight;
  const compact = w < 520;
  const margin = compact ? 16 : 32;
  const space = canvas.id === 'replay' ? 40 : compact ? 90 : 101;
  const scale = Math.min((w - margin * 2) / cfg.width, (h - space) / cfg.height);
  const x = (w - cfg.width * scale) / 2,
    y = (h + cfg.height * scale) / 2 - (compact ? 3 : 4);
  const world = ([px, py]) => [x + px * scale, y - py * scale];
  return { scale, world, x, y, compact };
}
export function getPoint(canvas, cfg, event) {
  const { x, y, scale } = transform(canvas, cfg);
  const b = canvas.getBoundingClientRect();
  const px = Math.round(((event.clientX - b.left - x) / scale) * 100) / 100;
  const py = Math.round(((y - event.clientY + b.top) / scale) * 100) / 100;
  return px >= 0 && py >= 0 && px <= cfg.width && py <= cfg.height ? { x: px, y: py } : null;
}

function shelf(g, tl, br, extra, compact) {
  const [x, y] = tl,
    w = br[0] - x,
    h = br[1] - y;
  const edge = extra ? '#f0ad6d' : '#7092a0';
  const fill = extra ? '#774835' : '#365362';
  const depth = compact ? 2 : 4;
  box(g, x - 2, y + depth + 1, w + 4, h + 2, 5, '#06131c72');
  box(g, x, y + depth, w, h, 3, extra ? '#623728' : '#243d4a', edge + '66');
  box(g, x, y, w, h, 3, fill, edge, 1.2);
  g.save();
  g.beginPath();
  g.rect(x + 2, y + 2, w - 4, h - 4);
  g.clip();
  for (let i = -h; i < w; i += 7) {
    path(
      g,
      [
        [x + i, y + h],
        [x + i + h, y],
      ],
      extra ? '#ec935c77' : '#7799a934',
    );
  }
  g.restore();
  if (extra) {
    text(g, '!', x + w / 2, y + h / 2 + 1, '#ffe2af', compact ? 11 : 17, 700);
    return;
  }
  for (const xx of [x + 2, x + w - 2]) {
    path(
      g,
      [
        [xx, y + 4],
        [xx, y + h - 4],
      ],
      '#91b6c043',
      1.5,
    );
  }
  for (const yy of [y + 2, y + h - 2]) {
    path(
      g,
      [
        [x + 2, yy],
        [x + w - 2, yy],
      ],
      '#b7d1df44',
    );
  }
  const count = Math.max(1, Math.round(h / (compact ? 32 : 50)));
  for (let i = 1; i < count; i++) {
    const yy = y + (i * h) / count;
    path(
      g,
      [
        [x, yy],
        [x + w, yy],
      ],
      '#233f4c',
      3,
    );
    path(
      g,
      [
        [x, yy + 1],
        [x + w, yy + 1],
      ],
      '#82a3b4',
      1,
    );
  }
}

function rover(g, x, y, yaw, small, locked) {
  const color = locked ? '#ff7268' : mint;
  g.save();
  g.translate(x, y);
  g.rotate(Math.PI / 2 - yaw);
  if (small) g.scale(0.78, 0.78);
  const glow = g.createRadialGradient(0, 0, 1, 0, 0, 33);
  glow.addColorStop(0, color + '88');
  glow.addColorStop(1, color + '00');
  dot(g, 0, 0, 33, glow);
  dot(g, 0, 0, 20, color + '12', color + 'aa', 1);
  path(
    g,
    [
      [-5, -23],
      [0, -28],
      [5, -23],
    ],
    color,
    2.7,
  );
  for (const j of [-1, 1]) {
    for (const k of [-1, 1]) {
      box(g, j * 8 - 2.5, k * 7 - 4, 5, 8, 1.5, '#10232b', '#a9c7d0');
    }
  }
  box(g, -8, -13, 16, 26, 4, white, '#092a34', 1.5);
  box(g, -6, -10, 12, 6, 2, '#163b46');
  box(g, -4, 7, 8, 3, 1, '#6a8790');
  dot(g, 0, 1, 4.7, '#163641', '#95abb0');
  dot(g, 0, 1, 2.3, color);
  g.restore();
}

export function drawMap(canvas, cfg, state, route = [], draft = [], cloud = false, grid = null) {
  const surfaceData = surface(canvas);
  if (!surfaceData || !cfg || !state) return;
  const { g, w, h } = surfaceData;
  const { scale: s, world, compact } = transform(canvas, cfg);
  const [left, top] = world([0, cfg.height]),
    [right, bottom] = world([cfg.width, 0]);
  const sw = right - left,
    sh = bottom - top;
  const { pose, ranges, extra } = state;
  const car = world([pose.x, pose.y]);

  for (let i = -Math.ceil(w / s); i <= Math.ceil(w / s) + cfg.width * 2; i++) {
    const x = left + (i * s) / 2;
    path(
      g,
      [
        [x, 0],
        [x, h],
      ],
      i % 2 ? '#9bd2d908' : '#9bd2d918',
    );
  }
  for (let i = -Math.ceil(h / s); i <= Math.ceil(h / s) + cfg.height * 2; i++) {
    const y = top + (i * s) / 2;
    path(
      g,
      [
        [0, y],
        [w, y],
      ],
      i % 2 ? '#9bd2d908' : '#9bd2d918',
    );
  }
  box(g, left - 4, top - 4, sw + 8, sh + 8, 7, '#16384345', '#54717f88', 1);
  box(g, left, top, sw, sh, 4, null, '#718d9b', 1.7);
  for (let i = 1; i < cfg.width; i++) {
    const x = left + i * s;
    path(
      g,
      [
        [x, top],
        [x, top + 4],
      ],
      '#9bb1ba88',
    );
    path(
      g,
      [
        [x, bottom],
        [x, bottom - 4],
      ],
      '#9bb1ba88',
    );
  }
  for (let i = 1; i < cfg.height; i++) {
    const y = top + i * s;
    path(
      g,
      [
        [left, y],
        [left + 4, y],
      ],
      '#9bb1ba88',
    );
    path(
      g,
      [
        [right, y],
        [right - 4, y],
      ],
      '#9bb1ba88',
    );
    if (!compact) text(g, String(cfg.height - i), left - 15, y, '#7694a3', 10);
  }
  for (let i = 2; i < cfg.width; i += 2) {
    if (!compact && canvas.id === 'replay') text(g, String(i), left + i * s, bottom + 13, '#7694a3', 10);
  }
  for (const x of [left, right])
    for (const y of [top, bottom]) {
      const dx = x === left ? 12 : -12,
        dy = y === top ? 12 : -12;
      path(
        g,
        [
          [x + dx, y],
          [x, y],
          [x, y + dy],
        ],
        '#a0bbc5',
        2.5,
      );
    }
  g.save();
  if (grid) {
    const unit = s * grid.resolution;
    const [ox, oy] = world(grid.origin);
    for (let i = 0; i < grid.data.length; i++) {
      const value = grid.data[i];
      if (value === -1) continue;
      g.fillStyle = value === 0 ? '#227569' : '#f0be73';
      const x = ox + (i % grid.width) * unit,
        y = oy - (1 + Math.floor(i / grid.width)) * unit;
      g.fillRect(x, y, unit + 0.25, unit + 0.25);
    }
    g.restore();
    path(g, (state.task.trail || []).map(world), white, 1.5);
    rover(g, ...car, pose.yaw, compact, state.locked || state.fault);
    return;
  }
  if (cloud) g.globalAlpha = 0.25;
  for (const [a, b, c, d] of cfg.layouts[state.layout || 'warehouse'].boxes)
    shelf(g, world([a, d]), world([c, b]), false, compact);
  g.restore();
  for (const [a, b, c, d] of extra) shelf(g, world([a, d]), world([c, b]), true, compact);

  if (ranges.length) {
    const pts = ranges.map((r, i) => {
      const a = pose.yaw + (tau * i) / ranges.length;
      return [car[0] + s * r * Math.cos(a), car[1] - s * r * Math.sin(a)];
    });
    g.save();
    g.beginPath();
    g.moveTo(...pts[0]);
    for (const pt of pts) g.lineTo(...pt);
    g.closePath();
    g.fillStyle = cloud ? '#59adff20' : '#63c2ed0e';
    g.fill();
    g.clip();
    for (let r = 1; r <= cfg.maxRange; r++) {
      dot(g, ...car, s * r, null, cloud ? '#90c8ff4f' : '#86c4f927');
    }
    for (let i = 0; i < pts.length; i += cloud ? 1 : 4) {
      path(g, [car, pts[i]], cloud ? '#81c7ff35' : '#90d5fa16');
    }
    g.restore();
    pts.forEach((pt, i) => {
      if (ranges[i] < cfg.maxRange) dot(g, ...pt, cloud ? 2 : 1.4, cloud ? '#91d6ff' : laser + 'cf');
    });
  }

  if (!cloud) {
    const points = route.map(world);
    path(g, points, '#091f27b0', 5);
    path(g, points, mint, 2.2, [7, 5]);
    for (let i = 1; i < points.length; i++) {
      const [x, y] = points[i - 1],
        dx = points[i][0] - x,
        dy = points[i][1] - y;
      if (Math.hypot(dx, dy) < 54) continue;
      g.save();
      g.translate(x + dx * 0.55, y + dy * 0.55);
      g.rotate(Math.atan2(dy, dx));
      path(
        g,
        [
          [-4, -4],
          [1, 0],
          [-4, 4],
        ],
        mint,
        2.3,
      );
      g.restore();
    }
    path(g, (state.task.trail || []).map(world), amber, 2.9);
    for (const [label, p] of Object.entries(cfg.landmarks)) {
      const [x, y] = world(p),
        isHome = label === 'H',
        active = draft.some((step) => step.target === label);
      const near = Math.hypot(x - car[0], y - car[1]) < (compact ? 27 : 34);
      if (near && !isHome) continue;
      const r = compact ? 10 : 13;
      if (isHome) {
        box(g, x - r - 5, y - r - 5, r * 2 + 10, r * 2 + 10, 6, '#4be0bd16', '#65cbbda0', 1.4);
        if (!near) text(g, 'H', x, y, mint, 13, 700);
        if (!compact) text(g, '基站', x, y + 31, '#a8ddd7', 11);
      } else {
        dot(g, x, y, r + 4, '#18333baa');
        dot(g, x, y, r, active ? '#143e42' : '#263f4c', active ? mint : '#85a1ae', 1.6);
        text(g, label, x, y + 0.5, active ? mint : white, compact ? 11 : 13, 700);
      }
    }
    draft.forEach((step, i) => {
      if (step.op === 'goto' && !step.target) {
        const [x, y] = world([step.x, step.y]);
        dot(g, x, y, 10, '#1b3a3c', mint, 1.5);
        text(g, '' + (i + 1), x, y, mint, 11, 700);
      }
    });
  }
  rover(g, ...car, pose.yaw, compact, state.locked || state.fault);
  const nx = w - (compact ? 23 : 32),
    ny = compact ? 22 : 37;
  text(g, 'N', nx, ny - 11, white, 10, 650);
  g.beginPath();
  g.moveTo(nx, ny - 3);
  g.lineTo(nx - 6, ny + 12);
  g.lineTo(nx, ny + 9);
  g.lineTo(nx + 6, ny + 12);
  g.closePath();
  g.fillStyle = '#c1d5db';
  g.fill();
  if (!compact && left > 78) {
    const start = 15;
    path(
      g,
      [
        [start, 71],
        [start, 75],
        [start + s, 75],
        [start + s, 71],
      ],
      '#a2bac4',
    );
    text(g, '1 m', start + s / 2, 63, '#b3c9d2', 10);
  }
}

export function drawRadar(canvas, scan) {
  const data = surface(canvas);
  if (!data) return;
  const { g, w, h } = data,
    cx = w / 2,
    cy = h / 2,
    r = Math.min(w, h) / 2 - 39;
  if (!scan || !scan.ranges.length) {
    text(g, '等待有效扫描', cx, cy, white, 15);
    return;
  }
  const max = scan.range_max;
  for (let i = 0; i < 12; i++) {
    const a = (i * tau) / 12;
    path(
      g,
      [
        [cx, cy],
        [cx + Math.sin(a) * r, cy - Math.cos(a) * r],
      ],
      '#96c4d833',
    );
  }
  for (let i = 1; i <= 4; i++) {
    dot(g, cx, cy, (r * i) / 4, null, '#89afbf66');
    text(g, Number(((max * i) / 4).toFixed(2)) + ' m', cx + 17, cy - (r * i) / 4 + 8, '#9ab8c7', 10);
  }
  for (const [label, x, y] of [
    ['前', cx, cy - r - 18],
    ['后', cx, cy + r + 18],
    ['左', cx - r - 18, cy],
    ['右', cx + r + 18, cy],
  ])
    text(g, label, x, y, white, 12);
  const points = [];
  scan.ranges.forEach((n, i) => {
    if (n === null || n >= max) return;
    const a = scan.angle_min + i * scan.angle_increment;
    const point = [cx - (Math.sin(a) * r * n) / max, cy - (Math.cos(a) * r * n) / max];
    if (i % Math.ceil(scan.ranges.length / 240) === 0) path(g, [[cx, cy], point], '#54eacc29');
    points.push(point);
  });
  points.forEach((pt) => dot(g, ...pt, 2, mint));
  rover(g, cx, cy, Math.PI / 2, true, false);
}
