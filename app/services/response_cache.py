"""Router 通用可控响应缓存（内存 LRU + 独立 SQLite 持久化 + 单飞并发合并）。

设计要点：
1. 默认绝不自动缓存普通对话，仅在调用方显式传入合法 `router_cache_key` 时生效；
2. 最终存储键由 `router_cache_key`、实际模型、推理档位与 `response_format` 规范化摘要共同生成，
   避免客户端修改模型或 JSON Schema 后命中陈旧结构；
3. 使用独立 SQLite 文件（默认与 `conversations.db` 同目录的 `response_cache.db`），
   避免与业务埋点主库争抢写入锁；容器重启后仍保留热词缓存；
4. 仅缓存 HTTP 200 且内容非空（JSON 模式同时校验合法 JSON）的响应，命中时将 `usage` 归零，
   防止上游费用统计重复计费。
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from app.core.config import (
    RESPONSE_CACHE_DB_PATH,
    RESPONSE_CACHE_DEFAULT_TTL_SECONDS,
    RESPONSE_CACHE_MAX_MEMORY,
    RESPONSE_CACHE_MAX_ROWS,
    RESPONSE_CACHE_MAX_TTL_SECONDS,
)
from app.core.logging import log

# 客户端显式传入的缓存键最大长度限制，防止异常长键占用内存与索引
MAX_CACHE_KEY_LEN = 256


def parse_cache_options(request_json: dict[str, Any]) -> tuple[str | None, int, bool]:
    """从请求体解析服务端缓存控制参数：`(raw_key, ttl_seconds, bypass)`。"""
    raw_key = request_json.get("router_cache_key")
    if not isinstance(raw_key, str):
        return None, 0, False
    key = raw_key.strip()
    if not key or len(key) > MAX_CACHE_KEY_LEN:
        return None, 0, False

    raw_ttl = request_json.get("router_cache_ttl")
    if raw_ttl is None:
        ttl = RESPONSE_CACHE_DEFAULT_TTL_SECONDS
    else:
        try:
            ttl = int(raw_ttl)
        except (TypeError, ValueError):
            ttl = RESPONSE_CACHE_DEFAULT_TTL_SECONDS
    if ttl <= 0:
        return None, 0, False
    ttl = min(ttl, RESPONSE_CACHE_MAX_TTL_SECONDS)

    bypass = bool(request_json.get("router_cache_bypass", False))
    return key, ttl, bypass


def build_cache_digest(
    *,
    raw_key: str,
    model: str,
    reasoning_effort: Any,
    response_format: Any,
) -> str:
    """结合模型、推理档与输出结构生成防漂移的最终缓存存储键。"""
    fingerprint = json.dumps(
        {
            "k": raw_key,
            "m": str(model or ""),
            "e": str(reasoning_effort or ""),
            "rf": response_format if isinstance(response_format, (dict, str)) else None,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()


def is_cacheable_response(response_json: Any, response_format: Any) -> bool:
    """判断上游返回是否为可安全缓存的有效非空响应（JSON 模式额外校验可解析性）。"""
    if not isinstance(response_json, dict):
        return False
    choices = response_json.get("choices")
    if not isinstance(choices, list) or not choices:
        return False
    first = choices[0]
    if not isinstance(first, dict):
        return False
    message = first.get("message")
    if not isinstance(message, dict):
        return False
    content = message.get("content")
    if isinstance(content, list):
        text = "".join(str(x.get("text", "")) for x in content if isinstance(x, dict)).strip()
    elif isinstance(content, str):
        text = content.strip()
    else:
        return False
    if not text:
        return False

    # 如果调用方要求严格 JSON / JSON Schema，确保文本本身能正常反序列化，避免缓存截断残稿
    if isinstance(response_format, dict) and response_format.get("type") in {"json_schema", "json_object"}:
        try:
            parsed = json.loads(text)
            if not isinstance(parsed, (dict, list)):
                return False
        except Exception:
            return False
    return True


def make_cached_hit_payload(stored_response: dict[str, Any]) -> dict[str, Any]:
    """构造缓存命中时返回给客户端的深拷贝负载，并将计费 token 归零。"""
    payload = copy.deepcopy(stored_response)
    payload["usage"] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }
    payload["router_cache"] = "hit"
    return payload


class ResponseCache:
    """进程内 LRU + 独立 SQLite 持久化的异步响应缓存，支持并发单飞合并。"""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        max_memory: int | None = None,
        max_rows: int | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else Path(RESPONSE_CACHE_DB_PATH)
        self.max_memory = max(16, int(max_memory if max_memory is not None else RESPONSE_CACHE_MAX_MEMORY))
        self.max_rows = max(64, int(max_rows if max_rows is not None else RESPONSE_CACHE_MAX_ROWS))
        # 进程内热缓存：digest -> (expires_at, response_dict)
        self._mem: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._mem_lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._db_ready = False
        self._db_disabled = False
        self._writes_since_prune = 0
        # 并发单飞表（按事件循环隔离，避免跨循环复用 Future）
        self._inflight: dict[tuple[int, str], asyncio.Future] = {}

    def _ensure_db(self) -> sqlite3.Connection | None:
        """延迟初始化独立缓存库，若磁盘权限异常则静默降级为纯内存缓存。"""
        if self._db_disabled:
            return None
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.db_path), timeout=3.0)
            if not self._db_ready:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA busy_timeout=3000")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS response_cache (
                        digest TEXT PRIMARY KEY,
                        raw_key TEXT NOT NULL,
                        model TEXT NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        expires_at REAL NOT NULL,
                        last_hit_at REAL NOT NULL,
                        hit_count INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_response_cache_expires ON response_cache(expires_at)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_response_cache_last_hit ON response_cache(last_hit_at)"
                )
                conn.commit()
                self._db_ready = True
            return conn
        except Exception as exc:
            self._db_disabled = True
            log(f"[WARNING] Response cache SQLite disabled, falling back to memory only: {exc}")
            return None

    def _mem_get(self, digest: str, now: float) -> dict[str, Any] | None:
        with self._mem_lock:
            item = self._mem.get(digest)
            if item is None:
                return None
            expires_at, data = item
            if expires_at <= now:
                self._mem.pop(digest, None)
                return None
            self._mem.move_to_end(digest)
            return data

    def _mem_put(self, digest: str, expires_at: float, data: dict[str, Any]) -> None:
        with self._mem_lock:
            self._mem[digest] = (expires_at, copy.deepcopy(data))
            self._mem.move_to_end(digest)
            while len(self._mem) > self.max_memory:
                self._mem.popitem(last=False)

    def _db_get(self, digest: str, now: float) -> tuple[float, dict[str, Any]] | None:
        with self._db_lock:
            conn = self._ensure_db()
            if conn is None:
                return None
            try:
                row = conn.execute(
                    "SELECT response_json, expires_at FROM response_cache WHERE digest = ?",
                    (digest,),
                ).fetchone()
                if not row:
                    return None
                raw_json, expires_at = row[0], float(row[1])
                if expires_at <= now:
                    conn.execute("DELETE FROM response_cache WHERE digest = ?", (digest,))
                    conn.commit()
                    return None
                data = json.loads(raw_json)
                conn.execute(
                    "UPDATE response_cache SET last_hit_at = ?, hit_count = hit_count + 1 WHERE digest = ?",
                    (now, digest),
                )
                conn.commit()
                return expires_at, data
            except Exception as exc:
                log(f"[WARNING] Response cache SQLite read failed: {exc}")
                return None
            finally:
                conn.close()

    def _db_put(self, digest: str, raw_key: str, model: str, data: dict[str, Any], ttl: int, now: float) -> None:
        expires_at = now + ttl
        serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        with self._db_lock:
            conn = self._ensure_db()
            if conn is None:
                return
            try:
                conn.execute(
                    """
                    INSERT INTO response_cache (
                        digest, raw_key, model, response_json, created_at, expires_at, last_hit_at, hit_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    ON CONFLICT(digest) DO UPDATE SET
                        raw_key = excluded.raw_key,
                        model = excluded.model,
                        response_json = excluded.response_json,
                        created_at = excluded.created_at,
                        expires_at = excluded.expires_at,
                        last_hit_at = excluded.last_hit_at
                    """,
                    (digest, raw_key, model, serialized, now, expires_at, now),
                )
                self._writes_since_prune += 1
                # 每累计写入一定次数自动清理过期记录与超量冷数据，避免文件无限增长
                if self._writes_since_prune >= 64:
                    self._writes_since_prune = 0
                    conn.execute("DELETE FROM response_cache WHERE expires_at <= ?", (now,))
                    total = conn.execute("SELECT COUNT(*) FROM response_cache").fetchone()[0]
                    if total > self.max_rows:
                        overflow = total - self.max_rows
                        conn.execute(
                            """
                            DELETE FROM response_cache
                            WHERE digest IN (
                                SELECT digest FROM response_cache ORDER BY last_hit_at ASC LIMIT ?
                            )
                            """,
                            (overflow,),
                        )
                conn.commit()
            except Exception as exc:
                log(f"[WARNING] Response cache SQLite write failed: {exc}")
            finally:
                conn.close()

    async def get(self, digest: str) -> dict[str, Any] | None:
        """优先查内存 LRU，未命中时异步查独立 SQLite 并回填内存。"""
        now = time.time()
        mem_hit = self._mem_get(digest, now)
        if mem_hit is not None:
            return make_cached_hit_payload(mem_hit)
        db_hit = await asyncio.to_thread(self._db_get, digest, now)
        if db_hit is None:
            return None
        expires_at, data = db_hit
        self._mem_put(digest, expires_at, data)
        return make_cached_hit_payload(data)

    async def set(self, digest: str, *, raw_key: str, model: str, data: dict[str, Any], ttl: int) -> None:
        """同步写入内存热缓存，并异步持久化到独立 SQLite。"""
        now = time.time()
        self._mem_put(digest, now + ttl, data)
        await asyncio.to_thread(self._db_put, digest, raw_key, model, data, ttl, now)

    def acquire_inflight(self, digest: str) -> tuple[bool, asyncio.Future]:
        """登记单飞并发槽位：返回 `(is_leader, future)`，仅领跑者请求上游。"""
        loop = asyncio.get_running_loop()
        slot_key = (id(loop), digest)
        existing = self._inflight.get(slot_key)
        if existing is not None and not existing.done():
            return False, existing
        fut: asyncio.Future = loop.create_future()
        self._inflight[slot_key] = fut
        return True, fut

    def release_inflight(self, digest: str, fut: asyncio.Future, result: dict[str, Any] | None) -> None:
        """释放单飞槽位并唤醒所有同键并发等待者。"""
        loop = asyncio.get_running_loop()
        slot_key = (id(loop), digest)
        if self._inflight.get(slot_key) is fut:
            self._inflight.pop(slot_key, None)
        if not fut.done():
            fut.set_result(result)


# 模块级默认单例（可在单元测试中通过 monkeypatch 替换为独立临时库实例）
DEFAULT_RESPONSE_CACHE = ResponseCache()
