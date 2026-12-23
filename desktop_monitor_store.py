"""《喵呜桌面伙伴》独立数据监控台 — SQLite 只读聚合查询层。

直接只读查询 meowu-router 现有 conversations.db 中的 lumina_events / lumina_sessions / lumina_steps，
不修改数据库结构、不获取写锁、不干扰 Unity 端 analytics_event_facts 报表。
所有时间展示与按日分桶统一采用北京时间 (UTC+8)。
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

# 北京时间与会话静默判定窗口（与 lumina_analytics.py 保持一致）
BEIJING_TZ = timezone(timedelta(hours=8))
END_AFTER_S = 300
DEFAULT_PLATFORM = "meowu_desktop"
ALLOWED_DAYS = {"1", "7", "14", "30", "90", "all"}
ALLOWED_AUDIENCE = {"external", "internal", "all"}

# 9 档有效陪伴时长分桶（与 lumina_analytics.py 保持一致）
DURATION_BUCKETS: List[Tuple[int, str, float, Optional[float]]] = [
    (1, "0–30s", 0.0, 30.0),
    (2, "30s–1m", 30.0, 60.0),
    (3, "1–3m", 60.0, 180.0),
    (4, "3–5m", 180.0, 300.0),
    (5, "5–10m", 300.0, 600.0),
    (6, "10–20m", 600.0, 1200.0),
    (7, "20–30m", 1200.0, 1800.0),
    (8, "30–60m", 1800.0, 3600.0),
    (9, "60m+", 3600.0, None),
]

# 11 大核心功能面板中文名（对齐 main_desktop.gd MODAL_SCRIPTS）
CORE_PANELS: List[Tuple[str, str]] = [
    ("wardrobe", "试衣间"),
    ("cat_house", "宠物猫窝"),
    ("rolebook", "角色手账"),
    ("synthesis", "10合1改造"),
    ("encyclopedia", "穿搭图鉴"),
    ("shop", "金币服装店"),
    ("skills", "动作与技能"),
    ("network", "同桌联机"),
    ("pack_preview", "卡包奖池"),
    ("settings", "海岛设置"),
    ("movie", "互动小剧场"),
]
PANEL_LABELS: Dict[str, str] = dict(CORE_PANELS)
PANEL_LABELS["award"] = "开包领奖浮层"

# 6 步新手引导目录（对齐 data/tutorial.csv）
TUTORIAL_STEPS: List[Tuple[str, str, str]] = [
    ("1001", "初次试衣", "save_dressup"),
    ("1002", "定下称呼", "set_owner_topic"),
    ("1003", "开启首包", "open_card_pack"),
    ("1004", "赋予身份", "set_identity_topic"),
    ("1005", "排排敲键盘", "toggle_sit_mode"),
    ("1006", "迎来新邻居", "create_second_oc"),
]
TUTORIAL_STEP_MAP: Dict[str, Tuple[str, str]] = {
    sid: (title, action) for sid, title, action in TUTORIAL_STEPS
}

# 各类枚举中文映射
PACK_LABELS: Dict[str, str] = {
    "pack_island": "海岛物语包",
    "pack_meowdew": "喵露山谷包",
}
RARITY_ORDER = ["Common", "Rare", "Epic", "Legend"]
RARITY_LABELS: Dict[str, str] = {
    "Common": "普通 (Common)",
    "Rare": "稀有 (Rare)",
    "Epic": "史诗 (Epic)",
    "Legend": "传说 (Legend)",
}
INTERACT_LABELS: Dict[str, str] = {
    "hello": "打招呼",
    "talk": "聊天",
    "argue": "吵架",
    "tietie": "贴贴",
    "dance": "跳舞",
}
MOVIE_LABELS: Dict[str, str] = {
    "movie_daily_fortune": "三贝壳占卜",
    "movie_night_hair": "深夜发际线",
    "movie_sakura_meet": "樱花初遇",
    "movie_sync_quiz": "默契大挑战",
}
IMAGINATION_LABELS: Dict[str, str] = {
    "Topic": "设定词条",
    "Choice": "互动选项",
    "Question": "趣味问答",
    "Food": "喂食需求",
    "Sleep": "哄睡需求",
    "Normal": "日常冒泡",
    "CreateRole": "新邻居邀请",
}
PET_MODE_LABELS: Dict[str, str] = {
    "sit_together": "排排敲键盘",
    "video_meeting": "视频会议画框",
    "motion_style": "站姿/步态切换",
    "screen_switch": "跨显示器切屏",
    "reset_position": "重置伙伴位置",
    "tray_recall": "托盘单击召回",
    "desk_receipt_toggle": "搬砖小票展开",
}
BGM_LABELS: Dict[str, str] = {
    "afternoon": "午后猫岛",
    "sunlit": "晴日循环",
    "moonlit": "月下溪涧",
}
REFUSED_LABELS: Dict[str, str] = {
    "gold_not_enough": "金币不足",
    "need_10": "改造不足10件",
    "cooldown": "冷却中/未就绪",
    "offline": "服务离线/网络不通",
    "quota_exhausted": "AI照片额度用尽",
    "rate_limited": "AI生图触发限流",
    "network_unreachable": "AI生图网络不可达",
    "ai_gen_failed": "AI生图任务失败",
    "image_too_large": "上传照片过大",
    "invalid_image": "图片格式无效",
    "no_server_url": "未配置服务地址",
    "other": "其他受阻提示",
}
DEVICE_LABELS: Dict[int, str] = {
    1: "键盘",
    2: "鼠标",
    3: "数位笔",
}
PULSE_TYPES = {"heartbeat", "visibility", "leave", "load_stage"}


def resolve_db_path(db_path: Optional[str] = None) -> str:
    """解析目标 SQLite 数据库路径（默认读环境变量 DB_PATH）。"""
    return db_path or os.getenv("DB_PATH", "/app/data/conversations.db")


@contextmanager
def connect_readonly(db_path: Optional[str] = None):
    """建立只读 SQLite 连接，绝不申请写锁也不自动建表。"""
    target = resolve_db_path(db_path)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        yield conn
    finally:
        conn.close()


def _tables_ready(conn: sqlite3.Connection) -> bool:
    """检查 lumina_events 与 lumina_sessions 表是否已迁移就绪。"""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('lumina_events','lumina_sessions','lumina_steps')"
    ).fetchall()
    names = {r["name"] for r in rows}
    return "lumina_events" in names and "lumina_sessions" in names


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    """解析 ISO 8601 UTC/带时区时间戳。"""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _to_beijing_str(value: Optional[str]) -> str:
    """将 UTC ISO 时间转为北京时间 YYYY-MM-DD HH:MM:SS。"""
    dt = _parse_iso(value)
    if dt is None:
        return "—"
    return dt.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _to_beijing_date(value: Optional[str]) -> str:
    """将 UTC ISO 时间转为北京时间日期 YYYY-MM-DD。"""
    dt = _parse_iso(value)
    if dt is None:
        return ""
    return dt.astimezone(BEIJING_TZ).strftime("%Y-%m-%d")


def _percentile(values: List[float], ratio: float) -> Optional[float]:
    """计算排序列表的百分位数（线性插值，空列表返回 None）。"""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return round(float(s[0]), 2)
    idx = (len(s) - 1) * ratio
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(float(s[lo]), 2)
    frac = idx - lo
    return round(float(s[lo] + (s[hi] - s[lo]) * frac), 2)


def _pct(num: float, den: float) -> Optional[float]:
    """计算百分比（保留 1 位小数，分母为 0 返回 None）。"""
    if not den:
        return None
    return round(100.0 * float(num) / float(den), 1)


def _safe_json(raw: Optional[str]) -> Dict[str, Any]:
    """安全解析事件 data_json 字段。"""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _extract_tut_step_id(step_str: Optional[str]) -> Optional[str]:
    """从 tut_1001_save_dressup 或 1001 中提取标准 4 位步骤编号。"""
    if not step_str:
        return None
    text = str(step_str).strip()
    for sid, _, action in TUTORIAL_STEPS:
        if text == sid or text.startswith(f"tut_{sid}") or text == action:
            return sid
    return None


def parse_filters(query: Dict[str, str]) -> Dict[str, Any]:
    """校验并标准化监控台全局筛选条件。"""
    days = (query.get("days") or "14").strip().lower()
    if days not in ALLOWED_DAYS:
        days = "14"

    platform = (query.get("platform") or DEFAULT_PLATFORM).strip()
    if not platform:
        platform = DEFAULT_PLATFORM
    if len(platform) > 32:
        raise ValueError("platform 参数过长")

    tb = (query.get("tb") or "all").strip()
    if not tb:
        tb = "all"
    if len(tb) > 64:
        raise ValueError("tb 参数过长")

    build = (query.get("build") or "all").strip()
    if not build:
        build = "all"
    if len(build) > 40:
        raise ValueError("build 参数过长")

    audience = (query.get("audience") or "external").strip().lower()
    if audience not in ALLOWED_AUDIENCE:
        audience = "external"

    since_utc: Optional[str] = None
    if days != "all":
        n_days = int(days)
        now_bj = datetime.now(BEIJING_TZ)
        start_bj = (now_bj - timedelta(days=n_days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        since_utc = start_bj.astimezone(timezone.utc).isoformat()

    return {
        "days": days,
        "platform": platform,
        "tb": tb,
        "build": build,
        "audience": audience,
        "since_utc": since_utc,
    }


def _session_where(filters: Dict[str, Any], alias: str = "s") -> Tuple[str, List[Any]]:
    """构造 lumina_sessions 表的 WHERE 子句与绑定参数。"""
    clauses: List[str] = ["1=1"]
    params: List[Any] = []
    if filters["since_utc"]:
        clauses.append(f"{alias}.first_at >= ?")
        params.append(filters["since_utc"])
    if filters["platform"] != "all":
        clauses.append(f"{alias}.platform = ?")
        params.append(filters["platform"])
    if filters["tb"] != "all":
        if filters["tb"] == "__none__":
            clauses.append(f"({alias}.tb IS NULL OR {alias}.tb = '')")
        else:
            clauses.append(f"{alias}.tb = ?")
            params.append(filters["tb"])
    if filters["build"] != "all":
        clauses.append(f"{alias}.build = ?")
        params.append(filters["build"])
    if filters["audience"] == "external":
        clauses.append(f"{alias}.internal = 0 AND COALESCE({alias}.fresh, 0) = 0")
    elif filters["audience"] == "internal":
        clauses.append(f"({alias}.internal = 1 OR COALESCE({alias}.fresh, 0) = 1)")
    return " AND ".join(clauses), params


def _fetch_filtered_sessions(conn: sqlite3.Connection, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按筛选条件拉取全部匹配的会话汇总行，并计算实时 ended 状态。"""
    where_sql, params = _session_where(filters, "s")
    rows = conn.execute(
        f"""
        SELECT
            s.session_id, s.player_id, s.archive_id, s.session_n,
            s.tb, s.src, s.build, s.platform, s.internal, s.fresh,
            s.first_at, s.last_at, s.events, s.last_seq,
            s.ready_at, s.load_ms, s.page_ms, s.load_failed,
            s.stage, s.created, s.chain_done, s.errors, s.left_page,
            s.max_eff_s, s.max_fg_s, s.max_afk_s, s.max_bg_s,
            s.last_task, s.last_step, s.last_room, s.last_day, s.act_type
        FROM lumina_sessions s
        WHERE {where_sql}
        ORDER BY s.first_at DESC
        """,
        params,
    ).fetchall()
    now_utc = datetime.now(timezone.utc)
    out: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        last_dt = _parse_iso(item.get("last_at"))
        first_dt = _parse_iso(item.get("first_at"))
        idle_s = (now_utc - last_dt).total_seconds() if last_dt else END_AFTER_S + 1
        item["ended"] = bool(item.get("left_page") or idle_s > END_AFTER_S)
        item["first_dt"] = first_dt
        item["last_dt"] = last_dt
        out.append(item)
    return out


def _fetch_events_for_sessions(
    conn: sqlite3.Connection,
    filters: Dict[str, Any],
    types: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """按筛选条件通过 JOIN lumina_sessions 批量查询所需类型的明细事件。"""
    where_sql, params = _session_where(filters, "s")
    extra_sql = ""
    if types:
        placeholders = ",".join("?" for _ in types)
        extra_sql = f" AND e.type IN ({placeholders})"
        params = list(params) + list(types)
    rows = conn.execute(
        f"""
        SELECT
            e.event_id, e.session_id, e.player_id, e.seq, e.type,
            e.occurred_at, e.eff_s, e.fg_s, e.afk_s, e.bg_s,
            e.task, e.step, e.room, e.day, e.stage, e.data_json
        FROM lumina_events e
        JOIN lumina_sessions s ON s.session_id = e.session_id
        WHERE {where_sql}{extra_sql}
        ORDER BY e.occurred_at ASC, e.seq ASC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def _compute_return_24h(conn: sqlite3.Connection, sessions: List[Dict[str, Any]], filters: Dict[str, Any]) -> Tuple[Optional[float], int, int]:
    """计算首会话满 24h 后的玩家回访率（跨时间窗检查该玩家后续是否有再次启动）。"""
    if not sessions:
        return None, 0, 0
    now_utc = datetime.now(timezone.utc)
    # 找出当前筛选范围内每个玩家最早的一次会话时间
    first_by_player: Dict[str, datetime] = {}
    for s in sessions:
        pid = s["player_id"]
        dt = s["first_dt"]
        if dt is None:
            continue
        if pid not in first_by_player or dt < first_by_player[pid]:
            first_by_player[pid] = dt

    # 仅统计首次启动已满 24h 的玩家，避免刚进来的新玩家拉低回访率
    eligible = {pid: dt for pid, dt in first_by_player.items() if (now_utc - dt).total_seconds() >= 86400}
    if not eligible:
        return None, 0, 0

    # 查出这些玩家在同平台/同人群下的全部会话时间（不受 days 截断）
    pids = list(eligible.keys())
    returned = 0
    # 分块查询避免超出 SQLite 变量数上限
    plat_sql = " AND platform = ?" if filters["platform"] != "all" else ""
    plat_arg = [filters["platform"]] if filters["platform"] != "all" else []
    for i in range(0, len(pids), 400):
        chunk = pids[i : i + 400]
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT player_id, first_at, session_n FROM lumina_sessions WHERE player_id IN ({ph}){plat_sql}",
            chunk + plat_arg,
        ).fetchall()
        by_p: Dict[str, List[Tuple[Optional[datetime], Optional[int]]]] = defaultdict(list)
        for r in rows:
            by_p[r["player_id"]].append((_parse_iso(r["first_at"]), r["session_n"]))
        for pid in chunk:
            base_dt = eligible[pid]
            has_return = False
            for dt, sn in by_p.get(pid, []):
                if dt is not None and (dt - base_dt).total_seconds() >= 3600:
                    has_return = True
                    break
                if sn is not None and sn >= 2:
                    has_return = True
                    break
            if has_return:
                returned += 1
    return _pct(returned, len(eligible)), returned, len(eligible)


def _compute_duration_buckets(sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """计算 9 档有效陪伴时长风险跳出与存活率（对齐 lumina_dashboards 口径）。"""
    ended_sessions = [s for s in sessions if s["ended"]]
    bucket_of: List[Tuple[int, Dict[str, Any]]] = []
    for s in ended_sessions:
        if not s.get("ready_at"):
            bucket_of.append((0, s))
            continue
        eff = float(s.get("max_eff_s") or 0.0)
        bi = 9
        for idx, _, lo, hi in DURATION_BUCKETS:
            if hi is None or eff < hi:
                bi = idx
                break
        bucket_of.append((bi, s))

    total_ready_ended = sum(1 for bi, _ in bucket_of if bi >= 1)
    result: List[Dict[str, Any]] = []
    # 先追加「未就绪/加载中离开」行（仅在存在此类样本时显示或始终保留为首行）
    loading_left = sum(1 for bi, _ in bucket_of if bi == 0)
    if loading_left > 0:
        result.append(
            {
                "bucket_i": 0,
                "label": "启动未就绪",
                "entered": len(ended_sessions),
                "ended_here": loading_left,
                "hazard_pct": _pct(loading_left, len(ended_sessions)),
                "survival_pct": _pct(total_ready_ended, len(ended_sessions)),
                "first_ended": sum(1 for bi, s in bucket_of if bi == 0 and (s.get("session_n") or 1) == 1),
            }
        )

    for idx, label, _, _ in DURATION_BUCKETS:
        entered = sum(1 for bi, _ in bucket_of if bi >= idx)
        ended_here = sum(1 for bi, _ in bucket_of if bi == idx)
        first_ended = sum(1 for bi, s in bucket_of if bi == idx and (s.get("session_n") or 1) == 1)
        result.append(
            {
                "bucket_i": idx,
                "label": label,
                "entered": entered,
                "ended_here": ended_here,
                "hazard_pct": _pct(ended_here, entered),
                "survival_pct": _pct(entered, total_ready_ended),
                "first_ended": first_ended,
            }
        )
    return result


def _compute_panel_ranking(
    panel_events: List[Dict[str, Any]],
    total_players: int,
) -> List[Dict[str, Any]]:
    """聚合 11 大功能面板打开次数、独立玩家渗透率、停留时长与交互率。"""
    opens: Counter = Counter()
    closes: Counter = Counter()
    players_by_panel: Dict[str, set] = defaultdict(set)
    dwells_by_panel: Dict[str, List[float]] = defaultdict(list)
    interacted_cnt: Counter = Counter()
    interacted_total: Counter = Counter()

    for ev in panel_events:
        d = _safe_json(ev.get("data_json"))
        name = str(d.get("name") or "").strip()
        if not name:
            continue
        action = str(d.get("action") or "").strip().lower()
        pid = ev["player_id"]
        if action == "open":
            opens[name] += 1
            players_by_panel[name].add(pid)
        elif action == "close":
            closes[name] += 1
            players_by_panel[name].add(pid)
            dwell = d.get("dwell_s", d.get("dur_s"))
            if isinstance(dwell, (int, float)) and not isinstance(dwell, bool) and dwell >= 0:
                dwells_by_panel[name].append(float(dwell))
            interacted = d.get("interacted")
            if isinstance(interacted, bool):
                interacted_total[name] += 1
                if interacted:
                    interacted_cnt[name] += 1

    # 合并固定 11 核心面板与实际观测到的扩展面板
    all_names: List[str] = [k for k, _ in CORE_PANELS]
    for extra in sorted(set(opens.keys()) | set(closes.keys())):
        if extra not in all_names:
            all_names.append(extra)

    rows: List[Dict[str, Any]] = []
    for name in all_names:
        op = int(opens.get(name, 0))
        cl = int(closes.get(name, 0))
        up = len(players_by_panel.get(name, set()))
        dwells = dwells_by_panel.get(name, [])
        avg_dwell = round(sum(dwells) / len(dwells), 1) if dwells else 0.0
        p50_dwell = round(_percentile(dwells, 0.5) or 0.0, 1) if dwells else 0.0
        total_dwell_min = round(sum(dwells) / 60.0, 2) if dwells else 0.0
        pen = _pct(up, total_players) or 0.0
        inter_pct = _pct(interacted_cnt[name], interacted_total[name]) if interacted_total[name] else None
        # 综合喜爱度评分：兼顾渗透率、打开频次与有效停留时长，便于快速识别最受欢迎功能
        score = round(pen * 0.5 + math.log1p(op) * 12.0 + math.log1p(total_dwell_min * 10.0) * 8.0, 1)
        rows.append(
            {
                "name": name,
                "label": PANEL_LABELS.get(name, name),
                "is_core": any(k == name for k, _ in CORE_PANELS),
                "opens": op,
                "closes": cl,
                "players": up,
                "penetration_pct": pen,
                "avg_dwell_s": avg_dwell,
                "p50_dwell_s": p50_dwell,
                "total_dwell_min": total_dwell_min,
                "interacted_pct": inter_pct,
                "score": score,
            }
        )

    rows.sort(key=lambda x: (-x["opens"], -x["total_dwell_min"], -x["players"], x["name"]))
    return rows


def _compute_tutorial_funnel(
    conn: sqlite3.Connection,
    sessions: List[Dict[str, Any]],
    skip_events: List[Dict[str, Any]],
    filters: Dict[str, Any],
) -> Dict[str, Any]:
    """计算 6 步新手引导漏斗（支持 lumina_steps 表与 tutorial_skip 主动跳过统计）。"""
    session_map = {s["session_id"]: s for s in sessions}
    where_sql, params = _session_where(filters, "s")
    has_steps_table = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lumina_steps'").fetchone()
    )

    reached_by_step: Dict[str, set] = defaultdict(set)
    done_by_step: Dict[str, set] = defaultdict(set)
    durs_by_step: Dict[str, List[float]] = defaultdict(list)

    if has_steps_table and sessions:
        step_rows = conn.execute(
            f"""
            SELECT t.session_id, t.step, t.step_i, t.label, t.started_eff, t.done_eff, t.dur_eff, t.resumed
            FROM lumina_steps t
            JOIN lumina_sessions s ON s.session_id = t.session_id
            WHERE {where_sql}
            """,
            params,
        ).fetchall()
        for r in step_rows:
            sid = _extract_tut_step_id(r["step"])
            if not sid:
                continue
            sess_id = r["session_id"]
            reached_by_step[sid].add(sess_id)
            if r["done_eff"] is not None:
                done_by_step[sid].add(sess_id)
                if r["dur_eff"] is not None and not r["resumed"]:
                    durs_by_step[sid].append(float(r["dur_eff"]))

    # 统计主动跳过引导的步位
    skips_by_step: Counter = Counter()
    skip_players: set = set()
    for ev in skip_events:
        d = _safe_json(ev.get("data_json"))
        sid = _extract_tut_step_id(str(d.get("at_step") or ""))
        if sid:
            skips_by_step[sid] += 1
        skip_players.add(ev["player_id"])

    # 统计结束会话且未完赛时停留在各步的人次
    left_here: Counter = Counter()
    for s in sessions:
        if s["ended"] and not s.get("chain_done"):
            sid = _extract_tut_step_id(s.get("last_step"))
            if sid:
                left_here[sid] += 1

    base_reached = len(reached_by_step.get("1001", set()))
    steps_out: List[Dict[str, Any]] = []
    for idx, (sid, title, action) in enumerate(TUTORIAL_STEPS):
        r_cnt = len(reached_by_step.get(sid, set()))
        d_cnt = len(done_by_step.get(sid, set()))
        durs = durs_by_step.get(sid, [])
        steps_out.append(
            {
                "step_id": sid,
                "step_i": idx,
                "title": title,
                "action": action,
                "reached": r_cnt,
                "done": d_cnt,
                "step_rate_pct": _pct(d_cnt, r_cnt),
                "overall_rate_pct": _pct(d_cnt, base_reached) if base_reached else None,
                "p50_dur_s": round(_percentile(durs, 0.5) or 0.0, 1) if durs else None,
                "dur_samples": len(durs),
                "skips": int(skips_by_step.get(sid, 0)),
                "left_here": int(left_here.get(sid, 0)),
            }
        )

    chain_done_sessions = sum(1 for s in sessions if s.get("chain_done"))
    chain_done_players = len({s["player_id"] for s in sessions if s.get("chain_done")})
    entered_players = len({session_map[sid]["player_id"] for sid in reached_by_step.get("1001", set()) if sid in session_map})
    return {
        "steps": steps_out,
        "chain_done_sessions": chain_done_sessions,
        "chain_done_players": chain_done_players,
        "entered_players": entered_players,
        "skip_players": len(skip_players),
    }


def get_facets(db_path: Optional[str] = None) -> Dict[str, Any]:
    """查询全部可用筛选维度（批次 tb、平台 platform、构建版本 build 及最近上报时间）。"""
    with connect_readonly(db_path) as conn:
        if not _tables_ready(conn):
            return {
                "schema_ready": False,
                "tbs": [],
                "platforms": [],
                "builds": [],
                "total_events": 0,
                "total_sessions": 0,
                "last_event_at": None,
                "last_event_bj": "—",
            }

        tb_rows = conn.execute(
            """
            SELECT COALESCE(NULLIF(tb, ''), '__none__') AS tb_key,
                   COUNT(*) AS sessions,
                   COUNT(DISTINCT player_id) AS players,
                   MAX(last_at) AS last_at
            FROM lumina_sessions
            GROUP BY tb_key
            ORDER BY last_at DESC
            """
        ).fetchall()
        plat_rows = conn.execute(
            """
            SELECT COALESCE(NULLIF(platform, ''), 'unknown') AS platform,
                   COUNT(*) AS sessions,
                   COUNT(DISTINCT player_id) AS players
            FROM lumina_sessions
            GROUP BY platform
            ORDER BY sessions DESC
            """
        ).fetchall()
        build_rows = conn.execute(
            """
            SELECT build, COUNT(*) AS sessions, MAX(last_at) AS last_at
            FROM lumina_sessions
            WHERE build IS NOT NULL AND build <> ''
            GROUP BY build
            ORDER BY last_at DESC
            LIMIT 30
            """
        ).fetchall()
        totals = conn.execute(
            "SELECT COUNT(*) AS ev_cnt, MAX(occurred_at) AS last_at FROM lumina_events"
        ).fetchone()
        sess_cnt = conn.execute("SELECT COUNT(*) AS n FROM lumina_sessions").fetchone()["n"]

        return {
            "schema_ready": True,
            "tbs": [
                {
                    "value": r["tb_key"],
                    "label": "未标批次" if r["tb_key"] == "__none__" else r["tb_key"],
                    "sessions": int(r["sessions"]),
                    "players": int(r["players"]),
                    "last_bj": _to_beijing_str(r["last_at"]),
                }
                for r in tb_rows
            ],
            "platforms": [
                {"value": r["platform"], "sessions": int(r["sessions"]), "players": int(r["players"])}
                for r in plat_rows
            ],
            "builds": [
                {"value": r["build"], "sessions": int(r["sessions"]), "last_bj": _to_beijing_str(r["last_at"])}
                for r in build_rows
            ],
            "total_events": int(totals["ev_cnt"] or 0),
            "total_sessions": int(sess_cnt or 0),
            "last_event_at": totals["last_at"],
            "last_event_bj": _to_beijing_str(totals["last_at"]),
        }


def get_overview(filters: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """查询总览与留存页所需全部聚合数据。"""
    with connect_readonly(db_path) as conn:
        if not _tables_ready(conn):
            return {"schema_ready": False, "filters": filters, "kpis": {}, "daily_trend": [], "duration_buckets": [], "panels": [], "tutorial_funnel": {"steps": []}, "input_devices": {}, "env_stats": {}}

        sessions = _fetch_filtered_sessions(conn, filters)
        total_sessions = len(sessions)
        player_ids = {s["player_id"] for s in sessions}
        total_players = len(player_ids)
        active_sessions = sum(1 for s in sessions if not s["ended"])
        first_sessions = sum(1 for s in sessions if (s.get("session_n") or 1) == 1)

        eff_list = [float(s.get("max_eff_s") or 0.0) for s in sessions]
        total_eff_s = round(sum(eff_list), 1)
        total_fg_s = round(sum(float(s.get("max_fg_s") or 0.0) for s in sessions), 1)
        total_afk_s = round(sum(float(s.get("max_afk_s") or 0.0) for s in sessions), 1)
        total_bg_s = round(sum(float(s.get("max_bg_s") or 0.0) for s in sessions), 1)
        load_ms_list = [float(s["load_ms"]) for s in sessions if s.get("load_ms") is not None and s["load_ms"] >= 0]
        total_events = sum(int(s.get("events") or 0) for s in sessions)
        error_sessions = sum(1 for s in sessions if int(s.get("errors") or 0) > 0)
        error_count = sum(int(s.get("errors") or 0) for s in sessions)
        last_event_at = max((s["last_at"] for s in sessions if s.get("last_at")), default=None)

        # 一次性取出总览所需的几类明细事件
        overview_events = _fetch_events_for_sessions(
            conn,
            filters,
            ["panel", "heartbeat", "leave", "first_input", "boot", "tutorial_skip", "refused"],
        )
        panel_events: List[Dict[str, Any]] = []
        skip_events: List[Dict[str, Any]] = []
        first_input_ms: List[float] = []
        first_input_dev: Counter = Counter()
        kb_total = mouse_total = pen_total = 0
        refused_count = 0
        screens_counter: Counter = Counter()
        lang_counter: Counter = Counter()
        os_counter: Counter = Counter()
        new_save_sessions = 0

        for ev in overview_events:
            et = ev["type"]
            if et == "panel":
                panel_events.append(ev)
            elif et == "tutorial_skip":
                skip_events.append(ev)
            elif et == "refused":
                refused_count += 1
            elif et in ("heartbeat", "leave"):
                d = _safe_json(ev.get("data_json"))
                kb_total += int(d.get("win_kb") or 0)
                mouse_total += int(d.get("win_mouse") or 0)
                pen_total += int(d.get("win_pen") or 0)
            elif et == "first_input":
                d = _safe_json(ev.get("data_json"))
                after_ms = d.get("after_ready_ms")
                if isinstance(after_ms, (int, float)) and after_ms >= 0:
                    first_input_ms.append(float(after_ms))
                dev_code = d.get("device")
                if isinstance(dev_code, int):
                    first_input_dev[dev_code] += 1
            elif et == "boot":
                d = _safe_json(ev.get("data_json"))
                if d.get("is_new_save") is True:
                    new_save_sessions += 1
                sc = d.get("screen_count")
                if isinstance(sc, int) and sc >= 1:
                    screens_counter["3屏+" if sc >= 3 else f"{sc}屏"] += 1
                lang = str(d.get("lang") or "").strip()
                if lang:
                    lang_counter[lang] += 1
                os_name = str(d.get("os") or "").strip()
                if os_name:
                    os_counter[os_name] += 1

        # 按北京时间日维度统计每日活跃趋势
        daily_players: Dict[str, set] = defaultdict(set)
        daily_sessions: Counter = Counter()
        daily_eff_s: Dict[str, float] = defaultdict(float)
        daily_events: Counter = Counter()
        first_day_of_player: Dict[str, str] = {}
        for s in sorted(sessions, key=lambda x: x.get("first_at") or ""):
            day_str = _to_beijing_date(s.get("first_at"))
            if not day_str:
                continue
            pid = s["player_id"]
            daily_players[day_str].add(pid)
            daily_sessions[day_str] += 1
            daily_eff_s[day_str] += float(s.get("max_eff_s") or 0.0)
            daily_events[day_str] += int(s.get("events") or 0)
            if pid not in first_day_of_player:
                first_day_of_player[pid] = day_str

        new_players_by_day: Counter = Counter(first_day_of_player.values())
        # 补齐近 N 天的连续空日（days != all 时），让折线/柱图时间轴连贯
        trend_days: List[str]
        if filters["days"] != "all":
            n_days = int(filters["days"])
            today_bj = datetime.now(BEIJING_TZ).date()
            trend_days = [(today_bj - timedelta(days=i)).isoformat() for i in range(n_days - 1, -1, -1)]
        else:
            trend_days = sorted(daily_sessions.keys())

        daily_trend = [
            {
                "date": day_s,
                "players": len(daily_players.get(day_s, set())),
                "new_players": int(new_players_by_day.get(day_s, 0)),
                "sessions": int(daily_sessions.get(day_s, 0)),
                "eff_min": round(daily_eff_s.get(day_s, 0.0) / 60.0, 1),
                "events": int(daily_events.get(day_s, 0)),
            }
            for day_s in trend_days
        ]

        return_pct, return_num, return_den = _compute_return_24h(conn, sessions, filters)
        duration_buckets = _compute_duration_buckets(sessions)
        panels = _compute_panel_ranking(panel_events, total_players)
        tutorial_funnel = _compute_tutorial_funnel(conn, sessions, skip_events, filters)

        # 引导完成率优先用进入首步的玩家作为分母，回退用总玩家数
        tut_den = tutorial_funnel["entered_players"] or total_players
        tut_done_pct = _pct(tutorial_funnel["chain_done_players"], tut_den) if tut_den else None

        total_dev_inputs = kb_total + mouse_total + pen_total
        build_counter = Counter(str(s.get("build") or "未标版本") for s in sessions)

        return {
            "schema_ready": True,
            "filters": {k: v for k, v in filters.items() if k != "since_utc"},
            "kpis": {
                "players": total_players,
                "sessions": total_sessions,
                "first_sessions": first_sessions,
                "new_save_sessions": new_save_sessions,
                "active_sessions": active_sessions,
                "total_eff_s": total_eff_s,
                "total_fg_s": total_fg_s,
                "total_afk_s": total_afk_s,
                "total_bg_s": total_bg_s,
                "p50_eff_s": _percentile(eff_list, 0.5),
                "p90_eff_s": _percentile(eff_list, 0.9),
                "avg_eff_s": round(total_eff_s / total_sessions, 1) if total_sessions else None,
                "return_24h_pct": return_pct,
                "return_24h_num": return_num,
                "return_24h_den": return_den,
                "tutorial_done_pct": tut_done_pct,
                "tutorial_done_players": tutorial_funnel["chain_done_players"],
                "tutorial_entered_players": tut_den,
                "p50_load_ms": _percentile(load_ms_list, 0.5),
                "p90_load_ms": _percentile(load_ms_list, 0.9),
                "p50_first_input_ms": _percentile(first_input_ms, 0.5),
                "total_events": total_events,
                "total_inputs": total_dev_inputs,
                "refused_count": refused_count,
                "error_count": error_count,
                "error_sessions": error_sessions,
                "last_event_bj": _to_beijing_str(last_event_at),
            },
            "daily_trend": daily_trend,
            "duration_buckets": duration_buckets,
            "panels": panels,
            "tutorial_funnel": tutorial_funnel,
            "input_devices": {
                "total": total_dev_inputs,
                "keyboard": kb_total,
                "mouse": mouse_total,
                "pen": pen_total,
                "keyboard_pct": _pct(kb_total, total_dev_inputs),
                "mouse_pct": _pct(mouse_total, total_dev_inputs),
                "pen_pct": _pct(pen_total, total_dev_inputs),
                "first_input_devices": [
                    {"device": DEVICE_LABELS.get(k, str(k)), "count": v}
                    for k, v in first_input_dev.most_common()
                ],
                "state_time": {
                    "eff_s": total_eff_s,
                    "afk_s": total_afk_s,
                    "bg_s": total_bg_s,
                },
            },
            "env_stats": {
                "screens": [{"label": k, "count": v} for k, v in screens_counter.most_common()],
                "languages": [{"label": k, "count": v} for k, v in lang_counter.most_common()],
                "os": [{"label": k, "count": v} for k, v in os_counter.most_common()],
                "builds": [{"label": k, "count": v} for k, v in build_counter.most_common(10)],
            },
        }


def get_features(filters: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """查询各核心玩法偏好、经济循环、音频/陪伴模式与受阻摩擦明细。"""
    with connect_readonly(db_path) as conn:
        if not _tables_ready(conn):
            return {"schema_ready": False}

        sessions = _fetch_filtered_sessions(conn, filters)
        total_players = len({s["player_id"] for s in sessions})

        feature_types = [
            "pack_open",
            "synthesis",
            "shop_buy",
            "shop_refresh",
            "wardrobe_action",
            "setting_card",
            "imagination",
            "pair_interact",
            "movie_play",
            "cat_action",
            "pomodoro",
            "audio_change",
            "net_room",
            "pet_mode",
            "character_lifecycle",
            "level_up",
            "skill_unlock",
            "refused",
            "error",
        ]
        events = _fetch_events_for_sessions(conn, filters, feature_types)

        # 1. 盲盒卡包
        pack_total = 0
        pack_new = 0
        pack_players: set = set()
        pack_by_id: Counter = Counter()
        pack_by_rarity: Counter = Counter()

        # 2. 10合1 改造与服装店
        synth_total = 0
        synth_new = 0
        synth_players: set = set()
        synth_by_rarity: Counter = Counter()
        shop_buys = 0
        shop_gold = 0
        shop_refreshes = 0
        shop_players: set = set()
        shop_by_rarity: Counter = Counter()

        # 3. 试衣间与照片 AI 生成
        wardrobe_edits = 0
        wardrobe_players: set = set()
        ai_submits = 0
        ai_dones = 0
        ai_players: set = set()

        # 4. 设定卡
        card_total = 0
        card_free = 0
        card_skill = 0
        card_players: set = set()
        card_fields: Counter = Counter()

        # 5. 脑洞气泡
        img_stats: Dict[str, Counter] = defaultdict(Counter)
        img_players: set = set()

        # 6. 双人互动
        pair_start: Counter = Counter()
        pair_end: Counter = Counter()
        pair_rel_new = 0
        pair_rel_del = 0
        pair_players: set = set()

        # 7. 小剧场
        movie_start: Counter = Counter()
        movie_finish: Counter = Counter()
        movie_players: set = set()

        # 8. 宠物猫
        cat_actions: Counter = Counter()
        cat_wears: Counter = Counter()
        cat_players: set = set()

        # 9. 番茄钟
        pomo_actions: Counter = Counter()
        pomo_gold = 0
        pomo_exp = 0
        pomo_players: set = set()

        # 10. 音乐与白噪音（按玩家取最后一次设置作为稳定偏好 + 切换总次）
        audio_changes = 0
        audio_latest_by_player: Dict[str, Dict[str, Any]] = {}

        # 11. 联机同桌
        net_enter = 0
        net_host = 0
        net_join = 0
        net_leave = 0
        net_gifts = 0
        net_players: set = set()
        net_max_members = 0

        # 12. 桌面陪伴模式
        pet_modes: Counter = Counter()
        pet_mode_players: Dict[str, set] = defaultdict(set)

        # 13. 角色成长
        char_create = 0
        char_delete = 0
        level_ups = 0
        max_lv = 1
        lv_dist: Counter = Counter()
        skill_unlocks: Counter = Counter()
        skill_types: Counter = Counter()
        skill_players: set = set()

        # 14. 受阻摩擦与报错
        refused_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
        error_map: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

        for ev in events:
            et = ev["type"]
            pid = ev["player_id"]
            occ = ev["occurred_at"]
            d = _safe_json(ev.get("data_json"))

            if et == "pack_open":
                pack_total += 1
                pack_players.add(pid)
                if d.get("is_new") is True:
                    pack_new += 1
                pack_by_id[str(d.get("pack_id") or "unknown")] += 1
                pack_by_rarity[str(d.get("rarity") or "Common")] += 1
            elif et == "synthesis":
                synth_total += 1
                synth_players.add(pid)
                if d.get("is_new") is True:
                    synth_new += 1
                synth_by_rarity[str(d.get("to_rarity") or "Unknown")] += 1
            elif et == "shop_buy":
                shop_buys += 1
                shop_players.add(pid)
                shop_gold += int(d.get("price") or 0)
                shop_by_rarity[str(d.get("rarity") or "Unknown")] += 1
            elif et == "shop_refresh":
                shop_refreshes += 1
                shop_players.add(pid)
            elif et == "wardrobe_action":
                act = str(d.get("action") or "")
                wardrobe_players.add(pid)
                if act == "appearance_edit":
                    wardrobe_edits += 1
                elif act == "ai_gen_submit":
                    ai_submits += 1
                    ai_players.add(pid)
                elif act == "ai_gen_done":
                    ai_dones += 1
                    ai_players.add(pid)
            elif et == "setting_card":
                card_total += 1
                card_players.add(pid)
                if d.get("via_free_card") is True:
                    card_free += 1
                else:
                    card_skill += 1
                fk = str(d.get("field_key") or "").strip()
                if fk:
                    card_fields[fk] += 1
            elif et == "imagination":
                it = str(d.get("img_type") or "Unknown")
                act = str(d.get("action") or "other")
                img_stats[it][act] += 1
                img_players.add(pid)
            elif et == "pair_interact":
                act = str(d.get("action") or "")
                iid = str(d.get("interact_id") or "")
                pair_players.add(pid)
                if act == "start" and iid:
                    pair_start[iid] += 1
                elif act == "end" and iid:
                    pair_end[iid] += 1
                elif act == "relation_new":
                    pair_rel_new += 1
                elif act == "relation_removed":
                    pair_rel_del += 1
            elif et == "movie_play":
                mid = str(d.get("movie_id") or "unknown")
                act = str(d.get("action") or "")
                movie_players.add(pid)
                if act == "start":
                    movie_start[mid] += 1
                elif act == "finish":
                    movie_finish[mid] += 1
            elif et == "cat_action":
                act = str(d.get("action") or "other")
                cat_actions[act] += 1
                cat_players.add(pid)
                ws = str(d.get("wear_skin") or "").strip()
                if ws:
                    cat_wears[ws] += 1
            elif et == "pomodoro":
                act = str(d.get("action") or "other")
                pomo_actions[act] += 1
                pomo_players.add(pid)
                if act == "claim":
                    pomo_gold += int(d.get("reward_gold") or 0)
                    pomo_exp += int(d.get("reward_exp") or 0)
            elif et == "audio_change":
                audio_changes += 1
                audio_latest_by_player[pid] = d
            elif et == "net_room":
                act = str(d.get("action") or "")
                net_players.add(pid)
                if act == "enter":
                    net_enter += 1
                    if d.get("is_host") is True:
                        net_host += 1
                    else:
                        net_join += 1
                    mc = int(d.get("member_count") or 0)
                    if mc > net_max_members:
                        net_max_members = mc
                elif act == "leave":
                    net_leave += 1
                elif act == "gift_helped":
                    net_gifts += 1
            elif et == "pet_mode":
                mode = str(d.get("mode") or "other")
                pet_modes[mode] += 1
                pet_mode_players[mode].add(pid)
            elif et == "character_lifecycle":
                act = str(d.get("action") or "")
                if act == "create":
                    char_create += 1
                elif act == "delete":
                    char_delete += 1
            elif et == "level_up":
                level_ups += 1
                lv = int(d.get("lv") or 1)
                if lv > max_lv:
                    max_lv = lv
                lv_dist[lv] += 1
            elif et == "skill_unlock":
                sid = str(d.get("skill_id") or "").strip()
                st = str(d.get("skill_type") or "other").strip()
                skill_players.add(pid)
                if sid:
                    skill_unlocks[sid] += 1
                skill_types[st] += 1
            elif et == "refused":
                reason = str(d.get("reason") or "other")
                ctx = str(d.get("context") or "unknown")
                key = (reason, ctx)
                rec = refused_map.setdefault(
                    key,
                    {
                        "reason": reason,
                        "label": REFUSED_LABELS.get(reason, reason),
                        "context": ctx,
                        "count": 0,
                        "players_set": set(),
                        "last_at": occ,
                    },
                )
                rec["count"] += 1
                rec["players_set"].add(pid)
                if occ > rec["last_at"]:
                    rec["last_at"] = occ
            elif et == "error":
                kind = str(d.get("kind") or "error")
                at = str(d.get("at") or "unknown")
                msg = str(d.get("message") or "")[:160]
                ekey = (kind, at, msg)
                erec = error_map.setdefault(
                    ekey,
                    {
                        "kind": kind,
                        "at": at,
                        "message": msg,
                        "count": 0,
                        "players_set": set(),
                        "last_at": occ,
                    },
                )
                erec["count"] += 1
                erec["players_set"].add(pid)
                if occ > erec["last_at"]:
                    erec["last_at"] = occ

        # 汇总音频偏好（按玩家最新状态）
        bgm_tracks: Counter = Counter()
        bgm_on = waves_on = rain_on = birds_on = 0
        audio_players = len(audio_latest_by_player)
        for cfg in audio_latest_by_player.values():
            tr = str(cfg.get("bgm_track") or "afternoon")
            bgm_tracks[tr] += 1
            if cfg.get("bgm_enabled") is not False:
                bgm_on += 1
            if cfg.get("waves") is True:
                waves_on += 1
            if cfg.get("rain") is True:
                rain_on += 1
            if cfg.get("birdsong") is True:
                birds_on += 1

        refused_top = sorted(
            [
                {
                    "reason": v["reason"],
                    "label": v["label"],
                    "context": v["context"],
                    "count": v["count"],
                    "players": len(v["players_set"]),
                    "last_bj": _to_beijing_str(v["last_at"]),
                }
                for v in refused_map.values()
            ],
            key=lambda x: (-x["count"], -x["players"], x["reason"]),
        )[:30]

        errors_top = sorted(
            [
                {
                    "kind": v["kind"],
                    "at": v["at"],
                    "message": v["message"],
                    "count": v["count"],
                    "players": len(v["players_set"]),
                    "last_bj": _to_beijing_str(v["last_at"]),
                }
                for v in error_map.values()
            ],
            key=lambda x: (-x["count"], -x["players"]),
        )[:30]

        # 玩法渗透总览（用于横向对比「玩家最喜欢哪些玩法」）
        feature_adoption = [
            {"key": "pack_open", "label": "拆盲盒卡包", "players": len(pack_players), "events": pack_total, "penetration_pct": _pct(len(pack_players), total_players) or 0.0},
            {"key": "wardrobe", "label": "试衣换装/染色", "players": len(wardrobe_players), "events": wardrobe_edits + ai_submits, "penetration_pct": _pct(len(wardrobe_players), total_players) or 0.0},
            {"key": "imagination", "label": "脑洞互动气泡", "players": len(img_players), "events": sum(sum(c.values()) for c in img_stats.values()), "penetration_pct": _pct(len(img_players), total_players) or 0.0},
            {"key": "setting_card", "label": "设定卡/词条", "players": len(card_players), "events": card_total, "penetration_pct": _pct(len(card_players), total_players) or 0.0},
            {"key": "cat_action", "label": "宠物猫互动", "players": len(cat_players), "events": sum(cat_actions.values()), "penetration_pct": _pct(len(cat_players), total_players) or 0.0},
            {"key": "shop", "label": "金币服装店", "players": len(shop_players), "events": shop_buys + shop_refreshes, "penetration_pct": _pct(len(shop_players), total_players) or 0.0},
            {"key": "synthesis", "label": "10合1改造", "players": len(synth_players), "events": synth_total, "penetration_pct": _pct(len(synth_players), total_players) or 0.0},
            {"key": "pair_interact", "label": "双人互动/关系", "players": len(pair_players), "events": sum(pair_start.values()) + pair_rel_new, "penetration_pct": _pct(len(pair_players), total_players) or 0.0},
            {"key": "movie_play", "label": "互动小剧场", "players": len(movie_players), "events": sum(movie_start.values()), "penetration_pct": _pct(len(movie_players), total_players) or 0.0},
            {"key": "pomodoro", "label": "海岛番茄钟", "players": len(pomo_players), "events": sum(pomo_actions.values()), "penetration_pct": _pct(len(pomo_players), total_players) or 0.0},
            {"key": "net_room", "label": "同桌室联机", "players": len(net_players), "events": net_enter + net_gifts, "penetration_pct": _pct(len(net_players), total_players) or 0.0},
            {"key": "ai_gen", "label": "照片AI生成", "players": len(ai_players), "events": ai_submits, "penetration_pct": _pct(len(ai_players), total_players) or 0.0},
        ]
        feature_adoption.sort(key=lambda x: (-x["players"], -x["events"], x["key"]))

        return {
            "schema_ready": True,
            "total_players": total_players,
            "feature_adoption": feature_adoption,
            "packs": {
                "total": pack_total,
                "new_count": pack_new,
                "new_pct": _pct(pack_new, pack_total),
                "players": len(pack_players),
                "by_pack": [{"pack_id": k, "label": PACK_LABELS.get(k, k), "count": v} for k, v in pack_by_id.most_common()],
                "by_rarity": [
                    {"rarity": r, "label": RARITY_LABELS.get(r, r), "count": int(pack_by_rarity.get(r, 0))}
                    for r in RARITY_ORDER
                    if pack_by_rarity.get(r, 0) > 0
                ],
            },
            "economy": {
                "synthesis_total": synth_total,
                "synthesis_new": synth_new,
                "synthesis_players": len(synth_players),
                "synthesis_by_rarity": [
                    {"rarity": r, "label": RARITY_LABELS.get(r, r), "count": int(synth_by_rarity.get(r, 0))}
                    for r in RARITY_ORDER
                    if synth_by_rarity.get(r, 0) > 0
                ],
                "shop_buys": shop_buys,
                "shop_gold": shop_gold,
                "shop_refreshes": shop_refreshes,
                "shop_players": len(shop_players),
                "shop_by_rarity": [
                    {"rarity": r, "label": RARITY_LABELS.get(r, r), "count": int(shop_by_rarity.get(r, 0))}
                    for r in RARITY_ORDER
                    if shop_by_rarity.get(r, 0) > 0
                ],
            },
            "wardrobe": {
                "appearance_edits": wardrobe_edits,
                "players": len(wardrobe_players),
                "ai_submits": ai_submits,
                "ai_dones": ai_dones,
                "ai_players": len(ai_players),
                "ai_success_pct": _pct(ai_dones, ai_submits),
            },
            "setting_cards": {
                "total": card_total,
                "via_free": card_free,
                "via_skill": card_skill,
                "players": len(card_players),
                "top_fields": [{"field": k, "count": v} for k, v in card_fields.most_common(12)],
            },
            "imaginations": [
                {
                    "img_type": it,
                    "label": IMAGINATION_LABELS.get(it, it),
                    "triggered": int(cnt.get("triggered", 0)),
                    "completed": int(cnt.get("completed", 0)),
                    "cancelled": int(cnt.get("cancelled", 0)),
                    "expired": int(cnt.get("expired", 0)),
                    "completion_pct": _pct(cnt.get("completed", 0), cnt.get("triggered", 0)),
                }
                for it, cnt in sorted(img_stats.items(), key=lambda kv: -sum(kv[1].values()))
            ],
            "pair_interact": {
                "players": len(pair_players),
                "relation_new": pair_rel_new,
                "relation_removed": pair_rel_del,
                "by_type": [
                    {
                        "id": k,
                        "label": INTERACT_LABELS.get(k, k),
                        "starts": int(pair_start.get(k, 0)),
                        "ends": int(pair_end.get(k, 0)),
                    }
                    for k in sorted(set(pair_start.keys()) | set(pair_end.keys()), key=lambda x: -pair_start.get(x, 0))
                ],
            },
            "movies": [
                {
                    "movie_id": mid,
                    "label": MOVIE_LABELS.get(mid, mid),
                    "starts": int(movie_start.get(mid, 0)),
                    "finishes": int(movie_finish.get(mid, 0)),
                    "finish_pct": _pct(movie_finish.get(mid, 0), movie_start.get(mid, 0)),
                }
                for mid in sorted(set(movie_start.keys()) | set(movie_finish.keys()), key=lambda x: -movie_start.get(x, 0))
            ],
            "cats": {
                "players": len(cat_players),
                "created": int(cat_actions.get("create", 0)),
                "deleted": int(cat_actions.get("delete", 0)),
                "wear_unlocks": int(cat_actions.get("wear_unlock", 0)),
                "top_wears": [{"skin": k, "count": v} for k, v in cat_wears.most_common(10)],
            },
            "pomodoro": {
                "players": len(pomo_players),
                "starts": int(pomo_actions.get("start", 0)),
                "pauses": int(pomo_actions.get("pause", 0)),
                "resets": int(pomo_actions.get("reset", 0)),
                "claims": int(pomo_actions.get("claim", 0)),
                "claim_rate_pct": _pct(pomo_actions.get("claim", 0), pomo_actions.get("start", 0)),
                "reward_gold": pomo_gold,
                "reward_exp": pomo_exp,
            },
            "audio": {
                "changes": audio_changes,
                "players": audio_players,
                "bgm_enabled_pct": _pct(bgm_on, audio_players),
                "waves_pct": _pct(waves_on, audio_players),
                "rain_pct": _pct(rain_on, audio_players),
                "birdsong_pct": _pct(birds_on, audio_players),
                "tracks": [{"track": k, "label": BGM_LABELS.get(k, k), "players": v} for k, v in bgm_tracks.most_common()],
            },
            "net_room": {
                "players": len(net_players),
                "penetration_pct": _pct(len(net_players), total_players),
                "enters": net_enter,
                "host_enters": net_host,
                "join_enters": net_join,
                "leaves": net_leave,
                "gifts_helped": net_gifts,
                "max_members": net_max_members,
            },
            "pet_modes": [
                {
                    "mode": m,
                    "label": PET_MODE_LABELS.get(m, m),
                    "count": c,
                    "players": len(pet_mode_players.get(m, set())),
                }
                for m, c in pet_modes.most_common()
            ],
            "growth": {
                "char_created": char_create,
                "char_deleted": char_delete,
                "level_ups": level_ups,
                "max_lv": max_lv,
                "level_dist": [{"lv": k, "count": v} for k, v in sorted(lv_dist.items())],
                "skill_players": len(skill_players),
                "top_skills": [{"skill_id": k, "count": v} for k, v in skill_unlocks.most_common(12)],
                "skill_types": [{"type": k, "count": v} for k, v in skill_types.most_common()],
            },
            "refused_top": refused_top,
            "errors_top": errors_top,
        }


def get_players(
    filters: Dict[str, Any],
    search: str = "",
    sort: str = "last_seen",
    limit: int = 80,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """查询匿名玩家列表（聚合会话数、有效时长、最爱面板、引导状态与输入总量）。"""
    limit = max(1, min(300, int(limit)))
    search_low = (search or "").strip().lower()
    with connect_readonly(db_path) as conn:
        if not _tables_ready(conn):
            return {"schema_ready": False, "items": [], "total": 0}

        sessions = _fetch_filtered_sessions(conn, filters)
        if not sessions:
            return {"schema_ready": True, "items": [], "total": 0}

        # 拉取各玩家面板打开偏好与输入总量
        extra_events = _fetch_events_for_sessions(conn, filters, ["panel", "heartbeat", "leave", "refused"])
        panel_by_player: Dict[str, Counter] = defaultdict(Counter)
        inputs_by_player: Counter = Counter()
        refused_by_player: Counter = Counter()
        for ev in extra_events:
            pid = ev["player_id"]
            et = ev["type"]
            if et == "panel":
                d = _safe_json(ev.get("data_json"))
                if d.get("action") == "open" and d.get("name"):
                    panel_by_player[pid][str(d["name"])] += 1
            elif et in ("heartbeat", "leave"):
                d = _safe_json(ev.get("data_json"))
                inputs_by_player[pid] += int(d.get("win_kb") or 0) + int(d.get("win_mouse") or 0) + int(d.get("win_pen") or 0)
            elif et == "refused":
                refused_by_player[pid] += 1

        by_player: Dict[str, Dict[str, Any]] = {}
        for s in sessions:
            pid = s["player_id"]
            rec = by_player.get(pid)
            if rec is None:
                rec = {
                    "player_id": pid,
                    "short_id": pid[:8] + "…" + pid[-4:] if len(pid) > 14 else pid,
                    "tb": s.get("tb") or "",
                    "build": s.get("build") or "",
                    "platform": s.get("platform") or "",
                    "sessions": 0,
                    "active": False,
                    "first_at": s["first_at"],
                    "last_at": s["last_at"],
                    "total_eff_s": 0.0,
                    "total_fg_s": 0.0,
                    "events": 0,
                    "errors": 0,
                    "chain_done": False,
                    "last_step": s.get("last_step") or "",
                    "latest_session_id": s["session_id"],
                }
                by_player[pid] = rec
            rec["sessions"] += 1
            if not s["ended"]:
                rec["active"] = True
            if s["first_at"] < rec["first_at"]:
                rec["first_at"] = s["first_at"]
            if s["last_at"] > rec["last_at"]:
                rec["last_at"] = s["last_at"]
                rec["last_step"] = s.get("last_step") or rec["last_step"]
                rec["latest_session_id"] = s["session_id"]
                if s.get("build"):
                    rec["build"] = s["build"]
            rec["total_eff_s"] = round(rec["total_eff_s"] + float(s.get("max_eff_s") or 0.0), 1)
            rec["total_fg_s"] = round(rec["total_fg_s"] + float(s.get("max_fg_s") or 0.0), 1)
            rec["events"] += int(s.get("events") or 0)
            rec["errors"] += int(s.get("errors") or 0)
            if s.get("chain_done"):
                rec["chain_done"] = True

        items: List[Dict[str, Any]] = []
        for pid, rec in by_player.items():
            if search_low and search_low not in pid.lower() and search_low not in rec["tb"].lower():
                continue
            top_panels = [
                {"name": pname, "label": PANEL_LABELS.get(pname, pname), "count": cnt}
                for pname, cnt in panel_by_player.get(pid, Counter()).most_common(3)
            ]
            rec["top_panels"] = top_panels
            rec["inputs"] = int(inputs_by_player.get(pid, 0))
            rec["refused"] = int(refused_by_player.get(pid, 0))
            rec["first_bj"] = _to_beijing_str(rec["first_at"])
            rec["last_bj"] = _to_beijing_str(rec["last_at"])
            items.append(rec)

        if sort == "eff_desc":
            items.sort(key=lambda x: (-x["total_eff_s"], -x["sessions"], x["player_id"]))
        elif sort == "sessions_desc":
            items.sort(key=lambda x: (-x["sessions"], -x["total_eff_s"], x["player_id"]))
        elif sort == "inputs_desc":
            items.sort(key=lambda x: (-x["inputs"], -x["total_eff_s"], x["player_id"]))
        else:
            items.sort(key=lambda x: (x["last_at"], x["total_eff_s"]), reverse=True)

        return {"schema_ready": True, "total": len(items), "items": items[:limit]}


def get_sessions(
    filters: Dict[str, Any],
    player_id: str = "",
    limit: int = 80,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """查询会话列表（支持按指定 player_id 下钻）。"""
    limit = max(1, min(300, int(limit)))
    pid_filter = (player_id or "").strip()
    with connect_readonly(db_path) as conn:
        if not _tables_ready(conn):
            return {"schema_ready": False, "items": [], "total": 0}
        sessions = _fetch_filtered_sessions(conn, filters)
        if pid_filter:
            sessions = [s for s in sessions if s["player_id"] == pid_filter]
        total = len(sessions)
        out: List[Dict[str, Any]] = []
        for s in sessions[:limit]:
            pid = s["player_id"]
            out.append(
                {
                    "session_id": s["session_id"],
                    "player_id": pid,
                    "short_player": pid[:8] + "…" + pid[-4:] if len(pid) > 14 else pid,
                    "session_n": s.get("session_n"),
                    "tb": s.get("tb") or "",
                    "build": s.get("build") or "",
                    "platform": s.get("platform") or "",
                    "internal": bool(s.get("internal")),
                    "ended": bool(s["ended"]),
                    "first_bj": _to_beijing_str(s.get("first_at")),
                    "last_bj": _to_beijing_str(s.get("last_at")),
                    "load_ms": s.get("load_ms"),
                    "max_eff_s": round(float(s.get("max_eff_s") or 0.0), 1),
                    "max_fg_s": round(float(s.get("max_fg_s") or 0.0), 1),
                    "max_afk_s": round(float(s.get("max_afk_s") or 0.0), 1),
                    "max_bg_s": round(float(s.get("max_bg_s") or 0.0), 1),
                    "events": int(s.get("events") or 0),
                    "errors": int(s.get("errors") or 0),
                    "chain_done": bool(s.get("chain_done")),
                    "last_step": s.get("last_step") or "",
                    "last_room": s.get("last_room") or "",
                    "act_type": s.get("act_type") or "",
                }
            )
        return {"schema_ready": True, "total": total, "items": out}


def _describe_event(ev_type: str, data: Dict[str, Any]) -> str:
    """将单条埋点事件翻译为便于一眼阅读的中文摘要。"""
    if ev_type == "boot":
        save_tag = "全新存档" if data.get("is_new_save") else "老存档"
        return f"启动应用（{save_tag} · {data.get('os', '')} · {data.get('screen_count', 1)}屏 · {data.get('lang', '')}）"
    if ev_type == "ready":
        return f"桌面主场景就绪（耗时 {data.get('load_ms', 0)} ms · 伙伴 {data.get('desktop_ocs', 0)} · 猫 {data.get('desktop_cats', 0)}）"
    if ev_type == "first_input":
        dev = DEVICE_LABELS.get(data.get("device"), str(data.get("device", "")))
        return f"首次有效输入（{dev} · 就绪后 {data.get('after_ready_ms', 0)} ms）"
    if ev_type == "panel":
        pname = PANEL_LABELS.get(str(data.get("name") or ""), str(data.get("name") or ""))
        if data.get("action") == "open":
            return f"打开面板「{pname}」"
        dwell = data.get("dwell_s", 0)
        inter = " · 有操作" if data.get("interacted") else " · 仅浏览"
        return f"关闭面板「{pname}」（停留 {dwell}s{inter}）"
    if ev_type == "step_start":
        return f"开始新手引导：{data.get('label') or data.get('step')}"
    if ev_type == "step_done":
        return f"完成新手引导：{data.get('step')}（有效耗时 {data.get('eff', 0)}s）"
    if ev_type == "tutorial_skip":
        return f"主动跳过新手引导（停在步骤 {data.get('at_step')}）"
    if ev_type == "chain_done":
        return f"全部 6 步新手引导完成！（累计有效 {data.get('eff_s', 0)}s）"
    if ev_type == "pack_open":
        pk = PACK_LABELS.get(str(data.get("pack_id") or ""), str(data.get("pack_id") or ""))
        new_tag = " · 新品" if data.get("is_new") else " · 重复"
        return f"拆开盲盒「{pk}」→ {data.get('rarity', '')}{new_tag}"
    if ev_type == "synthesis":
        return f"10合1改造升阶 → {data.get('to_rarity', '')}（{'新品' if data.get('is_new') else '重复'}）"
    if ev_type == "shop_buy":
        return f"服装店直购物品 #{data.get('item_id', '')}（{data.get('rarity', '')} · {data.get('price', 0)} 金币）"
    if ev_type == "shop_refresh":
        return "刷新每日服装店货架"
    if ev_type == "wardrobe_action":
        act = str(data.get("action") or "")
        mapping = {"appearance_edit": "试衣间调整外观/染色", "ai_gen_submit": "提交照片 AI 生成角色", "ai_gen_done": "照片 AI 角色生成完成"}
        return mapping.get(act, f"试衣间操作：{act}")
    if ev_type == "setting_card":
        src = "免费明信片" if data.get("via_free_card") else "技能点"
        return f"解锁设定词条 {data.get('field_key', '')}（{src}）"
    if ev_type == "imagination":
        it = IMAGINATION_LABELS.get(str(data.get("img_type") or ""), str(data.get("img_type") or ""))
        return f"脑洞气泡[{it}] · {data.get('action', '')} (#{data.get('img_id', '')})"
    if ev_type == "pair_interact":
        act = str(data.get("action") or "")
        if act == "relation_new":
            return "双人正式建立好友关系"
        if act == "relation_removed":
            return "解除双人好友关系"
        iid = INTERACT_LABELS.get(str(data.get("interact_id") or ""), str(data.get("interact_id") or ""))
        return f"双人互动「{iid}」· {act}"
    if ev_type == "movie_play":
        mv = MOVIE_LABELS.get(str(data.get("movie_id") or ""), str(data.get("movie_id") or ""))
        return f"小剧场「{mv}」· {'开演' if data.get('action') == 'start' else '完播'}"
    if ev_type == "cat_action":
        act = str(data.get("action") or "")
        if act == "create":
            return f"领养新猫咪（当前共 {data.get('total_cats', 0)} 只）"
        if act == "delete":
            return f"送走猫咪（剩余 {data.get('total_cats', 0)} 只）"
        if act == "wear_unlock":
            return f"解锁猫咪配饰 {data.get('wear_skin', '')}"
        return f"猫咪操作：{act}"
    if ev_type == "pomodoro":
        act = str(data.get("action") or "")
        if act == "claim":
            return f"番茄钟领奖（+{data.get('reward_gold', 0)} 金币 / +{data.get('reward_exp', 0)} EXP）"
        return f"番茄钟 · {act}（{data.get('minutes', '')}分钟）" if data.get("minutes") else f"番茄钟 · {act}"
    if ev_type == "audio_change":
        tr = BGM_LABELS.get(str(data.get("bgm_track") or ""), str(data.get("bgm_track") or ""))
        amb = [nm for k, nm in (("waves", "海浪"), ("rain", "细雨"), ("birdsong", "鸟鸣")) if data.get(k)]
        return f"音景调整：BGM {'开' if data.get('bgm_enabled') else '关'}({tr}) · 白噪音={'/'.join(amb) or '无'}"
    if ev_type == "net_room":
        act = str(data.get("action") or "")
        if act == "enter":
            role = "房主建房" if data.get("is_host") else "入座同桌"
            return f"进入联机同桌室（{role} · {data.get('member_count', 1)}人）"
        if act == "gift_helped":
            return f"好友帮忙拆礼盒（{PACK_LABELS.get(str(data.get('pack_id') or ''), str(data.get('pack_id') or ''))}）"
        return "离开联机同桌室"
    if ev_type == "pet_mode":
        mode = PET_MODE_LABELS.get(str(data.get("mode") or ""), str(data.get("mode") or ""))
        if "enabled" in data:
            return f"切换模式「{mode}」→ {'开启' if data.get('enabled') else '关闭'}"
        return f"桌面操作「{mode}」"
    if ev_type == "level_up":
        return f"伙伴升级至 Lv.{data.get('lv', '')}"
    if ev_type == "skill_unlock":
        return f"解锁技能 {data.get('skill_id', '')}（{data.get('skill_type', '')}）"
    if ev_type == "refused":
        r = REFUSED_LABELS.get(str(data.get("reason") or ""), str(data.get("reason") or ""))
        return f"受阻提示：{r}（来源 {data.get('context', '')}）"
    if ev_type == "error":
        return f"客户端错误 [{data.get('kind', '')}] {data.get('at', '')}: {data.get('message', '')}"
    if ev_type == "heartbeat":
        return f"周期心跳（状态 {data.get('state', '')} · 键 {data.get('win_kb', 0)} / 鼠 {data.get('win_mouse', 0)} / 笔 {data.get('win_pen', 0)} · {data.get('fps', 0)} FPS）"
    if ev_type == "leave":
        return f"关闭退出（总输入 {data.get('inputs', 0)} · 末窗 键 {data.get('win_kb', 0)} / 鼠 {data.get('win_mouse', 0)} / 笔 {data.get('win_pen', 0)}）"
    if ev_type == "visibility":
        return f"运行态切换 → {data.get('state', '')}"
    return ev_type


def get_session_detail(session_id: str, limit: int = 400, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """查询单次会话的完整元数据与按序号排列的行为时间线。"""
    sid = (session_id or "").strip()
    if not sid or len(sid) > 80:
        return None
    limit = max(1, min(1000, int(limit)))
    with connect_readonly(db_path) as conn:
        if not _tables_ready(conn):
            return None
        row = conn.execute("SELECT * FROM lumina_sessions WHERE session_id = ?", (sid,)).fetchone()
        if row is None:
            return None
        s = dict(row)
        now_utc = datetime.now(timezone.utc)
        last_dt = _parse_iso(s.get("last_at"))
        idle_s = (now_utc - last_dt).total_seconds() if last_dt else END_AFTER_S + 1
        ended = bool(s.get("left_page") or idle_s > END_AFTER_S)

        ev_rows = conn.execute(
            """
            SELECT event_id, seq, type, occurred_at, eff_s, fg_s, afk_s, bg_s, task, step, room, day, data_json
            FROM lumina_events
            WHERE session_id = ?
            ORDER BY seq ASC
            LIMIT ?
            """,
            (sid, limit),
        ).fetchall()

        events_out: List[Dict[str, Any]] = []
        for er in ev_rows:
            data = _safe_json(er["data_json"])
            ev_type = er["type"]
            events_out.append(
                {
                    "event_id": er["event_id"],
                    "seq": int(er["seq"]),
                    "type": ev_type,
                    "is_pulse": ev_type in PULSE_TYPES,
                    "time_bj": _to_beijing_str(er["occurred_at"]),
                    "eff_s": round(float(er["eff_s"] or 0.0), 1),
                    "task": er["task"] or "",
                    "step": er["step"] or "",
                    "room": er["room"] or "",
                    "summary": _describe_event(ev_type, data),
                    "data": data,
                }
            )

        return {
            "session": {
                "session_id": s["session_id"],
                "player_id": s["player_id"],
                "session_n": s.get("session_n"),
                "tb": s.get("tb") or "",
                "build": s.get("build") or "",
                "platform": s.get("platform") or "",
                "internal": bool(s.get("internal")),
                "ended": ended,
                "first_bj": _to_beijing_str(s.get("first_at")),
                "last_bj": _to_beijing_str(s.get("last_at")),
                "load_ms": s.get("load_ms"),
                "max_eff_s": round(float(s.get("max_eff_s") or 0.0), 1),
                "max_fg_s": round(float(s.get("max_fg_s") or 0.0), 1),
                "max_afk_s": round(float(s.get("max_afk_s") or 0.0), 1),
                "max_bg_s": round(float(s.get("max_bg_s") or 0.0), 1),
                "events_total": int(s.get("events") or 0),
                "errors": int(s.get("errors") or 0),
                "chain_done": bool(s.get("chain_done")),
                "last_step": s.get("last_step") or "",
                "last_room": s.get("last_room") or "",
            },
            "events": events_out,
        }


def build_markdown_report(filters: Dict[str, Any], db_path: Optional[str] = None) -> str:
    """导出当前筛选条件下的 Markdown 玩法调优报告，便于存档或分享复盘。"""
    ov = get_overview(filters, db_path)
    ft = get_features(filters, db_path)
    kpis = ov.get("kpis") or {}
    now_bj = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
    lines: List[str] = [
        "# 《喵呜桌面伙伴》行为监控调优报告",
        "",
        f"- 导出时间（北京时间）：{now_bj}",
        f"- 筛选范围：近 {filters['days']} 天 | 平台={filters['platform']} | 批次={filters['tb']} | 人群={filters['audience']} | 构建={filters['build']}",
        "",
        "## 一、核心指标总览",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 独立玩家数 | {kpis.get('players', 0)} |",
        f"| 总会话数（首会话） | {kpis.get('sessions', 0)}（{kpis.get('first_sessions', 0)}） |",
        f"| 有效陪伴中位时长 (P50) | {kpis.get('p50_eff_s') or 0} s |",
        f"| 有效陪伴 P90 时长 | {kpis.get('p90_eff_s') or 0} s |",
        f"| 24h 回访率 | {kpis.get('return_24h_pct') if kpis.get('return_24h_pct') is not None else '样本不足'}%（{kpis.get('return_24h_num', 0)}/{kpis.get('return_24h_den', 0)}） |",
        f"| 6 步新手引导完赛率 | {kpis.get('tutorial_done_pct') if kpis.get('tutorial_done_pct') is not None else '—'}%（{kpis.get('tutorial_done_players', 0)}/{kpis.get('tutorial_entered_players', 0)}） |",
        f"| 受阻事件 / 客户端错误 | {kpis.get('refused_count', 0)} / {kpis.get('error_count', 0)} |",
        "",
        "## 二、最受欢迎功能面板排行",
        "",
        "| 功能面板 | 打开次数 | 独立玩家 | 渗透率 | 平均停留(s) | 累计停留(m) | 有操作率 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for p in ov.get("panels", []):
        inter = f"{p['interacted_pct']}%" if p.get("interacted_pct") is not None else "—"
        lines.append(
            f"| {p['label']} (`{p['name']}`) | {p['opens']} | {p['players']} | {p['penetration_pct']}% | {p['avg_dwell_s']} | {p['total_dwell_min']} | {inter} |"
        )

    lines.extend(
        [
            "",
            "## 三、6 步新手引导漏斗",
            "",
            "| 步骤 | 标题 | 到达 | 完成 | 步骤完成率 | P50 耗时(s) | 跳过 | 停步离开 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for st in (ov.get("tutorial_funnel") or {}).get("steps", []):
        rate = f"{st['step_rate_pct']}%" if st.get("step_rate_pct") is not None else "—"
        p50 = str(st["p50_dur_s"]) if st.get("p50_dur_s") is not None else "—"
        lines.append(
            f"| {st['step_id']} | {st['title']} | {st['reached']} | {st['done']} | {rate} | {p50} | {st['skips']} | {st['left_here']} |"
        )

    lines.extend(
        [
            "",
            "## 四、玩法功能渗透榜",
            "",
            "| 玩法模块 | 独立玩家 | 渗透率 | 触发次数 |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for fa in ft.get("feature_adoption", []):
        lines.append(f"| {fa['label']} | {fa['players']} | {fa['penetration_pct']}% | {fa['events']} |")

    dev = ov.get("input_devices") or {}
    lines.extend(
        [
            "",
            "## 五、输入设备占比",
            "",
            f"- 键盘：{dev.get('keyboard', 0)}（{dev.get('keyboard_pct') or 0}%）",
            f"- 鼠标：{dev.get('mouse', 0)}（{dev.get('mouse_pct') or 0}%）",
            f"- 数位笔：{dev.get('pen', 0)}（{dev.get('pen_pct') or 0}%）",
            "",
            "## 六、受阻与摩擦 Top 榜",
            "",
            "| 原因 | 上下文 | 触发次数 | 影响玩家 | 最近出现（北京时间） |",
            "| --- | --- | ---: | ---: | --- |",
        ]
    )
    for rf in ft.get("refused_top", [])[:15]:
        lines.append(f"| {rf['label']} (`{rf['reason']}`) | {rf['context']} | {rf['count']} | {rf['players']} | {rf['last_bj']} |")

    return "\n".join(lines) + "\n"
