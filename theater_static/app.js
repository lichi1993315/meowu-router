/* AI 调用监控台 · 方案 A（深色三栏工作台）：成本总览 / 小剧场 / 玩家对话 / 后台生成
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
  const KIND_NAME = { live: '双猫小剧场', recap: '今日汇报', guess: '猜猜是哪个词', writer: '编剧', polish: '台词润色', director: '演出导演', impression: '演后印象',
    cat_reply: '猫 · 快速回复', cat_act: '猫 · 接着的动作', resident: '居民聊天', station: '驿站领养',
    diary: '岛屿日记', episode: '情节记忆', reflection: '认知反思', cat_auto: '猫 · 自己行动', other: '其他' };
  const KIND_COL = { live: '#7ecbc6', recap: '#f0c95a', writer: '#b7a6ea', polish: '#f2a66c', director: '#8fb8ea', guess: '#f2a0b6', impression: '#a8d48a',
    cat_reply: '#7ecbc6', cat_act: '#8fb8ea', resident: '#f2a66c', station: '#f2a0b6',
    diary: '#e8c89a', episode: '#b7a6ea', reflection: '#9fd6a6', cat_auto: '#8fd3ea', other: '#877b65' };
  // 三个区域：各自的名字、强调色、列表里叫什么
  const AREAS = [
    { id: 'theater', name: '小剧场', noun: '小剧场调用', kindLbl: '剧场' },
    { id: 'chat', name: '玩家对话', noun: '玩家对话', kindLbl: '对象' },
    { id: 'background', name: '后台生成', noun: '后台生成调用', kindLbl: '类型' },
  ];
  const AREA_IDS = AREAS.map((a) => a.id);
  const areaOf = (id) => AREAS.find((a) => a.id === id) || AREAS[0];
  const AREA_TAGS = {
    chat: ['答非所问', '人设跑偏', '太长', '被玩家带偏', '称呼错', '重复', '格式泄漏', '不当内容'],
    background: ['编造事实', '漏了重要事', '人设跑偏', '流水账', '格式错误'],
  };
  // 玩家对话的硬伤：与后端 ai_kinds.flags_of 同一套规则，前端再落到具体片段上
  const FLAG_NAME = { leak: '格式泄漏', bracket: '括号动作', long: '超长', emoji: 'emoji', traditional: '繁体字', empty: '空回复', master: '叫了主人', missing_word: '缺必用词', actor_collision: '不在场撞名', sleep_talk: '说话打瞌睡', missing_punct: '缺句末标点' };
  const LENGTH_CAP = { cat_reply: 30, resident: 44, station: 30 };
  const SPOKEN_KEYS = ['line', 'talk', 'text', 'content', 'say', 'self_talk', '_raw', 'quickReplies', 'replies'];
  const MOOD_ZH = { happy: '开心', sad: '难过', angry: '生气', curious: '好奇', hello: '打招呼', shy: '害羞', calm: '平静', excited: '兴奋', tired: '困倦', proud: '得意', scared: '害怕', annoyed: '不耐烦', neutral: '平常', lonely: '寂寞', surprised: '吃惊', playful: '调皮', sleepy: '困了', grumpy: '闹脾气', love: '喜欢', worried: '担心' };
  const TOOL_ZH = { submit_island_diary_outline: '日记大纲', submit_island_diary_draft: '日记草稿', submit_island_diary_patch: '日记修订', submit_island_diary_title: '日记标题',
    save_daily_episode: '保存当日情节记忆', update_cognitive_fields: '更新认知字段', resident_chat: '居民回话', perform: '表演动作' };
  const FIELD_ZH = { events: '事件', text: '内容', title: '标题', evidence_ids: '证据', diary_text: '日记正文', today_summary: '今日小结', emotion: '情绪',
    player_highlights: '玩家高光', significant_events: '重大事件', period_summaries: '阶段小结', weeks: '周', months: '月', quarters: '季度',
    episode_markdown: '分节记忆', cat_social: '和别的猫', emotion_trajectory: '情绪变化', with_owner: '和主人', actions: '自己做的事',
    cat_theories: '猫的推论', behavioral_habits: '行为习惯', mid_term_goals: '中期目标', has_updates: '有更新', new_insight_count: '新洞见数',
    updates: '更新的字段', content: '内容', value_type: '类型', entities: '涉及', mood: '情绪', animation: '动画', self_talk: '心里话',
    line: '台词', topic: '话题', bond: '好感', bondWhy: '好感理由', quickReplies: '快捷回复', insights: '洞见', summary: '小结' };
  const FEATURE = new Set(['diary_text', 'title', 'today_summary', 'line', 'summary']);
  const DIARY_STEP = { outline: '大纲', draft: '草稿', patch: '修订', title: '标题' };
  const ROLE_NAME = { system: '系统', user: '用户', assistant: '助手', tool: '工具' };
  const TRACK_NAME = { cam: '镜头', bg: '背景', fx: '特效', transition: '转场', action: '动作', expression: '表情' };
  const DEFAULT_TAGS = ['人设跑偏', '台词生硬', '逻辑不通', '重复', '与梗概不符', '导演用错动作', '格式错误', '不当内容'];
  // 每场戏自己的那几节 prompt 默认展开，固定规则收起
  const SPEC = /角色|本场|梗概|台词|这只猫|今天的事实|故事骨架|关系|素材|话题|原对白/;
  const NAME_COLS = ['#aebcf2', '#8fd3ea', '#f0c95a', '#f2a66c', '#c9b9ee', '#9fd6a6', '#f2a0b6', '#e8c89a', '#7ecbc6'];
  const FILTER_KEYS = ['q', 'verdict', 'date', 'kind', 'version', 'client', 'user_id', 'dev', 'error', 'said', 'flag', 'keyword'];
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
  // 统一展示玩家真实昵称与精简 ID（优先显示昵称，同时保留 ID 以区分同名玩家）
  const userTagHTML = (name, id, prefix = '玩家 ') => (name ? `<b class="unm">${esc(name)}</b> <span class="mono dim">${esc(shortId(id))}</span>` : `${prefix}<span class="mono">${esc(shortId(id))}</span>`);
  const userNameOf = (uid) => (S.userName && S.f.user_id === uid ? S.userName : (S.call && S.call.user_id === uid && S.call.player_name) || ((S.items || []).find((x) => x.user_id === uid && x.player_name) || {}).player_name || '');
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
    chev: '<svg viewBox="0 0 20 20" width="12" height="12" aria-hidden="true"><path d="M7.5 4.5L13 10l-5.5 5.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    filter: '<svg viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M3.5 5h13M6 10h8M8.5 15h3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    link: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><path d="M8.5 11.5a3.5 3.5 0 0 0 5 0l2.5-2.5a3.5 3.5 0 0 0-5-5L10 5M11.5 8.5a3.5 3.5 0 0 0-5 0L4 11a3.5 3.5 0 0 0 5 5l1-1" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
    // 区域：幕布 / 对话气泡 / 夜里写的本子
    theater: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M3 4.5Q3 3 4.5 3h11Q17 3 17 4.5V6Q14.5 7.6 12 6Q10 7.6 8 6Q5.5 7.6 3 6Z" fill="currentColor"/><path d="M3 6.5c2.2.6 2.8 5 3.6 10.5H4.4Q3 17 3 15.6Z M17 6.5c-2.2.6-2.8 5-3.6 10.5h2.2Q17 17 17 15.6Z" fill="currentColor" opacity=".55"/><ellipse cx="10" cy="15.6" rx="2.6" ry="1" fill="currentColor" opacity=".55"/></svg>',
    chat: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M3 5.5A2.5 2.5 0 0 1 5.5 3h6A2.5 2.5 0 0 1 14 5.5v3A2.5 2.5 0 0 1 11.5 11H7.5L4.6 13.2c-.4.3-.9 0-.9-.4V10.6A2.5 2.5 0 0 1 3 8.5Z" fill="currentColor"/><path d="M15.5 7.2A2 2 0 0 1 17 9.1v3a2 2 0 0 1-1 1.7v1.9c0 .4-.5.7-.8.4L12.8 14H10a2 2 0 0 1-1.7-1" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" opacity=".6"/></svg>',
    background: '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><rect x="4" y="2.8" width="11.5" height="14.4" rx="2.6" fill="currentColor" opacity=".55"/><path d="M7 6.6h5.5M7 9.4h5.5M7 12.2h3.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M14.6 11.2a3.4 3.4 0 1 0 2.6 4.6a2.7 2.7 0 0 1-2.6-4.6Z" fill="currentColor"/></svg>',
    think: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><path d="M5 11a3.2 3.2 0 0 1 1.2-6.1A3.6 3.6 0 0 1 12.8 4a3 3 0 0 1 2.7 4.6A2.7 2.7 0 0 1 14 13.6H6.4A2.6 2.6 0 0 1 5 11Z" fill="currentColor"/><circle cx="6" cy="16" r="1.3" fill="currentColor"/><circle cx="3.6" cy="18" r=".8" fill="currentColor"/></svg>',
    say: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><path d="M3 6a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v4.5a3 3 0 0 1-3 3H9l-3.6 3c-.4.3-1 0-1-.5v-2.6A3 3 0 0 1 3 10.5Z" fill="currentColor"/></svg>',
    act: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><path d="M11.5 2.5L5 11h4.2L8 17.5 15 8.6h-4.3Z" fill="currentColor"/></svg>',
    swap: '<svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true"><path d="M4 7h11l-3-3M16 13H5l3 3" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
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

  // 玩家对话的空状态：猫和玩家各一个气泡；后台生成：夜里自己写的本子
  const chatArt = (id, cls = '') => `<svg class="stage-art ${cls}" viewBox="0 0 180 120" aria-hidden="true">
    <defs><radialGradient id="cg${id}" cx="50%" cy="60%" r="60%"><stop offset="0" stop-color="#7ecbc6" stop-opacity=".22"/><stop offset="1" stop-color="#7ecbc6" stop-opacity="0"/></radialGradient></defs>
    <rect x="6" y="6" width="168" height="108" rx="18" fill="#2a251e"/><rect x="6" y="6" width="168" height="108" rx="18" fill="url(#cg${id})"/>
    <path d="M34 30 L38 20 L45 27 L53 27 L60 20 L64 30" fill="#433c31"/>
    <rect x="26" y="27" width="84" height="38" rx="16" fill="#433c31"/><path d="M38 63 L32 76 L50 64Z" fill="#433c31"/>
    <circle cx="54" cy="46" r="4" fill="#f0c95a"/><circle cx="68" cy="46" r="4" fill="#f0c95a" opacity=".7"/><circle cx="82" cy="46" r="4" fill="#f0c95a" opacity=".4"/>
    <rect x="80" y="70" width="74" height="30" rx="14" fill="#7ecbc6" opacity=".85"/><path d="M140 98 L150 108 L132 99Z" fill="#7ecbc6" opacity=".85"/>
    <rect x="92" y="81" width="36" height="5" rx="2.5" fill="#1b3634" opacity=".6"/><rect x="132" y="81" width="12" height="5" rx="2.5" fill="#1b3634" opacity=".6"/>
  </svg>`;
  const bgArt = (id, cls = '') => `<svg class="stage-art ${cls}" viewBox="0 0 180 120" aria-hidden="true">
    <defs><radialGradient id="bg${id}" cx="72%" cy="28%" r="55%"><stop offset="0" stop-color="#b7a6ea" stop-opacity=".28"/><stop offset="1" stop-color="#b7a6ea" stop-opacity="0"/></radialGradient></defs>
    <rect x="6" y="6" width="168" height="108" rx="18" fill="#2a251e"/><rect x="6" y="6" width="168" height="108" rx="18" fill="url(#bg${id})"/>
    <path d="M136 22a13 13 0 1 0 11 19.5a10.5 10.5 0 0 1-11-19.5Z" fill="#b7a6ea"/>
    <circle cx="112" cy="26" r="1.6" fill="#f1e8d4" opacity=".6"/><circle cx="158" cy="56" r="1.3" fill="#f1e8d4" opacity=".5"/><circle cx="34" cy="24" r="1.4" fill="#f1e8d4" opacity=".4"/>
    <rect x="40" y="34" width="70" height="72" rx="10" fill="#433c31" transform="rotate(-6 75 70)"/>
    <rect x="46" y="38" width="64" height="66" rx="9" fill="#353027" transform="rotate(-6 78 71)"/>
    <g transform="rotate(-6 78 71)" stroke="#877b65" stroke-width="3" stroke-linecap="round"><path d="M56 54h42"/><path d="M56 66h42"/><path d="M56 78h28"/></g>
    <path d="M100 92 L118 64 L124 68 L106 96 L99 98Z" fill="#f0c95a"/>
  </svg>`;
  const emptyArt = (id, cls = '') => (S.area === 'chat' ? chatArt(id, cls) : S.area === 'background' ? bgArt(id, cls) : stageArt(id, cls));

  /* ───────── 状态 ───────── */
  const S = {
    tab: 'calls', area: 'theater',
    f: { q: '', verdict: '', date: bjDate(), kind: '', version: '', client: '', user_id: '', dev: '', error: '', flag: '', keyword: '' },
    facets: null, tags: DEFAULT_TAGS, areaCounts: {},
    items: [], total: 0, cost: 0, counts: {}, listLoaded: false, listTok: 0,
    // 玩家对话：玩家 → session 两级；openPl 是展开着的玩家，sesOf 由调用 id 找到所在 session
    groups: [], openPl: new Set(), enterPl: new Set(), sesOf: {}, gapMin: 15,
    psort: ['time', 'turns', 'calls', 'sessions', 'len'].includes(localStorage.getItem('theater.chat.sort')) ? localStorage.getItem('theater.chat.sort') : 'time',
    fopen: localStorage.getItem('theater.filters.open') === '1',
    sel: null, call: null, model: null, callTok: 0, callLoading: false, callError: null,
    lab: { verdict: '', tags: [], note: '', starred: false },
    selLine: null, ldraft: null,
    openSecs: {}, outMode: 'rd', openParams: false,
    stats: null, days: 7, statsTok: 0,
    c: { days: 30, dev: '0', range: '7', day: bjDate(), sum: null, kinds: null, players: null, anom: null, open: null, tl: null, tok: 0, loaded: false },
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
    p.set('area', S.area);
    for (const k of FILTER_KEYS) if (f[k]) p.set(k, f[k]);
    return p;
  };
  const tagsFor = (area) => (S.facets && S.facets.tags_by_area && S.facets.tags_by_area[area]) || AREA_TAGS[area] || DEFAULT_TAGS;
  const countOf = (v, over = {}) => {
    const p = listQuery(Object.assign({ verdict: v }, over));
    p.set('limit', '1');
    return api('list?' + p).then((r) => r.total);
  };

  /* ───────── 地址栏：筛选 + 选中的调用 ───────── */
  function readUrl() {
    const p = new URLSearchParams(location.search);
    const hashCall = /^[0-9a-f]{16}$/.test(location.hash.slice(1));
    S.tab = p.get('tab') === 'stats' ? 'stats' : p.get('tab') === 'cost' || (!p.has('tab') && !p.has('area') && !hashCall) ? 'cost' : 'calls';
    if (['7', '30', '90'].includes(p.get('cdays'))) S.c.days = +p.get('cdays');
    if (['0', '1', 'all'].includes(p.get('cdev'))) S.c.dev = p.get('cdev');
    if (['today', 'yesterday', '7', '30'].includes(p.get('crange'))) S.c.range = p.get('crange');
    if (/^\d{4}-\d{2}-\d{2}$/.test(p.get('cday') || '')) S.c.day = p.get('cday');
    S.area = AREA_IDS.includes(p.get('area')) ? p.get('area') : 'theater';
    S.tags = tagsFor(S.area);
    for (const k of FILTER_KEYS) S.f[k] = p.get(k) || '';
    S.f.date = p.has('date') ? (p.get('date') === 'all' ? '' : p.get('date')) : bjDate();
    S.days = Math.max(1, Math.min(90, +p.get('days') || 7));
    S.sel = /^[0-9a-f]{16}$/.test(location.hash.slice(1)) ? location.hash.slice(1) : null;
  }
  function writeUrl() {
    const p = new URLSearchParams();
    if (S.tab === 'stats') p.set('tab', 'stats');
    if (S.tab === 'cost') {
      p.set('tab', 'cost');
      if (S.c.days !== 30) p.set('cdays', S.c.days);
      if (S.c.dev !== '0') p.set('cdev', S.c.dev);
      if (S.c.range !== '7') p.set('crange', S.c.range);
      if (S.c.day !== bjDate()) p.set('cday', S.c.day);
      history.replaceState(null, '', location.pathname + '?' + p.toString());
      return;
    }
    p.set('area', S.area);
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
    document.title = 'AI 调用监控台';
    app.innerHTML = `<div class="A" id="A" data-area="${S.area}">
      <header class="A-top">
        <div class="A-logo"><span class="paw">✦</span>AI 调用监控台<small>喵呜岛 · LLM 调用审阅</small></div>
        <nav class="areas" id="areas">${AREAS.map((a) => `<button data-area="${a.id}" class="ar-${a.id}">${ICON[a.id]}<b>${a.name}</b><span class="n" data-acnt="${a.id}"></span></button>`).join('')}</nav>
        <nav class="tabs" id="tabs"><button data-tab="cost">成本</button><button data-tab="calls">调用</button><button data-tab="stats">统计</button></nav>
        <span class="sp"></span>
        <span class="sync" id="sync"></span>
        <button class="iconbtn" data-refresh title="立即刷新">${ICON.refresh}</button>
        <span class="who">打标人 <b>${esc(USER)}</b></span>
        <a class="logout" href="/theater/logout">退出</a>
      </header>
      <main id="view"></main></div>
      <div class="toasts" id="toasts"></div><div class="tip" id="tip" hidden></div>`;
  }
  function renderTabs() {
    $$('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === S.tab));
    $$('#areas button').forEach((b) => b.classList.toggle('on', b.dataset.area === S.area));
    const A = $('#A');
    if (A) { A.dataset.area = S.area; A.dataset.tab = S.tab; }
  }
  function renderAreaCounts() {
    $$('[data-acnt]').forEach((n) => {
      const v = S.areaCounts[n.dataset.acnt];
      const t = v == null ? '' : num(v);
      if (n.textContent !== t) { n.textContent = t; n.classList.remove('bump'); void n.offsetWidth; n.classList.add('bump'); }
    });
  }
  function renderSync() {
    const el = $('#sync');
    if (el) el.innerHTML = S.syncedAt ? `每 60 秒自动刷新 · <b>${bjTime(S.syncedAt)}</b> 更新` : '正在读取…';
  }
  function renderView() {
    renderTabs();
    const v = $('#view');
    if (S.tab === 'cost') {
      v.innerHTML = `<div class="A-stats fade"><section class="A-col"><div class="scroll" id="cost">${S.c.loaded ? costHTML() : loadingBlock('正在汇总成本…')}</div></section></div>`;
      return;
    }
    if (S.tab === 'stats') {
      v.innerHTML = `<div class="A-stats fade"><section class="A-col"><div class="scroll" id="stats">${S.stats ? statsHTML() : loadingBlock('正在汇总统计…')}</div></section></div>`;
      return;
    }
    v.innerHTML = `<div class="A-body fade">
      <section class="A-col A-left"><div class="A-filter" id="filters"></div><div class="A-count" id="count"></div><div class="scroll A-list" id="list"></div></section>
      <section class="A-col A-mid" id="midcol"><div class="scroll" id="mid"></div></section>
      <section class="A-col A-right"><div class="scroll" id="right"></div>
        <div class="keys"><span><kbd>J</kbd> <kbd>K</kbd> 下 / 上一条</span><span><kbd>1</kbd> 好　<kbd>2</kbd> 差</span>${S.area === 'theater' ? '<span><kbd>Esc</kbd> 取消选句</span>' : ''}<span><kbd>/</kbd> 搜索</span></div></section>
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
    const active = activeFilters(fc, dateTag);
    const top = `<div class="ftop"><label class="search">${ICON.search}<input id="q" type="search" autocomplete="off" placeholder="${S.area === 'chat' ? '搜玩家原话 / 回复 / 名字 / 玩家 id' : S.area === 'background' ? '搜标题 / 内容 / 玩家 id' : '搜玩家 id / 标题 / 台词 / 话题 / 素材'}" value="${esc(f.q)}"><kbd>/</kbd></label>
      <button class="ftoggle${S.fopen ? ' on' : ''}" data-ftoggle title="${S.fopen ? '收起筛选' : '展开筛选'}">${ICON.filter}筛选${active.length ? `<span class="n">${active.length}</span>` : ''}<span class="chev"></span></button></div>`;
    const pins = `${f.keyword ? `<div class="fuser kw pop">只看话题<b>「${esc(f.keyword)}」</b><span class="sp"></span><button data-clearkw title="取消这个筛选">✕</button></div>` : ''}
      ${f.user_id ? `<div class="fuser pop">只看玩家 ${userTagHTML(userNameOf(f.user_id), f.user_id, '')}<button data-clearuser title="取消这个筛选">✕</button></div>` : ''}`;
    if (!S.fopen) {
      const vName = { '': '全部', todo: '待打标', good: '好', bad: '差', starred: '★黄金' }[f.verdict] || '全部';
      const vKey = { '': 'all', todo: 'todo', good: 'good', bad: 'bad', starred: 'starred' }[f.verdict] || 'all';
      el.innerHTML = `${top}
        <button class="fsum" data-ftoggle title="展开筛选"><b>${esc(f.date ? dateTag || f.date : '全部日期')}</b><span class="sepd">·</span><span>${vName} <span class="mono" data-cnt="${vKey}">${S.counts[vKey] ?? ''}</span></span>${active.filter((a) => a.key !== 'date' && a.key !== 'verdict').map((a) => `<span class="sepd">·</span><span class="fchip">${esc(a.text)}</span>`).join('')}</button>
        ${pins}`;
      return;
    }
    el.innerHTML = `${top}
      <div class="seg-switch" id="vseg">${[['', '全部', 'all'], ['todo', '待打标', 'todo'], ['good', '好', 'good'], ['bad', '差', 'bad'], ['starred', '★黄金', 'starred']].map(([k, t, c]) => `<button data-fv="${k}" class="${f.verdict === k ? 'on' : ''}">${t}<span class="n" data-cnt="${c}">${S.counts[c] ?? ''}</span></button>`).join('')}</div>
      <div class="datebar${f.date ? '' : ' all'}">
        <span class="lbl">日期</span>
        <button class="dnav" data-dshift="-1" title="前一天"${f.date ? '' : ' aria-disabled="true"'}>‹</button>
        <label class="dpick">${f.date ? `<input type="date" id="date" value="${esc(f.date)}" max="${today}"><em>${dateTag}</em>` : '<span class="alld">全部日期</span>'}</label>
        <button class="dnav" data-dshift="1" title="后一天"${!f.date || f.date >= today ? ' aria-disabled="true"' : ''}>›</button>
        <button class="chipbtn${f.date ? '' : ' on'}" data-dall>${f.date ? '全部日期' : '回到今天'}</button>
      </div>
      <div class="fgrid">
        ${selHTML(areaOf(S.area).kindLbl, 'kind', [['', '全部']].concat(fc.kinds.map((k) => [k.id, k.name])))}
        ${selHTML('版本', 'version', [['', '全部']].concat(fc.versions.filter(Boolean).map((v) => [v, v])))}
        ${selHTML('客户端', 'client', [['', '全部']].concat(fc.clients.map((c) => [c, prettyClient(c)])), 'span2')}
      </div>
      <div class="frow">
        <div class="seg-switch">${[['', '正式 + 开发'], ['0', '正式版'], ['1', '开发版']].map(([k, t]) => `<button data-fd="${k}" class="${f.dev === k ? 'on' : ''}">${t}</button>`).join('')}</div>
        <button class="toggle${f.error === '1' ? ' on' : ''}" data-ferr><span class="tk"></span>只看出错</button>
        ${S.area === 'chat' ? `<button class="toggle${f.said === '1' ? ' on' : ''}" data-fsaid data-tip="去掉居民开口没人接、猫自己动作这类玩家一句话都没说的"><span class="tk"></span>只看玩家说过话的</button>` : ''}
      </div>
      ${(S.area === 'chat' || S.area === 'theater') ? hurtBarHTML() : ''}
      ${S.area === 'background' ? sampleNoteHTML('fsample') : ''}
      ${pins}`;
  }
  // 收起时摘要里要提到的筛选（不含搜索框、玩家、话题：那三个另有显示）
  function activeFilters(fc, dateTag) {
    const f = S.f, out = [];
    if (f.date && f.date !== bjDate()) out.push({ key: 'date', text: dateTag || f.date });
    if (!f.date) out.push({ key: 'date', text: '全部日期' });
    if (f.verdict) out.push({ key: 'verdict', text: f.verdict });
    if (f.kind) out.push({ key: 'kind', text: ((fc.kinds || []).find((k) => k.id === f.kind) || {}).name || kindName(f.kind) });
    if (f.version) out.push({ key: 'version', text: '版本 ' + f.version });
    if (f.client) out.push({ key: 'client', text: prettyClient(f.client) });
    if (f.dev) out.push({ key: 'dev', text: f.dev === '1' ? '开发版' : '正式版' });
    if (f.error === '1') out.push({ key: 'error', text: '只看出错' });
    if (f.said === '1' && S.area === 'chat') out.push({ key: 'said', text: '只看玩家说过话的' });
    if (f.flag) out.push({ key: 'flag', text: f.flag === 'any' ? '有硬伤' : FLAG_NAME[f.flag] || f.flag });
    return out;
  }
  // 玩家对话：硬伤筛选（不限 / 任意硬伤 / 各项）
  function hurtBarHTML() {
    const f = S.f.flag;
    const flags = (S.facets && S.facets.flags) || Object.entries(FLAG_NAME).map(([id, name]) => ({ id, name }));
    return `<div class="hurtbar"><span class="lbl">硬伤</span>
      <button data-fflag="" class="${f ? '' : 'on'}">不限</button>
      <button data-fflag="any" class="any${f === 'any' ? ' on' : ''}">有硬伤<span class="n" data-cnt="hurt">${S.counts.hurt ?? ''}</span></button>
      ${flags.map((x) => `<button data-fflag="${esc(x.id)}" class="${f === x.id ? 'on' : ''}">${esc(x.name)}</button>`).join('')}</div>`;
  }
  const samplePct = () => {
    const p = S.facets && S.facets.background_percent;
    return p == null ? null : +p;
  };
  function sampleNoteHTML(cls = '') {
    const p = samplePct();
    if (p == null) return '';
    return `<div class="sample ${cls}"><span class="dial" style="--p:${Math.min(100, p)}"></span><span>${p >= 100 ? '后台调用<b>全部保留</b>（本机预览）' : `后台调用只抽样保留 <b>${p}%</b>，数量和成本都是抽样后的`}</span></div>`;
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
    if (!S.listLoaded) { el.innerHTML = '<span>读取中…</span>'; return; }
    if (S.area === 'chat') {
      const ses = S.groups.reduce((a, p) => a + p.sessions.length, 0);
      const allOpen = S.groups.length && S.groups.every((p) => S.openPl.has(p.user_id));
      el.innerHTML = `<span data-tip="一次启动游戏算一段；中间停了 ${S.gapMin} 分钟以上再切开"><b>${num(S.groups.length)}</b> 位玩家 · <b>${num(ses)}</b> 段对话 ·<b>${num(S.total)}</b> 次调用 · <b>${yen(S.cost)}</b></span>${S.groups.length > 1 ? `<button class="linkbtn" data-plall="${allOpen ? '0' : '1'}">${allOpen ? '全部收起' : '全部展开'}</button>` : ''}
        <div class="psort"><span class="lbl">排序</span>${PSORT.map(([k, t]) => `<button data-psort="${k}" class="${S.psort === k ? 'on' : ''}">${t}${S.psort === k && k !== 'time' ? ' ↓' : ''}</button>`).join('')}</div>`;
      return;
    }
    el.innerHTML = `<span><b>${num(S.total)}</b> 次调用 · 合计 <b>${yen(S.cost)}</b></span><span>按时间 ↓</span>`;
  }
  /* 玩家对话：玩家一行，展开后是这位玩家的一段段对话（session） */
  const bjHM = (iso) => { const p = bjParts(iso); return p ? `${p.h}:${p.mi}` : '—'; };
  function spanText(s) {
    const a = bjParts(s.start), b = bjParts(s.end);
    if (!a || !b) return '—';
    const mins = Math.round((Date.parse(s.end) - Date.parse(s.start)) / 60000);
    const day = `${a.mo}-${a.d}`;
    const range = s.start === s.end ? `${day} ${a.h}:${a.mi}` : `${day} ${a.h}:${a.mi}–${a.d !== b.d ? b.mo + '-' + b.d + ' ' : ''}${b.h}:${b.mi}`;
    return `${range}<small>${s.start === s.end ? '一次' : mins < 1 ? '不到 1 分钟' : mins >= 60 ? (mins / 60).toFixed(1) + ' 小时' : mins + ' 分钟'}</small>`;
  }
  const countPills = (x) => `${x.todo ? `<span class="pill pending">待打标 ${x.todo}</span>` : ''}${x.bad ? `<span class="pill bad">差 ${x.bad}</span>` : ''}${!x.todo && !x.bad && x.good ? `<span class="pill good">好 ${x.good}</span>` : ''}`;
  function sessionHTML(p, s) {
    const on = S.sel && S.sesOf[S.sel] === s.id;
    const said = s.first ? `<span class="q1">「${esc(s.first)}」</span>${s.last ? `<span class="dots">…</span><span class="q1">「${esc(s.last)}」</span>` : ''}` : '<span class="open">没有玩家原话</span>';
    return `<article class="ses${on ? ' on' : ''}${s.hurt ? ' hurt' : ''}" data-ses="${esc(s.id)}" data-sesu="${esc(p.user_id)}">
      <div class="t"><span class="tm">${spanText(s)}</span><span class="sp"></span>${s.errors ? '<span class="tagerr">出错</span>' : ''}${s.dev ? '<span class="tagdev">开发版</span>' : ''}${countPills(s)}</div>
      <div class="spk">${s.speakers.slice(0, 4).map((n) => `<span class="sp1">${face(n, (s.looks || {})[n], 18)}${esc(n)}</span>`).join('')}${s.speakers.length > 4 ? `<span class="dim">等 ${s.speakers.length} 位</span>` : ''}</div>
      <div class="said">${said}</div>
      <div class="s"><span>${s.turns} 句玩家话 · ${s.n < s.calls ? `命中 ${s.n} / 共 ${s.calls}` : s.calls} 次调用${s.missed ? ` · 开场没接上 ${s.missed}` : ''}</span>${s.hurt ? `<span class="hurtn">硬伤 ${s.hurt}</span>` : ''}<span class="sp"></span><b class="nowrap">${yen(s.cost_cny)}</b></div>
    </article>`;
  }
  // 玩家在这些段里一共回了几句（一句话只算一次）：没回过的标红
  const plTurnCount = (p) => p.sessions.reduce((a, s) => a + (s.turns || 0), 0);
  const plTurns = (p) => { const n = plTurnCount(p); return `<b class="pltn${n ? '' : ' zero'}">${n ? `回 ${n} 句` : '没回'}</b>`; };
  function playerHTML(p) {
    const open = S.openPl.has(p.user_id);
    const nm = p.player_name || '';
    return `<div class="pl${open ? ' open' : ''}">
      <div class="plh" data-pl="${esc(p.user_id)}">
        <span class="av me">${esc(avatarChar(nm || '?'))}</span>
        <span class="pln" data-tip="${esc(p.user_id)}"><b class="ell">${esc(nm || '未知玩家')}</b><span class="dim ell">${p.sessions.length} 段 · ${p.n} 次${S.psort === 'len' ? ` · 每段 ${fmt1(perSes(p))}` : ''}</span></span>
        <span class="sp"></span>
        ${p.cast && p.cast.faces.length ? `<button class="ch-cast${S.gal && S.gal.uid === p.user_id ? ' on' : ''}" data-gal="${esc(p.user_id)}" data-tip="看 ${esc(nm || '这位玩家')} 的角色">${p.cast.faces.slice(0, 4).map((f) => face(f.name, f, 22)).join('')}${p.cast.faces.length > 4 ? `<small>+${p.cast.faces.length - 4}</small>` : ''}${p.cast.miss ? `<b data-tip="自己生成了、但一次没聊过">${p.cast.miss}</b>` : ''}</button>` : ''}
        <span class="plc">${plTurns(p)}</span>
        ${p.todo ? `<span class="pill pending">${p.todo}</span>` : p.bad ? `<span class="pill bad">差 ${p.bad}</span>` : ''}
        ${S.f.user_id === p.user_id ? '' : `<button class="plonly" data-onlyuser="${esc(p.user_id)}" data-tip="只看这位玩家（所有日期）">只看</button>`}
        <span class="chev"></span>
      </div>
      ${open ? `<div class="pls${S.enterPl.has(p.user_id) ? ' enter' : ''}">${p.sessions.map((s) => sessionHTML(p, s)).join('')}</div>` : ''}
    </div>`;
  }
  function chatListHTML() {
    return S.groups.map(playerHTML).join('') +
      (S.total > S.items.length ? `<div class="more">只汇总了最近 ${num(S.items.length)} 次调用（共 ${num(S.total)} 次），缩小筛选看更早的</div>` : '');
  }
  // 把两级分组摊平成 J / K 的浏览顺序：玩家从新到旧，session 从新到旧，session 里按时间
  const PSORT = [['time', '最近'], ['turns', '回复'], ['calls', '次数'], ['sessions', '段数'], ['len', '每段长度']];
  const perSes = (p) => p.n / Math.max(1, p.sessions.length);
  function sortGroups() {
    const by = { turns: plTurnCount, calls: (p) => p.n, sessions: (p) => p.sessions.length, len: perSes }[S.psort];
    S.groups.sort((a, b) => (by ? by(b) - by(a) : 0) || (a.last < b.last ? 1 : a.last > b.last ? -1 : 0));
  }
  function setGroups(res) {
    S.groups = res.players || [];
    S.gapMin = res.gap_minutes || 15;
    sortGroups();
    buildItems();
    if (S.f.user_id || S.groups.length === 1) S.groups.forEach((p) => S.openPl.add(p.user_id));
  }
  function buildItems() {
    S.sesOf = {};
    const items = [];
    for (const p of S.groups) for (const s of p.sessions) s.ids.forEach((id, i) => {
      S.sesOf[id] = s.id;
      items.push({ id, area: 'chat', user_id: p.user_id, player_name: p.player_name, verdict: s.verdicts[i] || '', ses: s, pl: p });
    });
    S.items = items;
  }
  function setChatVerdict(id, v) {
    const it = S.items.find((x) => x.id === id);
    if (!it || it.verdict === v) return;
    const bump = (o, key, d) => { if (key) o[key] = (o[key] || 0) + d; };
    const keyOf = (x) => (x === 'good' ? 'good' : x === 'bad' ? 'bad' : 'todo');
    for (const o of [it.ses, it.pl]) { bump(o, keyOf(it.verdict), -1); bump(o, keyOf(v), 1); }
    it.ses.verdicts[it.ses.ids.indexOf(id)] = v;
    it.verdict = v;
    renderList();
  }
  function selectSession(sid) {
    const it = S.items.filter((x) => x.ses.id === sid);
    if (!it.length) return;
    if (it.some((x) => x.id === S.sel)) { if (S.gal) { S.gal = null; renderList(); renderDetail(true); } return; }
    select((it.find((x) => !x.verdict) || it[0]).id, { scroll: false });
  }
  const pillHTML = (v) => `<span class="pill ${v || 'pending'}">${v === 'good' ? '好' : v === 'bad' ? '差' : '待打标'}</span>`;
  const flagChips = (flags, cls = '') => (flags || []).map((f) => `<span class="flagc ${cls}" data-flag="${esc(f)}">${esc(FLAG_NAME[f] || f)}</span>`).join('');
  // 小剧场的话题与素材：话题可点，按 keyword 筛选
  function topicHTML(it, big) {
    const kw = it.keyword || '';
    const words = (it.words || []).filter((w) => w && w !== kw);
    if (!kw && !words.length) return '';
    const lbl = it.kind === 'guess' ? '谜底' : '话题';
    const kwBtn = kw ? `<button class="kwchip" data-fkw="${esc(kw)}" data-tip="${esc(S.f.keyword === kw ? '已在只看这个' + lbl : '只看「' + kw + '」这个' + lbl)}"><i>${lbl}</i>${esc(kw)}</button>` : '';
    const ws = words.length ? `<span class="words"><i>必须用上</i>${words.map((w) => `<span>${esc(w)}</span>`).join('')}</span>` : '';
    return `<div class="topic${big ? ' big' : ''}">${kwBtn}${ws}</div>`;
  }
  // 后台生成的卡片：从被截断的输出 JSON 里摘出第一句人能读的话
  function bgSummary(it) {
    const s = String(it.snippet || it.reply_text || '');
    const m = s.match(/"(?:title|diary_text|today_summary|text|content|cat_theories|summary|behavioral_habits|mid_term_goals)"\s*:\s*"((?:[^"\\]|\\.)*)/);
    if (m) { try { return JSON.parse('"' + m[1].replace(/\\$/, '') + '"'); } catch (e) { return m[1]; } }
    return /^[[{]/.test(s.trim()) ? '' : s;
  }
  const diaryStep = (version) => { const m = String(version || '').match(/^v\d+:([\w-]+):(\w+)$/); return m ? `${DIARY_STEP[m[2]] || m[2]} · ${m[1] === 'en' ? '英文' : m[1] === 'zh-CN' ? '中文' : m[1]}` : ''; };
  function cardHTML(it, fresh) {
    if (it.area === 'chat') return chatCardHTML(it, fresh);
    if (it.area === 'background') return bgCardHTML(it, fresh);
    const v = it.verdict || '';
    return `<article class="card${it.id === S.sel ? ' on' : ''}${fresh ? ' pop' : ''}" data-id="${it.id}" style="--kc:${kindCol(it.kind)}">
      <div class="t"><b>${titleHTML(it.title)}</b>${it.error ? `<span class="tagerr" title="${esc(it.error)}">出错</span>` : ''}${it.dev ? '<span class="tagdev">开发版</span>' : ''}${pillHTML(v)}</div>
      ${topicHTML(it)}
      ${it.snippet ? `<div class="q ell">「${esc(it.snippet)}」</div>` : ''}
      <div class="m ell"><span class="kd"><i></i>${esc(kindName(it.kind))}</span><span class="sepd">·</span><span class="mono">${esc(verLabel(it.version))}</span><span class="sepd">·</span>${userTagHTML(it.player_name, it.user_id)}</div>
      <div class="s"><span class="nowrap">提交（北京时间）${bjShort(it.at)}</span><span class="sp"></span><b class="nowrap">${secs(it.duration_ms)}</b><b class="nowrap">${yen(it.cost_cny)}</b></div>
    </article>`;
  }
  // 玩家对话：玩家原话是主信息，回复降一级；有硬伤的卡片左缘带印泥红
  function chatCardHTML(it, fresh) {
    const v = it.verdict || '';
    const flags = it.flags || [];
    const said = it.player_text
      ? `<span class="pn">${esc(it.player_name || '玩家')}</span><span class="colon">：</span>${esc(it.player_text)}`
      : `<span class="open">${it.kind === 'resident' ? (it.player_name ? `向 <span class="pn">${esc(it.player_name)}</span> 主动开口` : '居民主动开口') : '没有玩家原话'}</span>`;
    const reply = String(it.reply_text || '').replace(/\n+/g, '　');
    return `<article class="card chat${flags.length ? ' hurt' : ''}${it.id === S.sel ? ' on' : ''}${fresh ? ' pop' : ''}" data-id="${it.id}" style="--kc:${kindCol(it.kind)}">
      <div class="t"><span class="who"><span class="av">${esc(speakerChar(it))}</span><b class="ell">${esc(it.speaker || it.title || '—')}</b></span><span class="kd"><i></i>${esc(kindName(it.kind))}</span><span class="sp"></span>${it.error ? `<span class="tagerr" title="${esc(it.error)}">出错</span>` : ''}${it.dev ? '<span class="tagdev">开发版</span>' : ''}${pillHTML(v)}</div>
      <div class="said">${said}</div>
      <div class="rep">${reply ? esc(reply) : '<i class="dim">（没有回复）</i>'}</div>
      ${flags.length ? `<div class="flags">${flagChips(flags)}</div>` : ''}
      <div class="s"><span class="nowrap">提交（北京时间）${bjShort(it.at)}</span><span class="sp"></span><b class="nowrap">${secs(it.duration_ms)}</b><b class="nowrap">${yen(it.cost_cny)}</b></div>
    </article>`;
  }
  function bgCardHTML(it, fresh) {
    const v = it.verdict || '';
    const sum = bgSummary(it);
    const step = it.kind === 'diary' ? diaryStep(it.version) : '';
    const who = it.speaker && it.speaker !== it.title ? it.speaker : '';
    return `<article class="card bg${it.id === S.sel ? ' on' : ''}${fresh ? ' pop' : ''}" data-id="${it.id}" style="--kc:${kindCol(it.kind)}">
      <div class="t"><span class="kd big"><i></i>${esc(kindName(it.kind))}</span>${step ? `<span class="step">${esc(step)}</span>` : ''}<b class="ell bgt">${esc(it.kind === 'diary' ? '' : it.title || '')}${who ? ' · ' + esc(who) : ''}</b>${it.error ? `<span class="tagerr" title="${esc(it.error)}">出错</span>` : ''}${it.dev ? '<span class="tagdev">开发版</span>' : ''}${pillHTML(v)}</div>
      <div class="q2">${sum ? esc(sum) : `<i class="dim">${it.error ? esc(it.error) : '列表只存了输出的开头，没截到正文，点开看全文'}</i>`}</div>
      <div class="m ell"><span class="mono">${esc(verLabel(it.version))}</span><span class="sepd">·</span>${userTagHTML(it.player_name, it.user_id)}</div>
      <div class="s"><span class="nowrap">提交（北京时间）${bjShort(it.at)}</span><span class="sp"></span><b class="nowrap">${secs(it.duration_ms)}</b><b class="nowrap">${yen(it.cost_cny)}</b></div>
    </article>`;
  }
  const speakerChar = (c) => (c.kind === 'station' ? '驿' : avatarChar(c.speaker || c.title));
  const themFace = (call, x) => (x.kind !== 'station' && call.looks && call.looks[x.speaker] ? face(x.speaker, call.looks[x.speaker], 22) : `<span class="av">${esc(speakerChar(x))}</span>`);
  const avatarChar = (n) => { const t = String(n || '?').trim(); return t ? Array.from(t)[0].toUpperCase() : '?'; };
  /* ───────── 角色形象（catgen_chars.py）：居民是谁生成的、长什么样 ───────── */
  const LOOK_SRC = { own: '自己生成', borrow: '别人生成', cat: '猫', unknown: '无生成记录' };
  const lookText = (l) => (!l ? '' : l.src === 'borrow' ? (l.by_name ? `${l.by_name} 生成` : l.makers ? `${l.makers} 位玩家生成过同名角色` : '别人生成')
    : l.src === 'own' && l.failed ? '自己生成（失败）' : l.src === 'cat' && l.breed ? `猫 · ${l.breed}` : LOOK_SRC[l.src] || '');
  function face(name, l, size, cls = '') {
    const pic = l && l.thumb;
    return `<span class="ch-face${pic ? ' pic' : ''}${cls ? ' ' + cls : ''}" style="--sz:${size}px" title="${esc(name + (l ? ' · ' + lookText(l) : ''))}">${pic ? `<img src="${esc(l.thumb)}" alt="" loading="lazy">` : esc(avatarChar(name))}${l ? `<i class="ch-dot ${esc(l.src)}"></i>` : ''}</span>`;
  }
  const lookTag = (l) => (l ? `<span class="ch-src ${esc(l.src)}">${esc(lookText(l))}</span>` : '');
  function renderList(fresh) {
    const el = $('#list');
    if (!el) return;
    renderCount();
    if (!S.listLoaded) { el.innerHTML = Array.from({ length: 6 }, () => '<div class="card ghost"><i></i><i></i><i></i></div>').join(''); return; }
    if (!S.items.length) {
      const narrowed = FILTER_KEYS.some((k) => k !== 'date' && S.f[k]);
      el.innerHTML = `<div class="list-empty pop">${emptyArt('l', 'sm')}
        <b>${S.f.date ? (S.f.date === bjDate() ? '今天' : S.f.date) + '还没有' : '还没有'}${narrowed ? '符合筛选的' : ''}${areaOf(S.area).noun}</b>
        <p>${narrowed ? '放宽筛选，或者换一天看看。' : S.area === 'chat' ? '玩家一和猫、居民说话，一分钟内就会出现在这里。' : S.area === 'background' ? '后台生成只抽样保留，稍等一会儿或换一天看看。' : '玩家一演小剧场，一分钟内就会出现在这里。'}</p>
        <div class="row">${S.f.date ? '<button class="btn" data-dshift="-1">看前一天</button><button class="btn" data-dall>看全部日期</button>' : ''}${narrowed ? '<button class="btn pri" data-fclear>清除筛选</button>' : ''}</div></div>`;
      return;
    }
    const top = el.scrollTop;
    // only a player just opened unfolds; the rest are drawn again as they were (no animation on every redraw)
    if (S.area === 'chat') { el.innerHTML = chatListHTML(); S.enterPl.clear(); el.scrollTop = top; return; }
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
      const area = S.area;
      const [res, all, todo, good, bad, hurt] = await Promise.all([api((area === 'chat' ? 'sessions?' : 'list?') + q), countOf(''), countOf('todo'), countOf('good'), countOf('bad'),
        area === 'chat' ? countOf(S.f.verdict, { flag: 'any' }) : Promise.resolve(null)]);
      if (tok !== S.listTok || area !== S.area) return;
      const before = new Set(S.items.map((i) => i.id));
      if (area === 'chat') setGroups(res); else S.items = res.items;
      const fresh = quiet && S.listLoaded ? new Set(S.items.filter((i) => !before.has(i.id)).map((i) => i.id)) : null;
      S.total = res.total; S.cost = res.cost_cny; S.listLoaded = true;
      S.counts = { all, todo, good, bad, hurt };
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
      const area = S.area;
      const fc = await api('facets?area=' + area);
      if (area !== S.area) return;
      S.facets = fc;
      S.tags = tagsFor(area);
      (fc.areas || []).forEach((a) => { S.areaCounts[a.id] = a.count; });
      renderAreaCounts();
      const tg = $('#tags');
      if (tg && S.call && S.call.area === area) tg.innerHTML = tagBtns(S.lab.tags, 'data-tag');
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
      topic: c.keyword || (prompt.match(/话题[：:]\s*「(.+?)」/) || [])[1] || '',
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
    if (c.area === 'background') return `<div class="rd">${docVal(o, '', 0)}</div>`;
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
    if (c.output == null && c.output_raw && !c.error && c.area && c.area !== 'theater') {
      // 快速回复这类调用本来就输出纯文本，不是解析失败
      return `<div class="rd"><h6>纯文本输出</h6><p>${esc(c.output_raw)}</p></div>`;
    }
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
    const kw = c.keyword ? c : Object.assign({}, c, { keyword: m.topic });
    return `<div class="A-head">
      <div class="k"><span class="kd" style="--kc:${kindCol(c.kind)}"><i></i>${esc(c.kind_name || kindName(c.kind))}</span>
        ${c.dev ? '<span class="tagdev">开发版</span>' : '<span class="tagprod">正式版</span>'}
        ${m.skeleton ? `<span class="dim">故事骨架 ${esc(m.skeleton)}</span>` : ''}
        <span class="sp"></span><button class="linkbtn" data-copylink>${ICON.link}复制链接</button></div>
      <h1>${titleHTML(c.title)}</h1>
      ${topicHTML(kw, true)}
      ${cast ? `<div class="cast">${cast}</div>` : ''}
      ${siblingsHTML(c)}
      ${metaHTML(c)}</div>`;
  }
  function metaHTML(c, cls = '') {
    const effort = c.request && (c.request.reasoning_effort || (isObj(c.request.extra_body) && c.request.extra_body.reasoning_effort));
    return `
      <div class="meta ${cls}">
        <div><label>提交时间（北京）</label><span>${bj(c.at)}</span></div>
        <div><label>耗时</label><span>${secs(c.duration_ms)}</span></div>
        <div><label>成本</label><span class="${c.cost_cny == null ? 'dim' : ''}">${yen(c.cost_cny)}</span></div>
        <div><label>token　输入 / 缓存 / 输出</label><span class="mono">${num(c.input_tokens)} <i>/</i> ${num(c.cached_tokens)} <i>/</i> ${num(c.output_tokens)}</span></div>
        <div><label>玩家</label><span class="idline">${c.player_name ? `<b class="unm">${esc(c.player_name)}</b>` : ''}<button class="idbtn mono" data-copy="${esc(c.user_id)}" title="${esc(c.user_id)}（点击复制）">${esc(shortId(c.user_id))}${ICON.copy}</button>${S.f.user_id === c.user_id ? '' : `<button class="linkbtn" data-onlyuser="${esc(c.user_id)}">只看这位</button>`}</span></div>
        <div><label>客户端</label><span title="${esc(c.client)}">${esc(prettyClient(c.client))}${c.platform ? `<i class="dim"> · ${esc(c.platform)}</i>` : ''}</span></div>
        <div><label>模型</label><span class="mono">${esc(c.model || '—')}${effort ? `<i class="dim"> · ${esc(effort)}</i>` : ''}</span></div>
        <div><label>prompt 版本</label><span><span class="vc" title="${esc(c.prompt_key || '没有 prompt_cache_key')}"><span class="mono">${esc(verLabel(c.version))}</span></span></span></div>
        <div><label>结果</label><span class="${c.error ? 'bad' : c.status === 200 ? 'ok' : ''}">${c.status != null ? 'HTTP ' + esc(c.status) : '无响应'}${c.finish ? ' · ' + esc(c.finish) : ''}</span></div>
        ${c.session_id || c.request_id ? `<div class="wide"><label>会话 / 请求 id</label><span class="mono dim small">${c.session_id ? `<button class="idbtn" data-copy="${esc(c.session_id)}">${esc(c.session_id)}</button>` : '—'} <i>/</i> ${c.request_id ? `<button class="idbtn" data-copy="${esc(c.request_id)}">${esc(c.request_id)}</button>` : '—'}</span></div>` : ''}
      </div>`;
  }
  function errHTML(c) {
    if (!c.error) return '';
    const kind = c.status && c.status !== 200 ? '请求失败' : /截断/.test(c.error) ? '输出被截断' : /响应/.test(c.error) ? '没有收到响应' : '输出无法解析';
    return `<div class="errbar pop"><span class="ic">!</span><div><b>${kind}${c.status ? ' · HTTP ' + esc(c.status) : ''}${c.duration_ms != null ? ' · ' + secs(c.duration_ms) : ''}</b><p>${esc(c.error)}</p></div></div>`;
  }
  function midHTML(c, m, fresh) {
    if (c.area === 'chat') return `<div class="mid-in chatv${fresh ? ' fade' : ''}">${chatHeadHTML(c)}${castBarHTML(c)}${errHTML(c)}${convoSection(c, m)}${secTitle('调用信息', '', '')}<div class="metawrap">${metaHTML(c)}</div>${promptSection(c)}${outputSection(c, m)}${paramsSection(c)}</div>`;
    if (c.area === 'background') return `<div class="mid-in bgv${fresh ? ' fade' : ''}">${bgHeadHTML(c)}${errHTML(c)}${docSection(c)}${secTitle('调用信息', '', '')}<div class="metawrap">${metaHTML(c)}</div>${promptSection(c)}${outputSection(c, m)}${paramsSection(c)}</div>`;
    return `<div class="mid-in${fresh ? ' fade' : ''}">${headHTML(c, m)}${errHTML(c)}${scriptSection(c, m)}${c.kind === 'polish' ? diffSection(c, m) : ''}${scoreSection(c, m)}${promptSection(c)}${outputSection(c, m)}${paramsSection(c)}</div>`;
  }
  /* ───────── 玩家对话：对话串 + 当前这一轮 ───────── */
  const FLAG_RE = {
    leak: /<\/?[a-z_]+[^<>]*>|tool_call|```|\{\s*"/g,
    bracket: /[（(][^（()）]{1,20}[）)]/g,
    emoji: /[\u{1F300}-\u{1FAFF}☀-➿⭐⭕]/gu,
    traditional: /[們這個說話裡嗎麼類貓書讓愛聽還對東開關]/g,
    master: /主人/g,
  };
  const FLAG_DESC = {
    leak: '漏出了标签、代码块或未替换的 @@PF_ 占位符', bracket: '台词里用括号写了舞台动作，如（小声）', long: '超过单句字数上限（客户端可能拒稿）',
    emoji: '出现了 emoji', traditional: '混进了繁体字', empty: '存在空台词或双猫不足两人说话', master: '居民或驿站的猫把玩家叫成了「主人」',
    missing_word: '台词漏掉了必用话题词或素材词（Unity 客户端 Validate 会拒稿退回剧本库）',
    actor_collision: '「不在场角色」槽位抽到了台上演出的本猫（自己甩锅给自己）',
    sleep_talk: '正在开口说台词的角色动作被排成了打瞌睡或睡觉',
    missing_punct: '台词末尾缺少句末标点',
  };
  const visLen = (t) => {
    const s = String(t).replace(new RegExp(FLAG_RE.leak.source, 'g'), '').trim();
    return /[㐀-鿿]/.test(s) ? Array.from(s).length : (s.match(/[A-Za-z0-9']+/g) || []).length;
  };
  // 与后端同一套规则，落到单个片段上：哪几项、命中的字在哪
  function pieceCheck(kind, text) {
    const ranges = [], ids = new Set();
    for (const [id, re] of Object.entries(FLAG_RE)) {
      if (id === 'master' && kind !== 'resident' && kind !== 'station') continue;
      for (const mm of String(text).matchAll(new RegExp(re.source, re.flags))) { ids.add(id); ranges.push([mm.index, mm.index + mm[0].length, id]); }
    }
    const cap = LENGTH_CAP[kind] || null;
    const len = visLen(text);
    if (cap && len > cap) ids.add('long');
    return { ids: Object.keys(FLAG_NAME).filter((f) => ids.has(f)), ranges, len, cap };
  }
  function markText(text, ranges) {
    const rs = ranges.slice().sort((a, b) => a[0] - b[0] || b[1] - a[1]);
    let out = '', pos = 0;
    for (const [s, e, id] of rs) {
      if (s < pos) continue;
      out += esc(text.slice(pos, s)) + `<mark class="fm" data-tip="${esc(FLAG_NAME[id])}">${esc(text.slice(s, e))}</mark>`;
      pos = e;
    }
    return out + esc(text.slice(pos));
  }
  function toolCallsOf(c) {
    const ch = c.response && Array.isArray(c.response.choices) && c.response.choices[0];
    const msg = ch && ch.message;
    const out = [];
    for (const t of (msg && Array.isArray(msg.tool_calls) ? msg.tool_calls : [])) {
      const fn = (t && t.function) || {};
      let a = fn.arguments;
      if (typeof a === 'string') { try { a = JSON.parse(a.replace(/^\s*```(?:json)?\s*|\s*```\s*$/g, '')); } catch (e) { a = { _raw: a }; } }
      out.push({ name: String(fn.name || ''), args: isObj(a) ? a : { _raw: a } });
    }
    return out;
  }
  const contentOf = (c) => {
    const ch = c.response && Array.isArray(c.response.choices) && c.response.choices[0];
    return ch && ch.message ? textOf(ch.message.content).trim() : '';
  };
  const byAt = (a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0);
  // 同一句玩家话的快速回复与接着的动作并成一轮
  function roundsOf(c) {
    const th = (Array.isArray(c.thread) ? c.thread : []).slice();
    if (!th.some((x) => x.id === c.id)) th.push({ id: c.id, at: c.at, kind: c.kind, speaker: c.speaker, player_name: c.player_name, player_text: c.player_text, reply_text: c.reply_text, flags: c.flags, source_name: c.source_name, opener: c.opener });
    th.sort(byAt);
    const rounds = [];
    for (const x of th) {
      const last = rounds[rounds.length - 1];
      // 同一句话：同一只猫的快速回复 + 接着的动作；或聊天栏里没指定猫的一句，附近几只猫各回一次
      const cat = (k) => k === 'cat_reply' || k === 'cat_act';
      const same = last && x.player_text && last.player_text === x.player_text && Math.abs(Date.parse(x.at) - Date.parse(last.at)) < 120e3
        && !last.calls.some((y) => y.kind === x.kind && (y.speaker || '') === (x.speaker || ''))
        && (last.speaker === (x.speaker || '') || (cat(x.kind) && last.calls.every((y) => cat(y.kind))));
      if (same) last.calls.push(x);
      else rounds.push({ at: x.at, player_text: x.player_text, player_name: x.player_name, speaker: x.speaker || '', calls: [x] });
    }
    return rounds;
  }
  const moodZh = (v) => MOOD_ZH[v] || MOOD[v] || v;
  function chatSibsHTML(c) {
    const sib = Array.isArray(c.siblings) ? c.siblings : [];
    if (!sib.length) return '';
    const all = sib.concat([{ id: c.id, at: c.at, kind: c.kind, error: c.error, cur: true }]).sort(byAt);
    return `<div class="pair"><span class="lbl">同一句话引出的调用</span>${all.map((x, i) => `${i ? `<span class="sw">${ICON.swap}</span>` : ''}<button class="pairb${x.cur ? ' on' : ''}${x.error ? ' err' : ''}"${x.cur ? '' : ` data-goto="${esc(x.id)}"`} style="--kc:${kindCol(x.kind)}" title="${esc(bj(x.at) + (x.error ? ' · ' + x.error : ''))}"><i></i>${esc(kindName(x.kind))}<small>${bjTime(x.at)}</small></button>`).join('')}</div>`;
  }
  function chatHeadHTML(c) {
    const who = c.speaker || c.title || '—';
    const flags = c.flags || [];
    return `<div class="A-head chat">
      <div class="k"><span class="kd" style="--kc:${kindCol(c.kind)}"><i></i>${esc(c.kind_name || kindName(c.kind))}</span>
        ${c.dev ? '<span class="tagdev">开发版</span>' : '<span class="tagprod">正式版</span>'}
        <span class="dim mono">${esc(verLabel(c.version))}</span>
        <span class="sp"></span><button class="linkbtn" data-copylink>${ICON.link}复制链接</button></div>
      <h1 class="chath">${esc(who)}<small>${c.player_text ? `和 <b>${esc(c.player_name || '玩家')}</b> 的对话` : c.kind === 'resident' ? (c.player_name ? `向 <b>${esc(c.player_name)}</b> 主动开口` : '主动开口') : (c.player_name ? `和 <b>${esc(c.player_name)}</b> 的对话` : '对话')} · ${bjShort(c.at)}</small></h1>
      ${flags.length ? `<div class="hurtline pop"><span class="lbl">自动检出</span>${flagChips(flags, 'lg')}</div>` : ''}
      ${chatSibsHTML(c)}</div>`;
  }
  // 这一段里出场的角色：形象、来源、这段里被调用几次；点一个进这位玩家的角色画廊
  function castBarHTML(c) {
    const L = c.looks;
    if (!L || !Object.keys(L).length) return '';
    const n = {};
    for (const x of c.thread || []) if (x.speaker) n[x.speaker] = (n[x.speaker] || 0) + 1;
    return `<div class="ch-bar">${Object.keys(L).map((nm) => {
      const l = L[nm];
      return `<button class="ch-cb" data-galc="${esc(nm)}" data-galu="${esc(c.user_id)}" data-tip="在角色画廊里看 ${esc(nm)}">${face(nm, l, 44, 'sq')}<span class="t"><b>${esc(nm)}${l.vers > 1 ? `<span class="ch-ver">第 ${l.ver} 版</span>` : ''}</b><small>${lookTag(l)}<span>这段 ${n[nm] || 0} 次</span></small></span></button>`;
    }).join('')}</div>`;
  }
  function convoSection(c, m) {
    const rounds = roundsOf(c);
    const se = c.session;
    const who = [...new Set(rounds.map((r) => r.speaker).filter(Boolean))];
    const span = se ? `${bjHM(se.start)}–${bjHM(se.end)}` : '';
    const missed = rounds.filter(isMissed).length;
    const sub = rounds.length > 1 ? `这一段 ${span} · ${rounds.length - missed} 轮${missed ? ` · ${missed} 次开场没接上` : ''}${who.length > 1 ? ' · 和 ' + who.join('、') : ''}` : '这一段只有这一轮';
    // 居民主动开口但玩家没接话的，连着几条收成一行（正在看的那条不收）
    const parts = [];
    for (const r of rounds) {
      const last = parts[parts.length - 1];
      if (isMissed(r) && !r.calls.some((x) => x.id === c.id)) {
        if (last && last.fold) last.fold.push(r); else parts.push({ fold: [r] });
      } else parts.push({ round: r });
    }
    let prev = '';
    const body = parts.map((pt) => {
      if (pt.fold) return foldHTML(c, m, pt.fold);
      const r = pt.round;
      const sw = who.length > 1 && r.speaker && r.speaker !== prev ? `<div class="spkchg">${face(r.speaker, (c.looks || {})[r.speaker], 18)}转向 <b>${esc(r.speaker)}</b></div>` : '';
      if (r.speaker) prev = r.speaker;
      return sw + roundHTML(c, m, r);
    }).join('');
    return secTitle('对话串', sub, rounds.length > 1 ? '点别的一轮就跳到那条调用' : '') + `<div class="convo">${body}</div>`;
  }
  const isMissed = (r) => !r.player_text && r.calls.length === 1 && r.calls[0].opener === 'missed';
  function foldHTML(c, m, rs) {
    const names = [...new Set(rs.map((r) => r.speaker).filter(Boolean))];
    const tm = rs.length > 1 ? `${bjHM(rs[0].at)}–${bjHM(rs[rs.length - 1].at)}` : bjHM(rs[0].at);
    return `<details class="opfold"><summary>${ICON.chev}走近 ${esc(names.join('、') || '居民')} ${rs.length} 次，没聊起来<small>${tm}</small></summary>${rs.map((r) => roundHTML(c, m, r)).join('')}</details>`;
  }
  const replyParas = (t) => String(t || '').split(/\n+/).filter(Boolean).map((x) => `<p>${esc(x)}</p>`).join('') || '<p class="dim">（没有回复）</p>';
  function roundHTML(c, m, r) {
    const cur = r.calls.some((x) => x.id === c.id);
    const pname = r.player_name || '玩家';
    const go = cur ? '' : ` data-goto="${esc(r.calls[0].id)}"`;
    const src0 = (r.calls.find((x) => x.source_name) || {}).source_name;
    const cats = new Set(r.calls.map((x) => x.speaker).filter(Boolean)).size;
    const src = cats > 1 ? `${src0 || ''}${src0 ? ' · ' : ''}${cats} 只猫回了` : src0;
    const op = r.calls[0].opener === 'taken' ? ' · 接上了' : r.calls[0].opener === 'missed' ? ' · 没接上' : '';
    const player = r.player_text
      ? `<div class="brow me"${go}><div class="bub me"><div class="bn">${src ? `<span class="src" data-tip="这句话是怎么发出的">${esc(src)}</span>` : ''}${esc(pname)}</div><p>${esc(r.player_text)}</p></div><span class="av me">${esc(avatarChar(pname))}</span></div>`
      : `<div class="sysnote"${go}>${r.calls[0].kind === 'resident' ? (r.player_name ? `向 ${esc(r.player_name)} 主动开口` : '居民主动开口') + op : '没有玩家原话'}</div>`;
    const calls = r.calls.slice().sort(byAt).map((x) => themHTML(c, m, x, x.id === c.id)).join('');
    return `<div class="round${cur ? ' cur' : ''}"><div class="rtime">${bjTime(r.at)}${cur ? '<b>正在看</b>' : ''}</div>${player}${calls}</div>`;
  }
  // 对话串里每条回复（方案 A）：台词气泡最显眼；下面常驻一行小号注脚（类型、情绪、话题、动作、好感和理由、耗时、字数），
  // 居民回复再常驻一排玩家能做的选择（选项 1 / 2、点赞、点踩），玩家接着做了哪个就亮起来。正在看的那条只多一圈描边。
  const BOND_ZH = { small: '小幅上升', medium: '上升', large: '大幅上升', none: '不变', down: '下降' };
  const NEXT_ZH = { quick1: 0, quick2: 1, thumb: 'thumb', dislike: 'dislike' };
  function bondText(b) {
    if (b == null || b === '') return '';
    if (typeof b === 'number') return b > 0 ? '+' + b : String(b);
    return BOND_ZH[b] || String(b);
  }
  function replyBody(x, cur, c) {
    const pieces = cur && Array.isArray(c.pieces) ? c.pieces : null;
    if (pieces && !pieces.length) return { html: '<p class="dim">（空回复：玩家什么也没看到）</p>', ids: ['empty'], len: 0 };
    const items = pieces ? pieces.map((p) => ({ text: p.text || '', inner: p.part === 'self_talk', who: p.who }))
      : String(x.reply_text || '').split(/\n+/).filter(Boolean).map((t) => ({ text: t }));
    if (!items.length) return { html: '<p class="dim">（没有回复）</p>', ids: [], len: 0 };
    const ids = new Set();
    let len = 0;
    const html = items.map((it) => {
      const chk = pieceCheck(x.kind, it.text);
      chk.ids.forEach((f) => ids.add(f));
      if (!it.inner) len += chk.len;
      return `<p${it.inner ? ' class="inner"' : ''}>${it.who ? `<b class="pwho">${esc(it.who)}</b>` : ''}${it.inner ? '<i class="itag">心里话</i>' : ''}${markText(it.text, chk.ranges)}</p>`;
    }).join('');
    return { html, ids: [...ids], len };
  }
  function replyMeta(x, ex, dur, len) {
    const cap = LENGTH_CAP[x.kind];
    const bits = [`<span>${esc(kindName(x.kind))}</span>`];
    if (ex.mood) bits.push(`<span class="mood">${esc(moodZh(ex.mood))}</span>`);
    if (ex.topic) bits.push(`<span>${esc(ex.topic)}</span>`);
    if (Array.isArray(ex.actions) && ex.actions.length) bits.push(`<span>动作 ${esc(ex.actions.map((a) => TOOL_ZH[a] || a).join('、'))}</span>`);
    const bt = bondText(ex.bond);
    if (bt) bits.push(`<span class="bond">好感${esc(bt)}${ex.bondWhy ? `<em>（${esc(ex.bondWhy)}）</em>` : ''}</span>`);
    if (dur != null) bits.push(`<span class="mono">${secs(dur)}</span>`);
    if (cap) bits.push(`<span class="mono${len > cap ? ' over' : ''}">${len} / ${cap} 字</span>`);
    return `<div class="rmeta">${bits.join('<i class="sepd">·</i>')}</div>`;
  }
  function choicesHTML(x, ex, next) {
    if (x.kind !== 'resident') return '';
    const q = Array.isArray(ex.quick) ? ex.quick : [];
    const pick = NEXT_ZH[next];
    const chip = (on, label, text) => `<span class="rq${on ? ' on' : ''}"><i>${label}</i>${text ? esc(text) : ''}</span>`;
    const cs = q.map((t, i) => chip(pick === i, i + 1, t));
    cs.push(chip(pick === 'thumb', '赞'), chip(pick === 'dislike', '踩'));
    if (next === 'typed') cs.push(chip(true, '自己打字'));
    else if (next == null || next === '') cs.push('<span class="rq none">之后没接着回</span>');
    return `<div class="rqs">${cs.join('')}</div>`;
  }
  function themHTML(c, m, x, cur) {
    const t = cur ? (c.thread || []).find((y) => y.id === c.id) || {} : x;
    const ex = (cur ? c.reply_extra : x.extra) || {};
    const body = replyBody(cur ? c : x, cur, c);
    const ids = [...new Set([...(x.flags || []), ...body.ids])];
    const tools = cur && c.kind !== 'resident' && c.kind !== 'station' ? toolCallsOf(c) : [];
    const acts = tools.map((tl) => {
      const args = Object.entries(tl.args).filter(([k]) => !SPOKEN_KEYS.includes(k) && !(k === 'mood' && ex.mood));
      return args.length ? `<span class="ract"><b>${esc(TOOL_ZH[tl.name] || tl.name)}</b>${args.map(([k, v]) => `<span><i>${esc(FIELD_ZH[k] || k)}</i>${esc(typeof v === 'string' ? (k === 'mood' ? moodZh(v) : v) : JSON.stringify(v))}</span>`).join('')}</span>` : '';
    }).join('');
    const who = x.speaker || c.speaker || '';
    return `<div class="brow them${cur ? ' cur' : ''}"${cur ? '' : ` data-goto="${esc(x.id)}"`}>${themFace(c, x.speaker ? x : c)}
      <div class="rcol"><div class="rwho">${esc(who)}${flagChips(ids)}</div>
        <div class="bub them${ids.length ? ' hurt' : ''}">${body.html}</div>
        ${replyMeta(x, ex, cur ? c.duration_ms : t.duration_ms, body.len)}
        ${acts ? `<div class="racts">${acts}</div>` : ''}
        ${choicesHTML(x, ex, t.next)}</div></div>`;
  }

  /* ───────── 后台生成：工具参数排成可读文档 ───────── */
  function bgHeadHTML(c) {
    const step = c.kind === 'diary' ? diaryStep(c.version) : '';
    const who = c.speaker && c.speaker !== c.title ? c.speaker : c.kind !== 'diary' ? c.title : '';
    return `<div class="A-head bgh">
      <div class="k"><span class="kd" style="--kc:${kindCol(c.kind)}"><i></i>${esc(c.kind_name || kindName(c.kind))}</span>
        ${c.dev ? '<span class="tagdev">开发版</span>' : '<span class="tagprod">正式版</span>'}
        <span class="dim mono">${esc(verLabel(c.version))}</span>
        <span class="sp"></span><button class="linkbtn" data-copylink>${ICON.link}复制链接</button></div>
      <h1>${esc(kindName(c.kind))}${step ? `<em>·</em>${esc(step)}` : ''}${who ? `<em>·</em>${esc(who)}` : ''}</h1>
      ${sampleNoteHTML('inhead')}</div>`;
  }
  const fieldRank = (k) => (k === 'title' ? 0 : FEATURE.has(k) ? 1 : k === 'text' || k === 'content' ? 2 : k === 'evidence_ids' ? 9 : 5);
  const mdLite = (s) => esc(s).replace(/^\s*[-*]\s+/gm, '• ');
  function docVal(v, key, d) {
    if (v == null || v === '') return '<span class="dnull">空</span>';
    if (typeof v === 'boolean') return `<span class="dchip ${v ? 'yes' : 'no'}">${v ? '是' : '否'}</span>`;
    if (typeof v === 'number') return `<span class="dnum">${esc(v)}</span>`;
    if (typeof v === 'string') {
      if (key === 'emotion' || key === 'mood') return `<span class="dchip">${esc(moodZh(v))}<small>${esc(v)}</small></span>`;
      if (FEATURE.has(key)) return `<div class="feat k-${esc(key)}">${mdLite(v)}</div>`;
      return `<div class="dtext">${mdLite(v)}</div>`;
    }
    if (Array.isArray(v)) {
      if (key === 'evidence_ids') return `<span class="evi" data-tip="${esc(v.join('\n'))}">证据 ${v.length} 条</span>`;
      if (!v.length) return '<span class="dnull">空</span>';
      if (v.every((x) => x == null || typeof x !== 'object')) {
        if (v.every((x) => x == null || x === '')) return `<span class="dnull">${v.length} 格都空</span>`;
        return `<ol class="dlist">${v.map((x) => `<li>${x == null || x === '' ? '<span class="dnull">空</span>' : mdLite(String(x))}</li>`).join('')}</ol>`;
      }
      return `<ol class="dcards">${v.map((x, i) => `<li><span class="dcn">${i + 1}</span><div class="dcb">${isObj(x) ? docCard(x, d + 1) : docVal(x, '', d + 1)}</div></li>`).join('')}</ol>`;
    }
    if (isObj(v)) return docObj(v, d);
    return esc(String(v));
  }
  // 列表里的一项（事件、高光）：正文放大，证据和类型收成一行小字
  function docCard(o, d) {
    const main = ['text', 'content'].find((k) => typeof o[k] === 'string');
    if (!main) return docObj(o, d);
    const others = Object.keys(o).filter((k) => k !== main);
    const small = others.filter((k) => k === 'evidence_ids' || o[k] == null || typeof o[k] !== 'object' || (Array.isArray(o[k]) && o[k].every((x) => typeof x !== 'object')));
    const big = others.filter((k) => !small.includes(k));
    return `<p class="evt">${mdLite(o[main])}</p>${small.length ? `<div class="evm">${small.map((k) => (k === 'evidence_ids' ? docVal(o[k], k, d) : `<span class="dchip"><i>${esc(FIELD_ZH[k] || k)}</i>${esc(Array.isArray(o[k]) ? o[k].join('、') : FIELD_ZH[o[k]] || o[k])}</span>`)).join('')}</div>` : ''}${big.length ? docObj(Object.fromEntries(big.map((k) => [k, o[k]])), d) : ''}`;
  }
  function docObj(o, d) {
    const ks = Object.keys(o).sort((a, b) => fieldRank(a) - fieldRank(b));
    if (!ks.length) return '<span class="dnull">空</span>';
    return `<div class="dobj d${Math.min(d, 3)}">${ks.map((k) => {
      const v = o[k];
      const inl = v == null || v === '' || typeof v === 'number' || typeof v === 'boolean' || k === 'emotion' || k === 'mood' || k === 'evidence_ids' || (Array.isArray(v) && !v.length) || (Array.isArray(v) && v.every((x) => x == null || x === ''));
      return `<div class="df${inl ? ' inl' : ''}"><div class="dk"><b>${esc(FIELD_ZH[k] || k)}</b>${FIELD_ZH[k] ? `<span class="mono">${esc(k)}</span>` : ''}</div><div class="dv">${docVal(v, k, d + 1)}</div></div>`;
    }).join('')}</div>`;
  }
  function docSection(c) {
    const tools = toolCallsOf(c);
    const said = contentOf(c);
    let body = '';
    if (tools.length) body = tools.map((t) => `<div class="dtool"><div class="dth">${ICON.act}<b>${esc(TOOL_ZH[t.name] || t.name || '工具调用')}</b><span class="mono dim">${esc(t.name)}</span></div><div class="doc">${docVal(t.args, '', 0)}</div></div>`).join('');
    else if (c.output != null && typeof c.output === 'object') body = `<div class="dtool"><div class="doc">${docVal(c.output, '', 0)}</div></div>`;
    if (said && !tools.length && !(c.output != null && typeof c.output === 'object')) body += `<div class="dtool"><div class="dth"><b>文字输出</b></div><div class="doc"><div class="feat">${mdLite(said)}</div></div></div>`;
    if (!body) {
      if (!c.error) return '';
      return secTitle('生成结果', '', '') + `<div class="A-script"><div class="noscript">${stageArt('n', 'xs')}<div><b>这次调用没有可读的结果</b>${esc(c.error)}。原始输出见下方「输出」。</div></div></div>`;
    }
    return secTitle('生成结果', tools.length ? tools.map((t) => TOOL_ZH[t.name] || t.name).join(' · ') : '', '工具参数已排成可读的样子') + `<div class="docwrap">${body}</div>`;
  }

  function midEmpty() {
    const n = S.items.length;
    return `<div class="mid-empty pop">${emptyArt('m')}
      <h2>${n ? '挑一次调用来审' : S.area === 'chat' ? '还没有人说话' : S.area === 'background' ? '本子还是空的' : '幕布还没拉开'}</h2>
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
    const area = c.area || 'theater';
    const what = area === 'chat' ? '这一轮评价' : area === 'background' ? '这次生成评价' : '整场评价';
    const tail = area === 'theater' ? `${(c.flags && c.flags.length) ? autoFlagsHTML(c) : ''}<div class="blk" id="lnblk">${lineBlockHTML(m)}</div>` : area === 'chat' ? autoFlagsHTML(c) : `<div class="blk"><div class="rt-h">抽样</div>${sampleNoteHTML('inright') || '<div class="empty-hint">后台生成只按比例抽样保留。</div>'}</div>`;
    return `<div class="${fresh ? 'fade' : ''}">
      <div class="blk"><div class="rt-h">${what}<span class="sp"></span><span class="by" id="by">${byText(c.label)}</span></div>
        <div class="verdict"><button class="good${v === 'good' ? ' on' : ''}" data-v="good">${ICON.good}好<kbd>1</kbd></button><button class="bad${v === 'bad' ? ' on' : ''}" data-v="bad">${ICON.bad}差<kbd>2</kbd></button></div>
        <button class="starbtn${S.lab.starred ? ' on' : ''}" data-star="1" title="标记为典型正/负例，供 RSI 脚本拉入本地 _golden_pool 回归集">★ 收入 RSI 黄金回归集<kbd>S</kbd></button></div>
      <div class="blk"><div class="rt-h">问题标签<span class="sp"></span><span class="by">可多选 · 选了即记为差</span></div><div class="tags" id="tags">${tagBtns(S.lab.tags, 'data-tag')}</div></div>
      <div class="blk"><div class="rt-h">备注<span class="sp"></span><span class="saved" id="saveState"></span></div><textarea class="note" id="note" placeholder="哪里不对、想怎么改 prompt……（停笔后自动保存）">${esc(S.lab.note)}</textarea></div>
      ${tail}</div>`;
  }
  function autoFlagsHTML(c) {
    const flags = c.flags || [];
    const cap = LENGTH_CAP[c.kind];
    return `<div class="blk"><div class="rt-h">自动检出的硬伤<span class="sp"></span><span class="by">${flags.length ? flags.length + ' 项' : '没有'}</span></div>
      ${flags.length ? `<div class="autof">${flags.map((f) => `<div class="af"><span class="flagc lg">${esc(FLAG_NAME[f] || f)}</span><span>${esc(FLAG_DESC[f] || '')}${f === 'long' && cap ? `（${cap} 字）` : ''}</span></div>`).join('')}</div><div class="by sm">规则只抓显眼的硬伤；坏在哪还要看中间的对话，标出的字已经用红底圈出。</div>`
        : '<div class="empty-hint">规则没查出硬伤：没有格式泄漏、括号动作、超长、emoji、繁体字、空回复，也没叫主人。答得好不好，还要靠你的眼睛。</div>'}</div>`;
  }
  function rightEmpty() {
    const what = S.area === 'chat' ? '给这一轮打「好 / 差」、挑问题标签、写备注；自动检出的硬伤也列在这里。' : S.area === 'background' ? '给这次生成打「好 / 差」、挑问题标签、写备注。' : '给整场打「好 / 差」、挑问题标签、写备注；点中间的某句台词还能单句批注。';
    return `<div class="right-empty fade"><div class="rt-h">打标</div><div class="empty-hint">选中一次调用后，在这里${what}<br><br>改动会立刻存到服务器，打标人记为 <b>${esc(USER)}</b>。</div></div>`;
  }

  /* ───────── 角色画廊：一位玩家生成、借用、聊过的角色，点一个看它的时间线 ───────── */
  async function openGallery(uid, pick) {
    if (!uid) return;
    if (S.gal && S.gal.uid === uid && S.gal.data) { S.gal.pick = pick || S.gal.pick; renderList(); renderDetail(true); return; }
    const tok = ++S.callTok;
    S.gal = { uid, pick: pick || '', data: null, error: '' };
    renderList(); renderDetail(true);
    try {
      const d = await api('player_chars?user_id=' + encodeURIComponent(uid));
      if (tok !== S.callTok || !S.gal || S.gal.uid !== uid) return;
      S.gal.data = d;
      if (!S.gal.pick || !d.chars.some((c) => c.name === S.gal.pick)) S.gal.pick = (d.chars.find((c) => c.calls) || d.chars[0] || {}).name || '';
    } catch (e) {
      if (S.gal && S.gal.uid === uid) S.gal.error = e.message;
    }
    renderDetail(true);
  }
  const GAL_GROUPS = [['own', '自己生成'], ['borrow', '用别人生成的'], ['cat', '猫'], ['unknown', '无生成记录']];
  const lastVer = (c) => (c.versions && c.versions.length ? c.versions[c.versions.length - 1] : null);
  function galCard(c, max, pick) {
    if (c.src === 'own' && !(c.versions || []).length) {
      return `<div class="ch-card fail"><div class="img">生成失败</div><b>${esc(c.name)}</b><small>${c.failures && c.failures.length ? esc(bjShort(c.failures[c.failures.length - 1].made)) : ''}</small></div>`;
    }
    const v = lastVer(c), thumb = (v && v.thumb) || c.thumb;
    // 玩家回了几句最要紧（很多只是角色开口、玩家没接）；调用次数和段数次之
    const sub = c.calls ? `<span class="tn${c.turns ? '' : ' zero'}">${c.turns ? `玩家回 ${c.turns} 句` : '玩家没回'}</span><small>${c.calls} 次 · ${c.sessions.length} 段</small>` : '<span class="miss">没聊过</span>';
    return `<button class="ch-card${pick === c.name ? ' on' : ''}" data-galpick="${esc(c.name)}">
      <div class="img">${thumb ? `<img src="${esc(thumb)}" alt="" loading="lazy">` : `<span class="letter">${esc(avatarChar(c.name))}</span>`}${c.versions && c.versions.length > 1 ? `<span class="badge">${c.versions.length} 版</span>` : ''}</div>
      <b>${esc(c.name)}</b>${c.src === 'borrow' ? `<small>${esc(lookText(c))}</small>` : ''}<span class="sub">${sub}</span>
      <i class="bar"><i style="width:${c.calls ? Math.max(6, (c.calls / max) * 100) : 0}%"></i></i></button>`;
  }
  function galFocus(c) {
    const kv = [];
    if (c.src === 'own') {
      if ((c.versions || []).length) kv.push(`<span><b>生成</b>${c.versions.map((v) => `第 ${v.ver} 版 ${esc(bjShort(v.made))}${v.code ? ` <i class="mono">${esc(v.code)}</i>` : ''}`).join('，')}</span>`);
      if ((c.failures || []).length) kv.push(`<span><b>失败</b>${c.failures.length} 次</span>`);
    }
    if (c.src === 'borrow') {
      if (c.by_name || c.by) kv.push(`<span><b>原作者</b>${esc(c.by_name || shortId(c.by))}</span>`, `<span><b>生成</b>${esc(bjShort(c.made))}${c.code ? ` <i class="mono">${esc(c.code)}</i>` : ''}</span>`);
      else kv.push(`<span><b>原作者</b>${c.makers} 位玩家生成过同名角色，分不出是谁的</span>`);
      if (c.first) kv.push(`<span><b>首次出现</b>${esc(bjShort(c.first))}</span>`);
    }
    if (c.src === 'cat') kv.push(`<span><b>类型</b>岛上的猫${c.breed ? ` · ${esc(c.breed)}${c.thumb ? '（按品种的默认头像，不含换装）' : '（这个品种没有对应头像）'}` : '（对话里没写品种）'}</span>`);
    if (c.src === 'unknown') kv.push('<span><b>来源</b>没有这个名字的生成记录（可能是用部件搭的、改过名或游戏自带）</span>');
    kv.push(`<span><b>对话</b>${c.calls ? `${c.calls} 次调用 · ${c.turns} 句玩家话 · ${c.sessions.length} 段` : '无'}</span>`);
    if (c.last) kv.push(`<span><b>最近</b>${esc(bjShort(c.last))}</span>`);
    const v = lastVer(c);
    return `<div class="ch-focus">${face(c.name, { ...c, thumb: (v && v.thumb) || c.thumb }, 64, 'sq')}<div><div class="nm">${esc(c.name)}${lookTag(c)}</div><div class="kv">${kv.join('')}</div></div></div>`;
  }
  function galTimeline(c, pname) {
    const ev = [];
    for (const s of c.sessions) {
      const lines = s.lines.map((l) => (l.who === 'me'
        ? `<div class="brow me"><div class="bub me"><div class="bn">${esc(pname)}</div><p>${esc(l.text)}</p></div></div>`
        : `<div class="brow them">${face(c.name, c, 22)}<div class="bub them"><div class="bn">${esc(c.name)}</div>${replyParas(l.text)}</div></div>`)).join('');
      ev.push({ at: s.start, html: `<div class="ch-ev"><section class="ch-seg"><button class="h" data-goto="${esc(s.id)}" data-tip="打开这一段对话"><b>${esc(bjShort(s.start))}–${esc(bjHM(s.end))}</b><span class="dim">这段里 ${s.calls} 次</span><span class="sp"></span><span class="go">看整段 ›</span></button><div class="lines">${lines || '<div class="dim">（没有文字）</div>'}${s.more ? `<div class="dim more">还有 ${s.more} 句，看整段</div>` : ''}</div></section></div>` });
    }
    for (const v of c.versions || []) ev.push({ at: v.made, html: `<div class="ch-ev mark own">${face(c.name, { src: 'own', thumb: v.thumb }, 28)}<span>生成第 ${v.ver} 版</span><span class="when">${esc(bjShort(v.made))}</span></div>` });
    if (c.src === 'borrow' && c.first) ev.push({ at: c.first, mark: true, html: `<div class="ch-ev mark borrow">${face(c.name, c, 28)}<span>第一次出现在对话里</span><span class="when">${esc(bjShort(c.first))}</span></div>` });
    ev.sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : a.mark ? 1 : -1));
    if (!c.calls) ev.unshift({ html: `<div class="ch-ev"><div class="ch-empty">还没和 ${esc(c.name)} 说过话</div></div>` });
    return `<div class="ch-tl">${ev.map((e) => e.html).join('')}</div>`;
  }
  function galleryHTML() {
    const g = S.gal;
    if (g.error) return `<div class="mid-empty pop">${stageArt('e')}<h2>读不到角色</h2><p>${esc(g.error)}</p><div class="row"><button class="btn pri" data-gal="${esc(g.uid)}">重试</button></div></div>`;
    if (!g.data) return loadingBlock('正在读取角色…');
    const d = g.data, chars = d.chars, pname = d.player_name || '玩家';
    const max = Math.max(1, ...chars.map((c) => c.calls));
    const count = (k) => chars.filter((c) => c.src === k).length;
    const failed = chars.filter((c) => c.src === 'own' && !(c.versions || []).length).length;
    const sum = GAL_GROUPS.filter(([k]) => count(k)).map(([k, t]) => `${t} ${count(k)}${k === 'own' && failed ? `（${failed} 个失败）` : ''}`).join(' · ');
    const groups = GAL_GROUPS.map(([k, t]) => {
      const cs = chars.filter((c) => c.src === k);
      return cs.length ? `<div><div class="ch-grp"><i class="ch-dot ${k}"></i>${t}<span class="mono">${cs.length}</span></div><div class="ch-cards">${cs.map((c) => galCard(c, max, g.pick)).join('')}</div></div>` : '';
    }).join('');
    const c = chars.find((x) => x.name === g.pick);
    return `<div class="mid-in chatv ch-gal"><h1 class="chath">${esc(pname)}<small>${sum || '没有角色记录'}${d.synced ? '' : ' · 角色清单还没从 NAS 同步过来'}</small></h1>
      <div class="ch-groups">${groups}</div>${c ? galFocus(c) + galTimeline(c, pname) : ''}</div>`;
  }
  function renderDetail(fresh) {
    const mid = $('#mid'), right = $('#right');
    if (!mid || !right) return;
    if (S.gal && S.area === 'chat') {
      mid.innerHTML = galleryHTML();
      right.innerHTML = rightEmpty();
      if (fresh) mid.scrollTop = 0;
      return;
    }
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
    // 长对话里正在看的那一轮可能在很下面：滚到它
    if (fresh && S.call.area === 'chat') {
      const cur = $('#mid .round.cur');
      if (cur && cur.offsetTop > mid.clientHeight * 0.6) mid.scrollTop = cur.offsetTop - 120;
    }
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
    if (S.gal) { S.gal = null; renderList(); }
    writeUrl();
    if (S.area === 'chat') {
      const it = S.items.find((x) => x.id === id);
      if (it && !S.openPl.has(it.user_id)) { S.openPl.add(it.user_id); renderList(); renderCount(); }
      $$('.ses').forEach((c) => c.classList.toggle('on', !!S.sesOf[id] && c.dataset.ses === S.sesOf[id]));
      if (opts.scroll !== false) { const card = $(`.ses[data-ses="${S.sesOf[id]}"]`); if (card) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
    }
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
    if (c.area && c.area !== S.area && AREA_IDS.includes(c.area)) {
      // 从链接或跳转进了另一个区域的调用：跟着切过去
      S.area = c.area; S.tags = tagsFor(c.area);
      for (const k of ['kind', 'version', 'client', 'flag', 'keyword']) S.f[k] = '';
      S.items = []; S.listLoaded = false;
      S.call = c; S.model = buildModel(c);
      S.lab = { verdict: (c.label && c.label.verdict) || '', tags: ((c.label && c.label.tags) || []).slice(), note: (c.label && c.label.note) || '', starred: !!(c.label && c.label.starred) };
      writeUrl(); renderView(); loadFacets(); loadList(false);
      return;
    }
    S.call = c;
    S.model = buildModel(c);
    S.lab = { verdict: (c.label && c.label.verdict) || '', tags: ((c.label && c.label.tags) || []).slice(), note: (c.label && c.label.note) || '', starred: !!(c.label && c.label.starred) };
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
    const body = { verdict: S.lab.verdict, tags: S.lab.tags.slice(), note: S.lab.note, starred: !!S.lab.starred };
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
    if (S.area === 'chat') return setChatVerdict(id, v);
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
      const [all, todo, good, bad, starred, hurt] = await Promise.all([countOf(''), countOf('todo'), countOf('good'), countOf('bad'), countOf('starred'),
        (S.area === 'chat' || S.area === 'theater') ? countOf(S.f.verdict, { flag: 'any' }) : Promise.resolve(null)]);
      S.counts = { all, todo, good, bad, starred, hurt };
      renderCounts();
    } catch (e) { /* 下次刷新再算 */ }
  }
  function setVerdict(v) {
    if (!S.call) { refuse($('#mid .mid-empty')); return; }
    S.lab.verdict = S.lab.verdict === v ? '' : v;
    $$('.verdict button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.lab.verdict));
    saveLabel();
  }
  function toggleStar() {
    if (!S.call) { refuse($('#mid .mid-empty')); return; }
    S.lab.starred = !S.lab.starred;
    $$('[data-star]').forEach((b) => b.classList.toggle('on', S.lab.starred));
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
      const area = S.area;
      const st = await api('stats?days=' + S.days + '&area=' + area);
      if (area !== S.area) return;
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
  const statBars = (list, empty, cls = '', tipUnit = '次') => {
    if (!list || !list.length) return `<div class="empty-hint">${empty}</div>`;
    const mx = Math.max(...list.map((x) => x[1]));
    return list.map(([k, c, attr]) => `<div class="hb ${cls}"${attr || ''} data-tip="${esc(k)}：${c} ${tipUnit}"><span class="ell">${esc(k)}</span><span class="tr"><span class="fl" style="width:${(c / mx) * 100}%"></span></span><span class="v">${c}</span></div>`).join('');
  };
  const rateBar = (r, cls = '') => (r == null ? '<span class="dim">—</span>' : `<span class="bar ${cls}"><span class="tr"><span class="fl" style="width:${Math.min(100, r)}%"></span></span><b>${r}%</b></span>`);
  function statsHTML() {
    const st = S.stats;
    const t = st.totals || {};
    const n = t.n || 0, good = t.good || 0, bad = t.bad || 0, failed = t.failed || 0, flagged = t.flagged || 0;
    const rate = pct(good, good + bad);
    const allTime = st.days > 90;
    const days = allTime ? S.days : st.days;
    const span = allTime ? '全部时间' : st.days === 1 ? '24 小时' : `近 ${st.days} 天`;
    const area = S.area;
    const A = areaOf(area);
    const kpi = (k) => `<div class="kpi${k[4] ? ' hero' : ''}${k[4] === 'seal' ? ' seal' : ''}"><label>${k[0]}</label><b>${k[1]}</b><small class="${k[3] || ''}">${k[2]}</small></div>`;
    const callsK = [`${span}调用`, num(n), allTime ? '本机预览不限时间' : `日均 ${num(Math.round((n / days) * 10) / 10)}`];
    const rateK = ['好评率（已打标）', rate == null ? '—' : rate + '%', `好 ${good} · 差 ${bad}`, rate == null ? '' : rate >= 60 ? 'up' : 'dn'];
    const failK = ['失败率', n ? pct(failed, n) + '%' : '—', `${failed} 次出错`, failed ? 'dn' : ''];
    const costK = ['平均每次成本', n ? yen((t.cost || 0) / n) : '—', `合计 ${yen(t.cost || 0)}`];
    const msK = ['平均耗时', secs(t.ms), '每次调用'];
    const todoK = ['待打标', num(Math.max(0, n - good - bad)), `已打标 ${good + bad}`];
    let kpis;
    if (area === 'chat') kpis = [callsK, ['硬伤率', n ? pct(flagged, n) + '%' : '—', `${flagged} 次被规则抓到`, flagged ? 'dn' : 'up', flagged ? 'seal' : 1], rateK, failK, msK, costK];
    else if (area === 'background') {
      const p = samplePct();
      const est = p && p < 100 ? Math.round((n * 100) / p) : null;
      kpis = [[`${span}存下的调用`, num(n), p == null ? '' : p >= 100 ? '全部保留' : `抽样 ${p}%`, '', 1], ['推算实际调用', est == null ? num(n) : '≈ ' + num(est), est == null ? '没有抽样，就是实数' : `按 ${p}% 抽样倒推`], failK, msK, costK, ['推算实际成本', est == null ? yen(t.cost || 0) : '≈ ' + yen(((t.cost || 0) * 100) / p), est == null ? '没有抽样，就是实数' : '抽样成本按比例放大']];
    } else kpis = [callsK, rateK, failK, costK, msK, todoK];

    // 版本表：每个区域的列不一样
    const cols = area === 'chat'
      ? ['prompt 版本 · 模型', '调用', '已打标', '好评率', '硬伤率', '失败率', '平均成本', '平均 / P95 耗时', '硬伤']
      : area === 'background'
        ? ['prompt 版本 · 模型', '调用', '失败率', '平均成本', '合计成本', '平均 / P95 耗时', '问题标签']
        : ['prompt 版本 · 模型', '调用', '已打标', '好评率', '硬伤率', '失败率', '平均成本', '平均 / P95 耗时', '硬伤', '最多的问题标签'];
    const right = new Set(['调用', '已打标', '失败率', '平均成本', '合计成本', '平均 / P95 耗时']);
    let lastKind = null;
    const rows = (st.versions || []).map((v) => {
      let grp = '';
      if (v.kind !== lastKind) { lastKind = v.kind; grp = `<tr class="grp"><td colspan="${cols.length}"><span class="kd" style="--kc:${kindCol(v.kind)}"><i></i>${esc(v.kind_name || kindName(v.kind))}</span><span class="mono dim">${esc(v.kind)}</span></td></tr>`; }
      const g = v.good || 0, b = v.bad || 0, lab = g + b;
      const fr = pct(v.failed || 0, v.n);
      const tags = `<td><div class="ttop">${(v.tags || []).length ? v.tags.map(([tg, c]) => `<span>${esc(tg)}<b>${c}</b></span>`).join('') : '<span class="dim">—</span>'}</div></td>`;
      const cells = {
        'prompt 版本 · 模型': `<td><span class="mono strong">${esc(verLabel(v.version))}</span><span class="model">${esc(v.model)}</span></td>`,
        '调用': `<td class="r">${num(v.n)}</td>`, '已打标': `<td class="r">${num(lab)}</td>`,
        '好评率': `<td>${pct(g, lab) == null ? '<span class="dim">还没打标</span>' : rateBar(pct(g, lab))}</td>`,
        '硬伤率': `<td>${rateBar(pct(v.flagged || 0, v.n), 'seal')}</td>`,
        '失败率': `<td class="r${fr > 3 ? ' badc' : ''}">${fr == null ? '—' : fr + '%'}</td>`,
        '平均成本': `<td class="r${v.cost == null ? ' dim' : ''}">${yen(v.cost)}</td>`,
        '合计成本': `<td class="r${v.cost == null ? ' dim' : ''}">${v.cost == null ? '—' : yen(v.cost * v.n)}</td>`,
        '平均 / P95 耗时': `<td class="r">${secs(v.ms)}<span class="dim"> / ${secs(v.p95_ms)}</span></td>`,
        '硬伤': `<td><div class="ttop">${(v.flags || []).length ? v.flags.map(([tg, c]) => `<span>${esc(tg)}<b>${c}</b></span>`).join('') : '<span class="dim">—</span>'}</div></td>`,
        '问题标签': tags, '最多的问题标签': tags,
      };
      return grp + `<tr class="vrow-a" data-statver="${esc(v.kind)}|${esc(v.version)}" title="点击查看这个版本的调用（${esc(bj(v.first))} – ${esc(bj(v.last))}）">${cols.map((c) => cells[c]).join('')}</tr>`;
    }).join('');
    const table = rows ? `<table class="vt"><thead><tr>${cols.map((c) => `<th class="${right.has(c) ? 'r' : ''}">${c}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>`
      : `<div class="mid-empty">${stageArt('st')}<h2>这段时间没有调用</h2><p>换一个更长的时间范围看看。</p></div>`;
    const tagTotal = (st.tags || []).reduce((a, x) => a + x[1], 0);
    const errTotal = (st.errors || []).reduce((a, x) => a + x[1], 0);
    let extra = '';
    if (area === 'theater') {
      const kws = st.keywords || [];
      const mx = Math.max(1, ...kws.map((k) => k.n));
      extra = `<div class="panel kwp"><h4>玩家选的话题<small>${kws.length} 个 · 点一个只看它的调用</small></h4>${kws.length ? `<div class="kwt"><div class="kwr h"><span>话题</span><span>次数</span><span class="r">好</span><span class="r">差</span><span class="r">失败</span></div>${kws.map((k) => `<button class="kwr" data-statkw="${esc(k.keyword)}"><span class="kwn">${esc(k.keyword)}</span><span class="kwbar"><span class="tr"><span class="fl" style="width:${(k.n / mx) * 100}%"></span></span><b>${k.n}</b></span><span class="r${k.good ? ' ok' : ' dim'}">${k.good || '·'}</span><span class="r${k.bad ? ' bad' : ' dim'}">${k.bad || '·'}</span><span class="r${k.failed ? ' bad' : ' dim'}">${k.failed || '·'}</span></button>`).join('')}</div>` : '<div class="empty-hint">这段时间还没有带话题的小剧场。</div>'}</div>`;
    } else if (area === 'background') {
      // 各类后台生成：成本占比一条横条 + 每类的数量、失败、耗时、成本
      const byKind = {};
      for (const v of st.versions || []) {
        const k = byKind[v.kind] || (byKind[v.kind] = { kind: v.kind, name: v.kind_name || kindName(v.kind), n: 0, failed: 0, cost: 0, ms: 0, msn: 0 });
        k.n += v.n || 0; k.failed += v.failed || 0; k.cost += (v.cost || 0) * (v.n || 0);
        if (v.ms != null) { k.ms += v.ms * v.n; k.msn += v.n; }
      }
      const kinds = Object.values(byKind).sort((a, b) => b.cost - a.cost);
      const tot = kinds.reduce((a, k) => a + k.cost, 0) || 1;
      extra = kinds.length ? `<div class="panel costp"><h4>各类后台生成<small>横条是合计成本的占比</small></h4>
        <div class="costbar">${kinds.map((k) => `<span style="--kc:${kindCol(k.kind)};flex:${Math.max(k.cost, tot * 0.006)}" data-tip="${esc(k.name)}：${yen(k.cost)}（${pct(k.cost, tot)}%）"></span>`).join('')}</div>
        <div class="bgk">${kinds.map((k) => `<div class="bk" style="--kc:${kindCol(k.kind)}"><div class="hkh"><span class="kd"><i></i>${esc(k.name)}</span><span class="sp"></span><b class="share">${pct(k.cost, tot)}%</b></div>
          <div class="bkn"><div><label>调用</label><b>${num(k.n)}</b></div><div><label>失败</label><b class="${k.failed ? 'bad' : ''}">${num(k.failed)}</b></div><div><label>平均耗时</label><b>${k.msn ? secs(k.ms / k.msn) : '—'}</b></div><div><label>合计成本</label><b>${yen(k.cost)}</b></div></div></div>`).join('')}</div></div>` : '';
    } else if (area === 'chat') {
      // 各类对象的硬伤率与各项硬伤数
      const byKind = {};
      for (const v of st.versions || []) {
        const k = byKind[v.kind] || (byKind[v.kind] = { kind: v.kind, name: v.kind_name || kindName(v.kind), n: 0, flagged: 0, flags: {} });
        k.n += v.n || 0; k.flagged += v.flagged || 0;
        for (const [f, c] of v.flags || []) k.flags[f] = (k.flags[f] || 0) + c;
      }
      const kinds = Object.values(byKind);
      extra = kinds.length ? `<div class="hurtgrid">${kinds.map((k) => {
        const r = pct(k.flagged, k.n) || 0;
        const fl = Object.entries(k.flags).sort((a, b) => b[1] - a[1]);
        return `<div class="hk" style="--kc:${kindCol(k.kind)}"><div class="hkh"><span class="kd"><i></i>${esc(k.name)}</span><span class="sp"></span><span class="dim">${num(k.n)} 次</span></div>
          <div class="hkr"><span class="ring${r ? ' on' : ''}" style="--p:${r}"><b>${r}%</b><small>硬伤率</small></span><div class="hkl">${fl.length ? fl.map(([f, c]) => `<div class="hkf"><span class="flagc">${esc(f)}</span><b>${c}</b><span class="dim">次</span></div>`).join('') : '<div class="hkok">规则没抓到硬伤</div>'}</div></div></div>`;
      }).join('')}</div>` : '';
    }
    let panels;
    if (area === 'chat') {
      const said = (st.player_texts || []).map((x) => [x.player_text, x.n, ` data-statq="${esc(x.player_text)}"`]);
      panels = chatterHTML(st.chatters, span) + replyHTML(st.chatters) + `<div class="two"><div class="panel"><h4>玩家最常说的话<small>点一句去搜它 · 不含「接着的动作」重复计数</small></h4>${statBars(said, '这段时间还没有玩家说过话。', 'pt')}</div>
        <div class="panel"><h4>硬伤分布<small>${(st.flags || []).reduce((a, x) => a + x[1], 0)} 次</small></h4>${statBars(st.flags, '这段时间规则没抓到硬伤。')}
          <h4 class="h2">问题标签<small>${tagTotal} 次</small></h4>${statBars(st.tags, '还没有打过问题标签。')}</div></div>`;
    } else {
      panels = `<div class="two"><div class="panel"><h4>问题标签次数<small>${tagTotal} 次</small></h4>${statBars(st.tags, '这段时间还没有打过问题标签。')}</div>
        <div class="panel"><h4>失败原因<small>${errTotal} 次</small></h4>${statBars(st.errors, '这段时间没有出错的调用。')}</div></div>`;
    }
    const lead = area === 'chat' ? '玩家和猫、居民、驿站三只猫的对话；硬伤由规则自动抓，好坏靠打标。点一行去看那个版本的调用。' : area === 'background' ? '岛屿日记、情节记忆、认知反思等后台生成；只抽样保存。点一行去看那个版本的调用。' : '按剧场类型、prompt 版本和模型分组；点一行去看那个版本的调用。';
    return `<div class="fade st-${area}">
      <div class="st-head"><div><h2><span class="sti">${ICON[area]}</span>${span}的${A.name}</h2><p>${lead}</p></div><span class="sp"></span>
        <div class="seg-switch">${[1, 7, 30, 90].map((d) => `<button data-days="${d}" class="${S.days === d ? 'on' : ''}">${d === 1 ? '24 小时' : d + ' 天'}</button>`).join('')}</div></div>
      ${area === 'background' ? sampleNoteHTML('instats') : ''}
      <div class="kpis">${kpis.map(kpi).join('')}</div>
      ${area !== 'theater' ? extra : ''}
      ${table}
      ${area === 'theater' ? extra : ''}
      ${panels}</div>`;
  }


  // 玩家聊了多少：次数 / 段数 / 每段几次的合计、平均、中位数，和各项前几名
  const CHAT_METRICS = [
    { key: 'calls', name: '聊天次数', unit: '次', tip: '一位玩家的调用次数' },
    { key: 'sessions', name: '对话段数', unit: '段', tip: '一次启动游戏算一段，停了 15 分钟以上再切开' },
    { key: 'per_session', name: '每段长度', unit: '次 / 段', tip: '聊天次数 ÷ 对话段数' },
  ];
  const fmt1 = (v) => (v == null ? '—' : Number.isInteger(v) ? num(v) : Number(v).toFixed(1));
  function chatterHTML(ch, span) {
    if (!ch) return '';
    if (!ch.players) return `<div class="panel chp"><h4>玩家聊了多少</h4><div class="empty-hint">${esc(span)}没有正式版玩家聊过天。</div></div>`;
    const sum = ch.summary || {};
    const cards = CHAT_METRICS.map((m) => {
      const s = sum[m.key] || {};
      return `<div class="chm"><label data-tip="${esc(m.tip.replace('15', ch.gap_minutes || 15))}">${m.name}</label>
        <div class="chv"><div><small>${m.key === 'per_session' ? '整体' : '合计'}</small><b>${fmt1(s.total)}</b></div><div><small>平均</small><b>${fmt1(s.mean)}</b></div><div><small>中位数</small><b>${fmt1(s.median)}</b></div><div><small>最多</small><b>${fmt1(s.max)}</b></div></div></div>`;
    }).join('');
    const ranks = CHAT_METRICS.map((m) => {
      const list = (ch.top || {})[m.key] || [];
      const mx = Math.max(1, ...list.map((p) => p[m.key]));
      return `<div class="chr"><h5>${m.name}前 ${list.length} 名</h5>${list.map((p, i) => `<button class="chrow" data-statuser="${esc(p.user_id)}" data-tip="${esc((p.player_name || '未知玩家') + ' · ' + p.calls + ' 次 · ' + p.sessions + ' 段 · 每段 ' + p.per_session + ' 次')}">
        <span class="rk">${i + 1}</span><span class="nm ell">${esc(p.player_name || shortId(p.user_id))}</span>
        <span class="kwbar"><span class="tr"><span class="fl" style="width:${(p[m.key] / mx) * 100}%"></span></span><b>${fmt1(p[m.key])}</b></span></button>`).join('')}</div>`;
    }).join('');
    return `<div class="panel chp"><h4>玩家聊了多少<small>${num(ch.players)} 位玩家 · 只算正式版 · 点一位玩家看对话</small></h4>
      <div class="chms">${cards}</div><div class="chrs">${ranks}</div></div>`;
  }

  // 玩家怎么回话：每句话的来源占比、居民开场接没接上、各回话方式下一段聊多长
  const GROUP_NAME = { resident: '居民', cat: '猫' };
  function replyHTML(ch) {
    if (!ch || !ch.players) return '';
    const src = (ch.sources || []).map((g) => {
      const tot = g.items.reduce((a, x) => a + x.n, 0);
      const bars = g.items.filter((x) => x.n).map((x) => [`${x.name} · ${pct(x.n, tot)}%`, x.n]);
      return `<div class="rsg"><h5>回${GROUP_NAME[g.group]}<small>${num(tot)} 句</small></h5>${statBars(bars, '没有玩家话。', '', '句')}</div>`;
    }).join('');
    const o = ch.openers || {};
    const ot = (o.taken || 0) + (o.missed || 0);
    const op = ot ? `<p class="opn">居民主动开口 <b>${num(ot)}</b> 次：接上了 <b>${num(o.taken)}</b>（${pct(o.taken, ot)}%），没接上 <b>${num(o.missed)}</b>。<span class="dim">接上 = 10 分钟内玩家对这位居民说了话；没接上里“没选聊天、没看到”和“看到了没回”现在分不开。</span></p>` : '';
    const share = (v) => (v == null ? '—' : Math.round(v * 100) + '%');
    const row = (x) => `<tr><td>${esc(x.name)}</td><td class="r">${num(x.sessions)}</td><td class="r">${fmt1(x.turns_mean)}</td><td class="r">${fmt1(x.turns_median)}</td><td class="r">${share(x.long_share)}</td><td class="r">${fmt1(x.minutes_median)}</td></tr>`;
    const head = (t) => `<thead><tr><th>${t}</th><th class="r">段数</th><th class="r">平均句数</th><th class="r">句数中位数</th><th class="r">5 句以上</th><th class="r">时长中位数 · 分</th></tr></thead>`;
    const len = (ch.lengths || []).map((g) => `<div class="rlg"><h5>和${GROUP_NAME[g.group]}聊</h5>
      <table class="vt">${head('整段怎么回')}<tbody>${(g.by_mode || []).map(row).join('')}</tbody></table>
      <table class="vt">${head('第一句怎么回')}<tbody>${(g.by_first || []).map(row).join('')}</tbody></table></div>`).join('');
    return `<div class="panel chp"><h4>玩家怎么回话<small>只算正式版 · 来源按话的原文判断，玩家手打「你好」会算成按钮</small></h4><div class="rsgs">${src}</div>${op}</div>
      <div class="panel chp"><h4>回话方式和对话长度<small>句数 = 一段里玩家对居民或对猫说的话 · 时长 = 这些话从第一句到最后一句</small></h4><div class="rlgs">${len}</div>
        <p class="rnote">只是相关：聊得久的段更容易两种方式都用上，爱打字和爱点按钮的玩家本身也不一样。</p></div>`;
  }

  /* ═════════════ 成本总览 ═════════════ */
  const GROUP_COL = { chat: '#7ecbc6', theater: '#b7a6ea', auto: '#8fd3ea', memory: '#9fd6a6', diary: '#e8c89a', gen: '#f2a0b6', other: '#877b65' };
  const GROUP_ORDER = ['chat', 'theater', 'auto', 'memory', 'diary', 'gen', 'other'];
  // 能在「调用」里看原文的类别 → 所在区域
  const KIND_AREA = { cat_reply: 'chat', cat_act: 'chat', resident: 'chat', station: 'chat', cat_auto: 'background', episode: 'background',
    reflection: 'background', diary: 'background', live: 'theater', recap: 'theater', guess: 'theater', writer: 'theater', polish: 'theater',
    director: 'theater', impression: 'theater' };
  const yen2 = (v) => (v == null ? '—' : '¥' + Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const yenUnit = (v) => (v == null ? '未定价' : v >= 1 ? yen2(v) : '¥' + Number(v).toFixed(4));
  const tok = (n) => (n == null ? '—' : n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'k' : String(n));
  const change = (now, before) => {
    if (!before) return null;
    return Math.round(((now - before) / before) * 100);
  };
  const changeTag = (c, label) => (c == null ? `<small>${label}没有数据</small>` : `<small class="${c > 0 ? 'dn' : 'up'}">${label} ${c > 0 ? '+' : ''}${c}%</small>`);
  function costRange() {
    const today = bjDate();
    if (S.c.range === 'today') return [today, today];
    if (S.c.range === 'yesterday') { const y = shiftDate(today, -1); return [y, y]; }
    return [shiftDate(today, -(+S.c.range - 1)), today];
  }
  async function loadCost(quiet) {
    const t = ++S.c.tok;
    const el0 = $('#cost');
    if (el0 && S.c.loaded && !quiet) el0.classList.add('busy');
    const dev = 'dev=' + S.c.dev;
    const [start, end] = costRange();
    try {
      const [sum, kinds, players, anom] = await Promise.all([
        api(`cost/summary?days=${S.c.days}&${dev}`), api(`cost/kinds?start=${start}&end=${end}&${dev}`),
        api(`cost/players?day=${S.c.day}&${dev}`), api(`cost/anomalies?day=${bjDate()}&${dev}`)]);
      if (t !== S.c.tok) return;
      const first = !S.c.loaded;
      Object.assign(S.c, { sum, kinds, players, anom: anom.items, loaded: true });
      S.syncedAt = new Date().toISOString(); renderSync();
      const el = $('#cost');
      if (el && S.tab === 'cost') {
        const top = el.scrollTop;
        el.innerHTML = costHTML();
        el.scrollTop = top;
        if (!first) $$('[data-num]', el).forEach((n) => { if (n.dataset.num !== (S.c.prevNums || {})[n.dataset.k]) { n.classList.remove('bump'); void n.offsetWidth; n.classList.add('bump'); } });
        S.c.prevNums = Object.fromEntries($$('[data-num]', el).map((n) => [n.dataset.k, n.dataset.num]));
      }
    } catch (e) {
      const el = $('#cost');
      if (el && !S.c.loaded) el.innerHTML = `<div class="mid-empty pop">${stageArt('c')}<h2>成本读取失败</h2><p>${esc(e.message)}</p></div>`;
      if (!quiet) toast('成本读取失败：' + e.message, 'err');
    } finally {
      const el = $('#cost');
      if (el && t === S.c.tok) el.classList.remove('busy');
    }
  }
  async function toggleTimeline(user, T) {
    if (S.c.open === user) {
      const box = $('.ctl');
      popOut(box, () => { S.c.open = null; S.c.tl = null; const el = $('#cost'); if (el) el.innerHTML = costHTML(); });
      return;
    }
    S.c.open = user; S.c.tl = null;
    const el = $('#cost');
    if (el) { const top = el.scrollTop; el.innerHTML = costHTML(); el.scrollTop = top; }
    try {
      const tl = await api(`cost/timeline?user_id=${encodeURIComponent(user)}&day=${S.c.day}`);
      if (S.c.open !== user) return;
      S.c.tl = tl;
      const box = $('.ctl');
      if (box) { box.outerHTML = timelineHTML(); }
    } catch (e) { refuse(T); toast('流水读取失败：' + e.message, 'err'); }
  }
  function timelineHTML() {
    if (!S.c.tl) return `<tr class="ctl"><td colspan="7">${loadingBlock('正在读取这位玩家的调用流水…')}</td></tr>`;
    const calls = S.c.tl.calls || [];
    // 同一类连续调用合并成一行：循环空转一眼能看出来
    const runs = [];
    for (const c of calls) {
      const last = runs[runs.length - 1];
      if (last && last.kind === c.kind && new Date(c.at) - new Date(last.to) < 180e3) { last.n++; last.to = c.at; last.cost += c.cost_cny || 0; last.inp += c.input_tokens || 0; last.err += c.status === 'ok' ? 0 : 1; }
      else runs.push({ kind: c.kind, name: c.name, group: c.group, from: c.at, to: c.at, n: 1, cost: c.cost_cny || 0, inp: c.input_tokens || 0, err: c.status === 'ok' ? 0 : 1, tool: c.tool });
    }
    const shown = runs.slice(0, 300);
    return `<tr class="ctl"><td colspan="7"><div class="ctl-in unfold"><div class="ctl-h">${num(calls.length)} 次调用 · 连续 3 分钟内的同类调用合并成一行</div>
      <div class="ctl-rows">${shown.map((r) => `<div class="ctl-r${r.n >= 10 ? ' hot' : ''}"><span class="mono dim">${bjTime(r.from)}${r.n > 1 ? ' – ' + bjTime(r.to) : ''}</span>
        <span class="kd" style="--kc:${GROUP_COL[r.group] || '#877b65'}"><i></i>${esc(r.name)}</span><span class="mono dim ell">${esc(r.tool || '')}</span>
        <b>${r.n > 1 ? '× ' + r.n : ''}</b><span class="r">${tok(r.inp)}</span><span class="r">${yenUnit(r.cost)}</span><span class="r${r.err ? ' bad' : ' dim'}">${r.err ? r.err + ' 失败' : ''}</span></div>`).join('')}
      ${runs.length > shown.length ? `<div class="dim">还有 ${runs.length - shown.length} 段没显示</div>` : ''}</div></div></td></tr>`;
  }
  function costHTML() {
    const s = S.c.sum, k = S.c.kinds, pl = S.c.players;
    if (!s || !k || !pl) return loadingBlock('正在汇总成本…');
    const K = s.kpi, t = K.today, y = K.yesterday;
    const kpi = (label, value, sub, key, cls = '') => `<div class="kpi ${cls}"><label>${label}</label><b data-num="${esc(value)}" data-k="${key}">${value}</b>${sub}</div>`;
    const errRate = t.n ? Math.round((t.errors / t.n) * 1000) / 10 : null;
    const kpis = [
      kpi('今日成本', yen2(t.cost), `<small>按目前速度全天约 ${yen2(K.projected_today)}${s.budget ? ' · 预算 ' + yen2(s.budget) : ''}</small>`, 'today', 'hero'),
      kpi('昨日成本', yen2(y.cost), changeTag(change(y.cost, K.yesterday_week_ago.cost), '比上周同日'), 'y'),
      kpi('近 7 天日均', yen2(K.avg7), '<small>不含今天</small>', 'avg'),
      kpi('人均成本（今日）', t.users ? yen2(t.cost / t.users) : '—', `<small>${num(t.users)} 位玩家有调用</small>`, 'per'),
      kpi('今日调用', num(t.n), `<small class="${errRate > 3 ? 'dn' : ''}">失败率 ${errRate == null ? '—' : errRate + '%'}</small>`, 'n'),
      kpi('缓存命中率', t.inp ? Math.round((t.cached / t.inp) * 1000) / 10 + '%' : '—', `<small>Jev 接管 ${num(t.jev)} 次</small>`, 'cache'),
    ];
    const anom = S.c.anom || [];
    const anomHTML = anom.length ? `<div class="panel canom pop"><h4>今天的异常<small>${anom.length} 条 · 新出现的会发到飞书</small></h4>${anom.map((a) => `<div class="ca ca-${a.level}"><i></i><span>${esc(a.text)}</span>${a.user_id ? `<button class="chipbtn" data-cuser="${esc(a.user_id)}" title="${esc(a.user_id)} · 看这位玩家今天的调用流水">${a.player_name ? `<b>${esc(a.player_name)}</b> · ` : ''}${esc(shortId(a.user_id))}</button>` : ''}</div>`).join('')}</div>` : '';
    const notes = [];
    if (s.assumed) notes.push(`${s.assumed.from} – ${s.assumed.to} 有一部分数据是从 conversations.db 补回来的，那时没有记模型，按 gemini-3.5-flash-lite 计价。`);
    for (const u of s.unpriced || []) notes.push(`模型「${esc(u.model || '空')}」（${esc(u.provider)}）有 ${num(u.n)} 次调用没有价格，成本暂按 0 计，需要补价格表。`);
    // 每日柱状图：按分组堆叠
    const max = Math.max(1, ...s.daily.map((d) => d.cost));
    const ann = Object.fromEntries((s.annotations || []).map((a) => [a.day, a.text]));
    const bars = s.daily.map((d) => {
      const segs = GROUP_ORDER.filter((g) => d.groups[g] > 0).map((g) => `<span class="cseg" style="--kc:${GROUP_COL[g]};height:${(d.groups[g] / max) * 100}%" data-tip="${d.day} · ${esc(s.groups[g])}：${yen2(d.groups[g])}（${Math.round((d.groups[g] / d.cost) * 100)}%）"></span>`).join('');
      return `<div class="ccol${d.day === s.today ? ' today' : ''}" data-tip="${d.day}：${yen2(d.cost)} · ${num(d.n)} 次 · ${num(d.users)} 位玩家">
        ${ann[d.day] ? `<span class="cann" data-tip="${d.day}：${esc(ann[d.day])}">▼</span>` : ''}<span class="cv">${d.cost >= 1 ? Math.round(d.cost) : ''}</span>
        <div class="cstack">${segs}</div><span class="cd">${d.day.slice(5)}</span></div>`;
    }).join('');
    const legend = GROUP_ORDER.map((g) => `<span class="kd" style="--kc:${GROUP_COL[g]}"><i></i>${esc(s.groups[g])}</span>`).join('');
    // 分类明细
    const rangeName = { today: '今天', yesterday: '昨天', 7: '近 7 天', 30: '近 30 天' }[S.c.range];
    const rows = (k.kinds || []).map((x) => {
      const c = change(x.cost, x.prev_cost);
      const er = x.n ? Math.round((x.errors / x.n) * 1000) / 10 : 0;
      const ver = (k.versions || []).filter((v) => v.kind === x.kind);
      return `<tr class="vrow-a" data-ckind="${esc(x.kind)}" title="${esc(KIND_AREA[x.kind] ? '点击查看这一类的调用原文' : '这一类只记成本')}${ver.length ? '\n版本：' + ver.slice(0, 6).map((v) => (v.version || '未标版本') + ' · ' + v.model + ' · ' + yen2(v.cost)).join('\n') : ''}">
        <td><span class="kd" style="--kc:${GROUP_COL[x.group] || '#877b65'}"><i></i>${esc(x.name)}</span><span class="dim cgrp">${esc(x.group_name)}</span></td>
        <td class="r">${num(x.n)}</td><td class="r">${num(x.users)}</td><td class="r">${x.users ? (x.n / x.users).toFixed(1) : '—'}</td>
        <td class="r">${tok(x.inp)}</td><td class="r">${tok(x.out)}</td><td class="r">${x.inp ? Math.round((x.cached / x.inp) * 100) + '%' : '—'}</td>
        <td class="r strong">${yen2(x.cost)}${x.unpriced ? `<span class="badc" data-tip="${x.unpriced} 次没有价格"> *</span>` : ''}</td>
        <td><span class="bar"><span class="tr"><span class="fl" style="width:${Math.max(1, x.share * 100)}%;background:${GROUP_COL[x.group] || '#877b65'}"></span></span><b>${Math.round(x.share * 1000) / 10}%</b></span></td>
        <td class="r">${yenUnit(x.n ? x.cost / x.n : null)}</td><td class="r">${secs(x.p50_ms)}<span class="dim"> / ${secs(x.p90_ms)}</span></td>
        <td class="r${er > 3 ? ' badc' : ''}">${er}%</td><td class="r ${c == null ? 'dim' : c > 0 ? 'badc' : 'okc'}">${c == null ? '新' : (c > 0 ? '+' : '') + c + '%'}</td></tr>`;
    }).join('');
    const kindTable = rows ? `<table class="vt ct"><thead><tr><th>类别</th><th class="r">调用</th><th class="r">玩家</th><th class="r">人均次数</th><th class="r">输入 token</th><th class="r">输出 token</th><th class="r">缓存率</th><th class="r">成本</th><th>占比</th><th class="r">单次成本</th><th class="r">P50 / P90 耗时</th><th class="r">失败率</th><th class="r">比上期</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<div class="empty-hint">${rangeName}没有调用。</div>`;
    // 玩家消耗榜
    const per = (pl.players || []).map((p) => p.per_hour).sort((a, b) => a - b);
    const hotLine = Math.max(2, (per[Math.floor(per.length / 2)] || 0) * 4);
    const today = bjDate();
    const dayTag = S.c.day === today ? '今天' : S.c.day === shiftDate(today, -1) ? '昨天' : '';
    const prow = (pl.players || []).map((p) => `<tr class="vrow-a${S.c.open === p.user_id ? ' on' : ''}" data-cuser="${esc(p.user_id)}" title="点击展开这位玩家当天的调用流水">
        <td title="${esc(p.user_id)}">${p.player_name ? `<b class="unm">${esc(p.player_name)}</b> <span class="mono dim">${esc(shortId(p.user_id))}</span>` : `<span class="mono">${esc(shortId(p.user_id))}</span>`}</td><td class="dim ell" style="max-width:180px">${esc((p.clients || '').split(',').map(prettyClient).join('、'))}</td>
        <td class="r">${num(p.n)}</td><td class="r strong">${yen2(p.cost)}</td>
        <td class="r${p.per_hour > hotLine ? ' badc' : ''}" data-tip="只算 Gemini 调用：第一次到最后一次之间 ${p.hours.toFixed(1)} 小时（人物生成按单计，不算进来）">${p.per_hour ? yen2(p.per_hour) + '/时' : '—'}</td>
        <td><div class="ttop">${p.top.map((x) => `<span>${esc(x.name)}<b>${yen2(x.cost)}</b></span>`).join('')}</div></td>
        <td class="r dim">${bjTime(p.first)} – ${bjTime(p.last)}</td></tr>${S.c.open === p.user_id ? timelineHTML() : ''}`).join('');
    const ptable = prow ? `<table class="vt ct"><thead><tr><th>玩家</th><th>客户端</th><th class="r">调用</th><th class="r">成本</th><th class="r">每小时调用成本</th><th>花得最多的类别</th><th class="r">时间段</th></tr></thead><tbody>${prow}</tbody></table>`
      : `<div class="empty-hint">这一天没有调用。</div>`;
    return `<div class="${S.c.prevNums ? '' : 'fade '}st-cost">
      <div class="st-head"><div><h2><span class="sti">¥</span>AI 成本总览</h2><p>走 router 的每一次 Gemini 调用 + NAS 上的人物 / 猫皮生成订单；人民币，按北京时间切日，约 1 分钟延迟。</p></div><span class="sp"></span>
        <div class="seg-switch">${[['0', '正式版'], ['1', '开发版'], ['all', '全部']].map(([v, n]) => `<button data-cdev="${v}" class="${S.c.dev === v ? 'on' : ''}">${n}</button>`).join('')}</div></div>
      ${notes.map((n) => `<div class="cnote">${n}</div>`).join('')}
      <div class="kpis">${kpis.join('')}</div>
      ${anomHTML}
      <div class="panel cchart-p"><h4>每日成本<small>按类别分组堆叠 · ▼ 是改动日期</small><span class="sp"></span>
        <span class="seg-switch sm">${[7, 30, 90].map((d) => `<button data-cdays="${d}" class="${S.c.days === d ? 'on' : ''}">${d} 天</button>`).join('')}</span></h4>
        <div class="cchart" style="--cols:${s.daily.length}">${bars}</div><div class="clegend">${legend}</div></div>
      <div class="panel"><h4>分类明细<small>${rangeName} · 合计 ${yen2(k.total)} · 「比上期」对比前 ${k.prev[0]} – ${k.prev[1]}</small><span class="sp"></span>
        <span class="seg-switch sm">${[['today', '今天'], ['yesterday', '昨天'], ['7', '7 天'], ['30', '30 天']].map(([v, n]) => `<button data-crange="${v}" class="${S.c.range === v ? 'on' : ''}">${n}</button>`).join('')}</span></h4>${kindTable}</div>
      <div class="panel"><h4>玩家消耗榜<small>当天花得最多的 20 位 · 每小时成本标红的多半是循环在空转</small><span class="sp"></span>
        <span class="cdate"><button class="dnav" data-cdshift="-1" title="前一天">‹</button><b>${S.c.day}</b><em>${dayTag}</em><button class="dnav" data-cdshift="1" title="后一天"${S.c.day >= today ? ' aria-disabled="true"' : ''}>›</button></span></h4>${ptable}</div>
    </div>`;
  }

  /* ═════════════ 事件 ═════════════ */
  let qTimer = null;
  const SEL = '[data-gal],[data-galc],[data-galpick],[data-ftoggle],[data-pl],[data-plall],[data-ses],[data-psort],[data-statuser],[data-tab],[data-refresh],[data-fv],[data-fd],[data-ferr],[data-fsaid],[data-dshift],[data-dall],[data-fclear],[data-clearuser],.card[data-id],[data-goto],[data-copy],[data-copylink],[data-onlyuser],[data-sec],[data-secall],[data-om],[data-params],.ln,[data-v],[data-tag],[data-ltag],[data-lsave],[data-lclose],[data-ldel],[data-jump],[data-days],[data-statver],button[data-area],[data-fflag],[data-fkw],[data-clearkw],[data-statkw],[data-statq],[data-cdays],[data-cdev],[data-crange],[data-cdshift],[data-cuser],[data-ckind]';
  function setArea(area) {
    if (S.tab === 'cost' && AREA_IDS.includes(area)) { S.tab = 'calls'; if (area === S.area) { writeUrl(); renderView(); loadList(false); return; } }
    if (area === S.area || !AREA_IDS.includes(area)) return;
    if (noteTimer) saveLabel();
    S.area = area; S.tags = tagsFor(area);
    for (const k of ['kind', 'version', 'client', 'flag', 'keyword', 'verdict', 'error', 'said']) S.f[k] = '';
    S.sel = null; S.call = null; S.model = null; S.callError = null; S.selLine = null; S.ldraft = null;
    S.items = []; S.total = 0; S.cost = 0; S.counts = {}; S.listLoaded = false; S.stats = null;
    S.facets = null;
    writeUrl(); renderView(); loadFacets();
    if (S.tab === 'stats') loadStats(); else loadList(false);
  }
  app.addEventListener('click', (ev) => {
    const T = ev.target.closest(SEL);
    if (!T) return;
    const d = T.dataset;
    if (T.getAttribute('aria-disabled') === 'true') { refuse(T); return; }
    if (d.area && T.tagName === 'BUTTON') return setArea(d.area);
    if (d.ftoggle != null) {
      S.fopen = !S.fopen;
      localStorage.setItem('theater.filters.open', S.fopen ? '1' : '0');
      renderFilters();
      return;
    }
    if (d.gal) return openGallery(d.gal);
    if (d.galc) return openGallery(d.galu, d.galc);
    if (d.galpick != null) { if (S.gal) { S.gal.pick = d.galpick; renderDetail(); } return; }
    // a player's line: open (or close) their sessions; opening it also shows their characters (the gallery)
    if (d.pl) {
      if (S.openPl.has(d.pl)) { S.openPl.delete(d.pl); renderList(); renderCount(); return; }
      S.openPl.add(d.pl); S.enterPl.add(d.pl); renderCount();
      return openGallery(d.pl);
    }
    if (d.plall != null) {
      if (d.plall === '1') S.groups.forEach((p) => { if (!S.openPl.has(p.user_id)) { S.openPl.add(p.user_id); S.enterPl.add(p.user_id); } });
      else S.openPl.clear();
      renderList(); renderCount(); return;
    }
    if (d.ses) return selectSession(d.ses);
    if (d.psort) {
      if (S.psort === d.psort) return;
      S.psort = d.psort; localStorage.setItem('theater.chat.sort', d.psort);
      sortGroups(); buildItems(); renderCount(); renderList();
      const l = $('#list'); if (l) l.scrollTop = 0;
      return;
    }
    if (d.fflag != null) return setFilter('flag', S.f.flag === d.fflag && d.fflag ? '' : d.fflag);
    if (d.fkw) {
      if (S.f.keyword === d.fkw) { refuse(T); toast('已经只看这个话题了'); return; }
      setFilter('keyword', d.fkw); toast(`只看话题「${d.fkw}」`);
      if (S.call) rerenderMid();
      return;
    }
    if (d.clearkw != null) { const el = T.closest('.fuser'); popOut(el, () => setFilter('keyword', '')); return; }
    if (d.statuser) {
      for (const k of FILTER_KEYS) S.f[k] = '';
      S.f.date = ''; S.f.user_id = d.statuser;
      S.sel = null; S.call = null; S.model = null;
      S.tab = 'calls'; writeUrl(); renderView(); loadList();
      return;
    }
    if (d.statkw || d.statq) {
      for (const k of FILTER_KEYS) S.f[k] = '';
      S.f.date = '';
      if (d.statkw) S.f.keyword = d.statkw; else S.f.q = d.statq;
      S.tab = 'calls'; writeUrl(); renderView(); loadList();
      return;
    }
    if (d.tab) {
      if (S.tab !== d.tab) {
        if (noteTimer) saveLabel();
        S.tab = d.tab; writeUrl(); renderView();
        if (S.tab === 'cost') loadCost(); else if (S.tab === 'stats') loadStats(); else if (!S.listLoaded) loadList(); else loadList(true);
      }
      return;
    }
    if (d.cdays) { S.c.days = +d.cdays; writeUrl(); loadCost(); return; }
    if (d.cdev != null) { S.c.dev = d.cdev; S.c.open = null; S.c.tl = null; writeUrl(); loadCost(); return; }
    if (d.crange) { S.c.range = d.crange; writeUrl(); loadCost(); return; }
    if (d.cdshift) { const nd = shiftDate(S.c.day, +d.cdshift); if (nd > bjDate()) { refuse(T); return; } S.c.day = nd; S.c.open = null; S.c.tl = null; writeUrl(); loadCost(); return; }
    if (d.cuser) { toggleTimeline(d.cuser, T); return; }
    if (d.ckind) {
      const area = KIND_AREA[d.ckind];
      if (!area) { refuse(T); toast('这一类没有存原文，只能看成本'); return; }
      for (const k of FILTER_KEYS) S.f[k] = '';
      S.area = area; S.tags = tagsFor(area); S.f.kind = d.ckind; S.f.date = S.c.range === 'yesterday' ? shiftDate(bjDate(), -1) : S.c.range === 'today' ? bjDate() : '';
      S.tab = 'calls'; S.items = []; S.listLoaded = false; S.facets = null; S.stats = null;
      writeUrl(); renderView(); loadFacets(); loadList();
      if (area === 'background') toast('后台生成只抽样保存了一部分原文');
      return;
    }
    if (d.refresh != null) { T.classList.remove('spin'); void T.offsetWidth; T.classList.add('spin'); refresh(false); return; }
    if (d.fv != null) return setFilter('verdict', d.fv);
    if (d.fd != null) return setFilter('dev', d.fd);
    if (d.ferr != null) return setFilter('error', S.f.error === '1' ? '' : '1');
    if (d.fsaid != null) return setFilter('said', S.f.said === '1' ? '' : '1');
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
    if (d.star) return toggleStar();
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
    else if (k === 's') toggleStar();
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
    if (S.tab === 'cost') return loadCost(true);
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
  if (S.tab === 'cost') loadCost();
  else if (S.tab === 'stats') loadStats();
  else loadList(false).then(() => { if (S.sel) select(S.sel); });
})();
