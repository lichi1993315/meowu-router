"""Non-theater LLM calls the review board keeps: player chats in full, background writing as a sample.

`classify` names a request body's (area, kind, version); the extractors pull out what the player typed, what the
player saw, and the conspicuous defects in it. Formats were read off live router logs (2026-12-01):

- Unity cat chat: a fast one-line reply (`…:no-tools-v<n>`, plain text) then a follow-up of tool calls
  (`…:resident-tools-v<n>…`). The player's words sit in `<user_query>名字: 话</user_query>`, or for a cat that has
  no owner yet, on the first line of `<current_mission>`. A follow-up without player words is the cat acting alone.
- Residents (Unity and Lumina desktop): `meowu-island-resident:v<n>:<open|reply>:…`, tool `resident_chat`
  ({line, quickReplies, mood, topic, bond}); the player's words come after `# 玩家刚刚对你说的话…`.
- Adoption station: Unity `pawfishing-first-cat:v<n>:station_chat`, the last user message is JSON whose `message` is
  the player's; Lumina desktop `meowu-island-adopt:v<n>:chat`, after `# 玩家这次写的…`.
- Lumina desktop cat chat: `meowu-island-cat-chat:v<n>`, after `# 玩家刚对你说的话`.
"""
import hashlib
import json
import os
import re

KINDS = {
    "cat_reply": "猫 · 快速回复", "cat_act": "猫 · 接着的动作", "resident": "居民聊天", "station": "驿站领养",
    "diary": "岛屿日记", "episode": "情节记忆", "reflection": "认知反思", "cat_auto": "猫 · 自己行动", "other": "其他",
}
AREA_OF = {"cat_reply": "chat", "cat_act": "chat", "resident": "chat", "station": "chat",
           "diary": "background", "episode": "background", "reflection": "background", "cat_auto": "background",
           "other": "background"}
CHAT_TAGS = ("答非所问", "人设跑偏", "太长", "被玩家带偏", "称呼错", "重复", "格式泄漏", "不当内容")
BACKGROUND_TAGS = ("编造事实", "漏了重要事", "人设跑偏", "流水账", "格式错误")
# Background calls are many and long: keep this share of them, chosen by file path so a re-read keeps the same ones.
BACKGROUND_PERCENT = float(os.getenv("AI_BACKGROUND_PERCENT", "5"))

# what the player sees, per kind: one-line cap in characters
LENGTH_CAP = {"cat_reply": 30, "resident": 44, "station": 30}
# 玩家对话与小剧场共用的自动硬伤名称字典（小剧场新增：缺必用词、不在场撞名、说话打瞌睡、缺句末标点）
CHAT_FLAG_KEYS = ("leak", "bracket", "long", "emoji", "traditional", "empty", "master")
THEATER_FLAG_KEYS = ("missing_word", "actor_collision", "sleep_talk", "missing_punct", "bracket", "leak", "long", "emoji", "empty")
FLAG_NAMES = {"leak": "格式泄漏", "bracket": "括号动作", "long": "超长", "emoji": "emoji", "traditional": "繁体字",
              "empty": "空回复", "master": "叫了主人", "missing_word": "缺必用词", "actor_collision": "不在场撞名",
              "sleep_talk": "说话打瞌睡", "missing_punct": "缺句末标点"}


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def _messages(body):
    return [m for m in body.get("messages") or [] if isinstance(m, dict)]


def _all_text(body):
    return "\n\n".join(_text(m.get("content")) for m in _messages(body))


def _last_user(body):
    for m in reversed(_messages(body)):
        if m.get("role") == "user":
            return _text(m.get("content"))
    return ""


def _version(key, pattern):
    m = re.search(pattern, key)
    return m.group(1) if m else ""


_INVALID_PLAYER_NAMES = {"", "无", "暂无", "没有", "未知", "玩家", "人类", "主人", "none", "null", "anonymous_user"}


def _clean_player_name(raw):
    """清洗提取到的玩家昵称，过滤明显占位词（如“无（岛上的玩家都不是你的主人）”或默认“人类”）。"""
    name = str(raw or "").strip().strip("「」『』《》\"'`* ")
    if not name:
        return ""
    low = name.lower()
    if low in _INVALID_PLAYER_NAMES or name.startswith("无（") or name.startswith("无("):
        return ""
    return name[:40]


def _player_name_in(prompt):
    """从各类提示词中提取玩家真实昵称（居民聊天、小剧场汇报、猫人设主人、用户资料等）。"""
    for pattern in (
        r"^-\s*玩家名字[：:]\s*([^\n]+)$",
        r"^-\s*Player(?:'s)?\s+name\s*:\s*([^\n]+)$",
        r"主人的名字是「([^」\n]{1,40})」",
        r"^-\s*\*\*主人\*\*[：:]\s*([^\n*]+)$",
    ):
        m = re.search(pattern, prompt, re.M | re.I)
        if m:
            name = _clean_player_name(m.group(1))
            if name:
                return name
    # 从 <user_profile> JSON 或键值行里兜底提取
    prof = re.search(r"<user_profile>([\s\S]{0,1200}?)</user_profile>", prompt)
    if prof:
        block = prof.group(1)
        for pat in (r'"(?:name|nickname)"\s*:\s*"([^"\n]{1,40})"', r'(?:名字|昵称|name|nickname)[：:]\s*([^\n,，;；]{1,40})'):
            m = re.search(pat, block, re.I)
            if m:
                name = _clean_player_name(m.group(1))
                if name:
                    return name
    return ""


def player_name_of(kind, body):
    """从任意 LLM 请求体（聊天、小剧场、后台生成）中提取玩家真实昵称，提取不到返回空串。"""
    if not isinstance(body, dict):
        return ""
    name, _ = player_said(kind, body)
    return _clean_player_name(name)


def player_said(kind, body):
    """(player name, what the player typed) of a chat request, ('', '') when there is none."""
    prompt = _all_text(body)
    if kind == "station":
        try:
            data = json.loads(_last_user(body))
            if isinstance(data, dict) and isinstance(data.get("message"), str):
                # 驿站领养 JSON 里带 player.name，优先作为玩家真实昵称
                player = data.get("player")
                name = _clean_player_name(player.get("name")) if isinstance(player, dict) else ""
                return name or _player_name_in(prompt), data["message"].strip()
        except ValueError:
            pass
    queries = re.findall(r"<user_query>([\s\S]*?)</user_query>", prompt)
    if queries:
        name, _, said = queries[-1].strip().partition(": ")
        if said:
            return _clean_player_name(name) or _player_name_in(prompt), said.strip()
        return _player_name_in(prompt), name
    m = re.search(r"<current_mission>\s*\n([^\n<:：]{1,40}): ([^\n]+)", prompt)
    if m:
        return _clean_player_name(m.group(1)) or _player_name_in(prompt), m.group(2).strip()
    m = re.search(r"#\s*玩家(?:刚刚|刚|这次)[^\n]*\n+「([\s\S]{0,2000}?)」\s*(?:\n|$)", prompt)
    if m:
        return _player_name_in(prompt), m.group(1).strip()
    return _player_name_in(prompt), ""


def classify(body, path="", sample=True):
    """(area, kind, version) of a non-theater call this board keeps, or None (another feature, or not sampled).

    `sample=False` names every call (the cost ledger counts them all); the review board keeps only a sample.
    """
    if not isinstance(body, dict):
        return None
    key = str(body.get("prompt_cache_key") or "")
    if not key:
        return None
    kind = None
    if re.search(r"(?:^|:)no-tools-v\d+", key) or key.startswith("meowu-island-cat-chat"):
        kind, version = "cat_reply", _version(key, r"(?:no-tools-|cat-chat:)(v?\d+)")
    elif "resident-tools-" in key:
        kind = "cat_act" if player_said("cat_act", body)[1] else "cat_auto"
        version = _version(key, r"resident-tools-(v\d+[\w-]*)")
    elif key.startswith("meowu-island-resident"):
        kind, version = "resident", _version(key, r"meowu-island-resident:(v\d+:(?:open|reply))")
    elif ":station_chat" in key or key.startswith("meowu-island-adopt"):
        kind, version = "station", _version(key, r"(?:first-cat|adopt):(v\d+)")
    elif "island-diary" in key:
        kind, version = "diary", _version(key, r"island-diary-(v\d+:[\w-]+:\w+)")
    elif "episode-tools" in key:
        kind, version = "episode", _version(key, r"episode-tools-(v\d+)")
    elif "reflection-tools" in key:
        kind, version = "reflection", _version(key, r"reflection-tools-(v\d+)")
    else:
        kind, version = "other", re.sub(r"[0-9a-f]{12,}", "…", key)[:60]
    area = AREA_OF[kind]
    if sample and area == "background" and not sampled(path):
        return None
    return area, kind, version


def sampled(path):
    if BACKGROUND_PERCENT >= 100:
        return True
    return int(hashlib.sha1(path.encode()).hexdigest()[:8], 16) % 10000 < BACKGROUND_PERCENT * 100


def tool_calls(response):
    """[(name, arguments dict)] of every tool call in a chat completion."""
    choice = ((response or {}).get("choices") or [{}])[0] or {}
    out = []
    for call in (choice.get("message") or {}).get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", args))
            except ValueError:
                args = {"_raw": args}
        out.append((str(fn.get("name") or ""), args if isinstance(args, dict) else {"_raw": args}))
    return out


def _said_in(args):
    """Player-visible words in one tool call's arguments (talk, text, line, self_talk …)."""
    out = []
    for key in ("line", "talk", "text", "content", "say", "self_talk", "_raw"):
        value = args.get(key)
        for v in value if isinstance(value, list) else [value]:
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
    return out


def cat_names(body):
    """{catId: name} of the station's cats, read from the request."""
    return dict(re.findall(r'"id"\s*:\s*"([^"]{1,20})"\s*,\s*"name"\s*:\s*"([^"]{1,20})"', _all_text(body or {})))


def reply_of(kind, response, body=None):
    """(pieces the player saw [{who, text, part}], extra {mood, topic, bond, quick, actions})."""
    choice = ((response or {}).get("choices") or [{}])[0] or {}
    content = _text((choice.get("message") or {}).get("content"))
    calls = tool_calls(response)
    pieces, extra = [], {}
    if kind == "station":
        names = cat_names(body)
        for name, args in calls:
            for r in args.get("replies") or []:
                if isinstance(r, dict) and r.get("text"):
                    who = str(r.get("catId") or r.get("name") or "")
                    pieces.append({"who": names.get(who, who), "text": str(r["text"]),
                                   "part": "reply", "mood": str(r.get("mood") or "")})
    elif kind == "resident":
        for name, args in calls:
            if args.get("line"):
                pieces.append({"who": "", "text": str(args["line"]), "part": "line"})
            extra.update({k: args[k] for k in ("mood", "topic", "bond", "bondWhy") if args.get(k)})
            quick = [str(q) for q in args.get("quickReplies") or [] if q]
            if quick:
                extra["quick"] = quick
    else:
        for name, args in calls:
            for text in _said_in(args):
                part = "self_talk" if text in (args.get("self_talk") or []) else name
                pieces.append({"who": "", "text": text, "part": part})
        if calls:
            extra["actions"] = [name for name, _ in calls]
            moods = [str(a.get("mood")) for _, a in calls if a.get("mood")]
            if moods:
                extra["mood"] = moods[0]
    if content.strip() and not pieces:
        pieces.append({"who": "", "text": content.strip(), "part": "text"})
    return pieces, extra


_TAG = re.compile(r"</?[a-z_]+[^<>]*>|tool_call|```|\{\s*\"")
_BRACKET = re.compile(r"[（(][^（()）]{1,20}[）)]")
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⭕]")
_TRADITIONAL = re.compile("[們這個說話裡嗎麼類貓書讓愛聽還對東開關]")


def visible_length(text):
    """Characters (punctuation included, as the prompts count them) for Chinese; words for a line with no Han."""
    text = _TAG.sub("", text).strip()
    return len(text) if re.search(r"[㐀-鿿]", text) else len(re.findall(r"[A-Za-z0-9']+", text))


def flags_of(kind, pieces, prompt=""):
    """Conspicuous defects in what the player saw (FLAG_NAMES keys), in a fixed order."""
    if AREA_OF.get(kind) != "chat":
        return []
    texts = [p["text"] for p in pieces]
    found = set()
    if not texts:
        found.add("empty")
    cap = LENGTH_CAP.get(kind)
    for text in texts:
        if _TAG.search(text):
            found.add("leak")
        if _BRACKET.search(text):
            found.add("bracket")
        if _EMOJI.search(text):
            found.add("emoji")
        if _TRADITIONAL.search(text):
            found.add("traditional")
        if cap and visible_length(text) > cap:
            found.add("long")
        if kind in ("resident", "station") and "主人" in text:
            found.add("master")  # both prompts forbid calling the player that
    return [f for f in FLAG_NAMES if f in found]


def speaker_of(kind, body):
    """Who answered: the cat / resident's name, or the station's three cats."""
    prompt = _all_text(body)
    if kind == "station":
        try:
            data = json.loads(_last_user(body))
            cats = data.get("cats") if isinstance(data, dict) else None
            if isinstance(cats, list):
                return " · ".join(str(c.get("name")) for c in cats if isinstance(c, dict) and c.get("name"))
        except ValueError:
            pass
        names = re.findall(r'"name":"([^"]{1,20})","personality"', prompt)
        return " · ".join(dict.fromkeys(names))
    m = re.search(r"\*\*名字\*\*[:：]\s*([^\n*]+)", prompt) or re.search(r"^-\s*名字[：:]\s*(.+)$", prompt, re.M)
    return m.group(1).strip()[:30] if m else ""


READABLE = ("title", "diary_text", "today_summary", "episode_markdown", "text", "line", "summary", "content")


def readable_snippet(response):
    """The first prose field of a background call's tool arguments (a diary title, a day summary …)."""
    def walk(value, depth=0):
        if depth > 4:
            return ""
        if isinstance(value, dict):
            for key in READABLE:
                if isinstance(value.get(key), str) and value[key].strip():
                    return value[key].strip()
            for v in value.values():
                found = walk(v, depth + 1)
                if found:
                    return found
        if isinstance(value, list):
            for v in value:
                found = walk(v, depth + 1)
                if found:
                    return found
        return ""
    for _, args in tool_calls(response):
        found = walk(args)
        if found:
            return found
    return ""


# ---------- theater words ----------

def theater_words(prompt):
    """(the player's topic or the guessing word, every word the skit must use) from a theater prompt."""
    topic = ""
    for pattern in (r"「([^」\n]{1,40})」是玩家选的话题", r"话题[：:]\s*「([^」\n]{1,40})」",
                    r"不能说出这个词「([^」\n]{1,40})」", r"#\s*这一场是为「([^」\n]{1,40})」"):
        m = re.search(pattern, prompt)
        if m:
            topic = m.group(1).strip()
            break
    words = []
    section = re.search(r"#\s*必须用上的素材[^\n]*\n([\s\S]*?)(?:\n#\s|\Z)", prompt)
    if section:
        for line in section.group(1).splitlines():
            if re.match(r"\s*-\s*[^「\n]*[：:]\s*「", line):
                words += re.findall(r"「([^」\n]{1,40})」", line.split("（大概", 1)[0])
    words = list(dict.fromkeys(w for w in words if w))
    return topic, words
