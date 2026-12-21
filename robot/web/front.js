// Analytic pinhole projection of the current simulated site. No camera/network access.
const near = 0.1,
  eye = 0.55;
const faces = [
  [0, 1],
  [1, 2],
  [2, 3],
  [3, 0],
];
const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);

// Clip geometry before perspective division so objects crossing the vehicle
// plane never flip behind it or explode across the viewport.
function clip(vertices) {
  const out = [];
  let prev = vertices.at(-1);
  for (const next of vertices) {
    if (prev[1] > near !== next[1] > near) {
      out.push(mix(prev, next, (near - prev[1]) / (next[1] - prev[1])));
    }
    if (next[1] > near) out.push(next);
    prev = next;
  }
  return out;
}

export function drawFront(canvas, cfg, state, route, steps) {
  const w = canvas.clientWidth,
    h = canvas.clientHeight,
    ratio = Math.min(2, devicePixelRatio || 1);
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
  }
  const g = canvas.getContext('2d');
  g.setTransform(ratio, 0, 0, ratio, 0, 0);
  const { pose: p } = state;
  const c = Math.cos(p.yaw),
    s = Math.sin(p.yaw),
    f = Math.min(0.57 * w, h * 1.15),
    mid = h * 0.45;
  const view = ([x, y, z = 0]) => [(x - p.x) * s - (y - p.y) * c, (x - p.x) * c + (y - p.y) * s, z];
  const screen = ([x, y, z]) => [w / 2 + (f * x) / y, mid + (f * (eye - z)) / y];
  function polygon(points, fill, stroke, line = 1) {
    if (points.length < 3) return;
    g.beginPath();
    g.moveTo(...points[0]);
    for (let i = 1; i < points.length; i++) g.lineTo(...points[i]);
    g.closePath();
    if (fill) {
      g.fillStyle = fill;
      g.fill();
    }
    if (stroke) {
      g.lineWidth = line;
      g.strokeStyle = stroke;
      g.stroke();
    }
  }
  function surface(vertices, fill, stroke) {
    polygon(clip(vertices.map(view)).map(screen), fill, stroke);
  }
  function strip(a, b, low, high, fill, stroke) {
    surface(
      [
        [...a, low],
        [...b, low],
        [...b, high],
        [...a, high],
      ],
      fill,
      stroke,
    );
  }
  function line(a, b, color, width = 1) {
    const v = clip([view(a), view(b)]);
    if (v.length < 2) return;
    const start = screen(v[0]),
      end = screen(v[1]);
    g.beginPath();
    g.moveTo(...start);
    g.lineTo(...end);
    g.strokeStyle = color;
    g.lineWidth = width;
    g.stroke();
  }
  function path(a, b, width, color) {
    const l = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (l < 0.001) return;
    const dx = ((b[1] - a[1]) / l) * width,
      dy = (-(b[0] - a[0]) / l) * width;
    surface(
      [
        [a[0] - dx, a[1] - dy],
        [b[0] - dx, b[1] - dy],
        [b[0] + dx, b[1] + dy],
        [a[0] + dx, a[1] + dy],
      ],
      color,
    );
  }
  function gradient(y0, y1, stops) {
    const gr = g.createLinearGradient(0, y0, 0, y1);
    stops.forEach(([n, col]) => gr.addColorStop(n, col));
    return gr;
  }
  const sky = gradient(0, mid, [
    [0, '#537f91'],
    [0.7, '#a7c4cd'],
    [1, '#e6f0ee'],
  ]);
  g.fillStyle = sky;
  g.fillRect(0, 0, w, h);
  g.fillStyle = gradient(mid, h, [
    [0, '#7c989e'],
    [0.15, '#526e76'],
    [0.85, '#293f49'],
    [1, '#1d3039'],
  ]);
  g.fillRect(0, mid, w, h - mid);
  const W = cfg.width,
    H = cfg.height;
  for (let x = 0; x <= W; x++) line([x, 0], [x, H], '#abc1c738');
  for (let y = 0; y <= H; y++) line([0, y], [W, y], '#abc1c738');
  const boundary = [
    [0, 0],
    [W, 0],
    [W, H],
    [0, H],
  ];
  for (const [i, j] of faces) {
    const a = boundary[i],
      b = boundary[j];
    const n = Math.max(Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1]));
    strip(a, b, 0, 1.7, '#68838c');
    for (let k = 0; k < n; k++) {
      const u = mix(a, b, k / n),
        v = mix(a, b, (k + 1) / n);
      strip(u, v, 0.1, 1.68, k % 2 ? '#92abb0' : '#99b0b5', '#597783');
      strip(u, mix(u, v, 0.04), 0.05, 1.7, '#58747e');
    }
    strip(a, b, 0.42, 0.49, '#207e79');
    strip(a, b, 0, 0.09, '#243e49');
    strip(a, b, 1.67, 1.73, '#3e5e6a');
    strip(a, b, 1.71, 1.73, '#c9e1e1');
    path(mix(a, [W / 2, H / 2], 0.055), mix(b, [W / 2, H / 2], 0.055), 0.02, '#f7d791b8');
  }
  for (let i = 1; i < route.length; i++) {
    const a = route[i - 1],
      b = route[i],
      n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 0.48));
    path(a, b, 0.095, '#0f605b66');
    for (let j = 0; j < n; j++) path(mix(a, b, j / n), mix(a, b, (j + 0.68) / n), 0.041, '#71ffe0');
  }

  const items = [];
  function addBox([x, y, e, n], temporary) {
    const points = [
      [x, y],
      [e, y],
      [e, n],
      [x, n],
    ];
    const depth = Math.hypot(Math.max(x - p.x, 0, p.x - e), Math.max(y - p.y, 0, p.y - n));
    const height = temporary ? 0.88 : 1.38;
    items.push([
      depth,
      () => {
        surface(
          [
            [x - 0.06, y - 0.06],
            [e + 0.06, y - 0.06],
            [e + 0.06, n + 0.06],
            [x - 0.06, n + 0.06],
          ],
          '#14232d70',
        );
        for (const [i, j] of faces) {
          if (![p.y < y, p.x > e, p.y > n, p.x < x][i]) continue;
          const a = points[i],
            b = points[j],
            dark = i % 2;
          const trim = temporary ? '#994c20' : dark ? '#233c4b' : '#395568';
          strip(a, b, 0, height, trim, '#183541');
          const count = Math.max(1, Math.round(Math.hypot(a[0] - b[0], a[1] - b[1]) / 0.85));
          const rows = temporary ? 1 : 2;
          for (let k = 0; k < count; k++) {
            const u = mix(a, b, (k + 0.035) / count),
              v = mix(a, b, (k + 0.965) / count);
            for (let row = 0; row < rows; row++) {
              const base = (row * height) / rows,
                top = ((row + 1) * height) / rows - 0.04;
              const fill = temporary ? (dark ? '#cd6b2c' : '#ef9345') : dark ? '#365766' : '#527583';
              strip(u, v, base + 0.085, top, fill, '#132e3a');
              strip(u, v, top - 0.02, top, temporary ? '#ffcc7a' : '#89a4ad');
              strip(
                mix(u, v, 0.05),
                mix(u, v, 0.95),
                base + 0.15,
                top - 0.12,
                temporary ? '#c6682f' : '#18394629',
                trim,
              );
              strip(
                mix(u, v, 0.1),
                mix(u, v, 0.36),
                top - 0.235,
                top - 0.16,
                temporary ? '#fff1d6' : '#aec3c4',
              );
              strip(mix(u, v, 0.12), mix(u, v, 0.24), top - 0.21, top - 0.19, '#1c414b');
              if (temporary) strip(u, v, 0.32, 0.44, '#ffedc5');
            }
            strip(
              mix(u, v, 0.86),
              mix(u, v, 0.92),
              0.09,
              height - 0.045,
              temporary ? '#bd5618' : '#233e4c91',
            );
          }
          strip(a, b, height - 0.05, height, temporary ? '#ffc572' : '#8aabb7');
          strip(a, b, 0.03, 0.09, temporary ? '#fde2a1' : '#dba94c');
        }
      },
    ]);
  }
  for (const b of cfg.layouts[state.layout].boxes) addBox(b, false);
  for (const b of state.extra) addBox(b, true);
  for (const [key, pair] of Object.entries(cfg.landmarks)) {
    const [x, y] = pair,
      projection = view([x, y, 0.85]);
    if (projection[1] < 0.45) continue;
    const selected = steps.some((step) => step.target === key);
    items.push([
      Math.hypot(x - p.x, y - p.y),
      () => {
        const ring = Array.from({ length: 32 }, (_, i) => [
          x + 0.3 * Math.cos((i / 16) * Math.PI),
          y + 0.3 * Math.sin((i / 16) * Math.PI),
        ]);
        surface(ring, '#2ce8ca52', selected ? '#76ffdd' : '#cee6ed');
        const [sx, sy] = screen(projection),
          r = Math.min(18, Math.max(10, (f * 0.14) / projection[1]));
        line([x, y], [x, y, 0.85], '#b6ffe4aa', 1.5);
        g.beginPath();
        g.arc(sx, sy, r, 0, Math.PI * 2);
        g.fillStyle = selected ? '#0e655d' : '#233b48';
        g.fill();
        g.lineWidth = 1.5;
        g.strokeStyle = selected ? '#80f6da' : '#d0e5f0';
        g.stroke();
        g.fillStyle = 'white';
        g.font = 'bold ' + Math.round(r) + 'px sans-serif';
        g.textAlign = 'center';
        g.textBaseline = 'middle';
        g.fillText(key, sx, sy + 0.5);
      },
    ]);
  }
  items.sort((a, b) => b[0] - a[0]);
  for (const [, draw] of items) draw();
  const vignette = gradient(0, h, [
    [0, '#07161d6e'],
    [0.19, '#08182000'],
    [0.74, '#08182000'],
    [1, '#0818208c'],
  ]);
  g.fillStyle = vignette;
  g.fillRect(0, 0, w, h);
  polygon(
    [
      [0.16 * w, h],
      [0.26 * w, h * 0.91],
      [0.74 * w, h * 0.91],
      [0.84 * w, h],
    ],
    '#1a303b',
    '#95b2bc',
  );
  polygon(
    [
      [0.23 * w, h],
      [0.31 * w, h * 0.927],
      [0.69 * w, h * 0.927],
      [0.77 * w, h],
    ],
    '#2b4753',
    '#436773',
  );
  const color = state.locked || state.fault ? '#ff9b80' : '#73f9d8';
  g.fillStyle = color;
  g.fillRect(0.44 * w, h * 0.94, 0.12 * w, 3);
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.font = '600 12px "Noto Sans CJK SC",sans-serif';
  const front = state.ranges.length ? state.ranges[0].toFixed(2) + ' m' : '无回波';
  g.fillStyle = '#10232bed';
  g.fillRect(w / 2 - 77, h * 0.82 - 15, 154, 30);
  g.fillStyle = color;
  g.fillText('仿真前视 · ' + front, w / 2, h * 0.82);
}
