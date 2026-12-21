import {
  $,
  api,
  badge,
  button,
  download,
  el,
  events,
  fmt,
  label,
  modes,
  notify,
  uploader,
} from './common.js';
import { drawRadar, drawMap } from './map.js';
import { icon } from './icons.js';
import { validateRecord, exportTrace, position, chart } from './replay.js';

function rangeFrame(cfg, state) {
  return {
    angle_min: 0,
    angle_increment: (2 * Math.PI) / cfg.beams,
    range_min: 0.02,
    range_max: cfg.maxRange,
    ranges: state.ranges,
  };
}
export function setupInspect(cfg, state, loadDraft) {
  let sourceVersion = 0;
  let external = false,
    pending = false,
    externalFrame = null;
  let imported = null,
    run = null,
    playing = false,
    lastFrame = 0,
    selected = 0,
    loadId = 0;
  const field = (key, value) => {
    const row = el('div');
    row.append(el('span', key), el('strong', value));
    return row;
  };
  $('externalScan').disabled = !cfg.lidar;
  const sensorHint = cfg.lidar
    ? '已启用只读桥。外接测距不参与车辆控制。'
    : '接入外部扫描时，用 --lidar-file 指定只读桥文件。';
  $('externalInfo').textContent = sensorHint;
  async function fetchExternal() {
    if (pending || !external || $('view-sensors').hidden || document.hidden) return;
    pending = true;
    try {
      const data = await api('lidar', {}, 1200);
      if (!external) return;
      externalFrame = data.scan;
      $('externalInfo').textContent = '外接扫描 · ' + Math.round(data.age * 1000) + ' ms 前采集，仅供查看';
    } catch (e) {
      if (external) {
        externalFrame = null;
        $('externalInfo').textContent = e.message;
      }
    } finally {
      pending = false;
      if (external) sensorView();
    }
  }
  function selectFrame(frame = null, connect = false) {
    sourceVersion++;
    $('result').hidden = true;
    imported = frame;
    external = connect;
    externalFrame = null;
    $('externalInfo').textContent = sensorHint;
    sensorView();
    if (external) fetchExternal();
  }
  $('externalScan').onclick = () => selectFrame(null, true);
  setInterval(fetchExternal, 300);
  const current = () => (external ? externalFrame : imported || rangeFrame(cfg, state()));
  function sensorView() {
    const s = state();
    if (!s) return;
    const scan = current() || { ranges: [], range_max: 0, angle_increment: 0 };
    const values = scan.ranges.filter((v) => v !== null && v < scan.range_max);
    drawRadar($('radar'), scan);
    badge(
      'scanSource',
      external ? '外接 · 只读' : imported ? '离线 · 只读' : '仿真',
      imported || external ? 'warn' : 'sim',
    );
    badge('scanStatus', s.fault ? '仿真离线' : '仿真在线', s.fault ? 'bad' : 'good');
    $('toggleSensor').textContent = s.fault ? '恢复 LiDAR 信号' : '模拟 LiDAR 断连';
    $('liveScan').hidden = !imported && !external;
    $('saveScan').disabled = !scan.ranges.length;
    $('analyze').disabled = scan.ranges.length !== cfg.beams;
    for (const b of document.querySelectorAll('[data-sample]')) b.disabled = s.fault;
    if (!scan.ranges.length) $('result').hidden = true;
    $('coverage').textContent = '已知 ' + s.grid.coverage + '%';
    $('gridDetails').textContent =
      '已融合 ' +
      s.grid.frames +
      ' 帧仿真回波，分辨率 ' +
      s.grid.resolution +
      ' 米。导出含 PGM 与 YAML 的压缩包。';
    $('beams').textContent = scan.ranges.length;
    $('range').textContent = scan.range_max;
    $('hit').textContent = values.length ? Math.min(...values).toFixed(2) : '—';
    $('resolution').textContent = ((Math.abs(scan.angle_increment) * 180) / Math.PI).toFixed(2);
    $('telemetry').replaceChildren(
      field('坐标 X / Y', s.pose.x.toFixed(2) + ' / ' + s.pose.y.toFixed(2) + ' m'),
      field('轮距', cfg.track.toFixed(2) + ' m'),
      field('左轮 / 右轮', s.wheels.map((n) => n.toFixed(2)).join(' / ') + ' m/s'),
      field('角速度', s.w.toFixed(2) + ' rad/s'),
    );
  }
  const engine = cfg.qualityEngine === 'onnx' ? 'ONNX Runtime' : 'Python';
  $('signalEngine').textContent = 'MLP · ' + engine;
  $('analyze').onclick = async () => {
    const frame = current(),
      version = ++sourceVersion;
    if (!frame?.ranges.length) return;
    const stamp = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    const source = external ? '外接快照' : imported ? '离线快照' : '仿真快照';
    try {
      const scan = {};
      for (const key of ['angle_min', 'angle_increment', 'range_min', 'range_max', 'ranges'])
        scan[key] = frame[key];
      const r = await api('quality', { scan });
      if (version !== sourceVersion || !current()?.ranges.length) return;
      $('result').hidden = false;
      $('prediction').textContent = r.label + ' · 得分 ' + r.score.toFixed(2);
      $('prediction').className = r.code === 'baseline' ? '' : 'warn';
      $('analyzedAt').textContent = source + ' · ' + stamp;
      $('findings').textContent =
        '无效回波 ' +
        r.missing +
        ' 条，最长连续缺测 ' +
        r.gap +
        ' 条，跳点候选 ' +
        r.spikes +
        ' 个，最长连续重复 ' +
        r.repeated +
        ' 对。';
    } catch (err) {
      notify(err.message);
    }
  };
  for (const b of document.querySelectorAll('[data-sample]')) {
    b.onclick = () => {
      const sample = rangeFrame(cfg, state());
      if (!sample.ranges.length) return;
      // Perturb an isolated copy. The real-time scan and motion interlocks stay intact.
      sample.ranges = [...sample.ranges];
      if (b.dataset.sample === 'dropout') sample.ranges.fill(null, 12, 42);
      if (b.dataset.sample === 'stuck') sample.ranges.fill(2.05, 40, 69);
      if (b.dataset.sample === 'spikes') {
        for (let i = 4; i < sample.ranges.length; i += 11)
          sample.ranges[i] = sample.ranges[i] > 3 ? 0.5 : 7.4;
      }
      selectFrame(sample);
      $('analyze').click();
    };
  }
  $('saveGrid').onclick = async () => {
    try {
      const data = await api('map');
      const a = el('a');
      a.href = 'data:application/zip;base64,' + data.archive;
      a.download = 'pilens-map.zip';
      a.click();
    } catch (err) {
      notify(err.message);
    }
  };
  $('liveScan').onclick = () => selectFrame();
  $('saveScan').onclick = () => download('pilens-scan.json', current());
  uploader('loadScan', 'scanFile', async (data) => {
    selectFrame(await api('scan', { scan: data }));
  });

  badge('cameraStatus', cfg.camera ? '手动采集' : '未启用', cfg.camera ? 'sim' : '');
  $('snap').disabled = !cfg.camera;
  $('cameraHint').textContent = cfg.camera
    ? '仅当按下按钮时请求 PiLens 单帧。图像不进入对话和任务记录。'
    : '母机加上 --camera-port 8766 即可连接 PiLens。需另行启动相机服务。';
  $('snap').onclick = async () => {
    $('snap').disabled = true;
    $('cameraHint').textContent = '等待单帧和目标检测结果…';
    $('camera').hidden = true;
    try {
      const result = await api('vision', {}, 39000);
      const image = new Image();
      image.src = 'data:image/jpeg;base64,' + result.image;
      await image.decode();
      const canvas = $('camera'),
        g = canvas.getContext('2d');
      canvas.width = image.width;
      canvas.height = image.height;
      g.drawImage(image, 0, 0);
      g.lineWidth = 2;
      g.strokeStyle = '#75ffd6';
      g.fillStyle = '#75ffd6';
      g.font = 'bold 16px sans-serif';
      for (const b of result.boxes) {
        const [x, y, x2, y2] = b.xy;
        g.strokeRect(x, y, x2 - x, y2 - y);
        g.fillText(b.name + ' ' + Math.round(b.score * 100) + '%', x, Math.max(16, y - 5));
      }
      canvas.hidden = false;
      $('cameraHint').textContent = result.source + ' · ' + result.boxes.length + ' 个目标，单帧仅供观察。';
    } catch (e) {
      $('cameraHint').textContent = '采集失败。' + e.message;
    } finally {
      $('snap').disabled = false;
    }
  };

  function showReplay() {
    const canvas = $('replay');
    if (!run?.trace.length) {
      if (state())
        drawMap(canvas, cfg, {
          pose: { x: 1.5, y: 1.5, yaw: Math.PI / 2 },
          extra: [],
          ranges: [],
          task: {},
        });
      return;
    }
    const t = Number($('seek').value);
    const sample = position(run.trace, t >= run.elapsed ? run.trace.at(-1)[0] : t);
    const { i, x, y, yaw } = sample;
    const trail = run.trace.slice(0, i).map((row) => row.slice(1, 3));
    trail.push([x, y]);
    chart(run, t, sample);
    const extra = run.changes?.filter((change) => change.t <= t).at(-1)?.boxes || run.obstacles;
    drawMap(canvas, cfg, { layout: run.layout, pose: { x, y, yaw }, ranges: [], extra, task: { trail } });
    $('replayTime').textContent = fmt(t) + ' / ' + fmt(run.elapsed);
  }
  let animation;
  function stopPlayer() {
    cancelAnimationFrame(animation);
    playing = false;
    label($('play'), '', 'play');
  }
  function frame(now) {
    if (!playing) return;
    if ($('view-runs').hidden) {
      stopPlayer();
      return;
    }
    const t = Number($('seek').value) + ((now - lastFrame) * Number($('playRate').value)) / 1000;
    lastFrame = now;
    $('seek').value = String(Math.min(t, run.elapsed));
    showReplay();
    if (t >= run.elapsed) {
      stopPlayer();
      return;
    }
    animation = requestAnimationFrame(frame);
  }
  $('play').onclick = () => {
    if (playing || !run) {
      stopPlayer();
      return;
    }
    if (Number($('seek').value) >= run.elapsed) $('seek').value = '0';
    playing = true;
    label($('play'), '', 'pause');
    lastFrame = performance.now();
    animation = requestAnimationFrame(frame);
  };
  $('seek').oninput = showReplay;
  $('saveTrace').onclick = () => {
    if (run) exportTrace(run);
  };
  $('speedPlot').onclick = (e) => {
    if (!run) return;
    $('seek').value = String((run.elapsed * e.offsetX) / $('speedPlot').clientWidth);
    showReplay();
  };
  uploader(
    'loadRecord',
    'recordFile',
    (data) => {
      const current = validateRecord(data, cfg);
      ++loadId;
      stopPlayer();
      display(current, true);
      notify('已打开本机文件，仅回放，不会写入车端');
    },
    2048,
  );
  $('exportRun').onclick = () => {
    if (run) download('pilens-run-' + run.id + '.json', run);
  };
  async function selectRun(key) {
    stopPlayer();
    const id = ++loadId;
    const current = await api('run', { id: key });
    if (id !== loadId) return;
    display(current, false);
  }
  function display(current, local) {
    run = current;
    selected = local ? 0 : run.id;
    for (const row of $('runList').children) row.classList.toggle('selected', row.dataset.id == selected);
    badge(
      'runStatus',
      (local ? '文件' : '#' + run.id) + ' · ' + modes[run.status],
      run.status === 'completed' ? 'good' : '',
    );
    $('seek').step = '0.001';
    $('seek').max = String(run.elapsed);
    $('seek').value = String(run.elapsed);
    $('play').disabled = $('seek').disabled = !run.elapsed;
    $('exportRun').disabled = false;
    $('runData').replaceChildren(
      el(
        'span',
        run.done +
          '/' +
          run.steps.length +
          ' 步 · ' +
          run.distance.toFixed(2) +
          ' 米 · ' +
          run.scans.length +
          ' 帧扫描 · ' +
          cfg.layouts[run.layout || 'warehouse'].name,
      ),
      button('复制为草稿', 'route', () => loadDraft(run.steps, run.speed), 'text'),
    );
    events($('runEvents'), run.events);
    $('runScans').replaceChildren();
    for (const scan of run.scans) {
      $('runScans').append(
        button('第 ' + scan.step + ' 步扫描', 'lidar', () => {
          selectFrame(scan);
          location.hash = 'sensors';
        }),
      );
    }
    showReplay();
  }
  async function refresh(force = false) {
    stopPlayer();
    // Keep an explicitly opened file available when returning from a recorded scan.
    if (!force && run && selected === 0) return;
    const generation = ++loadId;
    try {
      const { runs } = await api('history');
      if (generation !== loadId) return;
      $('runList').replaceChildren();
      if (!runs.length) {
        run = null;
        $('tracePanel').hidden = true;
        selected = 0;
        badge('runStatus', '暂无记录');
        $('runList').append(el('p', '完成或取消第一个任务后，就能在这里查看轨迹。'));
        $('play').disabled = $('seek').disabled = $('exportRun').disabled = true;
        for (const id of ['runData', 'runScans', 'runEvents', 'replayTime']) $(id).replaceChildren();
        showReplay();
        return;
      }
      for (const row of runs) {
        const b = button('', null, () => selectRun(row.id).catch((e) => notify(e.message)));
        b.dataset.id = row.id;
        const top = el('div', '', 'row'),
          bottom = el('div', '', 'row');
        top.append(
          el('b', '任务 #' + row.id),
          el('span', modes[row.status], 'tag ' + (row.status === 'completed' ? 'good' : '')),
        );
        bottom.append(
          el('small', new Date(row.started).toLocaleString('zh-CN', { hour12: false })),
          el('small', row.done + '/' + row.total + ' 步 · ' + fmt(row.elapsed)),
        );
        b.append(top, bottom);
        $('runList').append(b);
      }
      await selectRun(runs.some((item) => item.id === selected) ? selected : runs[0].id);
    } catch (err) {
      notify(err.message);
    }
  }
  $('refresh').onclick = () => {
    selected = 0;
    refresh(true);
  };

  function extensions() {
    const platform = (info) => info.system + ' / ' + info.arch + ' · Python ' + info.python;
    const nodes = [
      ['drive', '中控母机', platform(cfg.stationRuntime) + '。负责 AI 对话、任务编排和回放。'],
      [
        'chip',
        '车端主机',
        platform(cfg.roverRuntime) +
          (cfg.split ? '。独立车端，通过本机端口或 SSH 隧道连接。' : '。与母机在同一进程运行。'),
      ],
      [
        'lidar',
        '感知与运动',
        cfg.beams + ' 线激光扫描、A* 规划、差速底盘和失联制动。单帧诊断使用 ' + engine + ' 神经网络。',
      ],
    ];
    $('nodes').replaceChildren();
    for (const [name, title, desc] of nodes) {
      const node = el('div', '', 'node'),
        h = el('h3', title);
      h.prepend(icon(name));
      node.append(h, el('p', desc));
      $('nodes').append(node);
    }
    const hints = {
      openai: 'OPENAI_API_KEY · OPENAI_MODEL',
      offline: '无需下载',
      ollama: '127.0.0.1:11434 · ROBOT_OLLAMA_MODEL',
      llamacpp: 'ROBOT_LLAMA_PORT · ROBOT_LLAMA_MODEL',
      compatible: 'ROBOT_LOCAL_PORT · ROBOT_LOCAL_MODEL',
    };
    $('models').replaceChildren();
    for (const [id, p] of Object.entries(cfg.providers)) {
      const node = el('div', '', 'model');
      const status =
        id === 'offline'
          ? '已就绪'
          : id === 'openai'
            ? p.enabled
              ? '已配置密钥'
              : '未配置密钥'
            : '按需连接';
      node.append(
        el('strong', p.label),
        el('code', p.model),
        el('span', hints[id]),
        el('span', status, 'tag ' + (id === 'offline' ? 'good' : '')),
      );
      if (!['offline', 'openai'].includes(id)) {
        const statusNode = node.lastElementChild;
        const check = button('检查连接', null, async () => {
          check.disabled = true;
          statusNode.textContent = '正在读取模型列表…';
          try {
            const result = await api('check', { provider: id });
            statusNode.textContent = result.text;
            statusNode.className = 'tag ' + (result.ok ? 'good' : 'warn');
          } catch (err) {
            statusNode.textContent = err.message;
          } finally {
            check.disabled = false;
          }
        });
        node.append(check);
      }
      $('models').append(node);
    }
  }
  extensions();
  return { sensorView, refresh, showReplay };
}
