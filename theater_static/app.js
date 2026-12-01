/* 小剧场监控台 · 方案 A（深色三栏工作台）
 * 纯原生 JS，无构建；CSP script-src 'self'：不写内联脚本、不用 onclick、不 eval。
 */
'use strict';
(function () {
  const app = document.getElementById('app');
  if (!app) return; // 登录页只用 app.css
  document.body.classList.add('theme-a');
  const USER = document.body.dataset.user || '';

  /* ───────── 词表（与导演 / 编剧 prompt 一致） ───────── */
  const MOOD = { ask: '疑问', exclaim: '惊叹', hesitate: '犹豫', whine: '撒娇', sad: '难过', coax: '哄劝', gasp: '倒吸气', laugh: '笑' };
  const PAUSE = { hesitate: '迟疑', wait: '等待', react: '反应' };
  const DO = { talk: '说话', listen: '倾听', wait: '等待', hello: '打招呼', happy: '开心', clap: '鼓掌', rub: '搓手', hearteyes: '星星眼', surprise: '吃惊', question: '疑问', thumb: '点赞', shy: '飞吻', sad: '难过', angry: '生气', huff: '威吓', rant: '抱怨', dizzy: '头晕', reel: '持续晕眩', bow: '鞠躬', nod: '点头', doze: '打瞌睡', sleep: '睡觉', poke: '戳一下', dance: '跳舞', pray: '祈祷', sit: '坐下' };
  const EXPR = { natural: '自然', wide_eyed: '睁大眼', shocked: '震惊', sparkly_eyed: '闪亮眼', deadpan: '面无表情', side_eye: '斜眼', smug: '得意', mischievous: '坏笑', flustered: '慌乱', panicked: '惊慌', angry: '生气', huffy: '气鼓鼓', pouting: '噘嘴', disgusted: '嫌弃', holding_back_tears: '忍泪', sobbing: '大哭', blissful: '陶醉', stunned: '呆住' };
  const CAM = { hold: '保持', wide: '双人全景', single: '说话者单人', close: '说话者近景', listener: '听者反应', 'kit:two': '双人定场', 'kit:far': '远景', 'kit:high': '俯拍', 'kit:low': '仰拍', 'kit:face': '脸部特写', 'kit:closer': '推到双人近景', 'kit:punch': '冲击推近', 'kit:snap': '猛推特写', 'kit:whip': '快速重新取景', 'kit:creep': '慢推', 'kit:ease': '收尾回双人' };
  const TRANS = { '': '无', cut: '硬切', fade: '黑场', flash: '闪白' };
  const FX = { lines: '集中线', heat: '红边怒气', fume: '吃醋火焰', glow: '结局金光', blush: '脸红', gloom: '失落阴云', lightsFocus: '集中线 + 震' };
  const RTYPE = { strangers: '陌生人', acquaintances: '熟人', friends: '朋友', 'crush-acq': '暗恋', 'crush-friend': '暗恋', sweethearts: '恋人', spouses: '配偶', family: '家人', relatives: '亲戚', 'ex-friends': '前朋友', 'ex-sweethearts': '前恋人', 'ex-spouses': '前配偶' };
  const MEMK = { feeling: '情绪很强', self: '和自己有关', change: '看法变了', first: '第一次' };
  const KIND_NAME = { live: '双猫小剧场', recap: '今日汇报', guess: '猜猜是哪个词', writer: '编剧', polish: '台词润色', director: '演出导演', impression: '演后印象' };
  const KIND_COL = { live: '#7ecbc6', recap: '#f0c95a', writer: '#b7a6ea', polish: '#f2a66c', director: '#8fb8ea', guess: '#f2a0b6', impression: '#a8d48a' };
  const ROLE_NAME = { system: '系统', user: '用户', assistant: '助手', tool: '工具' };
  const TRACK_NAME = { cam: '镜头', bg: '背景', fx: '特效', transition: '转场', action: '动作', expression: '表情' };
  const DEFAULT_TAGS = ['人设跑偏', '台词生硬', '逻辑不通', '重复', '与梗概不符', '导演用错动作', '格式错误', '不当内容'];
  // 每场戏自己的那几节 prompt 默认展开，固定规则收起
  const SPEC = /角色|本场|梗概|台词|这只猫|今天的事实|故事骨架|关系|素材|话题|原对白/;
  const NAME_COLS = ['#aebcf2', '#8fd3ea', '#f0c95a', '#f2a66c', '#c9b9ee', '#9fd6a6', '#f2a0b6', '#e8c89a', '#7ecbc6'];
  const FILTER_KEYS = ['q', 'verdict', 'date', 'kind', 'version', 'client', 'user_id', 'dev', 'error'];
  const REFRESH_MS = 60000;

  /* ───────── 小工具 ───────── */
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const isObj = (v) => v != null && typeof v === 'object' && !Array.isArray(v);
  const str = (v) => (v == null ? '' : typeof v === 'string' ? v : JSON.stringify(v));
  const pad = (n) => String(n).padStart(2, '0');
  const bjParts = (iso) => {
    const d = new Date(iso);
    if (isNaN(d)) return null;
    const b = new Date(d.getTime() + 8 * 3600e3);
    return { y: b.getUTCFullYear(), mo: pad(b.getUTCMonth() + 1), d: pad(b.getUTCDate()), h: pad(b.getUTCHours()), mi: pad(b.getUTCMinutes()), s: pad(b.getUTCSeconds()) };
  };
  const bj = (iso) => { const p = bjParts(iso); return p ? `${p.y}-${p.mo}-${p.d} ${p.h}:${p.mi}:${p.s}` : '—'; };
  const bjShort = (iso) => { const p = bjParts(iso); return p ? `${p.mo}-${p.d} ${p.h}:${p.mi}` : '—'; };
  const bjTime = (iso) => { const p = bjParts(iso); return p ? `${p.h}:${p.mi}:${p.s}` : '—'; };
  const bjDate = (ms = Date.now()) => new Date(ms + 8 * 3600e3).toISOString().slice(0, 10);
  const shiftDate = (d, n) => { const t = new Date(d + 'T00:00:00Z'); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
  const yen = (v) => (v == null ? '未定价' : '¥' + Number(v).toFixed(4));
  const secs = (ms) => (ms == null ? '—' : (ms / 1000).toFixed(ms < 10000 ? 2 : 1) + ' s');
  const num = (n) => (n == null ? '—' : Number(n).toLocaleString('zh-CN'));
  const pct = (a, b) => (b ? Math.round((a / b) * 1000) / 10 : null);
  const shortId = (id) => (id && id.length > 14 ? id.slice(0, 8) + '…' + id.slice(-4) : id || '—');
  const verLabel = (v) => v || '未标版本';
  const kindName = (k) => KIND_NAME[k] || k;
  const kindCol = (k) => KIND_COL[k] || '#bcae92';
  const prettyClient = (c) => {
    if (!c) return '未知客户端';
    if (c === 'node') return 'node（开发脚本）';
    const m = c.match(/^unity-([a-z]+)-([\d.]+?)(?:\.([0-9a-f]{7,}))?$/i);
    if (m) return `${m[1] === 'wegame' ? 'WeGame' : m[1] === 'steam' ? 'Steam' : m[1]} ${m[2]}`;
    return c;
  };
  const textOf = (content) => (typeof content === 'string' ? content : Array.isArray(content) ? content.map((p) => (p && p.text) || '').join('') : '');
  const promptOf = (req) => ((req && req.messages) || []).map((m) => textOf(m && m.content)).join('\n\n');

  const ICON = {
    search: '<svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M13 13l4 4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    good: '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="currentColor" opacity=".18"/><path d="M7.5 12.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    bad: '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="currentColor" opacity=".18"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>',
    copy: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><rect x="6.5" y="6.5" width="10" height="10" rx="3" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M13 4.2A2.5 2.5 0 0 0 10.8 3H5.5A2.5 2.5 0 0 0 3 5.5v5.3A2.5 2.5 0 0 0 4.2 13" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
    refresh: '<svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><path d="M16 10a6 6 0 1 1-1.8-4.3" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M16.5 3.5v3.8h-3.8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    link: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><path d="M8.5 11.5a3.5 3.5 0 0 0 5 0l2.5-2.5a3.5 3.5 0 0 0-5-5L10 5M11.5 8.5a3.5 3.5 0 0 0-5 0L4 11a3.5 3.5 0 0 0 5 5l1-1" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
  };
  // 空状态的小舞台：幕布、追光、台中央一只等候的猫
  const stageArt = (id, cls = '') => `<svg class="stage-art ${cls}" viewBox="0 0 180 120" aria-hidden="true">
    <defs><radialGradient id="sp${id}" cx="50%" cy="92%" r="55%"><stop offset="0" stop-color="#f0c95a" stop-opacity=".42"/><stop offset="1" stop-color="#f0c95a" stop-opacity="0"/></radialGradient>
    <linearGradient id="cu${id}" x1="0" x2="1"><stop offset="0" stop-color="#c94a35"/><stop offset="1" stop-color="#ef7a62"/></linearGradient></defs>
    <rect x="6" y="6" width="168" height="108" rx="18" fill="#2a251e"/>
    <path d="M60 14 L120 14 L150 108 L30 108Z" fill="url(#sp${id})"/>
    <ellipse cx="90" cy="101" rx="46" ry="7" fill="#f0c95a" opacity=".16"/>
    <path d="M6 24 Q6 6 24 6 L156 6 Q174 6 174 24 L174 30 Q158 38 140 30 Q122 38 104 30 Q90 38 76 30 Q58 38 40 30 Q22 38 6 30Z" fill="url(#cu${id})"/>
    <path d="M6 30 C26 36 34 70 46 114 L18 114 Q6 114 6 102Z" fill="#d9573f" opacity=".92"/>
    <path d="M174 30 C154 36 146 70 134 114 L162 114 Q174 114 174 102Z" fill="#d9573f" opacity=".92"/>
    <path d="M77 100 V82 Q77 72 82 69 L80 60 L88 66 H92 L100 60 L98 69 Q103 72 103 82 V100Z" fill="#433c31"/>
    <circle cx="85.5" cy="79" r="2" fill="#f0c95a"/><circle cx="94.5" cy="79" r="2" fill="#f0c95a"/>
    <path d="M103 96 Q114 94 112 84" fill="none" stroke="#433c31" stroke-width="4" stroke-linecap="round"/>
  </svg>`;

  /* ───────── 状态 ───────── */
  const S = {
    tab: 'calls',
    f: { q: '', verdict: '', date: bjDate(), kind: '', version: '', client: '', user_id: '', dev: '', error: '' },
    facets: null, tags: DEFAULT_TAGS,
    items: [], total: 0, cost: 0, counts: {}, listLoaded: false, listTok: 0,
    sel: null, call: null, model: null, callTok: 0, callLoading: false, callError: null,
    lab: { verdict: '', tags: [], note: '' },
    selLine: null, ldraft: null,
    openSecs: {}, outMode: 'rd', openParams: false,
    stats: null, days: 7, statsTok: 0,
    syncedAt: null,
  };

  /* ───────── 接口 ───────── */
  async function api(path, opts) {
    const r = await fetch('/theater/api/' + path, Object.assign({ credentials: 'same-origin', cache: 'no-store' }, opts || {}));
    if (r.status === 401) { location.reload(); throw new Error('请先登录'); }
    let data = null;
    try { data = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!r.ok) throw new Error((data && data.error) || 'HTTP ' + r.status);
    return data;
  }
  const listQuery = (over = {}) => {
    const p = new URLSearchParams();
    const f = Object.assign({}, S.f, over);
    for (const k of FILTER_KEYS) if (f[k]) p.set(k, f[k]);
    return p;
  };
  const countOf = (v) => {
    const p = listQuery({ verdict: v });
    p.set('limit', '1');
    return api('list?' + p).then((r) => r.total);
  };

  /* ───────── 地址栏：筛选 + 选中的调用 ───────── */
  function readUrl() {
    const p = new URLSearchParams(location.search);
    S.tab = p.get('tab') === 'stats' ? 'stats' : 'calls';
    for (const k of FILTER_KEYS) S.f[k] = p.get(k) || '';
    S.f.date = p.has('date') ? (p.get('date') === 'all' ? '' : p.get('date')) : bjDate();
    S.days = Math.max(1, Math.min(90, +p.get('days') || 7));
    S.sel = /^[0-9a-f]{16}$/.test(location.hash.slice(1)) ? location.hash.slice(1) : null;
  }
  function writeUrl() {
    const p = new URLSearchParams();
    if (S.tab === 'stats') p.set('tab', 'stats');
    for (const k of FILTER_KEYS) if (k !== 'date' && S.f[k]) p.set(k, S.f[k]);
    p.set('date', S.f.date || 'all');
    if (S.days !== 7) p.set('days', S.days);
    history.replaceState(null, '', location.pathname + '?' + p.toString() + (S.sel ? '#' + S.sel : ''));
  }

  /* ───────── 动效 ───────── */
  function popOut(el, done, cls = 'popout') {
    if (!el) { if (done) done(); return; }
    let fin = false;
    const f = () => { if (fin) return; fin = true; if (done) done(); };
    el.classList.add(cls);
    el.addEventListener('animationend', f, { once: true });
    setTimeout(f, 320);
  }
  function refuse(el) {
    if (!el) return;
    el.classList.remove('shake'); void el.offsetWidth; el.classList.add('shake');
  }
  function toast(msg, kind = '') {
    const box = $('#toasts');
    if (!box) return;
    const t = document.createElement('div');
    t.className = 'toast pop ' + kind;
    t.textContent = msg;
    box.appendChild(t);
    setTimeout(() => popOut(t, () => t.remove()), kind === 'err' ? 4200 : 1800);
  }
  async function copy(text, what) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) {
      const ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
    }
    toast('已复制' + (what ? ' ' + what : ''));
  }

  /* ───────── 外壳 ───────── */
  function shell() {
    app.innerHTML = `<div class="A">
      <header class="A-top">
        <div class="A-logo"><span class="paw">✦</span>小剧场监控台<small>喵呜岛 · LLM 调用审阅</small></div>
        <nav class="tabs" id="tabs"><button data-tab="calls">调用</button><button data-tab="stats">统计</button></nav>
        <span class="sp"></span>
        <span class="sync" id="sync"></span>
        <button class="iconbtn" data-refresh title="立即刷新">${ICON.refresh}</button>
        <span class="who">打标人 <b>${esc(USER)}</b></span>
        <a class="logout" href="/theater/logout">退出</a>
      </header>
      <main id="view"></main></div>
      <div class="toasts" id="toasts"></div><div class="tip" id="tip" hidden></div>`;
  }
  function renderTabs() { $$('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === S.tab)); }
  function renderSync() {
    const el = $('#sync');
    if (el) el.innerHTML = S.syncedAt ? `每 60 秒自动刷新 · <b>${bjTime(S.syncedAt)}</b> 更新` : '正在读取…';
  }
  function renderView() {
    renderTabs();
    const v = $('#view');
    if (S.tab === 'stats') {
      v.innerHTML = `<div class="A-stats fade"><section class="A-col"><div class="scroll" id="stats">${S.stats ? statsHTML() : loadingBlock('正在汇总统计…')}</div></section></div>`;
      return;
    }
    v.innerHTML = `<div class="A-body fade">
      <section class="A-col A-left"><div class="A-filter" id="filters"></div><div class="A-count" id="count"></div><div class="scroll A-list" id="list"></div></section>
      <section class="A-col A-mid" id="midcol"><div class="scroll" id="mid"></div></section>
      <section class="A-col A-right"><div class="scroll" id="right"></div>
        <div class="keys"><span><kbd>J</kbd> <kbd>K</kbd> 下 / 上一条</span><span><kbd>1</kbd> 好　<kbd>2</kbd> 差</span><span><kbd>Esc</kbd> 取消选句</span><span><kbd>/</kbd> 搜索</span></div></section>
    </div>`;
    renderFilters(); renderList(); renderDetail();
  }
  const loadingBlock = (t) => `<div class="loading fade"><span class="dots"><i></i><i></i><i></i></span>${esc(t)}</div>`;

  /* ═════════════ 左栏：筛选 + 列表 ═════════════ */
  function selHTML(label, key, opts, cls = '') {
    const v = S.f[key];
    if (v && !opts.some(([k]) => k === v)) opts = opts.concat([[v, v]]);
    return `<label class="sel ${cls}${v ? ' act' : ''}"><span>${label}</span><select data-f="${key}" title="${esc(v)}">${opts.map(([k, t]) => `<option value="${esc(k)}"${k === v ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></label>`;
  }
  function renderFilters() {
    const el = $('#filters');
    if (!el) return;
    const f = S.f;
    const fc = S.facets || { kinds: [], versions: [], clients: [] };
    const today = bjDate();
    const dateTag = !f.date ? '' : f.date === today ? '今天' : f.date === shiftDate(today, -1) ? '昨天' : f.date === shiftDate(today, -2) ? '前天' : '';
    el.innerHTML = `
      <label class="search">${ICON.search}<input id="q" type="search" autocomplete="off" placeholder="搜玩家 id / 标题 / 客户端 / 台词" value="${esc(f.q)}"><kbd>/</kbd></label>
      <div class="seg-switch" id="vseg">${[['', '全部', 'all'], ['todo', '待打标', 'todo'], ['good', '好', 'good'], ['bad', '差', 'bad']].map(([k, t, c]) => `<button data-fv="${k}" class="${f.verdict === k ? 'on' : ''}">${t}<span class="n" data-cnt="${c}">${S.counts[c] ?? ''}</span></button>`).join('')}</div>
      <div class="datebar${f.date ? '' : ' all'}">
        <span class="lbl">日期</span>
        <button class="dnav" data-dshift="-1" title="前一天"${f.date ? '' : ' aria-disabled="true"'}>‹</button>
        <label class="dpick">${f.date ? `<input type="date" id="date" value="${esc(f.date)}" max="${today}"><em>${dateTag}</em>` : '<span class="alld">全部日期</span>'}</label>
        <button class="dnav" data-dshift="1" title="后一天"${!f.date || f.date >= today ? ' aria-disabled="true"' : ''}>›</button>
        <button class="chipbtn${f.date ? '' : ' on'}" data-dall>${f.date ? '全部日期' : '回到今天'}</button>
      </div>
      <div class="fgrid">
        ${selHTML('剧场', 'kind', [['', '全部']].concat(fc.kinds.map((k) => [k.id, k.name])))}
        ${selHTML('版本', 'version', [['', '全部']].concat(fc.versions.filter(Boolean).map((v) => [v, v])))}
        ${selHTML('客户端', 'client', [['', '全部']].concat(fc.clients.map((c) => [c, prettyClient(c)])), 'span2')}
      </div>
      <div class="frow">
        <div class="seg-switch">${[['', '正式 + 开发'], ['0', '正式版'], ['1', '开发版']].map(([k, t]) => `<button data-fd="${k}" class="${f.dev === k ? 'on' : ''}">${t}</button>`).join('')}</div>
        <button class="toggle${f.error === '1' ? ' on' : ''}" data-ferr><span class="tk"></span>只看出错</button>
      </div>
      ${f.user_id ? `<div class="fuser pop">只看玩家 <span class="mono">${esc(shortId(f.user_id))}</span><button data-clearuser title="取消这个筛选">✕</button></div>` : ''}`;
  }
  function renderCounts() {
    $$('[data-cnt]').forEach((n) => {
      const v = S.counts[n.dataset.cnt];
      const t = v == null ? '' : String(v);
      if (n.textContent !== t) { n.textContent = t; n.classList.remove('bump'); void n.offsetWidth; n.classList.add('bump'); }
    });
  }
  function renderCount() {
    const el = $('#count');
    if (!el) return;
    el.innerHTML = S.listLoaded ? `<span><b>${num(S.total)}</b> 次调用 · 合计 <b>${yen(S.cost)}</b></span><span>按时间 ↓</span>` : '<span>读取中…</span>';
  }
  function cardHTML(it, fresh) {
    const v = it.verdict || '';
    return `<article class="card${it.id === S.sel ? ' on' : ''}${fresh ? ' pop' : ''}" data-id="${it.id}" style="--kc:${kindCol(it.kind)}">
      <div class="t"><b>${titleHTML(it.title)}</b>${it.error ? `<span class="tagerr" title="${esc(it.error)}">出错</span>` : ''}${it.dev ? '<span class="tagdev">开发版</span>' : ''}<span class="pill ${v || 'pending'}">${v === 'good' ? '好' : v === 'bad' ? '差' : '待打标'}</span></div>
      ${it.snippet ? `<div class="q ell">「${esc(it.snippet)}」</div>` : ''}
      <div class="m ell"><span class="kd"><i></i>${esc(kindName(it.kind))}</span><span class="sepd">·</span><span class="mono">${esc(verLabel(it.version))}</span><span class="sepd">·</span>玩家 <span class="mono">${esc(shortId(it.user_id))}</span></div>
      <div class="s"><span class="nowrap">提交（北京时间）${bjShort(it.at)}</span><span class="sp"></span><b class="nowrap">${secs(it.duration_ms)}</b><b class="nowrap">${yen(it.cost_cny)}</b></div>
    </article>`;
  }
  function renderList(fresh) {
    const el = $('#list');
    if (!el) return;
    renderCount();
    if (!S.listLoaded) { el.innerHTML = Array.from({ length: 6 }, () => '<div class="card ghost"><i></i><i></i><i></i></div>').join(''); return; }
    if (!S.items.length) {
      const narrowed = FILTER_KEYS.some((k) => k !== 'date' && S.f[k]);
      el.innerHTML = `<div class="list-empty pop">${stageArt('l', 'sm')}
        <b>${S.f.date ? (S.f.date === bjDate() ? '今天' : S.f.date) + '还没有' : '还没有'}${narrowed ? '符合筛选的' : ''}小剧场调用</b>
        <p>${narrowed ? '放宽筛选，或者换一天看看。' : '玩家一演小剧场，一分钟内就会出现在这里。'}</p>
        <div class="row">${S.f.date ? '<button class="btn" data-dshift="-1">看前一天</button><button class="btn" data-dall>看全部日期</button>' : ''}${narrowed ? '<button class="btn pri" data-fclear>清除筛选</button>' : ''}</div></div>`;
      return;
    }
    const top = el.scrollTop;
    el.innerHTML = S.items.map((it) => cardHTML(it, fresh && fresh.has(it.id))).join('') +
      (S.total > S.items.length ? `<div class="more">只列出最近 ${S.items.length} 条（共 ${num(S.total)} 条），缩小筛选看更早的</div>` : '');
    el.scrollTop = top;
  }
  async function loadList(quiet) {
    const tok = ++S.listTok;
    const el = $('#list');
    if (!quiet && el && S.listLoaded) el.classList.add('busy');
    try {
      const q = listQuery();
      q.set('limit', '200');
      const [res, all, todo, good, bad] = await Promise.all([api('list?' + q), countOf(''), countOf('todo'), countOf('good'), countOf('bad')]);
      if (tok !== S.listTok) return;
      const before = new Set(S.items.map((i) => i.id));
      const fresh = quiet && S.listLoaded ? new Set(res.items.filter((i) => !before.has(i.id)).map((i) => i.id)) : null;
      S.items = res.items; S.total = res.total; S.cost = res.cost_cny; S.listLoaded = true;
      S.counts = { all, todo, good, bad };
      S.syncedAt = new Date().toISOString();
      renderSync(); renderCounts(); renderList(fresh);
      if (!quiet && $('#list')) $('#list').scrollTop = 0;
      if (fresh && fresh.size) toast(`新来了 ${fresh.size} 次调用`);
      if (!S.call && !S.sel) renderDetail();
    } catch (e) {
      if (tok !== S.listTok) return;
      S.listLoaded = true;
      const l = $('#list');
      if (l && !S.items.length) l.innerHTML = `<div class="list-empty pop"><b>列表读取失败</b><p>${esc(e.message)}</p><div class="row"><button class="btn pri" data-refresh>重试</button></div></div>`;
      toast('列表读取失败：' + e.message, 'err');
    } finally {
      const l = $('#list');
      if (l && tok === S.listTok) l.classList.remove('busy');
    }
  }
  async function loadFacets() {
    try {
      S.facets = await api('facets');
      if (Array.isArray(S.facets.tags) && S.facets.tags.length) S.tags = S.facets.tags;
      const ae = document.activeElement;
      if (!(ae && $('#filters') && $('#filters').contains(ae))) renderFilters();
    } catch (e) { /* 不影响主流程 */ }
  }
  function setFilter(k, v) {
    if (S.f[k] === v) return;
    S.f[k] = v;
    writeUrl();
    renderFilters();
    loadList();
  }

  /* ═════════════ 中栏：一次调用 ═════════════ */
  const titleHTML = (t) => String(t || '').split(' · ').map(esc).join('<em>·</em>');

  function parseRoles(prompt) {
    const out = {};
    const re = /^(?:#+\s*|-\s*)?([A-E])[：:]\s*([^（(\n]+)/gm;
    let m;
    while ((m = re.exec(prompt))) if (!out[m[1]]) out[m[1]] = m[2].trim();
    return out;
  }
  // 「1. A（胖毛）：……  ←【只改这句】」或「2. B（胖毛）：…… [语气:gasp，停顿:react]」
  function parseNumbered(prompt) {
    const out = [];
    for (const line of prompt.split('\n')) {
      const m = line.match(/^\s*(\d+)\.\s*([A-E])(?:（([^）]*)）)?[：:]\s?(.*)$/);
      if (!m) continue;
      let say = m[4];
      let mark = false;
      if (/←\s*【只改这句】\s*$/.test(say)) { mark = true; say = say.replace(/\s*←\s*【只改这句】\s*$/, ''); }
      const meta = {};
      const mm = say.match(/\s*\[([^\]]*)\]\s*$/);
      if (mm && /语气|停顿|动作|表情/.test(mm[1])) {
        say = say.slice(0, mm.index);
        for (const part of mm[1].split(/[，,]/)) {
          const [k, v] = part.split(/[:：]/).map((x) => (x || '').trim());
          if (k === '语气') meta.mood = v; else if (k === '停顿') meta.pause = v; else if (k === '动作') meta.do = v; else if (k === '表情') meta.expr = v;
        }
      }
      out.push({ i: +m[1], who: m[2], name: (m[3] || '').trim(), say: say.trim(), mark, meta });
    }
    return out;
  }
  // 今日汇报里「- {coins}：今天收进的金币，24」→ 占位符的实际值
  function parseFacts(prompt) {
    const facts = {};
    for (const line of prompt.split('\n')) {
      const m = line.match(/^\s*-\s*((?:\{\w+\}\s*\/?\s*)+)[：:]\s*(.+)$/);
      if (!m) continue;
      const keys = m[1].match(/\{\w+\}/g) || [];
      const desc = m[2].trim();
      const last = desc.split('，').pop();
      const quoted = (desc.match(/「(.+?)」/) || [])[1];
      keys.forEach((k, i) => { facts[k] = { desc, val: keys.length === 1 ? last : i === 0 ? (quoted || desc) : last }; });
    }
    const you = prompt.match(/主人的名字是「(.+?)」/);
    if (you) facts['{you}'] = { desc: '主人的名字', val: you[1] };
    return facts;
  }
  // 与 theater_store.spoken_lines 同一顺序：call.lines 的下标 = 单句打标的 line
  function liMap(o) {
    const map = {};
    let k = 0;
    for (const key of ['lines', 'books', 'close', 'edits']) {
      const arr = o && Array.isArray(o[key]) ? o[key] : [];
      map[key] = arr.map((l) => (isObj(l) && (l.text || l.say || l.line) ? k++ : null));
    }
    return map;
  }
  function colorizer(names) {
    const used = new Set();
    const map = {};
    const hash = (n) => { let h = 7; for (const c of String(n)) h = (h * 31 + c.codePointAt(0)) >>> 0; return h; };
    for (const n of names) {
      if (!n || map[n]) continue;
      let i = hash(n) % NAME_COLS.length;
      for (let t = 0; t < NAME_COLS.length && used.has(i); t++) i = (i + 1) % NAME_COLS.length;
      used.add(i); map[n] = NAME_COLS[i];
    }
    return (n) => map[n] || NAME_COLS[hash(n || '?') % NAME_COLS.length];
  }

  function buildModel(c) {
    const o = isObj(c.output) ? c.output : null;
    const prompt = promptOf(c.request);
    const roles = Object.assign(parseRoles(prompt), c.roles || {});
    const numbered = parseNumbered(prompt);
    for (const n of numbered) if (n.name && !roles[n.who]) roles[n.who] = n.name;
    const m = {
      o, prompt, roles, numbered, groups: [], labelable: false, roHint: '', scriptTitle: '成品剧本',
      topic: (prompt.match(/话题[：:]\s*「(.+?)」/) || [])[1] || '',
      skeleton: ((prompt.match(/^#\s*故事骨架[：:]\s*(.+)$/m) || [])[1] || '').trim(),
      facts: c.kind === 'recap' ? parseFacts(prompt) : {},
    };
    const recapName = c.kind === 'recap' ? c.title : '';
    m.col = colorizer(Object.keys(roles).sort().map((k) => roles[k]).concat(recapName ? [recapName] : []));
    m.nameOf = (who) => (who ? roles[who] || who : recapName || '');
    const lm = liMap(o);
    const entry = (l, i, part) => ({ no: i + 1, who: str(l && (l.who || l.role)), say: str(l && (l.say ?? l.text ?? l.line)), li: lm[part] ? lm[part][i] : null, meta: isObj(l) ? l : {}, part });

    if (c.kind === 'recap' && o) {
      const nb = Array.isArray(o.books) ? o.books.length : 0;
      if (Array.isArray(o.books)) m.groups.push({ title: '报账', sub: 'books · 开场那句游戏已写好，从第二句起', entries: o.books.map((l, i) => entry(l, i, 'books')) });
      if (Array.isArray(o.close)) m.groups.push({ title: '收尾', sub: 'close', entries: o.close.map((l, i) => Object.assign(entry(l, i, 'close'), { no: nb + i + 1 })) });
      m.scriptTitle = '今日汇报';
    } else if (c.kind === 'polish') {
      const edits = o && Array.isArray(o.edits) ? o.edits : [];
      const byIndex = {};
      edits.forEach((e, i) => { if (isObj(e)) byIndex[e.index] = { say: str(e.say ?? e.text), li: lm.edits[i] }; });
      if (numbered.length) {
        m.groups.push({ entries: numbered.map((n) => {
          const ed = byIndex[n.i];
          return { no: n.i, who: n.who, name: n.name, say: ed ? ed.say : n.say, before: ed ? n.say : null, li: ed ? ed.li : null, meta: n.meta, mark: n.mark, ro: ed ? '' : '这句没被润色，不在本次输出里，不能单句打标' };
        }) });
      } else if (edits.length) {
        m.groups.push({ entries: edits.map((e, i) => ({ no: e.index ?? i + 1, who: '', say: str(e.say ?? e.text), li: lm.edits[i], meta: {} })) });
      }
      m.scriptTitle = '润色后的对白';
    } else if (c.kind === 'director') {
      const lines = numbered.map((n) => ({ no: n.i, who: n.who, name: n.name, say: n.say, li: null, meta: n.meta, ro: '导演调用不产出台词，台词问题请到对应的编剧调用里标' }));
      if (o && Array.isArray(o.segments) && o.segments.length) {
        o.segments.forEach((g, k) => {
          if (isObj(g)) m.groups.push({ seg: g, k, entries: lines.filter((e) => e.no >= +g.from && e.no <= +g.to) });
        });
      } else if (lines.length) {
        m.groups.push({ entries: lines });
      }
      m.scriptTitle = '定稿台词';
      m.roHint = '台词来自输入，导演只排演出，这里不能单句打标';
    } else if (o && Array.isArray(o.lines)) {
      m.groups.push({ entries: o.lines.map((l, i) => entry(l, i, 'lines')) });
    }
    m.count = m.groups.reduce((a, g) => a + g.entries.length, 0);
    m.labelable = m.groups.some((g) => g.entries.some((e) => e.li != null));
    return m;
  }

  function sayHTML(s, m) {
    return esc(s).replace(/\{(\w+)\}/g, (all) => {
      const f = m.facts[all];
      return `<span class="ph" title="${esc(f ? all + '：' + f.desc : all + '：游戏填入的占位符')}">${all}${f ? `<i>${esc(f.val)}</i>` : ''}</span>`;
    });
  }
  const labelOf = (li) => ((S.call && S.call.line_labels) || []).find((x) => x.line === li) || null;

  function lineHTML(e, m) {
    const name = e.name || m.nameOf(e.who);
    const lab = e.li != null ? labelOf(e.li) : null;
    const x = e.meta || {};
    const chips = [];
    if (x.mood) chips.push(`<span class="ps" title="mood: ${esc(x.mood)}">语气 · ${esc(MOOD[x.mood] || x.mood)}</span>`);
    if (x.pause) chips.push(`<span class="ps" title="pause: ${esc(x.pause)}">停顿 · ${esc(PAUSE[x.pause] || x.pause)}</span>`);
    if (x.do) chips.push(`<span class="ac" title="do: ${esc(x.do)}">动作 · ${esc(DO[x.do] || x.do)}</span>`);
    if (x.expr) chips.push(`<span class="ex" title="expr: ${esc(x.expr)}">表情 · ${esc(EXPR[x.expr] || x.expr)}</span>`);
    if (e.before != null) chips.push('<span class="pol">已润色</span>');
    else if (e.mark) chips.push('<span class="miss">标了只改，但输出里没有</span>');
    const say = e.say.trim() ? sayHTML(e.say, m) : '<span class="emptysay">（空台词）</span>';
    const attrs = e.li != null ? `data-li="${e.li}"` : `data-ro="${esc(e.ro || m.roHint || '这句不在本次输出里')}"`;
    return `<div class="ln${lab ? ' flag' : ''}${e.li != null && S.selLine === e.li ? ' on' : ''}${e.li == null ? ' ro' : ''}" ${attrs} style="--c1:${m.col(name)}">
      <span class="no">${esc(e.no)}</span><span class="who">${esc(name || '—')}</span>
      <div class="say"><p>${say}</p>${chips.length ? `<div class="tg">${chips.join('')}</div>` : ''}</div>
      ${lab ? `<span class="mark" title="${esc(lab.tags.join('、') || lab.note)}">${lab.tags.length || '✎'}</span>` : ''}</div>`;
  }
  function segHead(g, k, m) {
    const chips = [];
    if (g.from != null) chips.push(`<span class="chip"><i>句</i>${esc(g.from)}–${esc(g.to)}</span>`);
    if (g.cam) chips.push(`<span class="chip" title="cam: ${esc(g.cam)}"><i>镜头</i>${esc(CAM[g.cam] || g.cam)}</span>`);
    if (g.transition) chips.push(`<span class="chip tr"><i>转场</i>${esc(TRANS[g.transition] || g.transition)}</span>`);
    if (g.fx) chips.push(`<span class="chip fx"><i>特效</i>${esc(FX[g.fx] || g.fx)}${g.fxTarget ? ' → ' + esc(m.nameOf(g.fxTarget)) : ''}</span>`);
    if (g.bg) chips.push(`<span class="chip"><i>背景</i>${esc(g.bg)}</span>`);
    const actors = isObj(g.actors) ? Object.entries(g.actors).map(([w, a]) => {
      const n = m.nameOf(w);
      return isObj(a) ? `<span class="actor" style="--c1:${m.col(n)}"><span class="av"></span><b>${esc(n)}</b>${esc(DO[a.do] || a.do || '—')}<span class="raw">${esc(a.do || '')}</span><span class="sl">/</span>${esc(EXPR[a.expr] || a.expr || '—')}<span class="raw">${esc(a.expr || '')}</span></span>` : '';
    }).join('') : '';
    return `<div class="seg-h"><span class="seg-no">段 ${k + 1}</span><span class="seg-title">${esc(g.title || '')}</span>${chips.join('')}</div>
      ${actors ? `<div class="actors">${actors}</div>` : ''}${g.staging ? `<div class="staging">${esc(g.staging)}</div>` : ''}`;
  }
  function groupHTML(g, m) {
    let head = '';
    if (g.seg) head = segHead(g.seg, g.k, m);
    else if (g.title) head = `<div class="seg-h"><span class="seg-title">${esc(g.title)}</span>${g.sub ? `<span class="chip">${esc(g.sub)}</span>` : ''}</div>`;
    return `<div class="seg${head ? '' : ' bare'}">${head}<div class="lines">${g.entries.length ? g.entries.map((e) => lineHTML(e, m)).join('') : '<div class="emptyline">这一段没有对应的台词</div>'}</div></div>`;
  }
  function afterHTML(m) {
    const o = m.o;
    if (!o) return '';
    const N = (w) => { const n = m.nameOf(w) || w || '?'; return `<b style="color:${m.col(n)}">${esc(n)}</b>`; };
    const topic = m.topic ? `对「${esc(m.topic)}」的理解` : '理解';
    const boxes = [];
    if (Array.isArray(o.relations) && o.relations.length) {
      boxes.push(['关系变化', o.relations.filter(isObj).map((r) => `<div class="it">${N(r.from)} → ${N(r.to)}　${esc(r.type ? RTYPE[r.type] || r.type : '阶段不变')}${r.att ? `　态度 ${r.att > 0 ? '+' : ''}${esc(r.att)}` : ''}${r.tag ? `　<span class="mini">+${esc(r.tag)}</span>` : ''}${r.untag ? `　<span class="mini">−${esc(r.untag)}</span>` : ''}${r.nickname ? `　昵称「${esc(r.nickname)}」` : ''}${r.crisis ? `　<span class="mini warn">危机 · ${esc(r.crisis)}</span>` : ''}${r.why ? `<span class="why">${esc(r.why)}</span>` : ''}</div>`).join('')]);
    }
    const sen = Array.isArray(o.senses) ? o.senses.filter(isObj).map((r) => `<div class="it">${N(r.who)}　${esc(r.text)}</div>`).join('') : '';
    const sta = Array.isArray(o.stances) ? o.stances.filter(isObj).map((r) => `<div class="it">${N(r.holder || r.who)} 对「${esc(r.topic)}」：${esc(r.stance)}</div>`).join('') : '';
    if (sen || sta) boxes.push([sen ? topic : '看法', sen + (sen && sta ? '<h6 class="h2">看法</h6>' : '') + sta]);
    if (Array.isArray(o.memories)) boxes.push(['长期记忆', o.memories.length ? o.memories.filter(isObj).map((r) => `<div class="it">${N(r.who)}<span class="mini">${esc(MEMK[r.kind] || r.kind || '')}</span>${esc(r.text)}</div>`).join('') : '<div class="it dim">无（大多数场次如此）</div>']);
    if (!boxes.length) return '';
    return `<div class="after" style="grid-template-columns:repeat(${Math.min(3, boxes.length)},minmax(0,1fr))">${boxes.map(([h, b]) => `<div><h6>${h}</h6>${b}</div>`).join('')}</div>`;
  }
  const secTitle = (t, sub, hint, extra = '') => `<div class="secttl"><b>${esc(t)}</b>${sub ? `<span>${esc(sub)}</span>` : ''}<span class="rule"></span>${hint ? `<span class="hint">${esc(hint)}</span>` : ''}${extra}</div>`;
  function scriptSection(c, m) {
    const o = m.o;
    if (!m.count && !(o && (o.plan || o.banner))) {
      if (c.error) return secTitle(m.scriptTitle, '', '') + `<div class="A-script"><div class="noscript">${stageArt('n', 'xs')}<div><b>这次调用没有可读的成品</b>${esc(c.error)}。原始输出见下方「输出」。</div></div></div>`;
      return '';
    }
    const segs = m.groups.filter((g) => g.seg).length;
    const sub = m.count ? `${m.count} 句${segs ? ' · ' + segs + ' 段' : ''}${c.kind === 'polish' && m.groups[0] ? ' · 改了 ' + m.groups[0].entries.filter((e) => e.before != null).length + ' 句' : ''}` : '';
    const hint = m.labelable ? '点一句台词可单句打标' : m.roHint;
    return secTitle(m.scriptTitle, sub, hint) + `<div class="A-script">
      ${o && typeof o.plan === 'string' && o.plan ? `<div class="plan"><b>梗概　</b>${esc(o.plan)}</div>` : ''}
      ${o && o.banner && typeof o.banner !== 'object' ? `<div class="banner">结局横幅　${esc(o.banner)}</div>` : ''}
      ${m.groups.map((g) => groupHTML(g, m)).join('')}
      ${afterHTML(m)}</div>`;
  }

  // 润色对照：逐字 LCS
  function diffChars(a, b) {
    const n = a.length, mm = b.length;
    const D = Array.from({ length: n + 1 }, () => new Array(mm + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) for (let j = mm - 1; j >= 0; j--) D[i][j] = a[i] === b[j] ? D[i + 1][j + 1] + 1 : Math.max(D[i + 1][j], D[i][j + 1]);
    let i = 0, j = 0, A = '', B = '', da = '', ib = '';
    const fl = () => { if (da) { A += `<del>${esc(da)}</del>`; da = ''; } if (ib) { B += `<ins>${esc(ib)}</ins>`; ib = ''; } };
    while (i < n || j < mm) {
      if (i < n && j < mm && a[i] === b[j]) { fl(); A += esc(a[i]); B += esc(b[j]); i++; j++; }
      else if (j < mm && (i >= n || D[i][j + 1] >= D[i + 1][j])) ib += b[j++];
      else da += a[i++];
    }
    fl();
    return [A, B];
  }
  function diffSection(c, m) {
    const rows = (m.groups[0] && m.groups[0].entries) || [];
    if (!m.numbered.length) return secTitle('润色前后', '', '') + '<div class="nodiff">没能从输入里读出原对白（找不到「1. A（名字）：……」这样的行），只能看下方的输出。</div>';
    const changed = rows.filter((e) => e.before != null).length;
    return secTitle('润色前后', changed ? `${changed} 句改动` : '没有改动', '删去的字标红、新写的字标青') + `<div class="diff"><div class="drow h"><span></span><span></span><span>润色前（原句）</span><span>润色后</span></div>${rows.map((e) => {
      const name = e.name || m.nameOf(e.who);
      if (e.before == null) return `<div class="drow" style="--c1:${m.col(name)}"><span class="no">${esc(e.no)}</span><span class="who">${esc(name)}</span><span class="bf">${e.say ? esc(e.say) : '<i class="dim">（空）</i>'}</span><span class="bf same">${e.mark ? '<b class="miss">标了只改，但输出里没有</b>' : '同左'}</span></div>`;
      const [a, b] = diffChars(e.before, e.say);
      return `<div class="drow chg" style="--c1:${m.col(name)}"><span class="no">${esc(e.no)}</span><span class="who">${esc(name)}</span><span class="bf">${a}</span><span class="af">${b}</span></div>`;
    }).join('')}</div>`;
  }

  // 导演的独立演出轨道：横向时间轴（列 = 格，行 = 轨道）
  function trackValue(kind, v) {
    if (kind === 'cam') return CAM[v] || v || '保持上一镜';
    if (kind === 'action') return DO[v] || v || '等待';
    if (kind === 'expression') return EXPR[v] || v || '自然';
    if (kind === 'fx') return FX[v] || v || '—';
    if (kind === 'transition') return TRANS[v] || v || '无';
    if (kind === 'bg') return v || '岛上';
    return v || '—';
  }
  function scoreSection(c, m) {
    const sc = m.o && m.o.score;
    if (!isObj(sc)) return '';
    const beats = Array.isArray(sc.beats) ? sc.beats.filter(isObj) : [];
    const tracks = Array.isArray(sc.tracks) ? sc.tracks.filter(isObj) : [];
    const ends = tracks.flatMap((t) => (Array.isArray(t.clips) ? t.clips : []).map((k) => +(k && k.end) || 0));
    const N = Math.max(beats.length, ...ends, 1);
    const byNo = {};
    m.numbered.forEach((x) => { byNo[x.i] = x; });
    const head = Array.from({ length: N }, (_, i) => {
      const b = beats[i] || {};
      const ln = byNo[b.line];
      const nm = ln ? ln.name || m.nameOf(ln.who) : '';
      const tip = [b.title, ln ? `${nm}：${ln.say}` : '', !b.line && b.hold ? `留白 ${b.hold} 秒` : ''].filter(Boolean).join('\n');
      return `<div class="bh${b.line ? '' : ' gap'}" style="grid-column:${i + 2}" data-tip="${esc(tip || '第 ' + i + ' 格')}">${b.line ? `<b>${esc(b.line)}</b>${nm ? `<small style="color:${m.col(nm)}">${esc(nm)}</small>` : ''}` : `<b>留白</b><small>${esc(b.hold ?? '')}s</small>`}</div>`;
    }).join('');
    const rows = tracks.map((t, r) => {
      const who = t.role ? m.nameOf(t.role) : '';
      const label = `${who ? `<b style="color:${m.col(who)}">${esc(who)}</b>` : ''}${esc(TRACK_NAME[t.kind] || t.kind || '轨道')}`;
      const clips = (Array.isArray(t.clips) ? t.clips : []).filter(isObj).map((k) => {
        const s = Math.max(0, +k.start || 0), e = Math.max(s + 1, +k.end || s + 1);
        const target = k.target && !['action', 'expression'].includes(t.kind) ? m.nameOf(k.target) : '';
        const tip = `${TRACK_NAME[t.kind] || t.kind}：${trackValue(t.kind, k.value)}${k.value ? '（' + k.value + '）' : ''}${target ? ' → ' + target : ''}\n格 ${s}–${e}${k.reason ? '\n' + k.reason : ''}`;
        return `<div class="clip k-${esc(t.kind)}" style="grid-row:${r + 2};grid-column:${s + 2}/${Math.min(e, N) + 2}" data-tip="${esc(tip)}"><b>${esc(trackValue(t.kind, k.value))}</b>${target ? `<small>→ ${esc(target)}</small>` : ''}</div>`;
      }).join('');
      return `<div class="tl" style="grid-row:${r + 2}">${label}</div>${clips}`;
    }).join('');
    return secTitle('演出轨道', `${beats.length} 格 · ${tracks.length} 条轨道`, '悬停片段看导演写的理由') +
      `<div class="score"><div class="score-grid" style="grid-template-columns:118px repeat(${N},minmax(68px,1fr))"><div class="tl corner">轨道 ╲ 格</div>${head}${rows}</div></div>`;
  }

  // prompt：按「# 」切节
  function sections(text) {
    const out = [];
    let cur = { title: null, body: [] };
    for (const l of text.split('\n')) {
      if (/^# /.test(l)) { out.push(cur); cur = { title: l.slice(2).trim(), body: [] }; }
      else cur.body.push(l);
    }
    out.push(cur);
    return out.map((x) => ({ title: x.title, body: x.body.join('\n').replace(/^\n+|\s+$/g, '') })).filter((x) => x.title || x.body.trim()).map((x) => ({
      ...x,
      spec: x.title ? SPEC.test(x.title) : x.body.length <= 240 || /^[-#\s]*[A-E][：:]|话题[：:]|名字：/m.test(x.body),
    }));
  }
  function jsonTree(v) {
    if (v == null) return '<span class="tv-n">null</span>';
    if (typeof v !== 'object') return `<span class="tv-${typeof v === 'string' ? 's' : 'n'}">${esc(String(v))}</span>`;
    if (Array.isArray(v)) {
      if (!v.length) return '<span class="tv-n">[ ]</span>';
      if (v.every((x) => x == null || typeof x !== 'object')) return `<span class="tv-arr">${v.map((x) => `<span class="tv-item">${esc(String(x))}</span>`).join('')}</span>`;
      return `<ol class="tv-list">${v.map((x) => `<li>${jsonTree(x)}</li>`).join('')}</ol>`;
    }
    const ks = Object.keys(v);
    if (!ks.length) return '<span class="tv-n">{ }</span>';
    return `<div class="tv-obj">${ks.map((k) => `<div class="tv-row"><span class="tv-k">${esc(k)}</span><div class="tv-v">${jsonTree(v[k])}</div></div>`).join('')}</div>`;
  }
  function fmtLine(line) {
    if (/^##+\s/.test(line)) return `<span class="h2">${esc(line)}</span>`;
    return esc(line)
      .replace(/←\s*【只改这句】/g, '<span class="mk">← 只改这句</span>')
      .replace(/\{(\w+)\}/g, '<span class="phs">{$1}</span>');
  }
  function fmtBody(body) {
    let out = '';
    let prevBlock = false;
    body.split('\n').forEach((line, i) => {
      const t = line.trim();
      let piece = null;
      if (t.length > 160 && /^[[{]/.test(t)) {
        try { piece = `<div class="pj"><span class="pj-h">JSON · ${num(t.length)} 字 · 已展开成可读结构</span>${jsonTree(JSON.parse(t))}</div>`; } catch (e) { piece = null; }
      }
      if (piece) { out += piece; prevBlock = true; return; }
      if (i && !prevBlock) out += '\n';
      out += fmtLine(line);
      prevBlock = false;
    });
    return out;
  }
  function secHTML(key, s, fresh) {
    const open = S.openSecs[key] ?? s.spec;
    return `<div class="psec${open ? ' open' : ''}" data-psec="${esc(key)}">
      <div class="psec-h" data-sec="${esc(key)}" data-def="${s.spec ? 1 : 0}"><span class="hash">#</span><b>${esc(s.title || '开头')}</b><span class="kind ${s.spec ? 's' : 'f'}">${s.spec ? '本场' : '固定规则'}</span><span class="sp"></span><span class="len">${num(s.body.length)} 字</span><span class="chev"></span></div>
      ${open ? `<div class="psec-b${fresh ? ' unfold' : ''}">${fmtBody(s.body)}</div>` : ''}</div>`;
  }
  const messagesOf = (c) => (c.request && Array.isArray(c.request.messages) ? c.request.messages : []);
  function promptSection(c) {
    const msgs = messagesOf(c);
    if (!msgs.length) return '';
    const total = msgs.reduce((a, x) => a + textOf(x && x.content).length, 0);
    const extra = '<button class="linkbtn" data-secall="1">全部展开</button><button class="linkbtn" data-secall="0">全部收起</button>';
    return secTitle('输入 prompt', `${msgs.length} 条消息 · ${num(total)} 字 · ${num(c.input_tokens)} tok`, '', extra) + `<div class="io">${msgs.map((x, mi) => {
      if (!isObj(x)) return '';
      const text = textOf(x.content);
      const ss = sections(text);
      return `<div class="msg"><div class="msg-h"><span class="role r-${esc(x.role)}">${esc(ROLE_NAME[x.role] || x.role)}</span><span class="mono dim">${esc(x.role)}</span><span class="sp"></span><span class="len">${num(text.length)} 字 · ${ss.length} 节</span></div>${ss.map((s, si) => secHTML(`${c.id}:${mi}:${si}`, s)).join('')}</div>`;
    }).join('')}</div>`;
  }
  function hlJSON(obj) {
    return esc(JSON.stringify(obj, null, 2)).replace(/(&quot;(?:[^&\\]|\\.|&(?!quot;))*?&quot;)(\s*:)?|\b(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)\b|\b(true|false|null)\b|([{}[\],])/g, (mm, s, colon, n, b, p) => {
      if (s) return colon ? `<span class="j-k">${s}</span><span class="j-p">${colon}</span>` : `<span class="j-s">${s}</span>`;
      if (n) return `<span class="j-n">${n}</span>`;
      if (b) return `<span class="j-b">${b}</span>`;
      return `<span class="j-p">${p}</span>`;
    });
  }
  function lineTable(lines, m) {
    return `<table>${lines.map((l, i) => {
      if (!isObj(l)) return `<tr><td class="c mono">${i + 1}</td><td colspan="3">${esc(str(l))}</td></tr>`;
      const n = m.nameOf(str(l.who || l.role));
      const meta = [l.mood && (MOOD[l.mood] || l.mood), l.pause && '停顿 ' + (PAUSE[l.pause] || l.pause), l.do && (DO[l.do] || l.do), l.expr && (EXPR[l.expr] || l.expr)].filter(Boolean).join(' · ');
      return `<tr><td class="c mono">${i + 1}</td><td class="c"><b style="color:${m.col(n)}">${esc(n)}</b></td><td>${sayHTML(str(l.say ?? l.text ?? l.line), m)}</td><td class="c">${esc(meta)}</td></tr>`;
    }).join('')}</table>`;
  }
  function readable(c, m) {
    const o = c.output;
    if (!isObj(o)) return `<div class="rd">${jsonTree(o)}</div>`;
    const used = new Set();
    const out = [];
    const N = (w) => { const n = m.nameOf(w) || w || '?'; return `<b style="color:${m.col(n)}">${esc(n)}</b>`; };
    const take = (k) => { used.add(k); return o[k]; };
    if (typeof o.plan === 'string') out.push(`<h6>plan · 梗概</h6><p>${esc(take('plan'))}</p>`);
    for (const k of ['lines', 'books', 'close']) if (Array.isArray(o[k])) out.push(`<h6>${k} · ${o[k].length} 句</h6>${lineTable(take(k), m)}`);
    if (o.banner != null && typeof o.banner !== 'object') out.push(`<h6>banner · 横幅</h6><p>${esc(take('banner'))}</p>`);
    if (Array.isArray(o.edits)) out.push(`<h6>edits · ${o.edits.length} 句</h6><table>${take('edits').map((e) => (isObj(e) ? `<tr><td class="c mono">#${esc(e.index)}</td><td>${esc(str(e.say ?? e.text))}</td></tr>` : '')).join('')}</table>`);
    if (Array.isArray(o.relations)) {
      const rel = take('relations').filter(isObj);
      out.push(`<h6>relations · 关系</h6>${rel.length ? `<table>${rel.map((r) => `<tr><td class="c">${N(r.from)} → ${N(r.to)}</td><td class="c">${esc(r.type ? RTYPE[r.type] || r.type : '—')}　att ${esc(r.att ?? 0)}${r.tag ? '　+' + esc(r.tag) : ''}${r.untag ? '　−' + esc(r.untag) : ''}${r.crisis ? '　危机 ' + esc(r.crisis) : ''}</td><td>${esc(r.why || '')}</td></tr>`).join('')}</table>` : '<p class="empty">空</p>'}`);
    }
    const rows = [];
    if (Array.isArray(o.stances)) take('stances').filter(isObj).forEach((r) => rows.push(`<tr><td class="c">看法</td><td class="c">${N(r.holder || r.who)}</td><td>「${esc(r.topic)}」${esc(r.stance)}</td></tr>`));
    if (Array.isArray(o.memories)) {
      const mem = take('memories');
      if (!mem.length) rows.push('<tr><td class="c">记忆</td><td class="c">—</td><td class="empty">空（大多数场次如此）</td></tr>');
      mem.filter(isObj).forEach((r) => rows.push(`<tr><td class="c">记忆</td><td class="c">${N(r.who)}</td><td>［${esc(MEMK[r.kind] || r.kind || '')}］${esc(r.text)}</td></tr>`));
    }
    if (Array.isArray(o.senses)) take('senses').filter(isObj).forEach((r) => rows.push(`<tr><td class="c">理解</td><td class="c">${N(r.who)}</td><td>${esc(r.text)}</td></tr>`));
    if (rows.length) out.push(`<h6>stances / memories / senses</h6><table>${rows.join('')}</table>`);
    if (Array.isArray(o.segments)) {
      out.push(take('segments').filter(isObj).map((g, k) => `<h6>段 ${k + 1} · ${esc(g.title || '')} · 句 ${esc(g.from)}–${esc(g.to)}</h6><table>
        <tr><td class="c">镜头</td><td>${esc(CAM[g.cam] || g.cam || '—')} <span class="mono dim">${esc(g.cam || '')}</span>　转场 ${esc(TRANS[g.transition || ''] ?? g.transition)}　特效 ${g.fx ? esc(FX[g.fx] || g.fx) + (g.fxTarget ? ' → ' + esc(m.nameOf(g.fxTarget)) : '') : '无'}${g.bg ? '　背景 ' + esc(g.bg) : ''}</td></tr>
        ${isObj(g.actors) ? Object.entries(g.actors).map(([w, a]) => `<tr><td class="c">${N(w)}</td><td>${esc(DO[a && a.do] || (a && a.do) || '—')} · ${esc(EXPR[a && a.expr] || (a && a.expr) || '—')}</td></tr>`).join('') : ''}
        ${g.staging ? `<tr><td class="c">调度</td><td>${esc(g.staging)}</td></tr>` : ''}</table>`).join(''));
    }
    if (isObj(o.score)) {
      const sc = take('score');
      if (Array.isArray(sc.beats)) out.push(`<h6>score.beats · ${sc.beats.length} 格</h6><table>${sc.beats.filter(isObj).map((b, i) => `<tr><td class="c mono">${i}</td><td class="c">${b.line ? '第 ' + esc(b.line) + ' 句' : '留白 ' + esc(b.hold) + ' s'}</td><td>${esc(b.title || '')}</td></tr>`).join('')}</table>`);
      if (Array.isArray(sc.tracks)) out.push(sc.tracks.filter(isObj).map((t) => `<h6>track · ${esc(TRACK_NAME[t.kind] || t.kind)}${t.role ? ' · ' + N(t.role) : ''}</h6><table>${(Array.isArray(t.clips) ? t.clips : []).filter(isObj).map((k) => `<tr><td class="c mono">${esc(k.start)}–${esc(k.end)}</td><td class="c">${esc(trackValue(t.kind, k.value))}${k.target ? ' → ' + esc(m.nameOf(k.target)) : ''}</td><td>${esc(k.reason || '')}</td></tr>`).join('')}</table>`).join(''));
      const rest = Object.keys(sc).filter((k) => !['beats', 'tracks'].includes(k));
      if (rest.length) out.push(`<h6>score 其他字段</h6>${jsonTree(Object.fromEntries(rest.map((k) => [k, sc[k]])))}`);
    }
    for (const k of Object.keys(o)) if (!used.has(k)) out.push(`<h6>${esc(k)}</h6>${jsonTree(o[k])}`);
    return `<div class="rd">${out.join('')}</div>`;
  }
  function outputBody(c, m) {
    const mode = S.outMode;
    if (mode === 'raw') return c.response != null ? `<pre class="json">${hlJSON(c.response)}</pre>` : '<div class="empty">没有收到响应</div>';
    if (c.output == null) {
      return c.output_raw
        ? `<div class="perr"><b>解析失败</b>${esc(c.error || '输出不是可解析的 JSON')}</div><pre class="json">${esc(c.output_raw)}</pre>`
        : `<div class="empty">没有输出${c.error ? '：' + esc(c.error) : ''}</div>`;
    }
    if (mode === 'js') return `<pre class="json">${hlJSON(c.output)}</pre>`;
    return readable(c, m);
  }
  function outputSection(c, m) {
    const tabs = `<span class="tabs sm" id="omtabs">${[['rd', '可读'], ['js', 'JSON'], ['raw', '原始响应']].map(([k, t]) => `<button data-om="${k}" class="${S.outMode === k ? 'on' : ''}">${t}</button>`).join('')}</span>`;
    const sub = `${num(c.output_tokens)} tok${c.finish ? ' · finish ' + c.finish : ''}`;
    return secTitle('输出', sub, '', tabs) + `<div class="outbox" id="outbox">${outputBody(c, m)}</div>`;
  }
  function paramsSection(c) {
    const req = isObj(c.request) ? c.request : {};
    const keys = Object.keys(req).filter((k) => k !== 'messages');
    if (!keys.length) return '';
    const rest = Object.fromEntries(keys.map((k) => [k, req[k]]));
    return `<div class="secttl"><b>请求参数</b><span>${esc(keys.join(' · '))}</span><span class="rule"></span><button class="linkbtn" data-params>${S.openParams ? '收起' : '展开'}</button></div>
      <div id="paramsbox">${S.openParams ? `<div class="outbox unfold"><pre class="json">${hlJSON(rest)}</pre></div>` : ''}</div>`;
  }

  function siblingsHTML(c) {
    const sib = Array.isArray(c.siblings) ? c.siblings : [];
    if (!sib.length) return '';
    const all = sib.concat([{ id: c.id, at: c.at, kind: c.kind, version: c.version, error: c.error, cur: true }]).sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0));
    const same = all.every((x) => x.kind === all[0].kind);
    return `<div class="sibs"><span class="lbl">${same ? '同一场的多次调用' : '同一场的调用链'}</span>${all.map((x, i) => `${i ? '<span class="arr">→</span>' : ''}<button class="sib${x.cur ? ' on' : ''}${x.error ? ' err' : ''}"${x.cur ? '' : ` data-goto="${esc(x.id)}"`} title="${esc(bj(x.at) + (x.version ? ' · 版本 ' + x.version : '') + (x.error ? ' · ' + x.error : ''))}"><span class="n">${x.error ? '!' : i + 1}</span>${same ? `第 ${i + 1} 次` : esc(kindName(x.kind))}<small>${bjTime(x.at)}</small></button>`).join('')}</div>`;
  }
  function headHTML(c, m) {
    const cast = (c.kind === 'recap' ? [[c.title, '汇报']] : Object.keys(m.roles).sort().map((r) => [m.roles[r], r])).filter(([n]) => n)
      .map(([n, r]) => `<span class="castc" style="--c1:${m.col(n)}"><i></i><b>${esc(n)}</b><small>${esc(r)}</small></span>`).join('');
    const effort = c.request && (c.request.reasoning_effort || (isObj(c.request.extra_body) && c.request.extra_body.reasoning_effort));
    return `<div class="A-head">
      <div class="k"><span class="kd" style="--kc:${kindCol(c.kind)}"><i></i>${esc(c.kind_name || kindName(c.kind))}</span>
        ${c.dev ? '<span class="tagdev">开发版</span>' : '<span class="tagprod">正式版</span>'}
        ${m.skeleton ? `<span class="dim">故事骨架 ${esc(m.skeleton)}</span>` : ''}${m.topic ? `<span class="dim">话题「${esc(m.topic)}」</span>` : ''}
        <span class="sp"></span><button class="linkbtn" data-copylink>${ICON.link}复制链接</button></div>
      <h1>${titleHTML(c.title)}</h1>
      ${cast ? `<div class="cast">${cast}</div>` : ''}
      ${siblingsHTML(c)}
      <div class="meta">
        <div><label>提交时间（北京）</label><span>${bj(c.at)}</span></div>
        <div><label>耗时</label><span>${secs(c.duration_ms)}</span></div>
        <div><label>成本</label><span class="${c.cost_cny == null ? 'dim' : ''}">${yen(c.cost_cny)}</span></div>
        <div><label>token　输入 / 缓存 / 输出</label><span class="mono">${num(c.input_tokens)} <i>/</i> ${num(c.cached_tokens)} <i>/</i> ${num(c.output_tokens)}</span></div>
        <div><label>玩家</label><span class="idline"><button class="idbtn mono" data-copy="${esc(c.user_id)}" title="${esc(c.user_id)}（点击复制）">${esc(shortId(c.user_id))}${ICON.copy}</button>${S.f.user_id === c.user_id ? '' : `<button class="linkbtn" data-onlyuser="${esc(c.user_id)}">只看这位</button>`}</span></div>
        <div><label>客户端</label><span title="${esc(c.client)}">${esc(prettyClient(c.client))}${c.platform ? `<i class="dim"> · ${esc(c.platform)}</i>` : ''}</span></div>
        <div><label>模型</label><span class="mono">${esc(c.model || '—')}${effort ? `<i class="dim"> · ${esc(effort)}</i>` : ''}</span></div>
        <div><label>prompt 版本</label><span><span class="vc" title="${esc(c.prompt_key || '没有 prompt_cache_key')}"><span class="mono">${esc(verLabel(c.version))}</span></span></span></div>
        <div><label>结果</label><span class="${c.error ? 'bad' : c.status === 200 ? 'ok' : ''}">${c.status != null ? 'HTTP ' + esc(c.status) : '无响应'}${c.finish ? ' · ' + esc(c.finish) : ''}</span></div>
        ${c.session_id || c.request_id ? `<div class="wide"><label>会话 / 请求 id</label><span class="mono dim small">${c.session_id ? `<button class="idbtn" data-copy="${esc(c.session_id)}">${esc(c.session_id)}</button>` : '—'} <i>/</i> ${c.request_id ? `<button class="idbtn" data-copy="${esc(c.request_id)}">${esc(c.request_id)}</button>` : '—'}</span></div>` : ''}
      </div></div>`;
  }
  function errHTML(c) {
    if (!c.error) return '';
    const kind = c.status && c.status !== 200 ? '请求失败' : /截断/.test(c.error) ? '输出被截断' : /响应/.test(c.error) ? '没有收到响应' : '输出无法解析';
    return `<div class="errbar pop"><span class="ic">!</span><div><b>${kind}${c.status ? ' · HTTP ' + esc(c.status) : ''}${c.duration_ms != null ? ' · ' + secs(c.duration_ms) : ''}</b><p>${esc(c.error)}</p></div></div>`;
  }
  function midHTML(c, m, fresh) {
    return `<div class="mid-in${fresh ? ' fade' : ''}">${headHTML(c, m)}${errHTML(c)}${scriptSection(c, m)}${c.kind === 'polish' ? diffSection(c, m) : ''}${scoreSection(c, m)}${promptSection(c)}${outputSection(c, m)}${paramsSection(c)}</div>`;
  }
  function midEmpty() {
    const n = S.items.length;
    return `<div class="mid-empty pop">${stageArt('m')}
      <h2>${n ? '挑一次调用来审' : '幕布还没拉开'}</h2>
      <p>${n ? `左边有 ${num(S.total)} 次调用。点一张卡片，或者按 <kbd>J</kbd> 从最新的一条开始；看完按 <kbd>1</kbd> 好、<kbd>2</kbd> 差，再按 <kbd>J</kbd> 看下一条。` : '这个筛选下还没有调用。换一天，或者放宽左边的筛选。'}</p></div>`;
  }

  /* ═════════════ 右栏：打标 ═════════════ */
  const byText = (L) => (L && L.by && (L.verdict || (L.tags && L.tags.length) || L.note || L.line != null) ? `${esc(L.by)} · ${bjShort(L.at)}` : '未打标');
  const tagBtns = (sel, attr) => S.tags.map((t) => `<button class="tagbtn${sel.includes(t) ? ' on' : ''}" ${attr}="${esc(t)}">${esc(t)}</button>`).join('');
  function entryByLi(m, li) {
    for (const g of m.groups) for (const e of g.entries) if (e.li === li) return e;
    const raw = S.call && S.call.lines && S.call.lines[li];
    return raw ? { no: li + 1, who: raw.who, say: raw.text, li } : null;
  }
  function lineEditorHTML(m) {
    if (S.selLine == null) return '';
    const e = entryByLi(m, S.selLine);
    if (!e) return '';
    const name = e.name || m.nameOf(e.who);
    const existing = labelOf(S.selLine);
    const d = S.ldraft || { tags: existing ? existing.tags.slice() : [], note: existing ? existing.note : '' };
    S.ldraft = d;
    return `<div class="lnedit pop" id="lnedit" style="--c1:${m.col(name)}">
      <div class="q"><span class="no">#${esc(e.no)}</span><b>${esc(name)}</b>　${e.say ? sayHTML(e.say, m) : '（空台词）'}</div>
      <div class="tags sm">${tagBtns(d.tags, 'data-ltag')}</div>
      <textarea class="note" id="lnote" placeholder="这句的问题……">${esc(d.note)}</textarea>
      <div class="row">${existing ? '<button class="btn ghost" data-ldel>清除这句</button>' : ''}<span class="sp"></span><button class="btn" data-lclose>收起</button><button class="btn pri" data-lsave>保存这句</button></div>
      ${existing ? `<div class="by sm">${byText(existing)}</div>` : ''}</div>`;
  }
  function lineNotesHTML(m) {
    const notes = ((S.call && S.call.line_labels) || []).slice().sort((a, b) => a.line - b.line).filter((n) => n.line !== S.selLine);
    return notes.map((n) => {
      const e = entryByLi(m, n.line);
      const name = e ? e.name || m.nameOf(e.who) : '';
      const say = e ? e.say : '';
      return `<div class="lnote" data-jump="${n.line}" style="--c1:${m.col(name)}">
        <div class="q"><span class="mono dim">#${e ? esc(e.no) : n.line + 1}</span>　${name ? `<b>${esc(name)}</b>　` : ''}${e ? esc(say.length > 30 ? say.slice(0, 30) + '…' : say) : '<i class="dim">（这句已不在输出里）</i>'}</div>
        ${n.tags.length ? `<div class="tt">${n.tags.map((t) => `<span>${esc(t)}</span>`).join('')}</div>` : ''}
        ${n.note ? `<div class="nt">${esc(n.note)}</div>` : ''}<div class="by sm">${byText(n)}</div></div>`;
    }).join('');
  }
  function lineBlockHTML(m) {
    const count = ((S.call && S.call.line_labels) || []).length;
    const ed = lineEditorHTML(m);
    const list = lineNotesHTML(m);
    const hint = !ed && !list ? `<div class="empty-hint fade">${m.labelable ? '在中间的剧本里点一句台词，就能给这一句单独挑标签、写备注。' : esc(m.roHint || '这次调用没有可单句打标的台词。')}</div>` : '';
    return `<div class="rt-h">单句批注<span class="sp"></span><span class="by">${count} 条</span></div>${ed}${list}${hint}`;
  }
  function rightHTML(c, m, fresh) {
    const v = S.lab.verdict;
    return `<div class="${fresh ? 'fade' : ''}">
      <div class="blk"><div class="rt-h">整场评价<span class="sp"></span><span class="by" id="by">${byText(c.label)}</span></div>
        <div class="verdict"><button class="good${v === 'good' ? ' on' : ''}" data-v="good">${ICON.good}好<kbd>1</kbd></button><button class="bad${v === 'bad' ? ' on' : ''}" data-v="bad">${ICON.bad}差<kbd>2</kbd></button></div></div>
      <div class="blk"><div class="rt-h">问题标签<span class="sp"></span><span class="by">可多选 · 选了即记为差</span></div><div class="tags" id="tags">${tagBtns(S.lab.tags, 'data-tag')}</div></div>
      <div class="blk"><div class="rt-h">备注<span class="sp"></span><span class="saved" id="saveState"></span></div><textarea class="note" id="note" placeholder="哪里不对、想怎么改 prompt……（停笔后自动保存）">${esc(S.lab.note)}</textarea></div>
      <div class="blk" id="lnblk">${lineBlockHTML(m)}</div></div>`;
  }
  function rightEmpty() {
    return `<div class="right-empty fade"><div class="rt-h">打标</div><div class="empty-hint">选中一次调用后，在这里给整场打「好 / 差」、挑问题标签、写备注；点中间的某句台词还能单句批注。<br><br>改动会立刻存到服务器，打标人记为 <b>${esc(USER)}</b>。</div></div>`;
  }

  function renderDetail(fresh) {
    const mid = $('#mid'), right = $('#right');
    if (!mid || !right) return;
    if (!S.call || S.call.id !== S.sel) {
      if (S.sel && S.callLoading) { mid.innerHTML = loadingBlock('正在读取这次调用…'); right.innerHTML = ''; return; }
      if (S.sel && S.callError) {
        mid.innerHTML = `<div class="mid-empty pop">${stageArt('e')}<h2>读不到这次调用</h2><p>${esc(S.callError)}</p><div class="row"><button class="btn pri" data-goto="${esc(S.sel)}">重试</button></div></div>`;
        right.innerHTML = rightEmpty();
        return;
      }
      mid.innerHTML = midEmpty();
      right.innerHTML = rightEmpty();
      return;
    }
    mid.innerHTML = midHTML(S.call, S.model, fresh);
    right.innerHTML = rightHTML(S.call, S.model, fresh);
    if (fresh) { mid.scrollTop = 0; right.scrollTop = 0; }
  }
  function rerenderMid() {
    const mid = $('#mid');
    if (!mid || !S.call) return;
    const top = mid.scrollTop;
    mid.innerHTML = midHTML(S.call, S.model);
    mid.scrollTop = top;
  }
  function renderRightLines() {
    const blk = $('#lnblk');
    if (blk && S.call) blk.innerHTML = lineBlockHTML(S.model);
  }
  function renderMidLines() {
    $$('#mid .ln[data-li]').forEach((el) => {
      const li = +el.dataset.li;
      el.classList.toggle('on', S.selLine === li);
      const lab = labelOf(li);
      el.classList.toggle('flag', !!lab);
      let mk = el.querySelector('.mark');
      if (lab && !mk) { mk = document.createElement('span'); mk.className = 'mark pop'; el.appendChild(mk); }
      if (lab) { mk.textContent = lab.tags.length || '✎'; mk.title = lab.tags.join('、') || lab.note; }
      else if (mk) { const gone = mk; popOut(gone, () => gone.remove()); }
    });
  }

  async function select(id, opts = {}) {
    if (!id) return;
    if (noteTimer) saveLabel();
    S.sel = id; S.selLine = null; S.ldraft = null; S.callError = null;
    writeUrl();
    $$('.card').forEach((c) => c.classList.toggle('on', c.dataset.id === id));
    if (opts.scroll !== false) { const card = $(`.card[data-id="${id}"]`); if (card) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
    const tok = ++S.callTok;
    S.callLoading = true;
    const col = $('#midcol');
    if (col) col.classList.add('busy');
    if (!S.call) renderDetail();
    try {
      const c = await api('call/' + id);
      if (tok !== S.callTok) return;
      S.callLoading = false;
      setCall(c);
    } catch (e) {
      if (tok !== S.callTok) return;
      S.callLoading = false;
      S.call = null; S.callError = e.message;
      renderDetail();
    } finally {
      if (tok === S.callTok && col) col.classList.remove('busy');
    }
  }
  function setCall(c) {
    S.call = c;
    S.model = buildModel(c);
    S.lab = { verdict: (c.label && c.label.verdict) || '', tags: ((c.label && c.label.tags) || []).slice(), note: (c.label && c.label.note) || '' };
    renderDetail(true);
  }
  function nav(d) {
    if (!S.items.length) return;
    let i = S.items.findIndex((x) => x.id === S.sel);
    i = i < 0 ? (d > 0 ? 0 : S.items.length - 1) : Math.max(0, Math.min(S.items.length - 1, i + d));
    if (S.items[i].id === S.sel) { refuse($(`.card[data-id="${S.sel}"]`)); return; }
    select(S.items[i].id);
  }

  /* ───────── 打标保存 ───────── */
  let noteTimer = null;
  function setSaveState(t, kind = '') {
    const el = $('#saveState');
    if (!el) return;
    el.className = 'saved ' + kind + (kind === 'ok' ? ' pop' : '');
    el.textContent = t;
  }
  async function saveLabel() {
    clearTimeout(noteTimer); noteTimer = null;
    const c = S.call;
    if (!c) return;
    const id = c.id;
    const body = { verdict: S.lab.verdict, tags: S.lab.tags.slice(), note: S.lab.note };
    setSaveState('保存中…', 'dim');
    try {
      const res = await api('label/' + id, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (S.call && S.call.id === id) {
        S.call.label = res.label; S.call.line_labels = res.line_labels;
        const by = $('#by'); if (by) by.innerHTML = byText(res.label);
        setSaveState('已保存', 'ok');
      }
      updateItemVerdict(id, (res.label && res.label.verdict) || '');
      refreshCounts();
    } catch (e) {
      setSaveState('保存失败', 'err');
      toast('保存失败：' + e.message, 'err');
    }
  }
  function updateItemVerdict(id, v) {
    const it = S.items.find((x) => x.id === id);
    if (!it || it.verdict === v) return;
    it.verdict = v;
    const pill = $(`.card[data-id="${id}"] .pill`);
    if (pill) {
      pill.className = 'pill pop ' + (v || 'pending');
      pill.textContent = v === 'good' ? '好' : v === 'bad' ? '差' : '待打标';
    }
  }
  async function refreshCounts() {
    try {
      const [all, todo, good, bad] = await Promise.all([countOf(''), countOf('todo'), countOf('good'), countOf('bad')]);
      S.counts = { all, todo, good, bad };
      renderCounts();
    } catch (e) { /* 下次刷新再算 */ }
  }
  function setVerdict(v) {
    if (!S.call) { refuse($('#mid .mid-empty')); return; }
    S.lab.verdict = S.lab.verdict === v ? '' : v;
    $$('.verdict button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.lab.verdict));
    saveLabel();
  }
  function toggleTag(t, btn) {
    const L = S.lab;
    L.tags = L.tags.includes(t) ? L.tags.filter((x) => x !== t) : L.tags.concat([t]);
    if (L.tags.length && !L.verdict) {
      L.verdict = 'bad';
      $$('.verdict button').forEach((b) => b.classList.toggle('on', b.dataset.v === 'bad'));
    }
    if (btn) btn.classList.toggle('on', L.tags.includes(t));
    saveLabel();
  }
  async function saveLine(tags, note) {
    const c = S.call;
    if (!c || S.selLine == null) return;
    const li = S.selLine;
    try {
      const res = await api('label/' + c.id, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ line: li, tags, note }) });
      if (!S.call || S.call.id !== c.id) return;
      S.call.line_labels = res.line_labels; S.call.label = res.label;
      const e = entryByLi(S.model, li);
      toast(tags.length || note ? `第 ${e ? e.no : li + 1} 句已保存` : '已清除这句的批注');
      closeLineEditor();
    } catch (err) {
      toast('保存失败：' + err.message, 'err');
    }
  }
  function openLine(li) {
    if (S.selLine === li) { closeLineEditor(); return; }
    S.selLine = li; S.ldraft = null;
    renderMidLines(); renderRightLines();
    const ed = $('#lnedit');
    if (ed) ed.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  function closeLineEditor() {
    const ed = $('#lnedit');
    const done = () => { S.selLine = null; S.ldraft = null; renderMidLines(); renderRightLines(); };
    if (!ed) done(); else popOut(ed, done);
  }

  /* ═════════════ 统计 ═════════════ */
  async function loadStats() {
    const tok = ++S.statsTok;
    const el0 = $('#stats');
    if (el0 && S.stats) el0.classList.add('busy');
    try {
      const st = await api('stats?days=' + S.days);
      if (tok !== S.statsTok) return;
      S.stats = st; S.syncedAt = new Date().toISOString(); renderSync();
      const el = $('#stats');
      if (el) { const top = el.scrollTop; el.innerHTML = statsHTML(); el.scrollTop = top; }
    } catch (e) {
      const el = $('#stats');
      if (el && !S.stats) el.innerHTML = `<div class="mid-empty pop">${stageArt('s')}<h2>统计读取失败</h2><p>${esc(e.message)}</p></div>`;
      toast('统计读取失败：' + e.message, 'err');
    } finally {
      const el = $('#stats');
      if (el && tok === S.statsTok) el.classList.remove('busy');
    }
  }
  function statsHTML() {
    const st = S.stats;
    const t = st.totals || {};
    const n = t.n || 0, good = t.good || 0, bad = t.bad || 0, failed = t.failed || 0;
    const rate = pct(good, good + bad);
    const kpis = [
      [`近 ${st.days} 天调用`, num(n), `日均 ${num(Math.round((n / st.days) * 10) / 10)}`],
      ['好评率（已打标）', rate == null ? '—' : rate + '%', `好 ${good} · 差 ${bad}`, rate == null ? '' : rate >= 60 ? 'up' : 'dn'],
      ['失败率', n ? pct(failed, n) + '%' : '—', `${failed} 次出错`, failed ? 'dn' : ''],
      ['平均每次成本', n ? yen((t.cost || 0) / n) : '—', `合计 ${yen(t.cost || 0)}`],
      ['平均耗时', secs(t.ms), '每次调用'],
      ['待打标', num(Math.max(0, n - good - bad)), `已打标 ${good + bad}`],
    ];
    let lastKind = null;
    const rows = (st.versions || []).map((v) => {
      let grp = '';
      if (v.kind !== lastKind) { lastKind = v.kind; grp = `<tr class="grp"><td colspan="8"><span class="kd" style="--kc:${kindCol(v.kind)}"><i></i>${esc(v.kind_name || kindName(v.kind))}</span><span class="mono dim">${esc(v.kind)}</span></td></tr>`; }
      const g = v.good || 0, b = v.bad || 0, lab = g + b;
      const gr = pct(g, lab);
      const fr = pct(v.failed || 0, v.n);
      return grp + `<tr class="vrow-a" data-statver="${esc(v.kind)}|${esc(v.version)}" title="点击查看这个版本的调用（${esc(bj(v.first))} – ${esc(bj(v.last))}）">
        <td><span class="mono strong">${esc(verLabel(v.version))}</span><span class="model">${esc(v.model)}</span></td>
        <td class="r">${num(v.n)}</td><td class="r">${num(lab)}</td>
        <td>${gr == null ? '<span class="dim">还没打标</span>' : `<span class="bar"><span class="tr"><span class="fl" style="width:${gr}%"></span></span><b>${gr}%</b></span>`}</td>
        <td class="r${fr > 3 ? ' badc' : ''}">${fr == null ? '—' : fr + '%'}</td>
        <td class="r${v.cost == null ? ' dim' : ''}">${yen(v.cost)}</td>
        <td class="r">${secs(v.ms)}<span class="dim"> / ${secs(v.p95_ms)}</span></td>
        <td><div class="ttop">${(v.tags || []).length ? v.tags.map(([tg, c]) => `<span>${esc(tg)}<b>${c}</b></span>`).join('') : '<span class="dim">—</span>'}</div></td></tr>`;
    }).join('');
    const bars = (list, empty) => {
      if (!list || !list.length) return `<div class="empty-hint">${empty}</div>`;
      const mx = Math.max(...list.map((x) => x[1]));
      return list.map(([k, c]) => `<div class="hb" data-tip="${esc(k)}：${c} 次"><span class="ell">${esc(k)}</span><span class="tr"><span class="fl" style="width:${(c / mx) * 100}%"></span></span><span class="v">${c}</span></div>`).join('');
    };
    const tagTotal = (st.tags || []).reduce((a, x) => a + x[1], 0);
    const errTotal = (st.errors || []).reduce((a, x) => a + x[1], 0);
    return `<div class="fade">
      <div class="st-head"><div><h2>近 ${st.days === 1 ? '24 小时' : st.days + ' 天'}的小剧场</h2><p>按剧场类型、prompt 版本和模型分组；点一行去看那个版本的调用。</p></div><span class="sp"></span>
        <div class="seg-switch">${[1, 7, 30, 90].map((d) => `<button data-days="${d}" class="${S.days === d ? 'on' : ''}">${d === 1 ? '24 小时' : d + ' 天'}</button>`).join('')}</div></div>
      <div class="kpis">${kpis.map((k) => `<div class="kpi"><label>${k[0]}</label><b>${k[1]}</b><small class="${k[3] || ''}">${k[2]}</small></div>`).join('')}</div>
      ${rows ? `<table class="vt"><thead><tr><th>prompt 版本 · 模型</th><th class="r">调用</th><th class="r">已打标</th><th>好评率</th><th class="r">失败率</th><th class="r">平均成本</th><th class="r">平均 / P95 耗时</th><th>最多的问题标签</th></tr></thead><tbody>${rows}</tbody></table>`
        : `<div class="mid-empty">${stageArt('st')}<h2>这段时间没有调用</h2><p>换一个更长的时间范围看看。</p></div>`}
      <div class="two"><div class="panel"><h4>问题标签次数<small>${tagTotal} 次</small></h4>${bars(st.tags, '这段时间还没有打过问题标签。')}</div>
        <div class="panel"><h4>失败原因<small>${errTotal} 次</small></h4>${bars(st.errors, '这段时间没有出错的调用。')}</div></div></div>`;
  }

  /* ═════════════ 事件 ═════════════ */
  let qTimer = null;
  const SEL = '[data-tab],[data-refresh],[data-fv],[data-fd],[data-ferr],[data-dshift],[data-dall],[data-fclear],[data-clearuser],.card[data-id],[data-goto],[data-copy],[data-copylink],[data-onlyuser],[data-sec],[data-secall],[data-om],[data-params],.ln,[data-v],[data-tag],[data-ltag],[data-lsave],[data-lclose],[data-ldel],[data-jump],[data-days],[data-statver]';
  app.addEventListener('click', (ev) => {
    const T = ev.target.closest(SEL);
    if (!T) return;
    const d = T.dataset;
    if (T.getAttribute('aria-disabled') === 'true') { refuse(T); return; }
    if (d.tab) {
      if (S.tab !== d.tab) {
        if (noteTimer) saveLabel();
        S.tab = d.tab; writeUrl(); renderView();
        if (S.tab === 'stats') loadStats(); else if (!S.listLoaded) loadList(); else loadList(true);
      }
      return;
    }
    if (d.refresh != null) { T.classList.remove('spin'); void T.offsetWidth; T.classList.add('spin'); refresh(false); return; }
    if (d.fv != null) return setFilter('verdict', d.fv);
    if (d.fd != null) return setFilter('dev', d.fd);
    if (d.ferr != null) return setFilter('error', S.f.error === '1' ? '' : '1');
    if (d.dshift) { const nd = shiftDate(S.f.date || bjDate(), +d.dshift); if (nd > bjDate()) { refuse(T); return; } return setFilter('date', nd); }
    if (d.dall != null) return setFilter('date', S.f.date ? '' : bjDate());
    if (d.fclear != null) { for (const k of FILTER_KEYS) if (k !== 'date') S.f[k] = ''; writeUrl(); renderFilters(); loadList(); return; }
    if (d.clearuser != null) { const el = T.closest('.fuser'); popOut(el, () => setFilter('user_id', '')); return; }
    if (d.onlyuser) { setFilter('user_id', d.onlyuser); toast('只看这位玩家的调用'); rerenderMid(); return; }
    if (T.classList.contains('card') && d.id) { if (d.id !== S.sel) select(d.id, { scroll: false }); return; }
    if (d.goto) return select(d.goto);
    if (d.copy) return copy(d.copy);
    if (d.copylink != null) return copy(location.href, '链接');
    if (d.sec) {
      const cur = S.openSecs[d.sec] ?? d.def === '1';
      S.openSecs[d.sec] = !cur;
      const box = T.closest('.psec');
      const parts = d.sec.split(':');
      const msg = messagesOf(S.call)[+parts[1]];
      const s = sections(textOf(msg && msg.content))[+parts[2]];
      if (!s || !box) return;
      if (!cur) box.outerHTML = secHTML(d.sec, s, true);
      else { box.classList.remove('open'); popOut(box.querySelector('.psec-b'), () => { box.outerHTML = secHTML(d.sec, s); }, 'fold'); }
      return;
    }
    if (d.secall != null) { $$('#mid .psec-h').forEach((h) => { S.openSecs[h.dataset.sec] = d.secall === '1'; }); rerenderMid(); return; }
    if (d.om) {
      if (S.outMode === d.om) return;
      S.outMode = d.om;
      $$('#omtabs button').forEach((b) => b.classList.toggle('on', b.dataset.om === d.om));
      const ob = $('#outbox');
      if (ob) { ob.innerHTML = outputBody(S.call, S.model); ob.classList.remove('fade'); void ob.offsetWidth; ob.classList.add('fade'); }
      return;
    }
    if (d.params != null) {
      S.openParams = !S.openParams;
      T.textContent = S.openParams ? '收起' : '展开';
      const box = $('#paramsbox');
      if (!box) return;
      if (S.openParams) { const req = S.call.request || {}; box.innerHTML = `<div class="outbox unfold"><pre class="json">${hlJSON(Object.fromEntries(Object.entries(req).filter(([k]) => k !== 'messages')))}</pre></div>`; }
      else popOut(box.firstElementChild, () => { box.innerHTML = ''; }, 'fold');
      return;
    }
    if (T.classList.contains('ln')) {
      if (d.li != null) return openLine(+d.li);
      refuse(T); toast(d.ro || '这句不能单句打标');
      return;
    }
    if (d.v) return setVerdict(d.v);
    if (d.tag) return toggleTag(d.tag, T);
    if (d.ltag) {
      const dr = S.ldraft || (S.ldraft = { tags: [], note: '' });
      dr.tags = dr.tags.includes(d.ltag) ? dr.tags.filter((x) => x !== d.ltag) : dr.tags.concat([d.ltag]);
      T.classList.toggle('on', dr.tags.includes(d.ltag));
      return;
    }
    if (d.lsave != null) {
      const dr = S.ldraft || { tags: [], note: '' };
      const note = (($('#lnote') || {}).value || '').trim();
      if (!dr.tags.length && !note && !labelOf(S.selLine)) { refuse(T); toast('先挑个标签或写句备注'); return; }
      return saveLine(dr.tags, note);
    }
    if (d.ldel != null) return saveLine([], '');
    if (d.lclose != null) return closeLineEditor();
    if (d.jump != null) {
      const li = +d.jump;
      const ln = $(`#mid .ln[data-li="${li}"]`);
      if (ln) { ln.scrollIntoView({ block: 'center', behavior: 'smooth' }); ln.animate([{ background: 'rgba(240,201,90,.32)' }, { background: 'rgba(240,201,90,0)' }], { duration: 1200, easing: 'ease-out' }); }
      openLine(li);
      return;
    }
    if (d.days) { S.days = +d.days; writeUrl(); $$('[data-days]').forEach((b) => b.classList.toggle('on', +b.dataset.days === S.days)); loadStats(); return; }
    if (d.statver) {
      const [kind, version] = d.statver.split('|');
      for (const k of FILTER_KEYS) S.f[k] = '';
      S.f.kind = kind; S.f.version = version; S.f.date = '';
      S.tab = 'calls'; writeUrl(); renderView(); loadList();
      if (!version) toast('「未标版本」不能单独筛选，已列出这个剧场类型的全部调用');
    }
  });
  app.addEventListener('input', (ev) => {
    const t = ev.target;
    if (t.id === 'q') { clearTimeout(qTimer); qTimer = setTimeout(() => { S.f.q = t.value.trim(); writeUrl(); loadList(); }, 280); return; }
    if (t.id === 'note') { S.lab.note = t.value; setSaveState('输入中…', 'dim'); clearTimeout(noteTimer); noteTimer = setTimeout(saveLabel, 900); return; }
    if (t.id === 'lnote') { if (S.ldraft) S.ldraft.note = t.value; }
  });
  app.addEventListener('change', (ev) => {
    const t = ev.target;
    if (t.dataset.f) return setFilter(t.dataset.f, t.value);
    if (t.id === 'date' && t.value) return setFilter('date', t.value > bjDate() ? bjDate() : t.value);
  });
  app.addEventListener('focusout', (ev) => { if (ev.target.id === 'note' && noteTimer) saveLabel(); });
  document.addEventListener('keydown', (ev) => {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const typing = ev.target.matches && ev.target.matches('input,textarea,select');
    if (ev.key === 'Escape') {
      if (typing) { ev.target.blur(); return; }
      if (S.selLine != null) closeLineEditor();
      return;
    }
    if (typing || S.tab !== 'calls') return;
    const k = ev.key.toLowerCase();
    if (k === 'j') { ev.preventDefault(); nav(1); }
    else if (k === 'k') { ev.preventDefault(); nav(-1); }
    else if (k === '1') setVerdict('good');
    else if (k === '2') setVerdict('bad');
    else if (k === '/') { ev.preventDefault(); const q = $('#q'); if (q) q.focus(); }
  });
  window.addEventListener('hashchange', () => {
    const id = location.hash.slice(1);
    if (/^[0-9a-f]{16}$/.test(id) && id !== S.sel) {
      if (S.tab !== 'calls') { S.tab = 'calls'; renderView(); loadList(); }
      select(id);
    }
  });
  window.addEventListener('beforeunload', () => { if (noteTimer) saveLabel(); });
  // 悬停提示
  document.addEventListener('mousemove', (ev) => {
    const tip = $('#tip');
    if (!tip) return;
    const t = ev.target.closest && ev.target.closest('[data-tip]');
    if (!t) { if (!tip.hidden) tip.hidden = true; return; }
    if (tip.hidden || tip.dataset.for !== t.dataset.tip) {
      tip.textContent = t.dataset.tip; tip.dataset.for = t.dataset.tip; tip.hidden = false;
      tip.classList.remove('pop'); void tip.offsetWidth; tip.classList.add('pop');
    }
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(8, Math.min(ev.clientX + 14, innerWidth - w - 10)) + 'px';
    tip.style.top = (ev.clientY + 18 + h > innerHeight ? ev.clientY - h - 12 : ev.clientY + 18) + 'px';
  });

  /* ───────── 刷新 ───────── */
  function refresh(quiet) {
    loadFacets();
    if (S.tab === 'stats') return loadStats();
    return loadList(quiet);
  }
  setInterval(() => { if (!document.hidden) refresh(true); }, REFRESH_MS);

  /* ───────── 启动 ───────── */
  readUrl();
  shell();
  renderSync();
  renderView();
  writeUrl();
  loadFacets();
  if (S.tab === 'stats') loadStats();
  else loadList(false).then(() => { if (S.sel) select(S.sel); });
})();
