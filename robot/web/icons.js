const shapes = {
  drive: '<rect x="3" y="4" width="18" height="13" rx="3"/><path d="M8 21h8m-4-4v4M8 13l4-6 4 6-4-2z"/>',
  route:
    '<circle cx="5" cy="6" r="2"/><circle cx="19" cy="18" r="2"/><path d="M7 6h10a3 3 0 0 1 0 6H7a3 3 0 0 0 0 6h10"/>',
  lidar: '<path d="M20 12a8 8 0 1 1-8-8m4 8a4 4 0 1 1-4-4m0 4 8-8"/><circle cx="12" cy="12" r="1"/>',
  history: '<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l4 2"/>',
  plugins:
    '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/><path d="M14 6.5h7M17.5 3v7"/>',
  stop: '<path d="m8 2 8 0 6 6v8l-6 6H8l-6-6V8z"/><rect x="9" y="9" width="6" height="6" rx="1" fill="currentColor"/>',
  map: '<path d="M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zm6-2v16m6-14v16"/>',
  arrows: '<path d="M8 3H3v5m13-5h5v5M8 21H3v-5m13 5h5v-5"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  cross: '<circle cx="12" cy="12" r="7"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/>',
  speed: '<path d="M3 18a10 10 0 1 1 18 0M12 15l5-6"/><circle cx="12" cy="15" r="1"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="m16 8-2 6-6 2 2-6z"/>',
  pin: '<path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 0 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
  reset: '<path d="M3 4v6h6M3 10a9 9 0 1 1 2 8"/>',
  crate: '<path d="m3 7 9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5"/>',
  remote:
    '<path d="M5 7q1-2 4-1h6q3-1 4 1c2 3 5 12 1 12-2 0-3-3-5-3H9c-2 0-3 3-5 3C0 19 3 10 5 7zm1 4h4m-2-2v4m7-1h.1m2-2h.1"/>',
  up: '<path d="M12 20V4m-7 7 7-7 7 7"/>',
  down: '<path d="M12 4v16m-7-7 7 7 7-7"/>',
  left: '<path d="M20 12H4m7-7-7 7 7 7"/>',
  right: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
  arrow: '<path d="m9 6 6 6-6 6"/>',
  play: '<path fill="currentColor" stroke-width="1" d="M6 4q0-2 2-1l13 8q1.5 1 0 2L8 21q-2 1-2-1z"/>',
  pause: '<path d="M8 5v14m8-14v14" stroke-width="4"/>',
  task: '<rect x="5" y="4" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="4" rx="1" fill="white"/><path d="m8.5 13 2.5 2.5 4.5-5"/>',
  edit: '<path d="m4 16 12-12a3 3 0 0 1 4 4L8 20l-5 1zm10-10 4 4"/>',
  ai: '<path d="M10 3c1.5 7 2 8 8 9-6 1.5-6.5 2-8 9-1.5-7-2-7.5-8-9 6-1 6.5-2 8-9zM19 2v6m-3-3h6m-3 11v5m-2.5-2.5h5"/>',
  send: '<path d="M12 20V4M5 11l7-7 7 7" stroke-width="2.4"/>',
  plus: '<path d="M12 4v16M4 12h16"/>',
  trash: '<path d="M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7"/>',
  download: '<path d="M4 16v4h16v-4M12 3v12m-5-5 5 5 5-5"/>',
  upload: '<path d="M4 16v4h16v-4M12 15V3m-5 5 5-5 5 5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
  camera: '<path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4"/>',
  list: '<path d="M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11"/>',
  bolt: '<path d="M14 2 4 14h7l-1 8 10-12h-7z"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  speaker: '<path d="M3 9h4l5-5v16l-5-5H3zm13 0q3 3 0 6m3-9q6 6 0 12"/>',
  car: '<path d="M3 15V9l3-5h12l3 5v8H3zm0-6h18M6 13h2m8 0h2M5 17v3m14-3v3"/>',
  chip: '<rect x="5" y="5" width="14" height="14" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  home: '<path d="m3 11 9-8 9 8v10H3zM9 21v-7h6v7"/>',
  alert: '<path d="M12 3 2 20h20zM12 9v5m0 3v.1"/>',
};
export function icon(name) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  el.setAttribute('viewBox', '0 0 24 24');
  el.setAttribute('aria-hidden', 'true');
  el.classList.add('icon');
  el.innerHTML = shapes[name] || '';
  return el;
}
document.querySelectorAll('[data-icon]').forEach((el) => el.prepend(icon(el.dataset.icon)));
