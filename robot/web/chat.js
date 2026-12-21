import { $, api, badge, button, el, confirmAction, notify } from './common.js';
import { icon } from './icons.js';

const greetings = {
  dispatcher: '我是任务指挥。告诉我想巡检的区域，我会把路线和扫描动作编排成可编辑的任务。',
  navigator: '我是路径规划员。A 在西北，B 在北面，C 和 D 在东侧。告诉我途经点，我会给你一条候选路线。',
  safety: '我是安全员。我可以检查急停、雷达和任务状态。紧急情况请直接按急停键。',
  analyst: '我是数据分析员。我可以汇总当前任务进度、行驶距离和采集到的扫描帧数。',
};
const suggestions = {
  dispatcher: [
    ['规划近场巡检', '帮我规划近场巡检'],
    ['查看车况', '车辆当前状态怎么样？'],
  ],
  navigator: [
    ['最快全场巡检', '最快全场巡检'],
    ['优化全场巡检', '优化全场巡检'],
  ],
  safety: [
    ['安全检查', '帮我做安全检查'],
    ['故障诊断', '检查故障原因'],
  ],
  analyst: [
    ['查看进度', '汇报当前任务进度'],
    ['建图进度', '地图覆盖率是多少？'],
  ],
};

export function setupChat(cfg, loadDraft, getSpeed) {
  let role = 'dispatcher',
    busy = false,
    history = [],
    previous = [];
  // Keep each (provider, role) transcript separate, in this tab only.
  const threads = new Map();
  let threadKey,
    lastReview = [];
  const root = $('messages'),
    provider = $('provider');
  for (const [id, p] of Object.entries(cfg.providers)) {
    const option = new Option(p.label + (p.enabled ? '' : ' · 未配置'), id);
    option.disabled = !p.enabled;
    provider.add(option);
  }
  function showReview(items = [], pending = false) {
    lastReview = items;
    const hints = ['整理自然语言指令', '检查场地与障碍物', '读取急停和雷达状态', '汇总任务动作'];
    const passed = items.every((item) => item.ok);
    badge(
      'reviewStatus',
      pending ? '分析中' : items.length ? (passed ? '已检查' : '有提示') : '等待方案',
      items.length ? (passed ? 'good' : 'warn') : '',
    );
    $('review').replaceChildren();
    Object.entries(cfg.roles).forEach(([id, title], i) => {
      const item = items.find((stage) => stage.role === id);
      const row = el('div', '', 'review-item ' + (item ? (item.ok ? 'good' : 'warn') : ''));
      const detail = el('div');
      detail.append(el('strong', title), el('p', item?.text || hints[i]));
      row.append(icon(item ? (item.ok ? 'check' : 'alert') : 'clock'), detail);
      $('review').append(row);
    });
  }
  function message(content, kind = '', steps = [], review = [], proposalSpeed) {
    const row = el('div', '', 'message ' + kind);
    if (kind !== 'user') {
      const face = el('div', '', 'avatar');
      face.append(icon('ai'));
      row.append(face);
    }
    const bubble = el('div', content, 'bubble');
    const tools = el('div', '', 'tools');
    if (steps.length) {
      showReview(review);
      const failures = review.filter((item) => !item.ok);
      if (failures.length)
        bubble.append(el('div', failures.map((item) => item.text).join(' · '), 'review-note warn'));
      else if (review.length) bubble.append(el('div', review[1].text + ' · 已检查联锁', 'review-note'));
      tools.append(
        button(
          '载入草稿 · ' + steps.length + ' 步',
          'route',
          async () => {
            if (
              await confirmAction(
                '载入 AI 方案',
                '这将替换当前草稿。你可以在编排页核对每一步，车辆会保持静止。',
                '载入草稿',
              )
            ) {
              await loadDraft(steps, proposalSpeed);
            }
          },
          'text',
        ),
      );
    }
    if (kind === 'answer' && 'speechSynthesis' in window) {
      const speak = button(
        '朗读',
        'speaker',
        () => {
          const synth = window.speechSynthesis;
          if (synth.speaking) {
            synth.cancel();
            return;
          }
          const voice = synth.getVoices().find((v) => v.localService && /^zh/i.test(v.lang));
          if (!voice) {
            notify('浏览器没有可用的本地中文语音');
            return;
          }
          const utterance = new SpeechSynthesisUtterance(content);
          utterance.voice = voice;
          utterance.lang = voice.lang;
          synth.speak(utterance);
        },
        'text',
      );
      tools.append(speak);
    }
    if (tools.childElementCount) bubble.append(tools);
    row.append(bubble);
    root.append(row);
    while (root.childElementCount > 32) root.firstElementChild.remove();
    root.scrollTop = root.scrollHeight;
    return row;
  }
  function switchThread(clear = false) {
    window.speechSynthesis?.cancel();
    if (threadKey && !clear)
      threads.set(threadKey, {
        nodes: [...root.children],
        history,
        previous,
        lastReview,
        input: $('prompt').value,
      });
    threadKey = provider.value + '-' + role;
    if (clear) threads.delete(threadKey);
    const saved = threads.get(threadKey);
    history = saved?.history || [];
    previous = saved?.previous || [];
    $('prompt').value = saved?.input || '';
    root.replaceChildren(...(saved?.nodes || []));
    showReview(saved?.lastReview || []);
    if (!saved) message(greetings[role]);
    root.scrollTop = root.scrollHeight;
    $('roles').replaceChildren();
    for (const [name, title] of Object.entries(cfg.roles)) {
      const b = button(
        title,
        null,
        () => {
          if (name !== role && !busy) {
            role = name;
            switchThread();
          }
        },
        role === name ? 'selected' : '',
      );
      b.setAttribute('aria-pressed', String(role === name));
      $('roles').append(b);
    }
    $('suggest').replaceChildren();
    for (const [title, query] of suggestions[role]) {
      $('suggest').append(button(title, 'bolt', () => send(query)));
    }
    const current = cfg.providers[provider.value];
    $('modelHint').hidden = provider.value === 'offline';
    $('modelHint').textContent =
      current.model +
      (provider.value === 'openai' ? ' · 会向 OpenAI 发送对话和状态摘要，按 API 计费' : ' · 连接本地服务');
  }
  function setBusy(value) {
    busy = value;
    for (const b of [...$('roles').children, ...$('suggest').children, $('send'), $('clearChat'), provider])
      b.disabled = busy;
  }
  async function send(text) {
    const query = text.trim();
    if (!query || busy) return;
    if (provider.value === 'openai' && !history.length) {
      const ok = await confirmAction(
        '使用 OpenAI API',
        '将发送问题、同一对话最近 6 条消息、上一份方案与仿真状态摘要。可能产生 API 费用。不会发送图片和点云。',
        '发送',
      );
      if (!ok) return;
    }
    setBusy(true);
    $('prompt').value = '';
    showReview([], true);
    message(query, 'user');
    const wait = message('正在分析…');
    try {
      const result = await api(
        'chat',
        { query, provider: provider.value, role, history, previous, speed: getSpeed() },
        50000,
      );
      if (result.steps.length) previous = result.steps;
      history.push(
        { role: 'user', content: query },
        { role: 'assistant', content: result.answer.slice(0, 2000) },
      );
      history = history.slice(-6);
      wait.remove();
      showReview();
      message(result.answer, 'answer', result.steps, result.review, result.speed);
    } catch (err) {
      wait.remove();
      showReview();
      message(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }
  $('clearChat').onclick = async () => {
    if (
      !history.length ||
      (await confirmAction('清空当前对话', '只清空当前后端和角色的聊天。草稿和任务记录会保留。', '清空'))
    )
      switchThread(true);
  };
  provider.onchange = () => switchThread();
  $('composer').onsubmit = (e) => {
    e.preventDefault();
    send($('prompt').value);
  };
  $('prompt').onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send(e.target.value);
    }
  };
  switchThread();
}
