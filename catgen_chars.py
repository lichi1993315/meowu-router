"""Who a player talked to, as a picture: the characters players made with catgen (`?type=player`), matched to the
residents in /theater's player chats.

deploy/nas/catgen_chars_sync.py mirrors `index.jsonl` (one character order per line) and `thumbs/` into
`data/catgen_chars/`. A chat only carries the resident's name, so a resident is matched by name:

- own     the player made a character by that name (the version shown is the newest one made before the chat);
- borrow  someone else did (exactly one other player; with several the maker is unknown and no picture is shown);
- cat     cats are the game's own (adopted, named by the player): the head icon of the breed its prompt names
          (theater_static/cat/ via /theater/media/cat/, deploy/build_cat_heads.py), when the breed is known;
- unknown nobody made one by that name (a resident the game ships, or a renamed character).
"""
import os
import re
import zlib
from datetime import datetime, timezone
from pathlib import Path
import json

CAT_KINDS = frozenset(("cat_reply", "cat_act", "station"))
THUMB_URL = "/theater/media/char/"
SRC_ORDER = {"own": 0, "borrow": 1, "cat": 2, "unknown": 3}
LINES_PER_SESSION = 12
CAT_URL = "/theater/media/cat/"
CAT_DIR = Path(__file__).resolve().parent / "theater_static" / "cat"
CAT_TABLE = CAT_DIR / "breeds.json"
BREED_LINE = re.compile(r"品种\*\*\s*[:：]\s*([^\n\\\"*]{1,40})")


def folder():
    env = os.getenv("CATGEN_CHARS")
    if env:
        return Path(env)
    return Path(os.getenv("THEATER_DB", "/app/data/theater_monitor.sqlite3")).parent / "catgen_chars"


class Index:
    """index.jsonl, looked up by player and by name."""

    def __init__(self, records):
        self.records = records
        self.by_user = {}   # user_id -> {name -> [records, oldest first]}
        self.owners = {}    # name -> {user_id} who made it (finished)
        for r in sorted(records, key=lambda r: r.get("created") or ""):
            name = r.get("name") or ""
            if not name:
                continue
            self.by_user.setdefault(r["user_id"], {}).setdefault(name, []).append(r)
            if r.get("state") == "done":
                self.owners.setdefault(name, set()).add(r["user_id"])

    def versions(self, user_id, name):
        """The finished orders of one player's character, oldest first, numbered from 1."""
        return [r for r in self.by_user.get(user_id, {}).get(name, []) if r.get("state") == "done"]


_cache = {"key": None, "index": Index([])}


def load(path=None):
    """The index, re-read when index.jsonl changes; empty when there is none."""
    file = Path(path or folder()) / "index.jsonl"
    try:
        st = file.stat()
    except OSError:
        return Index([])
    key = (str(file), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        records = []
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("id") and r.get("user_id"):
                records.append(r)
        _cache.update(key=key, index=Index(records))
    return _cache["index"]


_breeds = {"key": None, "table": {}}
_breed_of_call = {}


def breed_table(path=None):
    """{breed name in any language: skin}, re-read when breeds.json changes."""
    file = Path(path or CAT_TABLE)
    try:
        st = file.stat()
    except OSError:
        return {}
    key = (str(file), st.st_mtime_ns)
    if _breeds["key"] != key:
        try:
            _breeds.update(key=key, table=json.loads(file.read_text(encoding="utf-8")))
        except ValueError:
            _breeds.update(key=key, table={})
    return _breeds["table"]


def breed_in(prompt):
    """The breed a cat's prompt gives it (`- **品种**: 蓝猫`), or ""."""
    m = BREED_LINE.search(prompt or "")
    return m.group(1).strip() if m else ""


def breeds_of(db, ids):
    """{call id: breed} for these calls (cats' prompts, read once each and remembered)."""
    want = [i for i in dict.fromkeys(ids) if i not in _breed_of_call]
    for k in range(0, len(want), 500):
        part = want[k:k + 500]
        for r in db.execute(f"SELECT id, request FROM calls WHERE id IN ({','.join('?' * len(part))})", part):
            raw = r["request"]
            try:
                text = zlib.decompress(raw).decode() if isinstance(raw, bytes) else (raw or "")
            except (zlib.error, UnicodeDecodeError):
                text = ""
            _breed_of_call[r["id"]] = breed_in(text)
    if len(_breed_of_call) > 200000:
        _breed_of_call.clear()
    return {i: _breed_of_call.get(i, "") for i in ids}


def cat_look(breed):
    """A cat's look: its breed and, when the game has a head icon for it, the picture."""
    skin = breed_table().get(breed) if breed else None
    return {"src": "cat", **({"breed": breed} if breed else {}),
            **({"skin": skin, "thumb": f"{CAT_URL}{skin}.webp"} if skin else {})}


def cat_head_path(name):
    """The file for a /theater/media/cat/<skin>.webp request, or None."""
    if not re.fullmatch(r"[A-Za-z0-9]{1,6}\.webp", name or ""):
        return None
    file = CAT_DIR / name
    return file if file.is_file() else None


def thumb_path(name, path=None):
    """The picture file for a /theater/media/char/<name> request, or None (only names index.jsonl could produce)."""
    if not name or "/" in name or "\\" in name or not name.endswith(".webp") or name.startswith("."):
        return None
    file = Path(path or folder()) / "thumbs" / name
    return file if file.is_file() else None


def _pick(vers, at):
    """(number, record) of the newest version made before `at`, else the first."""
    best = 0
    for i, r in enumerate(vers):
        if (r.get("created") or "") <= (at or ""):
            best = i
    return best + 1, vers[best]


def _look(r, number, count):
    return {"job": r["id"], "code": r.get("code") or "", "ver": number, "vers": count, "made": r.get("created") or "",
            "thumb": THUMB_URL + r["thumb"] if r.get("thumb") else ""}


def resolve(ix, user_id, speaker, kind, at, names=None, breed=""):
    """What `speaker` looked like to this player at `at`: {"src": own|borrow|cat|unknown, …}; `breed` a cat's."""
    if kind in CAT_KINDS:
        return cat_look(breed)
    if not speaker:
        return {"src": "unknown"}
    vers = ix.versions(user_id, speaker)
    if vers:
        n, r = _pick(vers, at)
        return {"src": "own", **_look(r, n, len(vers))}
    if ix.by_user.get(user_id, {}).get(speaker):
        return {"src": "own", "failed": True}
    others = ix.owners.get(speaker, set()) - {user_id}
    if len(others) == 1:
        by = next(iter(others))
        vers = ix.versions(by, speaker)
        n, r = _pick(vers, at)
        return {"src": "borrow", "by": by, "by_name": (names or {}).get(by, ""), **_look(r, n, len(vers))}
    if others:
        return {"src": "borrow", "by": "", "makers": len(others)}
    return {"src": "unknown"}


def user_names(db):
    return {r["user_id"]: r["name"] for r in db.execute("SELECT user_id, name FROM user_names")}


def speakers_ever(db, user_ids):
    """{user_id: {speaker: {kind, id, at}}} over all their chats (any date): who they talked to (one call each, for a
    cat's breed), to tell which characters were never talked to."""
    out = {}
    ids = list(user_ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in db.execute(f"SELECT user_id, speaker, MIN(kind) kind, MIN(id) id, MIN(at) at FROM calls"
                            f" WHERE area = 'chat' AND speaker != '' AND speaker NOT LIKE '% · %'"
                            f" AND user_id IN ({','.join('?' * len(part))}) GROUP BY user_id, speaker", part):
            out.setdefault(r["user_id"], {})[r["speaker"]] = {"kind": r["kind"], "id": r["id"], "at": r["at"]}
    return out


def player_cast(ix, user_id, spoken, names, now=None, breeds=None):
    """The row of faces on a player's line in the list: their own finished characters, then others' they talked to,
    then the cats they talked to (first talked to first; `breeds` {call id: breed}); `miss` counts their own finished
    characters they never talked to."""
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    faces, miss = [], 0
    for name, recs in ix.by_user.get(user_id, {}).items():
        vers = [r for r in recs if r.get("state") == "done"]
        if not vers:
            continue
        r = vers[-1]
        faces.append({"name": name, "src": "own", "thumb": THUMB_URL + r["thumb"] if r.get("thumb") else "",
                      "made": r.get("created") or "", "talked": name in spoken})
        miss += name not in spoken
    faces.sort(key=lambda f: f["made"])
    cats = []
    for name, sp in sorted(spoken.items(), key=lambda x: x[1]["at"] or ""):
        if any(f["name"] == name for f in faces):
            continue
        if sp["kind"] in CAT_KINDS:
            look = cat_look((breeds or {}).get(sp["id"], ""))
            if look.get("thumb"):
                cats.append({"name": name, "src": "cat", "thumb": look["thumb"], "breed": look["breed"], "talked": True})
            continue
        look = resolve(ix, user_id, name, sp["kind"], now, names)
        if look["src"] == "borrow" and look.get("thumb"):
            faces.append({"name": name, "src": "borrow", "thumb": look["thumb"], "by_name": look.get("by_name", ""),
                          "talked": True})
    return {"faces": faces + cats, "miss": miss}


def player_chars(db, ix, user_id, sessions_of):
    """Everything the gallery shows for one player: each character they made or talked to, its versions, how much they
    talked and, per session, the lines with it. `sessions_of` cuts rows into sessions (theater_store._sessions_of)."""
    names = user_names(db)
    rows = db.execute(
        "SELECT id, at, user_id, session_id, speaker, kind, player_text, reply_text, dev FROM calls"
        " WHERE area = 'chat' AND user_id = ? ORDER BY at", (user_id,)).fetchall()
    chars = {}
    first_cat = {}
    for r in rows:
        if r["kind"] in CAT_KINDS and r["speaker"]:
            first_cat.setdefault(r["speaker"], r["id"])
    breed = breeds_of(db, list(first_cat.values()))

    def char(name, kind, at):
        if name not in chars:
            look = resolve(ix, user_id, name, kind, at, names, breed.get(first_cat.get(name), ""))
            chars[name] = {"name": name, **look, "calls": 0, "turns": 0,
                           "sessions": [], "first": "", "last": ""}
        return chars[name]

    for name, recs in ix.by_user.get(user_id, {}).items():
        c = char(name, "resident", recs[-1].get("created") or "")
        c["versions"] = [{"ver": i + 1, "made": r.get("created") or "", "job": r["id"], "code": r.get("code") or "",
                          "thumb": THUMB_URL + r["thumb"] if r.get("thumb") else ""}
                         for i, r in enumerate(x for x in recs if x.get("state") == "done")]
        c["failures"] = [{"made": r.get("created") or "", "job": r["id"], "code": r.get("code") or ""}
                       for r in recs if r.get("state") == "failed"]
    for s in sessions_of(rows):
        per = {}
        for r in s:
            for name in [n.strip() for n in (r["speaker"] or "").split(" · ") if n.strip()]:
                per.setdefault(name, []).append(r)
        for name, rs in per.items():
            c = char(name, rs[0]["kind"], s[0]["at"])
            c["calls"] += len(rs)
            # player messages, once each (a cat's fast reply and its follow-up share the words)
            c["turns"] += len({(r["player_text"], r["at"][:16]) for r in rs if r["player_text"]})
            c["first"] = c["first"] or rs[0]["at"]
            c["last"] = rs[-1]["at"]
            lines, seen = [], set()
            for r in rs:
                if r["player_text"] and (r["player_text"], r["at"][:16]) not in seen:
                    seen.add((r["player_text"], r["at"][:16]))
                    lines.append({"who": "me", "text": r["player_text"]})
                if r["reply_text"]:
                    lines.append({"who": "them", "text": r["reply_text"]})
            c["sessions"].append({"id": rs[0]["id"], "start": s[0]["at"], "end": s[-1]["at"], "calls": len(rs),
                                  "lines": lines[:LINES_PER_SESSION], "more": max(0, len(lines) - LINES_PER_SESSION)})
    out = sorted(chars.values(), key=lambda c: (SRC_ORDER[c["src"]], c.get("made") or c["first"] or ""))
    for c in out:
        c["sessions"].reverse()
    name = next((r["player_name"] for r in db.execute(
        "SELECT player_name FROM calls WHERE user_id = ? AND player_name != '' ORDER BY at DESC LIMIT 1", (user_id,))), "")
    return {"user_id": user_id, "player_name": name or names.get(user_id, ""), "chars": out,
            "synced": bool(ix.records)}
