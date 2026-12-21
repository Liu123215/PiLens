import { icon } from './icons.js';

export const $ = (id) => document.getElementById(id);
export const modes = {
  idle: '待命',
  running: '执行中',
  manual: '手动',
  paused: '已暂停',
  completed: '已完成',
  cancelled: '已取消',
  interrupted: '已中断',
};
export const session = Array.from(crypto.getRandomValues(new Uint8Array(16)), (x) =>
  x.toString(16).padStart(2, '0'),
).join('');
export function el(tag, txt = '', cls = '') {
  const node = document.createElement(tag);
  if (txt !== null) node.textContent = txt;
  if (cls) node.className = cls;
  return node;
}
export function label(node, txt, symbol) {
  node.replaceChildren(...(symbol ? [icon(symbol), txt] : [txt]));
}
export function button(txt, symbol, handler, cls = '') {
  const node = el('button', '', cls);
  label(node, txt, symbol);
  node.type = 'button';
  node.addEventListener('click', handler);
  return node;
}
export function badge(id, txt, type = '') {
  $(id).textContent = txt;
  $(id).className = 'tag ' + type;
}
export function fmt(seconds) {
  const n = Math.max(0, Math.floor(seconds));
  return String(Math.floor(n / 60)).padStart(2, '0') + ':' + String(n % 60).padStart(2, '0');
}
export function stepName(s) {
  if (s.op === 'goto')
    return s.target === 'H'
      ? '返回基站'
      : s.target
        ? '前往 ' + s.target + ' 点'
        : '坐标 (' + s.x + ', ' + s.y + ')';
  if (s.op === 'scan') return '激光扫描';
  if (s.op === 'wait') return '等待 ' + s.seconds + ' 秒';
  if (s.op === 'turn') return '转向 ' + s.degrees + '°';
  return '未知步骤';
}
export function events(root, items) {
  root.replaceChildren();
  for (const event of items) {
    const row = el('div', '', event.level);
    const time = el('time', new Date(event.at).toLocaleTimeString('zh-CN', { hour12: false }));
    row.append(time, el('span', event.text));
    root.append(row);
  }
}
export function confirmAction(title, body, yes) {
  const dialog = $('confirm');
  if (dialog.open) return Promise.resolve(false);
  $('confirmTitle').textContent = title;
  $('confirmBody').textContent = body;
  $('confirmYes').textContent = yes;
  dialog.returnValue = 'no';
  dialog.showModal();
  return new Promise((resolve) =>
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true }),
  );
}
let toast;
export function notify(text) {
  clearTimeout(toast);
  $('toast').textContent = text;
  $('toast').hidden = false;
  toast = setTimeout(() => ($('toast').hidden = true), 3500);
}
export async function api(name, body = {}, timeout = 3500, keepalive = false) {
  const abort = new AbortController(),
    timer = setTimeout(() => abort.abort(), timeout);
  let response, result;
  try {
    response = await fetch('/api/' + name, {
      method: 'POST',
      headers: { 'X-PiLens': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, client: session }),
      signal: abort.signal,
      keepalive,
    });
    result = await response.json();
  } catch {
    throw new Error('连接超时或中断，请检查母机服务');
  } finally {
    clearTimeout(timer);
  }
  if (!response.ok) throw new Error(result.error || '请求失败');
  return result;
}
export function download(name, data) {
  saveBlob(name, new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
}
export function saveBlob(name, blob) {
  const url = URL.createObjectURL(blob);
  const a = el('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
export function uploader(trigger, fileId, handler, maxKiB = 120) {
  const input = $(fileId);
  $(trigger).onclick = () => input.click();
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    input.value = '';
    try {
      if (file.size > maxKiB * 1024) throw new Error('请选择不超过 ' + maxKiB + ' KiB 的文件');
      const data = JSON.parse(await file.text());
      await handler(data);
    } catch (err) {
      notify(err instanceof SyntaxError ? '文件内容不是有效的 JSON' : err.message);
    }
  };
}
