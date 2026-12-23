/* 《喵呜桌面伙伴》独立数据监控台前端应用（纯原生 JS，零构建、零外部依赖，严格遵守 CSP script-src 'self'） */
'use strict';

(function () {
  const root = document.getElementById('app');
  if (!root) return; // 登录页仅复用样式表

  const USER = document.body.dataset.user || '';
  const REFRESH_MS = 60000;

  // 应用全局状态
  const S = {
    tab: 'overview', // overview | features | health | replay
    filters: {
      days: '14',
      platform: 'meowu_desktop',
      tb: 'all',
      build: 'all',
      audience: 'external',
    },
    facets: null,
    overview: null,
    features: null,
    players: null,
    sessions: null,
    replayMode: 'sessions', // sessions | players
    playerSearch: '',
    playerSort: 'last_seen',
    selectedPlayer: '',
    selectedSessionId: '',
    sessionDetail: null,
    hidePulse: true,
    trendMetric: 'players', // players | eff_min
    panelSort: { key: 'opens', dir: -1 },
    loading: false,
    error: '',
    lastSync: '',
  };

  // ==================== 基础工具函数 ====================
  const esc = (v) =>
    String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const fmtNum = (n) => (n == null ? '—' : Number(n).toLocaleString('zh-CN'));
  const fmtPct = (v) => (v == null ? '—' : Number(v).toFixed(1) + '%');

  // 将秒数格式化为可读的中文时长（如 45s / 8.5m / 2.1h）
  const fmtDur = (sec) => {
    if (sec == null) return '—';
    const v = Number(sec);
    if (v < 60) return Math.round(v) + 's';
    if (v < 3600) return (v / 60).toFixed(1) + 'm';
    return (v / 3600).toFixed(2) + 'h';
  };

  const fmtMs = (ms) => {
    if (ms == null) return '—';
    const v = Number(ms);
    return v >= 1000 ? (v / 1000).toFixed(2) + 's' : Math.round(v) + 'ms';
  };

  const buildQuery = (extra) => {
    const p = new URLSearchParams();
    Object.entries(S.filters).forEach(([k, v]) => {
      if (v != null && v !== '') p.set(k, v);
    });
    if (extra) {
      Object.entries(extra).forEach(([k, v]) => {
        if (v != null && v !== '') p.set(k, String(v));
      });
    }
    return p.toString();
  };

  async function apiGet(path) {
    const resp = await fetch('/desktop/api/' + path, {
      credentials: 'same-origin',
      cache: 'no-store',
    });
    if (resp.status === 401) {
      window.location.reload();
      throw new Error('登录已过期');
    }
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || '请求失败 HTTP ' + resp.status);
    }
    return data;
  }

  // ==================== 数据拉取调度 ====================
  async function loadFacets() {
    S.facets = await apiGet('facets');
    // 若数据库里存在批次数据但当前 platform=meowu_desktop 下暂无记录，仍保留默认选项并在空态提示用户切换
  }

  async function loadCurrentTab(silent) {
    if (!silent) {
      S.loading = true;
      S.error = '';
      render();
    }
    try {
      const q = buildQuery();
      if (!S.facets) {
        S.facets = await apiGet('facets');
      }
      if (S.tab === 'overview') {
        S.overview = await apiGet('overview?' + q);
      } else if (S.tab === 'features' || S.tab === 'health') {
        const [ov, ft] = await Promise.all([
          apiGet('overview?' + q),
          apiGet('features?' + q),
        ]);
        S.overview = ov;
        S.features = ft;
      } else if (S.tab === 'replay') {
        const [pl, ss] = await Promise.all([
          apiGet('players?' + buildQuery({ q: S.playerSearch, sort: S.playerSort, limit: 120 })),
          apiGet('sessions?' + buildQuery({ player_id: S.selectedPlayer, limit: 100 })),
        ]);
        S.players = pl;
        S.sessions = ss;
        // 自动打开首条会话方便立即预览回放
        if (!S.selectedSessionId && ss.items && ss.items.length > 0) {
          S.selectedSessionId = ss.items[0].session_id;
          S.sessionDetail = await apiGet('session/' + encodeURIComponent(S.selectedSessionId));
        } else if (S.selectedSessionId) {
          S.sessionDetail = await apiGet('session/' + encodeURIComponent(S.selectedSessionId)).catch(() => null);
        }
      }
      const now = new Date();
      const pad = (x) => String(x).padStart(2, '0');
      S.lastSync = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
      S.error = '';
    } catch (err) {
      S.error = err.message || String(err);
    } finally {
      S.loading = false;
      render();
    }
  }

  async function selectSession(sid) {
    if (!sid) return;
    S.selectedSessionId = sid;
    S.loading = true;
    render();
    try {
      S.sessionDetail = await apiGet('session/' + encodeURIComponent(sid));
    } catch (err) {
      S.error = err.message || String(err);
    } finally {
      S.loading = false;
      render();
    }
  }

  // ==================== 通用渲染组件 ====================
  function renderTopBar() {
    const tabs = [
      ['overview', '总览与留存'],
      ['features', '功能偏好与玩法'],
      ['health', '受阻与健康度'],
      ['replay', '玩家与会话回放'],
    ];
    const exportHref = '/desktop/api/export.md?' + buildQuery();
    return `
      <header class="topbar">
        <div class="brand">
          <span class="brand-mark">喵</span>
          <span>喵呜桌面伙伴 <small>行为监控台</small></span>
        </div>
        <nav class="tabs" role="tablist">
          ${tabs.map(([id, lbl]) => `<button type="button" data-tab="${id}" class="${S.tab === id ? 'on' : ''}">${lbl}</button>`).join('')}
        </nav>
        <div class="sp"></div>
        <div class="top-links">
          <a class="pill-link gold" href="${esc(exportHref)}">导出 Markdown 报告</a>
          <a class="pill-link" href="/theater">AI 监控台</a>
          <a class="pill-link" href="/bugs">Bug 看板</a>
          <button type="button" class="icon-btn" data-action="refresh">刷新</button>
          <span class="sync-meta">同步 <b>${esc(S.lastSync || '—')}</b></span>
          <span class="sync-meta">账号 <b>${esc(USER)}</b></span>
          <a class="pill-link" href="/desktop/logout">退出</a>
        </div>
      </header>
    `;
  }

  function renderFilterBar() {
    const dayOpts = [
      ['1', '今天'],
      ['7', '7天'],
      ['14', '14天'],
      ['30', '30天'],
      ['90', '90天'],
      ['all', '全部'],
    ];
    const audOpts = [
      ['external', '外部测试玩家'],
      ['internal', '仅内部调试'],
      ['all', '全部流量'],
    ];
    const f = S.facets || { tbs: [], platforms: [], builds: [] };
    const tbOptions = [
      `<option value="all"${S.filters.tb === 'all' ? ' selected' : ''}>全部批次</option>`,
      ...(f.tbs || []).map(
        (t) =>
          `<option value="${esc(t.value)}"${S.filters.tb === t.value ? ' selected' : ''}>${esc(t.label)} (${t.players}人 / ${t.sessions}会话)</option>`
      ),
    ].join('');

    const platValues = new Map();
    platValues.set('meowu_desktop', '喵呜桌面 (meowu_desktop)');
    (f.platforms || []).forEach((p) => {
      if (!platValues.has(p.value)) platValues.set(p.value, `${p.value} (${p.sessions})`);
    });
    const platOptions = [
      ...Array.from(platValues.entries()).map(
        ([v, lbl]) => `<option value="${esc(v)}"${S.filters.platform === v ? ' selected' : ''}>${esc(lbl)}</option>`
      ),
      `<option value="all"${S.filters.platform === 'all' ? ' selected' : ''}>全部平台 (含网页版)</option>`,
    ].join('');

    const buildOptions = [
      `<option value="all"${S.filters.build === 'all' ? ' selected' : ''}>全部版本</option>`,
      ...(f.builds || []).map(
        (b) => `<option value="${esc(b.value)}"${S.filters.build === b.value ? ' selected' : ''}>${esc(b.value)} (${b.sessions})</option>`
      ),
    ].join('');

    return `
      <div class="filterbar">
        <div class="seg" aria-label="时间范围">
          ${dayOpts.map(([v, l]) => `<button type="button" data-days="${v}" class="${S.filters.days === v ? 'on' : ''}">${l}</button>`).join('')}
        </div>
        <label class="fsel ${S.filters.tb !== 'all' ? 'active' : ''}">
          <span>批次</span>
          <select data-filter="tb">${tbOptions}</select>
        </label>
        <label class="fsel ${S.filters.platform !== 'all' ? 'active' : ''}">
          <span>平台</span>
          <select data-filter="platform">${platOptions}</select>
        </label>
        <label class="fsel ${S.filters.build !== 'all' ? 'active' : ''}">
          <span>版本</span>
          <select data-filter="build">${buildOptions}</select>
        </label>
        <div class="seg" aria-label="人群口径">
          ${audOpts.map(([v, l]) => `<button type="button" data-audience="${v}" class="${S.filters.audience === v ? 'on' : ''}">${l}</button>`).join('')}
        </div>
        <div class="sp"></div>
        <span class="sync-meta">最新事件 <b>${esc((S.facets && S.facets.last_event_bj) || '—')}</b></span>
      </div>
    `;
  }

  function renderEmptyGuide(schemaReady) {
    if (schemaReady === false) {
      return `
        <div class="empty-box">
          <h3>数据库尚未初始化 lumina_* 埋点表</h3>
          <p>请在服务器执行一次迁移脚本后刷新本页面：</p>
          <pre class="code-block">python3 -m tools.telemetry_database --apply</pre>
        </div>
      `;
    }
    const hintAll =
      S.filters.audience === 'external'
        ? '如果你正在本机编辑器或 Debug 构建里自测，客户端默认会打标 internal=true，请先切换上方「仅内部调试」或「全部流量」查看！'
        : '当前筛选条件下还没有收到埋点事件。';
    return `
      <div class="empty-box">
        <h3>暂无符合条件的桌面端埋点数据</h3>
        <p>${esc(hintAll)}</p>
        <p>发给朋友测试时，先在服务器 <code>.env</code> 的 <code>LUMINA_INGEST_TOKENS</code> 追加一个测试令牌，再用下面命令打包：</p>
        <pre class="code-block">powershell -ExecutionPolicy Bypass -File scripts\\tools\\build_win64.ps1 -AnalyticsToken "&lt;你的Token&gt;" -AnalyticsBatch "md-friends-1"</pre>
      </div>
    `;
  }

  // ==================== 纯 SVG 每日活跃趋势图 ====================
  function renderTrendSvg(days) {
    if (!days || days.length === 0) {
      return '<div class="dim">暂无每日趋势数据</div>';
    }
    const W = 680;
    const H = 190;
    const padL = 36;
    const padR = 14;
    const padT = 18;
    const padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const metric = S.trendMetric;
    const vals = days.map((d) => Number(d[metric] || 0));
    const maxV = Math.max(1, ...vals);
    const barW = Math.max(6, Math.min(30, (plotW / Math.max(1, days.length)) * 0.56));
    const stepX = days.length === 1 ? plotW : plotW / days.length;

    const gridLines = [0, 0.5, 1]
      .map((r) => {
        const y = padT + plotH * (1 - r);
        const lbl = Math.round(maxV * r);
        return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="rgba(241,232,212,0.08)" stroke-dasharray="3 3"/>
                <text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#877b65" font-size="10.5">${lbl}</text>`;
      })
      .join('');

    const bars = days
      .map((d, i) => {
        const v = Number(d[metric] || 0);
        const h = (v / maxV) * plotH;
        const cx = padL + stepX * i + stepX / 2;
        const x = cx - barW / 2;
        const y = padT + plotH - h;
        const color = metric === 'players' ? '#7ecbc6' : '#f0c95a';
        const subH = metric === 'players' ? (Number(d.new_players || 0) / maxV) * plotH : 0;
        const showLabel = days.length <= 14 || i % Math.ceil(days.length / 10) === 0 || i === days.length - 1;
        return `
          <g class="trend-bar" data-tip="${esc(d.date)} · 活跃 ${d.players} 人（新增 ${d.new_players}）· ${d.sessions} 会话 · 有效 ${d.eff_min} 分钟">
            <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, h).toFixed(1)}" rx="4" fill="${color}" opacity="0.82"/>
            ${subH > 0 ? `<rect x="${x.toFixed(1)}" y="${(padT + plotH - subH).toFixed(1)}" width="${barW.toFixed(1)}" height="${subH.toFixed(1)}" rx="3" fill="#f0c95a"/>` : ''}
            ${showLabel ? `<text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#877b65" font-size="10.5">${esc(d.date.slice(5))}</text>` : ''}
          </g>
        `;
      })
      .join('');

    return `
      <svg class="svg-chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="每日趋势图">
        ${gridLines}
        ${bars}
      </svg>
      <div class="chart-tip" id="trend-tip">将鼠标移至柱条查看每日详细指标${metric === 'players' ? '（青色=总活跃玩家，金色=当日新玩家）' : '（金色=当日累计有效陪伴分钟）'}</div>
    `;
  }

  // ==================== Tab 1：总览与留存 ====================
  function renderOverview() {
    const ov = S.overview;
    if (!ov) return '<div class="dim">正在加载总览数据...</div>';
    if (ov.schema_ready === false || !ov.kpis || ov.kpis.sessions === 0) {
      return renderEmptyGuide(ov.schema_ready);
    }
    const k = ov.kpis;
    const dev = ov.input_devices || {};
    const stTime = dev.state_time || {};
    const totalStateS = Math.max(1, Number(stTime.eff_s || 0) + Number(stTime.afk_s || 0) + Number(stTime.bg_s || 0));
    const effRatio = ((Number(stTime.eff_s || 0) / totalStateS) * 100).toFixed(1);
    const afkRatio = ((Number(stTime.afk_s || 0) / totalStateS) * 100).toFixed(1);
    const bgRatio = ((Number(stTime.bg_s || 0) / totalStateS) * 100).toFixed(1);

    const kpisHtml = `
      <section class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label"><span>独立玩家</span><span class="tag teal">匿名去重</span></div>
          <div class="kpi-val teal">${fmtNum(k.players)}</div>
          <div class="kpi-sub">全新存档 ${fmtNum(k.new_save_sessions)} 次</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>总会话数</span>${k.active_sessions > 0 ? `<span class="tag green">在线 ${k.active_sessions}</span>` : ''}</div>
          <div class="kpi-val">${fmtNum(k.sessions)}</div>
          <div class="kpi-sub">首会话 ${fmtNum(k.first_sessions)} · 事件 ${fmtNum(k.total_events)}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>有效陪伴 P50</span><span class="tag gold">核心留存</span></div>
          <div class="kpi-val gold">${fmtDur(k.p50_eff_s)}</div>
          <div class="kpi-sub">P90 ${fmtDur(k.p90_eff_s)} · 累计 ${fmtDur(k.total_eff_s)}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>24h 回访率</span></div>
          <div class="kpi-val green">${k.return_24h_pct != null ? fmtPct(k.return_24h_pct) : '待满24h'}</div>
          <div class="kpi-sub">回访 ${k.return_24h_num || 0} / 满24h样本 ${k.return_24h_den || 0}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>6步引导完赛率</span></div>
          <div class="kpi-val">${fmtPct(k.tutorial_done_pct)}</div>
          <div class="kpi-sub">完赛 ${k.tutorial_done_players || 0} / 进入 ${k.tutorial_entered_players || 0}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>启动加载 P50</span></div>
          <div class="kpi-val">${fmtMs(k.p50_load_ms)}</div>
          <div class="kpi-sub">首输入中位 ${fmtMs(k.p50_first_input_ms)}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>键鼠/笔总敲击</span></div>
          <div class="kpi-val">${fmtNum(k.total_inputs)}</div>
          <div class="kpi-sub">键 ${fmtPct(dev.keyboard_pct)} · 鼠 ${fmtPct(dev.mouse_pct)} · 笔 ${fmtPct(dev.pen_pct)}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label"><span>受阻 / 技术报错</span></div>
          <div class="kpi-val ${k.error_count > 0 ? 'seal' : ''}">${fmtNum(k.refused_count)} / ${fmtNum(k.error_count)}</div>
          <div class="kpi-sub">报错会话 ${fmtNum(k.error_sessions)}</div>
        </div>
      </section>
    `;

    // 9 档时长留存表
    const bucketsHtml = (ov.duration_buckets || [])
      .map(
        (b) => `
        <tr>
          <td>${esc(b.label)}</td>
          <td class="right num">${b.entered}</td>
          <td class="right num">${b.ended_here}</td>
          <td class="right num">${b.hazard_pct != null ? b.hazard_pct + '%' : '—'}</td>
          <td>
            <div class="bar-track"><div class="bar-fill ${b.bucket_i === 0 ? 'seal' : ''}" style="width:${b.survival_pct || 0}%"></div></div>
          </td>
          <td class="right num">${b.survival_pct != null ? b.survival_pct + '%' : '—'}</td>
          <td class="right num dim">${b.first_ended}</td>
        </tr>
      `
      )
      .join('');

    // 6 步新手引导漏斗
    const funnel = ov.tutorial_funnel || { steps: [] };
    const maxReached = Math.max(1, ...(funnel.steps || []).map((s) => s.reached || 0));
    const funnelHtml = (funnel.steps || [])
      .map((st) => {
        const pctW = Math.round(((st.done || 0) / maxReached) * 100);
        return `
          <div class="funnel-row">
            <div class="funnel-step">
              ${esc(st.step_id)} · ${esc(st.title)}
              <small>${esc(st.action)}</small>
            </div>
            <div>
              <div class="bar-track"><div class="bar-fill gold" style="width:${pctW}%"></div></div>
              <div class="dim" style="font-size:11.5px;margin-top:4px;">
                到达 ${st.reached} → 完成 ${st.done}（步骤完成率 ${fmtPct(st.step_rate_pct)}）
              </div>
            </div>
            <div class="funnel-meta">
              <div>P50 ${st.p50_dur_s != null ? st.p50_dur_s + 's' : '—'}</div>
              <div class="dim">跳过 ${st.skips} · 离开 ${st.left_here}</div>
            </div>
          </div>
        `;
      })
      .join('');

    // 热门功能面板 Top 6 快览
    const topPanels = (ov.panels || []).slice(0, 6);
    const maxOpen = Math.max(1, ...topPanels.map((p) => p.opens));
    const topPanelsHtml = topPanels
      .map(
        (p) => `
        <div class="hbar-row">
          <div class="hbar-label">${esc(p.label)}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.round((p.opens / maxOpen) * 100)}%"></div></div>
          <div class="hbar-val">${p.opens}次 · ${p.penetration_pct}%</div>
        </div>
      `
      )
      .join('');

    return `
      ${kpisHtml}
      <div class="grid-2">
        <section class="card">
          <div class="card-head">
            <h2>每日活跃趋势（北京时间）</h2>
            <div class="seg">
              <button type="button" data-trend="players" class="${S.trendMetric === 'players' ? 'on' : ''}">活跃/新玩家</button>
              <button type="button" data-trend="eff_min" class="${S.trendMetric === 'eff_min' ? 'on' : ''}">有效陪伴(分)</button>
            </div>
          </div>
          ${renderTrendSvg(ov.daily_trend)}
        </section>

        <section class="card">
          <div class="card-head">
            <h2>有效陪伴时长留存分桶</h2>
            <small>按已结束会话核算 9 档跳出风险与存活率</small>
          </div>
          <div class="tbl-wrap">
            <table>
              <thead>
                <tr><th>时长桶</th><th class="right">进入</th><th class="right">桶内结束</th><th class="right">跳出率</th><th>存活曲线</th><th class="right">存活率</th><th class="right">首会话</th></tr>
              </thead>
              <tbody>${bucketsHtml}</tbody>
            </table>
          </div>
        </section>
      </div>

      <div class="grid-2">
        <section class="card">
          <div class="card-head">
            <h2>6 步新手引导漏斗</h2>
            <small>完赛 ${funnel.chain_done_players || 0} 人 · 主动跳过 ${funnel.skip_players || 0} 人</small>
          </div>
          <div class="funnel-list">${funnelHtml}</div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>设备输入占比与陪伴时间结构</h2>
            <small>识别键鼠/数位笔用户分布与后台挂机比例</small>
          </div>
          <div>
            <div class="muted" style="font-size:12.5px;margin-bottom:6px;">输入设备分布（总计 ${fmtNum(dev.total || 0)} 次有效输入）</div>
            <div class="stack-bar">
              <div class="stack-seg" style="width:${dev.keyboard_pct || 0}%;background:var(--teal)" title="键盘"></div>
              <div class="stack-seg" style="width:${dev.mouse_pct || 0}%;background:var(--gold)" title="鼠标"></div>
              <div class="stack-seg" style="width:${dev.pen_pct || 0}%;background:var(--violet)" title="数位笔"></div>
            </div>
            <div class="legend" style="margin-top:8px;">
              <span class="legend-item"><i class="dot" style="background:var(--teal)"></i>键盘 ${fmtNum(dev.keyboard || 0)} (${fmtPct(dev.keyboard_pct)})</span>
              <span class="legend-item"><i class="dot" style="background:var(--gold)"></i>鼠标 ${fmtNum(dev.mouse || 0)} (${fmtPct(dev.mouse_pct)})</span>
              <span class="legend-item"><i class="dot" style="background:var(--violet)"></i>数位笔 ${fmtNum(dev.pen || 0)} (${fmtPct(dev.pen_pct)})</span>
            </div>
          </div>

          <div>
            <div class="muted" style="font-size:12.5px;margin-bottom:6px;">四时钟运行态占比（有效交互 vs 挂机 AFK vs 静音免打扰）</div>
            <div class="stack-bar">
              <div class="stack-seg" style="width:${effRatio}%;background:var(--green)"></div>
              <div class="stack-seg" style="width:${afkRatio}%;background:var(--gold)"></div>
              <div class="stack-seg" style="width:${bgRatio}%;background:var(--s4)"></div>
            </div>
            <div class="legend" style="margin-top:8px;">
              <span class="legend-item"><i class="dot" style="background:var(--green)"></i>有效陪伴 ${fmtDur(stTime.eff_s)} (${effRatio}%)</span>
              <span class="legend-item"><i class="dot" style="background:var(--gold)"></i>挂机 AFK ${fmtDur(stTime.afk_s)} (${afkRatio}%)</span>
              <span class="legend-item"><i class="dot" style="background:var(--s4)"></i>静默/暂停 ${fmtDur(stTime.bg_s)} (${bgRatio}%)</span>
            </div>
          </div>

          <div style="margin-top:4px;border-top:1px solid var(--line);padding-top:12px;">
            <div class="card-head" style="margin-bottom:8px;">
              <h2 style="font-size:13.5px;">最常打开的功能面板 Top 6</h2>
              <button type="button" class="pill-link" data-tab="features">查看全部 11 面板与玩法 →</button>
            </div>
            <div class="hbar-list">${topPanelsHtml}</div>
          </div>
        </section>
      </div>
    `;
  }

  // ==================== Tab 2：功能偏好与玩法 ====================
  function renderFeatures() {
    const ov = S.overview;
    const ft = S.features;
    if (!ov || !ft) return '<div class="dim">正在加载玩法偏好数据...</div>';
    if (ov.schema_ready === false || !ov.kpis || ov.kpis.sessions === 0) {
      return renderEmptyGuide(ov.schema_ready);
    }

    // 按选定列排序功能面板全表
    const panels = [...(ov.panels || [])];
    const sk = S.panelSort.key;
    const sd = S.panelSort.dir;
    panels.sort((a, b) => {
      const va = a[sk] == null ? -1 : a[sk];
      const vb = b[sk] == null ? -1 : b[sk];
      return (va - vb) * sd;
    });
    const maxOpen = Math.max(1, ...panels.map((p) => p.opens));
    const sortArrow = (k) => (S.panelSort.key === k ? (S.panelSort.dir < 0 ? ' ↓' : ' ↑') : '');

    const panelRows = panels
      .map(
        (p) => `
        <tr>
          <td><b>${esc(p.label)}</b> <span class="mono dim">${esc(p.name)}</span></td>
          <td class="right num">${fmtNum(p.opens)}</td>
          <td><div class="bar-track"><div class="bar-fill" style="width:${Math.round((p.opens / maxOpen) * 100)}%"></div></div></td>
          <td class="right num">${fmtNum(p.players)}</td>
          <td class="right num"><span class="tag ${p.penetration_pct >= 50 ? 'teal' : ''}">${p.penetration_pct}%</span></td>
          <td class="right num">${p.avg_dwell_s}s</td>
          <td class="right num dim">${p.p50_dwell_s}s</td>
          <td class="right num">${p.total_dwell_min}m</td>
          <td class="right num">${p.interacted_pct != null ? p.interacted_pct + '%' : '—'}</td>
        </tr>
      `
      )
      .join('');

    const adoption = ft.feature_adoption || [];
    const adoptionHtml = adoption
      .map(
        (fa) => `
        <div class="hbar-row">
          <div class="hbar-label">${esc(fa.label)}</div>
          <div class="bar-track"><div class="bar-fill violet" style="width:${Math.min(100, fa.penetration_pct)}%"></div></div>
          <div class="hbar-val">${fa.players}人 · ${fa.penetration_pct}%</div>
        </div>
      `
      )
      .join('');

    const pk = ft.packs || {};
    const eco = ft.economy || {};
    const wd = ft.wardrobe || {};
    const sc = ft.setting_cards || {};
    const pi = ft.pair_interact || {};
    const cats = ft.cats || {};
    const pomo = ft.pomodoro || {};
    const aud = ft.audio || {};
    const net = ft.net_room || {};
    const gr = ft.growth || {};

    return `
      <section class="card">
        <div class="card-head">
          <h2>11 大核心功能面板偏好排行榜</h2>
          <small>点击列头可切换排序 · 「有操作率」= 打开该面板后真实产生业务动作的比例</small>
        </div>
        <div class="tbl-wrap">
          <table>
            <thead>
              <tr>
                <th>功能面板</th>
                <th class="right sortable" data-sort="opens">打开次数${sortArrow('opens')}</th>
                <th>热度条</th>
                <th class="right sortable" data-sort="players">独立玩家${sortArrow('players')}</th>
                <th class="right sortable" data-sort="penetration_pct">渗透率${sortArrow('penetration_pct')}</th>
                <th class="right sortable" data-sort="avg_dwell_s">平均停留${sortArrow('avg_dwell_s')}</th>
                <th class="right sortable" data-sort="p50_dwell_s">中位停留${sortArrow('p50_dwell_s')}</th>
                <th class="right sortable" data-sort="total_dwell_min">累计停留${sortArrow('total_dwell_min')}</th>
                <th class="right sortable" data-sort="interacted_pct">有操作率${sortArrow('interacted_pct')}</th>
              </tr>
            </thead>
            <tbody>${panelRows}</tbody>
          </table>
        </div>
      </section>

      <div class="grid-2">
        <section class="card">
          <div class="card-head">
            <h2>12 大核心玩法玩家渗透榜</h2>
            <small>基数：${fmtNum(ft.total_players || 0)} 位独立玩家（一眼看出最受欢迎与冷门玩法）</small>
          </div>
          <div class="hbar-list">${adoptionHtml}</div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>盲盒、10合1改造与每日服装店</h2>
            <small>核心经济消耗与收集循环</small>
          </div>
          <div class="mini-stats">
            <div class="mini-box"><b>${fmtNum(pk.total || 0)}</b><span>拆盲盒总次 (${pk.players || 0}人)</span></div>
            <div class="mini-box"><b>${fmtPct(pk.new_pct)}</b><span>盲盒新品率</span></div>
            <div class="mini-box"><b>${fmtNum(eco.synthesis_total || 0)}</b><span>10合1改造 (${eco.synthesis_players || 0}人)</span></div>
            <div class="mini-box"><b>${fmtNum(eco.shop_buys || 0)}</b><span>商店直购 (花 ${fmtNum(eco.shop_gold || 0)} 币)</span></div>
          </div>
          <div class="legend">
            ${(pk.by_pack || []).map((x) => `<span class="tag teal">${esc(x.label)} ${x.count}</span>`).join('')}
            ${(pk.by_rarity || []).map((x) => `<span class="tag gold">${esc(x.rarity)} ${x.count}</span>`).join('')}
            ${eco.shop_refreshes ? `<span class="tag">刷新货架 ${eco.shop_refreshes} 次</span>` : ''}
          </div>
          <div style="border-top:1px solid var(--line);padding-top:10px;">
            <div class="muted" style="font-size:12.5px;margin-bottom:8px;">试衣间换装与照片 AI 生成转化</div>
            <div class="mini-stats">
              <div class="mini-box"><b>${fmtNum(wd.appearance_edits || 0)}</b><span>外观/染色编辑</span></div>
              <div class="mini-box"><b>${fmtNum(wd.ai_submits || 0)}</b><span>AI照片提交 (${wd.ai_players || 0}人)</span></div>
              <div class="mini-box"><b>${fmtNum(wd.ai_dones || 0)}</b><span>AI生成成功</span></div>
              <div class="mini-box"><b>${fmtPct(wd.ai_success_pct)}</b><span>AI生图成功率</span></div>
            </div>
          </div>
        </section>
      </div>

      <div class="grid-3">
        <section class="card">
          <div class="card-head">
            <h2>脑洞气泡完成率</h2>
            <small>各类型触发与响应</small>
          </div>
          ${
            (ft.imaginations || []).length
              ? `<div class="tbl-wrap"><table>
                  <thead><tr><th>类型</th><th class="right">触发</th><th class="right">完成</th><th class="right">过期/取消</th><th class="right">完成率</th></tr></thead>
                  <tbody>${ft.imaginations
                    .map(
                      (i) =>
                        `<tr><td>${esc(i.label)}</td><td class="right num">${i.triggered}</td><td class="right num">${i.completed}</td><td class="right num dim">${i.expired}/${i.cancelled}</td><td class="right num">${fmtPct(i.completion_pct)}</td></tr>`
                    )
                    .join('')}</tbody>
                </table></div>`
              : '<div class="dim">暂无脑洞气泡记录</div>'
          }
        </section>

        <section class="card">
          <div class="card-head">
            <h2>双人互动与小剧场</h2>
            <small>建交 ${pi.relation_new || 0} · 解绑 ${pi.relation_removed || 0}</small>
          </div>
          <div class="legend">
            ${(pi.by_type || []).length ? pi.by_type.map((x) => `<span class="tag violet">${esc(x.label)} ${x.starts}次</span>`).join('') : '<span class="dim">暂无双人互动</span>'}
          </div>
          <div style="border-top:1px solid var(--line);padding-top:10px;">
            <div class="muted" style="font-size:12px;margin-bottom:6px;">互动小剧场开演与完播</div>
            ${
              (ft.movies || []).length
                ? `<div class="tbl-wrap"><table>
                    <thead><tr><th>剧目</th><th class="right">开演</th><th class="right">完播</th><th class="right">完播率</th></tr></thead>
                    <tbody>${ft.movies
                      .map((m) => `<tr><td>${esc(m.label)}</td><td class="right num">${m.starts}</td><td class="right num">${m.finishes}</td><td class="right num">${fmtPct(m.finish_pct)}</td></tr>`)
                      .join('')}</tbody>
                  </table></div>`
                : '<div class="dim">暂无小剧场记录</div>'
            }
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>猫咪、番茄钟与同桌联机</h2>
            <small>桌面陪伴高频场景</small>
          </div>
          <div class="mini-stats">
            <div class="mini-box"><b>${fmtNum(cats.created || 0)}</b><span>领养猫咪 (${cats.players || 0}人)</span></div>
            <div class="mini-box"><b>${fmtNum(cats.wear_unlocks || 0)}</b><span>解锁猫配饰</span></div>
            <div class="mini-box"><b>${fmtNum(pomo.starts || 0)}</b><span>番茄钟启动 (${fmtPct(pomo.claim_rate_pct)}领奖)</span></div>
            <div class="mini-box"><b>${fmtNum(net.enters || 0)}</b><span>联机入房 (${fmtPct(net.penetration_pct)}渗透)</span></div>
          </div>
          <div class="legend">
            <span class="tag">房主建房 ${net.host_enters || 0}</span>
            <span class="tag">好友入座 ${net.join_enters || 0}</span>
            <span class="tag gold">互拆礼盒 ${net.gifts_helped || 0}</span>
            <span class="tag teal">番茄钟领币 ${fmtNum(pomo.reward_gold || 0)}</span>
          </div>
        </section>
      </div>

      <div class="grid-3">
        <section class="card">
          <div class="card-head">
            <h2>桌面陪伴模式使用</h2>
            <small>排排敲键盘 / 会议画框 / 多屏 / 托盘</small>
          </div>
          ${
            (ft.pet_modes || []).length
              ? `<div class="hbar-list">${ft.pet_modes
                  .map((m) => {
                    const maxM = Math.max(1, ft.pet_modes[0].count);
                    return `<div class="hbar-row">
                      <div class="hbar-label">${esc(m.label)}</div>
                      <div class="bar-track"><div class="bar-fill teal" style="width:${Math.round((m.count / maxM) * 100)}%"></div></div>
                      <div class="hbar-val">${m.count}次 · ${m.players}人</div>
                    </div>`;
                  })
                  .join('')}</div>`
              : '<div class="dim">暂无模式切换记录</div>'
          }
        </section>

        <section class="card">
          <div class="card-head">
            <h2>BGM 与白噪音偏好</h2>
            <small>有音频调整记录的玩家：${aud.players || 0} 人</small>
          </div>
          <div class="mini-stats">
            <div class="mini-box"><b>${fmtPct(aud.bgm_enabled_pct)}</b><span>开启 BGM</span></div>
            <div class="mini-box"><b>${fmtPct(aud.waves_pct)}</b><span>海浪声</span></div>
            <div class="mini-box"><b>${fmtPct(aud.rain_pct)}</b><span>细雨声</span></div>
            <div class="mini-box"><b>${fmtPct(aud.birdsong_pct)}</b><span>鸟鸣声</span></div>
          </div>
          <div class="legend">
            ${(aud.tracks || []).length ? aud.tracks.map((t) => `<span class="tag gold">${esc(t.label)} · ${t.players}人</span>`).join('') : '<span class="dim">暂无曲目切换偏好</span>'}
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2>设定卡与角色成长热度</h2>
            <small>建角 ${gr.char_created || 0} · 升级 ${gr.level_ups || 0} (最高 Lv.${gr.max_lv || 1})</small>
          </div>
          <div class="legend">
            <span class="tag teal">免费设定卡 ${sc.via_free || 0}</span>
            <span class="tag violet">技能点词条 ${sc.via_skill || 0}</span>
          </div>
          <div class="dim" style="font-size:12px;">热门设定词条：</div>
          <div class="legend">
            ${(sc.top_fields || []).slice(0, 8).map((x) => `<span class="tag">${esc(x.field)} (${x.count})</span>`).join('') || '<span class="dim">暂无</span>'}
          </div>
          <div class="dim" style="font-size:12px;">热门解锁技能：</div>
          <div class="legend">
            ${(gr.top_skills || []).slice(0, 8).map((x) => `<span class="tag">${esc(x.skill_id)} (${x.count})</span>`).join('') || '<span class="dim">暂无</span>'}
          </div>
        </section>
      </div>
    `;
  }

  // ==================== Tab 3：受阻与健康度 ====================
  function renderHealth() {
    const ov = S.overview;
    const ft = S.features;
    if (!ov || !ft) return '<div class="dim">正在加载健康度数据...</div>';
    if (ov.schema_ready === false || !ov.kpis || ov.kpis.sessions === 0) {
      return renderEmptyGuide(ov.schema_ready);
    }
    const env = ov.env_stats || {};
    const k = ov.kpis;
    const refused = ft.refused_top || [];
    const errors = ft.errors_top || [];
    const maxRef = Math.max(1, ...refused.map((r) => r.count));

    const refusedHtml = refused.length
      ? `<table>
          <thead><tr><th>受阻原因</th><th>来源</th><th>占比</th><th class="right">触发次数</th><th class="right">影响玩家</th><th class="right">最近出现</th></tr></thead>
          <tbody>${refused
            .map(
              (r) => `
            <tr>
              <td><b>${esc(r.label)}</b> <span class="mono dim">${esc(r.reason)}</span></td>
              <td><span class="tag">${esc(r.context)}</span></td>
              <td style="width:120px"><div class="bar-track"><div class="bar-fill seal" style="width:${Math.round((r.count / maxRef) * 100)}%"></div></div></td>
              <td class="right num">${r.count}</td>
              <td class="right num">${r.players}</td>
              <td class="right mono dim">${esc(r.last_bj)}</td>
            </tr>
          `
            )
            .join('')}</tbody>
        </table>`
      : '<div class="dim">太棒了！当前筛选范围内没有受阻摩擦记录。</div>';

    const errorsHtml = errors.length
      ? `<table>
          <thead><tr><th>类型</th><th>位置</th><th>错误摘要</th><th class="right">次数</th><th class="right">玩家</th><th class="right">最近出现</th></tr></thead>
          <tbody>${errors
            .map(
              (e) => `
            <tr>
              <td><span class="tag seal">${esc(e.kind)}</span></td>
              <td class="mono">${esc(e.at)}</td>
              <td>${esc(e.message)}</td>
              <td class="right num">${e.count}</td>
              <td class="right num">${e.players}</td>
              <td class="right mono dim">${esc(e.last_bj)}</td>
            </tr>
          `
            )
            .join('')}</tbody>
        </table>`
      : '<div class="dim">当前筛选范围内 0 条客户端技术报错。</div>';

    const renderDist = (title, items) => `
      <div class="card">
        <div class="card-head"><h2>${esc(title)}</h2></div>
        ${
          (items || []).length
            ? `<div class="hbar-list">${items
                .map((x) => {
                  const mx = Math.max(1, items[0].count);
                  return `<div class="hbar-row">
                    <div class="hbar-label">${esc(x.label)}</div>
                    <div class="bar-track"><div class="bar-fill teal" style="width:${Math.round((x.count / mx) * 100)}%"></div></div>
                    <div class="hbar-val">${x.count} 会话</div>
                  </div>`;
                })
                .join('')}</div>`
            : '<div class="dim">暂无数据</div>'
        }
      </div>
    `;

    return `
      <section class="kpi-grid">
        <div class="kpi"><div class="kpi-label"><span>启动加载 P50</span></div><div class="kpi-val teal">${fmtMs(k.p50_load_ms)}</div><div class="kpi-sub">P90 ${fmtMs(k.p90_load_ms)}</div></div>
        <div class="kpi"><div class="kpi-label"><span>首输入延迟 P50</span></div><div class="kpi-val">${fmtMs(k.p50_first_input_ms)}</div><div class="kpi-sub">就绪到首次敲击</div></div>
        <div class="kpi"><div class="kpi-label"><span>受阻摩擦总次</span></div><div class="kpi-val gold">${fmtNum(k.refused_count)}</div><div class="kpi-sub">共 ${refused.length} 类受阻原因</div></div>
        <div class="kpi"><div class="kpi-label"><span>技术报错总次</span></div><div class="kpi-val ${k.error_count > 0 ? 'seal' : 'green'}">${fmtNum(k.error_count)}</div><div class="kpi-sub">波及 ${fmtNum(k.error_sessions)} 会话</div></div>
      </section>

      <section class="card">
        <div class="card-head">
          <h2>受阻与摩擦 Top 榜（refused）</h2>
          <small>重点关注金币不足、AI生图限流、网络离线等影响体验的卡点</small>
        </div>
        <div class="tbl-wrap">${refusedHtml}</div>
      </section>

      <section class="card">
        <div class="card-head">
          <h2>客户端受控错误（error）</h2>
          <small>已脱敏，不含用户隐私原文</small>
        </div>
        <div class="tbl-wrap">${errorsHtml}</div>
      </section>

      <div class="grid-3">
        ${renderDist('显示器数量分布', env.screens)}
        ${renderDist('客户端语言分布', env.languages)}
        ${renderDist('构建版本分布', env.builds)}
      </div>
    `;
  }

  // ==================== Tab 4：玩家与会话回放 ====================
  function evCategory(t) {
    if (t === 'panel') return 'panel';
    if (t === 'step_start' || t === 'step_done' || t === 'chain_done' || t === 'tutorial_skip') return 'tutorial';
    if (t === 'refused' || t === 'error') return 'refused';
    if (t === 'heartbeat' || t === 'visibility' || t === 'leave' || t === 'load_stage') return 'pulse';
    return 'gameplay';
  }

  function renderReplay() {
    const pl = S.players || { items: [], total: 0 };
    const ss = S.sessions || { items: [], total: 0 };

    const leftBody =
      S.replayMode === 'players'
        ? (pl.items || [])
            .map(
              (p) => `
            <button type="button" class="item-row ${S.selectedPlayer === p.player_id ? 'sel' : ''}" data-pick-player="${esc(p.player_id)}">
              <div class="item-top">
                <span class="mono"><b>${esc(p.short_id)}</b></span>
                <div>
                  ${p.active ? '<span class="tag green">在线</span>' : ''}
                  ${p.chain_done ? '<span class="tag gold">已完赛引导</span>' : '<span class="tag">引导中</span>'}
                </div>
              </div>
              <div class="item-sub">
                <span>${p.sessions} 会话</span>
                <span>有效 ${fmtDur(p.total_eff_s)}</span>
                <span>输入 ${fmtNum(p.inputs)}</span>
                ${p.refused ? `<span style="color:var(--seal)">受阻 ${p.refused}</span>` : ''}
              </div>
              <div class="legend">
                ${(p.top_panels || []).map((tp) => `<span class="tag teal">${esc(tp.label)} ${tp.count}</span>`).join('')}
                <span class="dim mono" style="font-size:11px;margin-left:auto">${esc(p.last_bj.slice(5, 16))}</span>
              </div>
            </button>
          `
            )
            .join('') || '<div class="dim">暂无匿名玩家记录</div>'
        : (ss.items || [])
            .map(
              (s) => `
            <button type="button" class="item-row ${S.selectedSessionId === s.session_id ? 'sel' : ''}" data-pick-session="${esc(s.session_id)}">
              <div class="item-top">
                <span class="mono"><b>${esc(s.short_player)}</b> #${s.session_n || 1}</span>
                <div>
                  ${!s.ended ? '<span class="tag green">在线</span>' : '<span class="tag">已结束</span>'}
                  ${s.errors ? `<span class="tag seal">错 ${s.errors}</span>` : ''}
                </div>
              </div>
              <div class="item-sub">
                <span>有效 <b>${fmtDur(s.max_eff_s)}</b></span>
                <span>事件 ${s.events}</span>
                <span>${esc(s.last_step || 'free_play')}</span>
              </div>
              <div class="item-sub dim mono" style="font-size:11.5px;">
                <span>${esc(s.first_bj)}</span>
                ${s.tb ? `<span>批次 ${esc(s.tb)}</span>` : ''}
              </div>
            </button>
          `
            )
            .join('') || '<div class="dim">暂无会话记录</div>';

    let rightHtml = '<div class="dim">请从左侧选择一位玩家或一次会话，查看其完整行为回放时间线。</div>';
    if (S.sessionDetail && S.sessionDetail.session) {
      const ds = S.sessionDetail.session;
      const allEvs = S.sessionDetail.events || [];
      const shownEvs = S.hidePulse ? allEvs.filter((e) => !e.is_pulse) : allEvs;
      rightHtml = `
        <div class="card-head">
          <h2>会话回放 · <span class="mono">${esc(ds.session_id.slice(0, 12))}…</span></h2>
          <div class="top-links">
            <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--t2);cursor:pointer;">
              <input type="checkbox" data-action="toggle-pulse"${S.hidePulse ? ' checked' : ''}> 隐藏心跳脉冲 (${allEvs.length - shownEvs.length})
            </label>
          </div>
        </div>
        <div class="mini-stats">
          <div class="mini-box"><b>${fmtDur(ds.max_eff_s)}</b><span>有效陪伴</span></div>
          <div class="mini-box"><b>${fmtDur(ds.max_afk_s)}</b><span>挂机 AFK</span></div>
          <div class="mini-box"><b>${fmtDur(ds.max_bg_s)}</b><span>静默/暂停</span></div>
          <div class="mini-box"><b>${fmtMs(ds.load_ms)}</b><span>启动加载</span></div>
          <div class="mini-box"><b>${ds.events_total}</b><span>事件总数</span></div>
        </div>
        <div class="legend dim mono" style="font-size:12px;">
          <span>玩家 ${esc(ds.player_id)}</span>
          <span>开始 ${esc(ds.first_bj)}</span>
          <span>结束 ${esc(ds.last_bj)}</span>
          ${ds.tb ? `<span>批次 ${esc(ds.tb)}</span>` : ''}
          ${ds.build ? `<span>版本 ${esc(ds.build)}</span>` : ''}
        </div>
        <div class="timeline">
          ${
            shownEvs
              .map(
                (ev) => `
              <div class="ev-card ${evCategory(ev.type)}">
                <div class="ev-head">
                  <span class="mono">#${ev.seq}</span>
                  <span class="mono">${esc(ev.time_bj.slice(11))}</span>
                  <span class="tag">${esc(ev.type)}</span>
                  <span class="mono">有效 ${ev.eff_s}s</span>
                  ${ev.step ? `<span class="dim">${esc(ev.step)}</span>` : ''}
                </div>
                <div class="ev-summary">${esc(ev.summary)}</div>
                <details class="ev-raw">
                  <summary>查看原始 JSON</summary>
                  <pre>${esc(JSON.stringify(ev.data, null, 2))}</pre>
                </details>
              </div>
            `
              )
              .join('') || '<div class="dim">该会话在当前过滤条件下无行为事件（可取消勾选「隐藏心跳脉冲」查看全部）。</div>'
          }
        </div>
      `;
    }

    return `
      <div class="replay-grid">
        <section class="card">
          <div class="card-head">
            <div class="seg">
              <button type="button" data-replay-mode="sessions" class="${S.replayMode === 'sessions' ? 'on' : ''}">会话列表 (${ss.total || 0})</button>
              <button type="button" data-replay-mode="players" class="${S.replayMode === 'players' ? 'on' : ''}">玩家目录 (${pl.total || 0})</button>
            </div>
            ${S.selectedPlayer ? `<button type="button" class="pill-link" data-action="clear-player">清除玩家筛选</button>` : ''}
          </div>
          ${
            S.replayMode === 'players'
              ? `<div class="list-controls">
                  <input class="search-input" type="search" data-action="player-search" value="${esc(S.playerSearch)}" placeholder="搜索玩家 ID / 批次...">
                  <label class="fsel">
                    <span>排序</span>
                    <select data-action="player-sort">
                      <option value="last_seen"${S.playerSort === 'last_seen' ? ' selected' : ''}>最近活跃</option>
                      <option value="eff_desc"${S.playerSort === 'eff_desc' ? ' selected' : ''}>有效时长</option>
                      <option value="sessions_desc"${S.playerSort === 'sessions_desc' ? ' selected' : ''}>会话最多</option>
                      <option value="inputs_desc"${S.playerSort === 'inputs_desc' ? ' selected' : ''}>敲击最多</option>
                    </select>
                  </label>
                </div>`
              : ''
          }
          <div class="scroll-list">${leftBody}</div>
        </section>

        <section class="card">${rightHtml}</section>
      </div>
    `;
  }

  // ==================== 总渲染与事件代理 ====================
  function render() {
    let body = '';
    if (S.tab === 'overview') body = renderOverview();
    else if (S.tab === 'features') body = renderFeatures();
    else if (S.tab === 'health') body = renderHealth();
    else body = renderReplay();

    root.innerHTML = `
      <div class="shell">
        ${renderTopBar()}
        ${renderFilterBar()}
        <main class="main ${S.loading ? 'loading' : ''}">
          ${S.error ? `<div class="banner-err">加载异常：${esc(S.error)}</div>` : ''}
          ${body}
        </main>
      </div>
    `;
  }

  // 统一事件委托（无任何内联 onclick，严格满足 CSP）
  root.addEventListener('click', (ev) => {
    const tabBtn = ev.target.closest('[data-tab]');
    if (tabBtn) {
      const next = tabBtn.dataset.tab;
      if (next && next !== S.tab) {
        S.tab = next;
        loadCurrentTab(false);
      }
      return;
    }

    const daysBtn = ev.target.closest('[data-days]');
    if (daysBtn) {
      S.filters.days = daysBtn.dataset.days;
      S.selectedSessionId = '';
      loadCurrentTab(false);
      return;
    }

    const audBtn = ev.target.closest('[data-audience]');
    if (audBtn) {
      S.filters.audience = audBtn.dataset.audience;
      S.selectedSessionId = '';
      loadCurrentTab(false);
      return;
    }

    const trendBtn = ev.target.closest('[data-trend]');
    if (trendBtn) {
      S.trendMetric = trendBtn.dataset.trend;
      render();
      return;
    }

    const sortTh = ev.target.closest('[data-sort]');
    if (sortTh) {
      const k = sortTh.dataset.sort;
      if (S.panelSort.key === k) S.panelSort.dir *= -1;
      else S.panelSort = { key: k, dir: -1 };
      render();
      return;
    }

    const rmBtn = ev.target.closest('[data-replay-mode]');
    if (rmBtn) {
      S.replayMode = rmBtn.dataset.replayMode;
      render();
      return;
    }

    const pickPl = ev.target.closest('[data-pick-player]');
    if (pickPl) {
      S.selectedPlayer = pickPl.dataset.pickPlayer;
      S.replayMode = 'sessions';
      S.selectedSessionId = '';
      loadCurrentTab(false);
      return;
    }

    const pickSs = ev.target.closest('[data-pick-session]');
    if (pickSs) {
      selectSession(pickSs.dataset.pickSession);
      return;
    }

    const actBtn = ev.target.closest('[data-action]');
    if (actBtn) {
      const act = actBtn.dataset.action;
      if (act === 'refresh') {
        loadFacets().then(() => loadCurrentTab(false));
      } else if (act === 'clear-player') {
        S.selectedPlayer = '';
        S.selectedSessionId = '';
        loadCurrentTab(false);
      }
    }
  });

  root.addEventListener('change', (ev) => {
    const sel = ev.target.closest('[data-filter]');
    if (sel) {
      S.filters[sel.dataset.filter] = sel.value;
      S.selectedSessionId = '';
      loadCurrentTab(false);
      return;
    }
    if (ev.target.matches('[data-action="toggle-pulse"]')) {
      S.hidePulse = Boolean(ev.target.checked);
      render();
      return;
    }
    if (ev.target.matches('[data-action="player-sort"]')) {
      S.playerSort = ev.target.value;
      loadCurrentTab(false);
    }
  });

  let searchTimer = null;
  root.addEventListener('input', (ev) => {
    if (ev.target.matches('[data-action="player-search"]')) {
      S.playerSearch = ev.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadCurrentTab(false), 260);
    }
  });

  // 趋势柱图悬停提示
  root.addEventListener('mouseover', (ev) => {
    const bar = ev.target.closest('.trend-bar');
    if (bar && bar.dataset.tip) {
      const tip = document.getElementById('trend-tip');
      if (tip) tip.textContent = bar.dataset.tip;
    }
  });

  // 启动首屏拉取与 60 秒自动后台静默刷新
  render();
  loadFacets()
    .then(() => loadCurrentTab(false))
    .catch((err) => {
      S.error = err.message || String(err);
      render();
    });

  setInterval(() => {
    if (!document.hidden && !S.loading) {
      loadFacets().then(() => loadCurrentTab(true)).catch(() => {});
    }
  }, REFRESH_MS);
})();
