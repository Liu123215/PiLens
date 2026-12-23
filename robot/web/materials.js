import { $, confirmAction, el, notify, saveBlob } from './common.js';

const STORE = 'pilens.materials.v1';
const yuan = (n) => '¥' + n.toLocaleString('zh-CN');
const span = (a, b) => (a === b ? yuan(a) : yuan(a) + ' – ' + yuan(b));

function buildItem(r, saved) {
  const qty = Number(r.数量);
  const stock = saved?.stock?.[r.编号];
  const optional = r.阶段.startsWith('X');
  return {
    record: r,
    qty,
    optional,
    active: !optional || saved?.extras?.[r.编号] === true,
    owned:
      !r.随套编号 && Number.isInteger(stock) && stock >= 0 && stock <= qty ? stock : Number(r.默认已有),
    search: Object.values(r).join(' ').toLowerCase(),
  };
}

function amount(item) {
  const r = item.record;
  const need = r.随套编号 || !item.active ? 0 : item.qty - item.owned;
  return { need, low: need * Number(r.单价下限), high: need * Number(r.单价上限) };
}

function buildRow(item, change) {
  const r = item.record;
  const row = el('article', '', 'bom-item');
  row.dataset.material = r.编号;
  const info = el('div');
  const title = el('strong', r.物料);
  title.prepend(el('small', r.编号));
  info.append(title, el('p', r.规格与接口), el('small', '验收 · ' + r.到货核对));
  const inputs = el('div', '', 'bom-inputs');
  if (item.optional) {
    const add = el('input');
    add.type = 'checkbox';
    add.checked = item.active;
    add.setAttribute('aria-label', '计入' + r.物料);
    add.onchange = () => {
      item.active = add.checked;
      change();
    };
    const label = el('label', '计入');
    label.prepend(add);
    inputs.append(label);
  }
  inputs.append(el('span', '需 ' + item.qty + ' ' + r.单位));
  if (!r.随套编号) {
    const label = el('label', '已有');
    const stock = el('select');
    stock.setAttribute('aria-label', r.物料 + '已有数量');
    for (let n = 0; n <= item.qty; n++) stock.add(new Option(String(n), String(n)));
    stock.value = String(item.owned);
    stock.onchange = () => {
      item.owned = Number(stock.value);
      change();
    };
    label.append(stock);
    inputs.append(label);
  }
  const total = el('div', '', 'bom-subtotal');
  const status = el('strong');
  const price = r.随套编号
    ? '随 ' + r.随套编号 + ' 核对'
    : Number(r.单价上限)
      ? '单价 ' + span(Number(r.单价下限), Number(r.单价上限))
      : '场地另行询价';
  total.append(status, el('small', price));
  row.append(info, inputs, total);
  return { row, status };
}

function exportRows(rows) {
  const keys = Object.keys(rows[0].record);
  const data = [[...keys, '计价状态', '当前已有', '待购数量', '小计下限', '小计上限']];
  for (const item of rows) {
    const r = item.record;
    const { need, low, high } = amount(item);
    data.push([
      ...keys.map((key) => r[key]),
      r.随套编号 ? '随套' : !item.active ? '未选' : Number(r.单价上限) ? '计入' : '场地另核',
      r.随套编号 ? '' : item.owned,
      need,
      low,
      high,
    ]);
  }
  const csv = data
    .map((row) => row.map((v) => '"' + String(v).replaceAll('"', '""') + '"').join(','))
    .join('\r\n');
  saveBlob('PiLens-Rover-BOM.csv', new Blob(['\ufeff', csv, '\r\n'], { type: 'text/csv;charset=utf-8' }));
}

function attach(records) {
  const stage = $('bomPhase'),
    search = $('bomSearch'),
    missing = $('bomMissing');
  let saved, items, visible;
  try {
    saved = JSON.parse(localStorage.getItem(STORE));
  } catch {
    notify('无法读取材料库存，已使用默认值');
  }
  function render() {
    const term = search.value.trim().toLowerCase();
    let low = 0,
      high = 0,
      pending = 0,
      count = 0,
      extras = 0;
    visible = [];
    for (const item of items) {
      const r = item.record;
      const inScope = item.optional || Number(r.阶段[0]) <= Number(stage.value);
      const cost = amount(item);
      if (inScope && item.active && !r.随套编号) {
        low += cost.low;
        high += cost.high;
        count++;
        if (item.optional) extras++;
        if (cost.need) pending++;
      }
      item.row.hidden = !inScope || !item.search.includes(term) || (missing.checked && !cost.need);
      if (!item.row.hidden) visible.push(item);
      item.status.textContent = r.随套编号
        ? '套内核对'
        : !item.active
          ? '未计入'
          : !cost.need
            ? '已备齐'
            : !cost.high
              ? '另核场地'
              : '缺 ' + cost.need + r.单位 + ' · ' + span(cost.low, cost.high);
    }
    for (const group of $('bomList').children) group.hidden = !group.querySelector('article:not([hidden])');
    $('bomCost').textContent = span(low, high);
    $('bomCount').textContent = pending + ' / ' + count;
    $('bomShown').textContent =
      '显示 ' + visible.length + ' 行 · 已选 ' + extras + ' 项选配 · 筛选不改变总预算';
    $('bomCSV').disabled = !visible.length;
  }
  function change() {
    render();
    const stock = {},
      extras = {};
    for (const item of items) {
      if (!item.record.随套编号) stock[item.record.编号] = item.owned;
      if (item.optional) extras[item.record.编号] = item.active;
    }
    try {
      localStorage.setItem(STORE, JSON.stringify({ stock, extras }));
    } catch {
      notify('浏览器未保存库存，请导出 CSV');
    }
  }
  function populate(state) {
    const list = $('bomList');
    list.replaceChildren();
    let group, last;
    items = records.map((r) => buildItem(r, state));
    for (const item of items) {
      const r = item.record;
      const title = r.阶段 + '　/　' + r.分组;
      if (title !== last) {
        group = el('section');
        group.append(el('h3', title));
        list.append(group);
        last = title;
      }
      Object.assign(item, buildRow(item, change));
      group.append(item.row);
    }
  }
  stage.onchange = missing.onchange = search.oninput = render;
  $('bomCSV').onclick = () => exportRows(visible);
  $('bomReset').onclick = async () => {
    if (
      !(await confirmAction(
        '恢复材料清单',
        '将清除当前浏览器内的库存修改与选配，任务和运行记录不受影响。',
        '恢复默认',
      ))
    )
      return;
    stage.value = '3';
    missing.checked = false;
    search.value = '';
    populate(null);
    change();
  };
  populate(saved);
  render();
}

export function setupMaterials() {
  const toggle = $('bomToggle'),
    body = $('bomBody');
  let loaded = false;
  toggle.onclick = async () => {
    if (!loaded) {
      toggle.disabled = true;
      try {
        const response = await fetch('/bom.json');
        if (!response.ok) throw new Error();
        attach(await response.json());
        loaded = true;
      } catch {
        notify('无法载入材料清单，请检查母机文件后重试');
        return;
      } finally {
        toggle.disabled = false;
      }
    }
    body.hidden = !body.hidden;
    toggle.setAttribute('aria-expanded', String(!body.hidden));
    toggle.textContent = body.hidden ? '查看清单' : '收起清单';
  };
}
