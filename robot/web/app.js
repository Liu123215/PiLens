import {
  $,
  api,
  badge,
  button,
  confirmAction,
  download,
  el,
  events,
  fmt,
  label,
  modes,
  notify,
  stepName,
  uploader,
} from './common.js';
import { drawMap, getPoint } from './map.js';
import { drawFront } from './front.js';
import { icon } from './icons.js';
import { setupChat } from './chat.js';
import { setupInspect } from './inspect.js';
import { setupMaterials } from './materials.js';

let cfg,
  state,
  inspect,
  online = false,
  page = 'drive',
  tool = '',
  mapView = 'route',
  grid = null,
  fetching = false;
let draft = [],
  speed = 0.65,
  preview = null,
  planError = '',
  planRevision = 0,
  planKey = '',
  lastEvent = '';
let held = null,
  polling = false,
  heartPending = false,
  starting = false,
  seq = 0,
  accepted = 0,
  expanded = false,
  dirty = false;
const STORE = 'pilens.rover.v1';
const active = () => ['running', 'paused'].includes(state?.mode);
const busy = () => active() || state?.mode === 'manual';
const ready = () => online && state && !state.locked && !state.fault;
const visibleSteps = () => (active() ? state.task.steps : draft);
const nameOf = (steps) =>
  Object.keys(cfg.presets).find((name) => JSON.stringify(cfg.presets[name]) === JSON.stringify(steps)) ||
  '自定义路线';
const canJog = () => ready() && !busy() && !held && page === 'drive' && !document.hidden;
function toolMode(mode) {
  tool = mode;
  $('pointTool').classList.toggle('selected', tool === 'point');
  $('boxTool').classList.toggle('selected', tool === 'box');
  $('map').classList.toggle('selecting', !!tool);
  $('cursor').hidden = true;
}
function expand(value) {
  expanded = value;
  $('mapPanel').classList.toggle('expanded', expanded);
  label($('expand'), '', expanded ? 'close' : 'arrows');
  $('expand').title = expanded ? '收起地图' : '展开地图';
  $('expand').setAttribute('aria-label', $('expand').title);
  paint();
}
function navigate() {
  const previous = page;
  const link = Array.from(document.querySelectorAll('nav a')).find((a) => a.hash === location.hash);
  page = link ? link.hash.slice(1) : 'drive';
  for (const a of document.querySelectorAll('nav a')) {
    if (a.hash === '#' + page) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  if (previous !== page) {
    release();
    toolMode('');
    expand(false);
  }
  $('dashboard').hidden = !['drive', 'tasks', 'copilot'].includes(page);
  for (const id of ['sensors', 'runs', 'extensions']) $('view-' + id).hidden = id !== page;
  $('dashboard').classList.toggle('chat-layout', page === 'copilot');
  $('assistant').hidden = page === 'tasks';
  $('workflow').hidden = page !== 'copilot';
  $('chatOpen').hidden = page === 'copilot';
  $('mapPanel').hidden = $('timeline').hidden = page === 'copilot';
  $('editLink').hidden = page === 'tasks';
  $('remotePanel').hidden = page !== 'drive';
  $('editor').hidden = page !== 'tasks';
  if (page === 'runs' && inspect) inspect.refresh();
  if (state) render();
  window.scrollTo(0, 0);
  $('messages').scrollTop = $('messages').scrollHeight;
}
function setOnline(flag, message = '') {
  online = flag;
  $('online').replaceChildren(el('i'), flag ? '车端在线' : '车端离线');
  $('online').className = flag ? 'good' : 'bad';
  if (!flag) {
    held = null;
    notice(message || '与车端的连接中断，等待恢复。');
    for (const id of ['run', 'reset', 'layout', 'pointTool', 'boxTool', 'clearBoxes'])
      $(id).disabled = true;
    for (const b of $('pad').children) b.disabled = true;
    for (const id of ['speed', 'nearest', 'yaw', 'distance']) $(id).textContent = '—';
    $('mapMode').textContent = '离线';
    $('estimate').hidden = true;
  }
}
let recoverAction = null;
function notice(text = '', action = null, title = '') {
  $('banner').hidden = !text;
  label($('noticeText'), text, 'alert');
  $('recover').hidden = !action;
  $('recover').textContent = title;
  recoverAction = action;
}
function renderNotice() {
  if (!online) return;
  if (state.fault)
    notice(
      'LiDAR 信号丢失，运动已禁用。' + (state.locked ? '急停仍然锁定。' : ''),
      () => sensor(true),
      '恢复信号',
    );
  else if (state.locked) notice('急停已锁定。确认环境安全后再解除，任务不会自动恢复。', unlock, '解除急停');
  else if (state.mode === 'paused')
    notice(state.reason + '。请核对路线，再继续或取消任务。', () => (location.hash = 'drive'), '查看进度');
  else if (state.mode === 'running' && (!state.owned || !['drive', 'tasks'].includes(page) || expanded)) {
    notice(
      (state.owned ? '' : '另一会话正在控制 · ') +
        '任务 #' +
        state.task.id +
        ' 执行中 · ' +
        Math.floor(state.task.progress * 100) +
        '%',
      () => command('pause'),
      '暂停任务',
    );
  } else notice();
}
async function fetchGrid() {
  if (fetching || grid?.frames === state.grid.frames || document.hidden) return;
  fetching = true;
  const layout = state.layout;
  try {
    const next = await api('grid');
    if (layout !== state.layout) return;
    grid = next;
    if (mapView === 'grid') paint();
  } catch (e) {
    notify(e.message);
  } finally {
    fetching = false;
  }
}
function paint() {
  if (!cfg || !state) return;
  if (page === 'sensors') {
    inspect.sensorView();
    return;
  }
  if (page === 'runs') {
    inspect.showReplay();
    return;
  }
  if ($('dashboard').hidden || page === 'copilot') return;
  const steps = visibleSteps();
  let route = preview?.route || [];
  if (active() && route.length) {
    const points = state.task.waypoints;
    const goal = points.at(-1);
    const end = goal ? route.findIndex((p) => p[0] === goal[0] && p[1] === goal[1]) : -1;
    route = [
      [state.pose.x, state.pose.y],
      ...(end !== -1 ? [...points, ...route.slice(end + 1)] : route.slice(1)),
    ];
  }
  if (state.mode === 'manual') route = [];
  if (mapView === 'front') {
    drawFront($('map'), cfg, state, route, steps);
    return;
  }
  const mapping = mapView === 'grid';
  if (mapping) {
    fetchGrid();
    $('gridSummary').textContent = '已知 ' + state.grid.coverage + '%';
  }
  drawMap($('map'), cfg, state, route, steps, mapView === 'cloud', mapping ? grid : null);
}
function updatePlan(force = false) {
  const task = state.task;
  const key = JSON.stringify([
    active() ? task.id : 0,
    active() ? task.done : 0,
    visibleSteps(),
    state.layout,
    !busy() ? state.permit : null,
    state.extra,
    state.mode,
  ]);
  if (!force && planKey === key) return;
  planKey = key;
  const id = ++planRevision;
  const steps = active() ? task.steps.slice(task.done) : draft;
  preview = null;
  planError = '';
  if (!steps.length || state.mode === 'manual') {
    renderProgress();
    paint();
    return;
  }
  const requestSpeed = active() ? task.speed : speed;
  const offset = active() && steps[0]?.op === 'goto' ? task.step_elapsed : 0;
  api('plan', { steps, speed: requestSpeed })
    .then((data) => {
      if (id !== planRevision) return;
      preview = { ...data, offset };
      renderProgress();
      paint();
    })
    .catch((err) => {
      if (id !== planRevision) return;
      planError = err.message;
      renderProgress();
      paint();
    });
}
function makeSequence(steps, done) {
  const root = $('sequence');
  root.replaceChildren();
  const start = Math.max(0, Math.min(done - 2, steps.length - 8));
  for (const [i, step] of steps.entries()) {
    if (i < start || i >= start + 8) continue;
    if (i > start) root.append(el('i'));
    const node = el('span', '', i < done ? 'done' : i === done ? 'active' : '');
    const symbol = { scan: 'lidar', wait: 'clock', turn: 'reset' }[step.op];
    if (i < done) node.append(icon('check'));
    else if (symbol) node.append(icon(symbol));
    else if (step.target === 'H') node.append(icon('home'));
    else node.textContent = step.target || String(i + 1);
    node.title = String(i + 1) + ' · ' + stepName(step);
    node.setAttribute('aria-label', node.title);
    root.append(node);
  }
  if (steps.length > 8) root.setAttribute('title', '显示当前附近的 8 步');
  if (!steps.length) root.append(el('small', '添加动作或在地图上选点以开始编排'));
}
function renderProgress() {
  const task = state.task;
  const past =
    !dirty &&
    ['completed', 'cancelled'].includes(state.mode) &&
    JSON.stringify(task.steps) === JSON.stringify(draft);
  const live = active() || past;
  const steps = visibleSteps(),
    done = live ? task.done : 0;
  const pct = live ? Math.floor(task.progress * 100) : 0;
  const status = live ? modes[state.mode] : '草稿';
  badge('phase', status, live ? (state.mode === 'paused' ? 'warn' : 'good') : '');
  $('taskName').textContent = nameOf(steps) + (live ? ' · #' + task.id : '');
  label($('editLink'), active() ? '进度台' : '编排', active() ? 'list' : 'edit');
  $('percent').textContent = pct + '%';
  $('progress').value = pct;
  $('stepCount').textContent = live
    ? done + ' / ' + steps.length + ' 步' + (active() ? ' · ' + stepName(steps[done]) : '')
    : steps.length + ' 个步骤 · ' + speed.toFixed(2) + ' m/s';
  $('taskLength').textContent = live
    ? task.distance.toFixed(1) + ' m · ' + fmt(task.elapsed)
    : preview
      ? '预计 ' + preview.distance.toFixed(1) + ' m'
      : '—';
  const estimate = $('estimate');
  estimate.hidden = !preview || past || preview.speed !== (active() ? task.speed : speed);
  if (!estimate.hidden) {
    const seconds = Math.max(
      1,
      Math.ceil(preview.eta - (active() ? task.step_elapsed - preview.offset : 0)),
    );
    estimate.textContent =
      (active() ? '剩余约 ' : '预计用时 ') +
      fmt(seconds) +
      (active() ? ' · 不含暂停时间' : ' · 含转向和停留');
  }
  makeSequence(steps, done);
  const running = state.mode === 'running',
    paused = state.mode === 'paused';
  label(
    $('run'),
    running ? '暂停任务' : paused ? '继续任务' : past ? '再次启动' : '启动任务',
    running ? 'pause' : 'play',
  );
  $('run').disabled =
    !online || (!running && (!ready() || !preview || !steps.length || state.mode === 'manual'));
  $('cancel').hidden = !active();
  $('planError').hidden = !planError;
  $('planError').textContent = planError;
  if (active()) {
    const pct = Math.floor(task.step_progress * 100);
    $('currentStep').textContent = '第 ' + (done + 1) + ' 步 · ' + stepName(steps[done]);
    $('stepElapsed').textContent = fmt(task.step_elapsed) + ' · ' + pct + '%';
    $('stepProgress').value = pct;
    $('stepHint').textContent =
      '限速 ' +
      task.speed.toFixed(2) +
      ' m/s · 已扫描 ' +
      task.scans +
      ' 次 · ' +
      (state.owned ? '当前会话控制' : paused ? '已暂停' : '其他会话控制');
    const items = [...$('stepList').children];
    items.forEach((row, i) => {
      row.classList.toggle('finished', i < done);
      row.classList.toggle('current', i === done);
      const status = row.querySelector('.step-tag');
      if (status)
        status.textContent = i < done ? '已完成' : i === done ? (paused ? '已暂停' : '执行中') : '待执行';
    });
    if (page === 'tasks' && items[done] && $('stepList').dataset.current !== String(done)) {
      $('stepList').dataset.current = String(done);
      $('stepList').scrollTop = items[done].offsetTop - 50;
    }
  }
}
function render() {
  if (!online) return;
  renderNotice();
  $('mapMode').textContent = state.locked ? '急停' : state.fault ? '故障' : modes[state.mode];
  $('speed').textContent = state.v.toFixed(2);
  $('yaw').textContent = String(Math.round(((state.pose.yaw * 180) / Math.PI + 360) % 360) % 360);
  $('nearest').textContent = state.ranges.length ? Math.min(...state.ranges).toFixed(2) : '—';
  $('distance').textContent = state.odometer.toFixed(2);
  $('clearBoxes').hidden = !state.extra.length;
  $('reset').disabled = busy() || !ready();
  $('layout').disabled = busy() || !ready();
  if (document.activeElement !== $('layout')) $('layout').value = state.layout;
  $('pointTool').disabled = busy();
  $('boxTool').disabled = state.mode === 'manual';
  $('manualHint').textContent = active() ? '结束当前任务后可手动控制' : '按住方向键移动，松开即停';
  for (const b of $('pad').children) {
    b.disabled = !ready() || active() || (state.mode === 'manual' && !state.owned);
    b.classList.toggle('held', held?.direction === b.dataset.dir);
  }
  if (lastEvent !== JSON.stringify(state.events[0])) {
    lastEvent = JSON.stringify(state.events[0]);
    events($('events'), state.events.slice(0, 3));
    events($('eventList'), state.events);
  }
  updatePlan();
  renderProgress();
  paint();
  const editLock = active() ? state.task.id : busy();
  if ($('editor').dataset.lock !== String(editLock)) {
    $('editor').dataset.lock = String(editLock);
    renderEditor();
    renderProgress();
  }
}
function accept(data, id) {
  if (id < accepted) return;
  const recovered = !online;
  accepted = id;
  if (recovered) planKey = '';
  const old = state;
  state = data;
  if (recovered || old?.layout !== data.layout || old?.grid.frames > data.grid.frames) {
    grid = null;
    $('layout').value = data.layout;
  }
  if (old?.mode === 'manual' && state.mode !== 'manual') {
    held = null;
    if (state.reason && state.reason !== '已松开手动控制') notify(state.reason);
  }
  if (
    active() &&
    (!old || old.task.id !== state.task.id || JSON.stringify(draft) !== JSON.stringify(state.task.steps))
  ) {
    draft = state.task.steps;
    speed = state.task.speed;
    dirty = false;
    saveLocal();
    renderEditor();
  }
  setOnline(true);
  render();
}
async function poll() {
  if (polling || document.hidden) return;
  polling = true;
  const id = ++seq;
  try {
    if (!cfg) await setup();
    const result = await api('state');
    accept(result, id);
  } catch (e) {
    if (id >= accepted) setOnline(false, e.message);
  } finally {
    polling = false;
  }
}
async function command(action, data = {}, permit = state?.permit) {
  const id = ++seq;
  try {
    const next = await api(
      'command',
      { action, permit, ...data },
      3200,
      ['release', 'pause', 'estop'].includes(action),
    );
    if (action === 'reset') {
      planKey = '';
      grid = null;
    }
    if (['start', 'resume'].includes(action)) dirty = false;
    accept(next, id);
    if (action === 'manual' && !held && next.mode === 'manual') await command('release');
    return true;
  } catch (e) {
    notify(e.message);
    poll();
    return false;
  }
}
async function pulse() {
  if (heartPending || document.hidden || !online || !state?.owned) return;
  if (state.mode !== 'running' && !(state.mode === 'manual' && held)) return;
  heartPending = true;
  const permit = state.permit;
  try {
    const result = await api('command', { action: 'heartbeat', permit }, 900);
    if (!result.ok && state?.permit === permit) {
      held = null;
      poll();
    }
  } catch {
    if (state?.permit === permit) {
      held = null;
      poll();
    }
  } finally {
    heartPending = false;
  }
}
function press(direction, kind) {
  if (!canJog() || document.querySelector('dialog[open]')) return;
  held = { direction, kind };
  command('manual', { direction, speed: Number($('jog').value) / 100 }).then((ok) => {
    if (!ok) held = null;
  });
}
function release(kind) {
  if (!held || (kind !== undefined && kind !== held.kind)) return;
  held = null;
  command('release');
}
function emergency() {
  held = null;
  for (const d of document.querySelectorAll('dialog[open]')) d.close('no');
  if (expanded) expand(false);
  command('estop');
}
async function unlock() {
  const permit = state.permit;
  if (
    await confirmAction('解除急停', '仿真车将保持静止。需要再次点击启动或继续，任务才会执行。', '解除锁定')
  ) {
    await command('unlock', {}, permit);
  }
}
async function sensor(online) {
  if (
    !online &&
    !(await confirmAction('模拟雷达断连', '当前运动会立即停止。恢复雷达后，需要明确继续任务。', '模拟断连'))
  )
    return;
  await command('sensor', { online });
}
async function runTask() {
  if (starting || document.hidden) return;
  if (state.mode === 'running') {
    await command('pause');
    return;
  }
  if (!preview || !ready()) return;
  const permit = state.permit,
    paused = state.mode === 'paused';
  const steps = preview.steps;
  const text =
    steps.map(stepName).join(' → ') +
    '\n\n预计行驶 ' +
    preview.distance.toFixed(1) +
    ' 米，限速 ' +
    (paused ? state.task.speed : speed).toFixed(2) +
    ' m/s。仅在仿真场地执行。切到后台会暂停，按 Esc 可急停。';
  if (
    await confirmAction(paused ? '继续仿真任务' : '启动仿真任务', text, paused ? '确认继续' : '确认启动')
  ) {
    if (document.hidden || !online || state.permit !== permit) {
      notify('场地或车端状态已变化，请重新核对任务');
      return;
    }
    toolMode('');
    starting = true;
    try {
      await command(paused ? 'resume' : 'start', paused ? {} : { steps, speed }, permit);
    } finally {
      starting = false;
    }
  }
}
function saveLocal() {
  try {
    localStorage.setItem(STORE, JSON.stringify({ steps: draft, speed }));
  } catch {
    notify('浏览器无法保存草稿，请使用导出任务保留更改');
  }
}
function change(next) {
  if (busy()) {
    notify('请先结束当前任务和手动控制');
    return false;
  }
  if (next.length > cfg.maxSteps) {
    notify('最多 ' + cfg.maxSteps + ' 步');
    return false;
  }
  draft = next;
  dirty = true;
  saveLocal();
  renderEditor();
  updatePlan(true);
  renderProgress();
  paint();
  return true;
}
async function loadDraft(steps, limit = speed) {
  try {
    if (!Number.isFinite(limit) || limit < 0.1 || limit > 0.9) throw new Error('限速超出范围');
    const result = await api('plan', { steps });
    if (busy()) throw new Error('当前任务结束后才能载入新草稿');
    speed = limit;
    if (change(result.steps)) {
      location.hash = 'tasks';
      notify('已载入，请核对执行顺序');
    }
  } catch (e) {
    notify(e.message);
  }
}
function addStep(step) {
  if (change([...draft, step])) $('stepList').scrollTop = $('stepList').scrollHeight;
}
function renderEditor() {
  label($('editorTitle'), active() ? '执行进度台' : '编辑任务', active() ? 'task' : 'route');
  for (const id of ['presetsField', 'editControls', 'clearSteps', 'loadDraft']) $(id).hidden = active();
  $('stepStatus').hidden = !active();
  $('stepList').dataset.current = '';
  $('preset').value = nameOf(draft);
  $('editorCount').textContent = active()
    ? '共 ' + draft.length + ' 步'
    : draft.length + ' / ' + cfg.maxSteps;
  $('cruise').value = Math.round(speed * 100);
  $('cruiseValue').textContent = speed.toFixed(2) + ' m/s';
  $('stepList').replaceChildren();
  draft.forEach((step, i) => {
    const li = el('li');
    li.append(el('span', String(i + 1).padStart(2, '0')), el('span', stepName(step)));
    function edit(name, title, delta, disabled) {
      const b = button(
        '',
        name,
        () => {
          const copy = draft.slice();
          copy.splice(i, 1);
          if (delta) copy.splice(i + delta, 0, step);
          change(copy);
        },
        'square' + (delta === -1 ? ' push' : ''),
      );
      b.disabled = busy() || disabled;
      b.title = title;
      b.setAttribute('aria-label', title + '第 ' + (i + 1) + ' 步');
      li.append(b);
    }
    if (active()) li.append(el('span', '', 'step-tag push'));
    else {
      edit('up', '上移', -1, i === 0);
      edit('down', '下移', 1, i + 1 === draft.length);
      edit('close', '删除', 0, false);
    }
    $('stepList').append(li);
  });
  for (const id of ['preset', 'clearSteps', 'actionType', 'arg', 'addStep', 'cruise', 'loadDraft'])
    $(id).disabled = busy();
  $('saveDraft').disabled = !draft.length;
}
function setupEditor() {
  $('preset').add(new Option('自定义路线', '自定义路线'));
  for (const name of Object.keys(cfg.presets)) $('preset').add(new Option(name, name));
  $('preset').onchange = () => change(cfg.presets[$('preset').value] || []);
  $('actionType').onchange = () => {
    const op = $('actionType').value;
    $('arg').hidden = !['wait', 'turn'].includes(op);
    $('arg').value = op === 'wait' ? 2 : 90;
  };
  $('addStep').onclick = () => {
    const op = $('actionType').value,
      n = Number($('arg').value);
    if (op === 'turn' && !(Math.abs(n) >= 1 && Math.abs(n) <= 180))
      notify('请输入转向角度，绝对值为 1 至 180 度');
    else if (op === 'wait' && !(n >= 0.5 && n <= 30)) notify('请输入 0.5 到 30 秒');
    else if (op === 'turn') addStep({ op, degrees: n });
    else if (op === 'wait') addStep({ op, seconds: n });
    else if (op === 'scan') addStep({ op });
    else addStep({ op: 'goto', target: op });
  };
  $('clearSteps').onclick = () => change([]);
  $('saveDraft').onclick = () => download('pilens-mission.json', { steps: draft, speed });
  uploader('loadDraft', 'draftFile', (data) => loadDraft(data.steps, data.speed));
  $('cruise').oninput = (e) => {
    speed = Number(e.target.value) / 100;
    dirty = true;
    $('cruiseValue').textContent = speed.toFixed(2) + ' m/s';
    saveLocal();
    renderProgress();
  };
  $('cruise').onchange = () => updatePlan(true);
  $('jog').oninput = () => ($('jogValue').textContent = (Number($('jog').value) / 100).toFixed(2) + ' m/s');
  $('jog').oninput();
}
function setupControls() {
  $('recover').onclick = () => recoverAction?.();
  $('run').onclick = runTask;
  $('cancel').onclick = async () => {
    const permit = state.permit;
    if (await confirmAction('取消此任务？', '车辆会停止，已记录的轨迹仍可回放。', '取消任务'))
      command('cancel', {}, permit);
  };
  for (const [id, site] of Object.entries(cfg.layouts)) $('layout').add(new Option(site.name, id));
  $('layout').onchange = async () => {
    if (!state) return;
    const layout = $('layout').value;
    $('layout').value = state.layout;
    const permit = state.permit;
    if (
      layout !== state.layout &&
      (await confirmAction(
        '切换到' + cfg.layouts[layout].name + '？',
        '小车会返回基站，清空仿真地图、临时障碍和里程，重新检查草稿路线。',
        '切换场地',
      ))
    ) {
      toolMode('');
      await command('reset', { layout }, permit);
    }
  };
  $('reset').onclick = async () => {
    const permit = state.permit;
    if (
      await confirmAction(
        '复位场地',
        '小车返回初始位置，清空临时障碍、栅格地图和累计里程，保留草稿与运行记录。',
        '复位',
      )
    ) {
      toolMode('');
      await command('reset', {}, permit);
    }
  };
  $('toggleSensor').onclick = () => sensor(state.fault);
  $('allEvents').onclick = () => $('eventDialog').showModal();
  $('closeEvents').onclick = () => $('eventDialog').close();
  $('expand').onclick = () => expand(!expanded);
  for (const b of document.querySelectorAll('[data-map]')) {
    b.onclick = () => {
      mapView = b.dataset.map;
      $('legend').hidden = mapView !== 'route';
      $('gridLegend').hidden = mapView !== 'grid';
      $('mapControls').hidden = ['grid', 'front'].includes(mapView);
      toolMode('');
      for (const tab of document.querySelectorAll('[data-map]'))
        tab.classList.toggle('selected', tab === b);
      paint();
    };
  }
  $('showGrid').onclick = () => {
    location.hash = 'drive';
    document.querySelector('[data-map=grid]').click();
  };
  for (const [id, mode] of [
    ['pointTool', 'point'],
    ['boxTool', 'box'],
  ]) {
    $(id).onclick = () => {
      if (mapView !== 'route') document.querySelector('[data-map=route]').click();
      toolMode(tool === mode ? '' : mode);
      if (tool)
        notify(
          tool === 'point'
            ? '点击空白区域添加途经点，再按「加点」退出'
            : '点击地图放置临时障碍，车端会检查并重新规划',
        );
    };
  }
  $('clearBoxes').onclick = () => command('obstacle', { clear: true });
  $('map').onpointermove = (e) => {
    const p = getPoint($('map'), cfg, e);
    $('cursor').hidden = !tool || !p || e.pointerType === 'touch';
    if (p) {
      $('cursor').textContent = p.x + ', ' + p.y + ' m';
      $('cursor').style.left = Math.min(e.offsetX + 12, $('map').clientWidth - 106) + 'px';
      $('cursor').style.top = Math.max(e.offsetY - 32, 4) + 'px';
    }
  };
  $('map').onpointerleave = () => ($('cursor').hidden = true);
  $('map').onclick = async (e) => {
    if (!tool || !state) return;
    const p = getPoint($('map'), cfg, e);
    if (!p) {
      notify('请在场地范围内选择');
      return;
    }
    if (tool === 'box') {
      await command('obstacle', p);
      return;
    }
    const next = [...draft, { op: 'goto', ...p }];
    try {
      const result = await api('plan', { steps: next });
      change(result.steps);
    } catch (err) {
      notify(err.message);
    }
  };
  for (const b of $('pad').children) {
    b.oncontextmenu = (e) => e.preventDefault();
    b.onpointerdown = (e) => {
      if (e.button !== 0 || !e.isPrimary) return;
      e.preventDefault();
      b.setPointerCapture(e.pointerId);
      press(b.dataset.dir, e.pointerId);
    };
    b.onpointerup = b.onpointercancel = b.onlostpointercapture = (e) => release(e.pointerId);
  }
  const keys = {
    ArrowUp: 'forward',
    KeyW: 'forward',
    ArrowDown: 'reverse',
    KeyS: 'reverse',
    ArrowLeft: 'left',
    KeyA: 'left',
    ArrowRight: 'right',
    KeyD: 'right',
  };
  window.addEventListener('keydown', (e) => {
    if (e.code === 'Escape' && !e.repeat) {
      e.preventDefault();
      emergency();
      return;
    }
    if (
      e.ctrlKey ||
      e.altKey ||
      e.metaKey ||
      e.isComposing ||
      page !== 'drive' ||
      !keys[e.code] ||
      e.target.closest('textarea,input,select,dialog,[contenteditable]')
    )
      return;
    e.preventDefault();
    if (!e.repeat) press(keys[e.code], e.code);
  });
  window.addEventListener('keyup', (e) => release(e.code));
  window.addEventListener('blur', () => release());
  function leave() {
    release();
    // Also invalidate a delayed start that has not reached the vehicle yet.
    if (starting || (state?.mode === 'running' && state.owned)) command('pause');
  }
  document.addEventListener('visibilitychange', () => (document.hidden ? leave() : poll()));
  window.addEventListener('pagehide', leave);
}
async function setup() {
  cfg = await api('config');
  draft = cfg.presets['环场巡检'];
  speed = cfg.defaultSpeed;
  try {
    const saved = JSON.parse(localStorage.getItem(STORE));
    if (
      saved &&
      Array.isArray(saved.steps) &&
      Number.isFinite(saved.speed) &&
      saved.speed >= 0.1 &&
      saved.speed <= 0.9
    ) {
      draft = saved.steps.length ? (await api('plan', { steps: saved.steps })).steps : [];
      speed = saved.speed;
    }
  } catch {
    notify('无法读取上次草稿，已载入环场巡检');
  }
  inspect = setupInspect(cfg, () => state, loadDraft);
  setupChat(cfg, loadDraft, () => (active() ? state.task.speed : speed));
  setupEditor();
  setupControls();
  navigate();
  renderEditor();
}
$('estop').onclick = emergency;
setupMaterials();
for (const item of document.querySelectorAll('[data-emergency]')) item.onclick = emergency;
window.addEventListener('hashchange', navigate);
const resize = new ResizeObserver(() => paint());
for (const canvas of ['map', 'radar', 'replay']) resize.observe($(canvas));
navigate();
poll();
setInterval(poll, 200);
setInterval(pulse, 150);
