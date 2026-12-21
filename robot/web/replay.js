// This module has no transport. Imported files can only populate the local player.
import { $, modes, saveBlob } from './common.js';

function check(ok) {
  if (!ok) throw new Error('记录不完整或格式不正确，请选择从运行记录导出的 JSON 文件');
}
function list(a, max) {
  return Array.isArray(a) && a.length <= max;
}
function range(n, min, max) {
  return Number.isFinite(n) && n >= min && n <= max;
}
function boxes(values, cfg) {
  return (
    list(values, 8) &&
    values.every(
      (b) =>
        list(b, 4) &&
        b.length === 4 &&
        range(b[0], 0, cfg.width) &&
        range(b[1], 0, cfg.height) &&
        range(b[2], b[0], cfg.width) &&
        range(b[3], b[1], cfg.height),
    )
  );
}
function validStep(s, cfg) {
  if (!s || Array.isArray(s) || typeof s !== 'object') return false;
  const n = Object.keys(s).length;
  if (s.op === 'goto') {
    if (n === 2) return typeof s.target === 'string' && Object.hasOwn(cfg.landmarks, s.target);
    return n === 3 && range(s.x, 0, cfg.width) && range(s.y, 0, cfg.height);
  }
  if (s.op === 'scan') return n === 1;
  if (s.op === 'wait') return n === 2 && range(s.seconds, 0.5, 30);
  return n === 2 && s.op === 'turn' && range(s.degrees, -180, 180) && Math.abs(s.degrees) >= 1;
}
export function validateRecord(data, cfg) {
  check(
    data &&
      Number.isSafeInteger(data.id) &&
      data.id > 0 &&
      typeof data.status === 'string' &&
      Object.hasOwn(modes, data.status),
  );
  check(data.format === undefined || data.format === 'pilens.rover.v1');
  check(
    data.layout === undefined ||
      (typeof data.layout === 'string' && Object.hasOwn(cfg.layouts, data.layout)),
  );
  check(
    list(data.steps, cfg.maxSteps) &&
      data.steps.length > 0 &&
      Number.isInteger(data.done) &&
      range(data.done, 0, data.steps.length) &&
      range(data.distance, 0, 100000) &&
      range(data.elapsed, 0, 86400) &&
      range(data.speed, 0.1, 0.9),
  );
  check(data.steps.every((s) => validStep(s, cfg)));
  check(list(data.trace, 4500) && data.trace.length);
  let last = 0;
  for (const row of data.trace) {
    check(
      list(row, 7) &&
        [4, 7].includes(row.length) &&
        row.length === data.trace[0].length &&
        row.every(Number.isFinite),
    );
    const [t, x, y, yaw, v, w, index] = row;
    check(
      range(t, last, data.elapsed + 0.01) &&
        range(x, 0, cfg.width) &&
        range(y, 0, cfg.height) &&
        range(yaw, -3.142, 3.142),
    );
    if (row.length === 7)
      check(
        range(v, -1, 1) && range(w, -2, 2) && Number.isInteger(index) && range(index, 0, data.steps.length),
      );
    last = t;
  }
  check(boxes(data.obstacles, cfg) && list(data.changes ?? [], 500));
  for (const change of data.changes || [])
    check(change && range(change.t, 0, data.elapsed + 0.01) && boxes(change.boxes, cfg));
  check(list(data.scans, cfg.maxSteps) && list(data.events, 200));
  for (const scan of data.scans) {
    check(
      scan &&
        range(scan.step, 1, data.steps.length) &&
        Number.isInteger(scan.step) &&
        list(scan.ranges, cfg.beams) &&
        scan.ranges.length === cfg.beams &&
        scan.ranges.every((r) => range(r, 0, cfg.maxRange)) &&
        scan.range_max === cfg.maxRange &&
        scan.angle_min === 0 &&
        range(scan.angle_increment, 0.0001, Math.PI) &&
        range(scan.range_min, 0, cfg.maxRange) &&
        data.steps[scan.step - 1].op === 'scan' &&
        range(scan.t, 0, data.elapsed + 0.01),
    );
  }
  for (const event of data.events)
    check(
      event &&
        typeof event.text === 'string' &&
        event.text.length <= 300 &&
        ['info', 'warn', 'success'].includes(event.level) &&
        typeof event.at === 'string' &&
        Number.isFinite(Date.parse(event.at)),
    );
  if (!data.changes) data.changes = [];
  return data;
}

export function exportTrace(run) {
  const headings = ['time_s', 'x_m', 'y_m', 'yaw_rad', 'v_m_s', 'omega_rad_s', 'steps_done'];
  const lines = [
    headings.join(','),
    ...run.trace.map((row) => headings.map((_, i) => row[i] ?? '').join(',')),
  ];
  saveBlob(
    'pilens-trace-' + run.id + '.csv',
    new Blob([lines.join('\r\n') + '\r\n'], { type: 'text/csv' }),
  );
}

// The input may be downsampled. Find the last sample at or before the cursor.
export function position(trace, time) {
  let lo = 0,
    hi = trace.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (trace[mid][0] <= time) lo = mid + 1;
    else hi = mid;
  }
  const index = Math.max(0, lo - 1);
  const [t, x, y, a, v, w, done] = trace[index];
  if (lo === trace.length || lo === 0) return { i: lo, x, y, yaw: a, v, w, done };
  const [next, nx, ny, na] = trace[lo];
  const k = (time - t) / (next - t);
  const da = Math.atan2(Math.sin(na - a), Math.cos(na - a));
  return { i: lo, x: x + k * (nx - x), y: y + k * (ny - y), yaw: a + k * da, v, w, done };
}

export function chart(run, t, position) {
  const canvas = $('speedPlot');
  const show = run.trace.length > 1 && run.trace[0].length === 7 && run.elapsed > 0;
  $('tracePanel').hidden = !show;
  if (!show || !canvas.clientWidth) return;
  $('traceStats').textContent =
    '线速度 ' + position.v.toFixed(2) + ' m/s · 角速度 ' + position.w.toFixed(2) + ' rad/s';
  const w = canvas.clientWidth,
    h = canvas.clientHeight;
  const dpr = Math.min(devicePixelRatio || 1, 2);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const g = canvas.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const X = (s) => Math.min(w, Math.max(0, (w * s) / run.elapsed)),
    Y = (v) => h - 4 - ((h - 10) * Math.abs(v)) / run.speed;
  g.fillStyle = '#f2f6f6';
  g.fillRect(0, 0, w, h);
  for (const scan of run.scans) {
    if (!Number.isFinite(scan.t)) continue;
    g.fillStyle = '#ffcf8c';
    g.fillRect(X(scan.t) - 2, 0, 4, h);
  }
  g.beginPath();
  g.moveTo(0, h);
  for (const row of run.trace) g.lineTo(X(row[0]), Y(row[4]));
  g.lineTo(w, h);
  g.closePath();
  g.fillStyle = '#12a68b32';
  g.fill();
  g.strokeStyle = '#008774';
  g.lineWidth = 1.6;
  g.stroke();
  g.fillStyle = '#12363c';
  g.fillRect(Math.min(w - 2, X(t)), 0, 2, h);
}
