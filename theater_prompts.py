"""AI 小剧场提示词远端热更包托管与按玩家 UID 灰度分流模块。

存储在 PROMPT_DIR（默认 /app/data/theater_prompts）：
  - manifest.json: 由本地 tools/theater-rsi/release-prompt.mjs 原子上传的契约版本映射
  - <kind>-v<N>-<hash>.json.gz: 内容寻址不可变压缩包
"""
import hashlib
import json
import os
import re
from pathlib import Path

# 允许公开下载的热更包文件名白名单正则（严禁任何目录穿越或非预期后缀）
BUNDLE_NAME_RE = re.compile(r"^(live|recap|guess)-v\d+-[0-9a-f]{8,16}\.json\.gz$")


def prompt_dir() -> Path:
    """返回热更包存储目录路径（支持通过环境变量在单测中覆盖）。"""
    return Path(os.getenv("THEATER_PROMPT_DIR", "/app/data/theater_prompts"))


def _in_canary_bucket(kind: str, canary_version: str, uid: str, percent: int) -> bool:
    """按玩家 UID 计算确定性哈希桶（0-99），保证同一玩家在同一灰度版本下始终命中同一分支。"""
    if percent <= 0 or not uid:
        return False
    if percent >= 100:
        return True
    digest = hashlib.sha1(f"{kind}:{canary_version}:{uid}".encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) % 100
    return bucket < percent


def resolve_manifest(contract: str = "1", uid: str = "") -> dict:
    """按客户端声明的契约版本与玩家 UID 返回当前应加载的热更包清单。"""
    c_key = str(contract or "1").strip()
    m_file = prompt_dir() / "manifest.json"
    raw = {}
    if m_file.is_file():
        try:
            raw = json.loads(m_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}

    slots = (raw.get("contracts") or {}).get(c_key) or {}
    bundles = {}
    for kind, cfg in slots.items():
        if not isinstance(cfg, dict):
            continue
        canary = cfg.get("canary")
        stable = cfg.get("stable")
        chosen = None
        channel = "stable"
        if isinstance(canary, dict) and canary.get("version"):
            pct = int(canary.get("percent") or 0)
            if _in_canary_bucket(kind, str(canary["version"]), uid, pct):
                chosen = canary
                channel = "canary"
        if chosen is None and isinstance(stable, dict) and stable.get("version"):
            chosen = stable
            channel = "stable"
        if chosen:
            bundles[kind] = {
                "version": chosen["version"],
                "sha256": chosen.get("sha256", ""),
                "gzBytes": chosen.get("gzBytes", 0),
                "url": chosen.get("url") or f"/theater/prompts/{chosen.get('file', '')}",
                "channel": channel,
            }

    return {
        "contractVersion": int(c_key) if c_key.isdigit() else 1,
        "updatedAt": raw.get("updatedAt", ""),
        "bundles": bundles,
    }


def read_bundle_bytes(name: str):
    """安全读取指定热更包原始 .json.gz 字节流；文件名不合法或不存在时返回 None。"""
    clean = (name or "").strip()
    if not BUNDLE_NAME_RE.fullmatch(clean):
        return None
    base = prompt_dir().resolve()
    target = (base / clean).resolve()
    if target.parent != base or not target.is_file():
        return None
    try:
        return target.read_bytes()
    except OSError:
        return None
