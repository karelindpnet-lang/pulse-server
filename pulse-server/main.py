import os
import json
import sqlite3
import hashlib
import secrets
from datetime import datetime, timezone
from typing import Dict, Optional, Set

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

DB_PATH = os.environ.get("PULSE_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "pulse.db"))

app = FastAPI(title="Pulse")

def db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            pwhash TEXT NOT NULL,
            salt TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS sessions(
            sid TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender INTEGER NOT NULL,
            receiver INTEGER NOT NULL,
            text TEXT NOT NULL,
            ts TEXT NOT NULL)""")

init_db()

def hash_pw(pw: str, salt: str) -> str:
    return hashlib.sha256((salt + pw).encode("utf-8")).hexdigest()

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

class Creds(BaseModel):
    name: str
    password: str

def set_session(response: Response, user_id: int):
    sid = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO sessions(sid, user_id) VALUES(?,?)", (sid, user_id))
    response.set_cookie("pulse_sid", sid, max_age=60 * 60 * 24 * 30, samesite="lax")

def get_user(request: Request) -> Optional[dict]:
    sid = request.cookies.get("pulse_sid")
    if not sid:
        return None
    with db() as c:
        row = c.execute(
            "SELECT u.id, u.name FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.sid=?",
            (sid,),
        ).fetchone()
    return {"id": row[0], "name": row[1]} if row else None

def require_user(request: Request) -> dict:
    me = get_user(request)
    if not me:
        raise HTTPException(401, "Требуется вход")
    return me

@app.post("/api/register")
def register(creds: Creds, response: Response):
    name = creds.name.strip()
    if not (1 <= len(name) <= 30):
        raise HTTPException(400, "Имя: от 1 до 30 символов")
    if not (1 <= len(creds.password) <= 128):
        raise HTTPException(400, "Слишком длинный пароль")
    salt = secrets.token_hex(8)
    h = hash_pw(creds.password, salt)
    try:
        with db() as c:
            cur = c.execute("INSERT INTO users(name, pwhash, salt) VALUES(?,?,?)", (name, h, salt))
            uid = int(cur.lastrowid)
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Это имя уже занято")
    set_session(response, uid)
    return {"id": uid, "name": name}

@app.post("/api/login")
def login(creds: Creds, response: Response):
    name = creds.name.strip()
    with db() as c:
        row = c.execute("SELECT id, name, pwhash, salt FROM users WHERE name=?", (name,)).fetchone()
    if not row or hash_pw(creds.password, row[3]) != row[2]:
        raise HTTPException(401, "Неверное имя или пароль")
    set_session(response, row[0])
    return {"id": row[0], "name": row[1]}

@app.post("/api/logout")
def logout(request: Request, response: Response):
    sid = request.cookies.get("pulse_sid")
    if sid:
        with db() as c:
            c.execute("DELETE FROM sessions WHERE sid=?", (sid,))
    response.delete_cookie("pulse_sid")
    return {"ok": True}

@app.get("/api/session")
def session_info(request: Request):
    return {"user": get_user(request)}

@app.get("/api/chats")
def chats(request: Request):
    me = require_user(request)
    online = set(conns.keys())
    with db() as c:
        rows = c.execute("SELECT id, name FROM users WHERE id != ? ORDER BY name", (me["id"],)).fetchall()
        last_rows = c.execute(
            """SELECT peer, text, ts FROM (
                 SELECT CASE WHEN sender=? THEN receiver ELSE sender END AS peer,
                        text, ts, MAX(id)
                 FROM messages WHERE sender=? OR receiver=?
                 GROUP BY peer
               )""",
            (me["id"], me["id"], me["id"]),
        ).fetchall()
    last_by_peer = {r[0]: {"text": r[1], "ts": r[2]} for r in last_rows}
    users = [
        {"id": r[0], "name": r[1], "online": r[0] in online} for r in rows
    ]
    users.sort(key=lambda u: (not u["online"], -_ts_key(last_by_peer.get(u["id"], {}).get("ts", "")), u["name"].lower()))
    return {"users": users, "chats": last_by_peer}

def _ts_key(ts: str) -> float:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0

@app.get("/api/messages/{peer_id}")
def messages(peer_id: int, request: Request):
    me = require_user(request)
    with db() as c:
        rows = c.execute(
            """SELECT sender, receiver, text, ts FROM messages
               WHERE (sender=? AND receiver=?) OR (sender=? AND receiver=?)
               ORDER BY id ASC""",
            (me["id"], peer_id, peer_id, me["id"]),
        ).fetchall()
    return {"messages": [
        {"from": r[0], "to": r[1], "text": r[2], "ts": r[3]} for r in rows
    ]}

conns: Dict[int, Set[WebSocket]] = {}

async def broadcast_presence():
    online = sorted(conns.keys())
    payload = json.dumps({"type": "presence", "online": online})
    for uid in list(conns.keys()):
        for ws in list(conns[uid]):
            try:
                await ws.send_text(payload)
            except Exception:
                pass

@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    sid = websocket.cookies.get("pulse_sid")
    uid: Optional[int] = None
    if sid:
        with db() as c:
            row = c.execute("SELECT user_id FROM sessions WHERE sid=?", (sid,)).fetchone()
            uid = row[0] if row else None
    if uid is None:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    conns.setdefault(uid, set()).add(websocket)
    await broadcast_presence()
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except Exception:
                continue
            if data.get("type") != "msg":
                continue
            try:
                peer = int(data.get("to"))
            except (TypeError, ValueError):
                continue
            text = str(data.get("text", "")).strip()[:4000]
            if not text:
                continue
            with db() as c:
                exists = c.execute("SELECT 1 FROM users WHERE id=?", (peer,)).fetchone()
            if not exists:
                continue
            ts = now_iso()
            with db() as c:
                c.execute("INSERT INTO messages(sender, receiver, text, ts) VALUES(?,?,?,?)", (uid, peer, text, ts))
            msg = json.dumps({"type": "msg", "from": uid, "to": peer, "text": text, "ts": ts})
            for ws in list(conns.get(peer, [])):
                try:
                    await ws.send_text(msg)
                except Exception:
                    pass
            for ws in list(conns.get(uid, [])):
                if ws is websocket:
                    continue
                try:
                    await ws.send_text(msg)
                except Exception:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        sockets = conns.get(uid)
        if sockets:
            sockets.discard(websocket)
            if not sockets:
                conns.pop(uid, None)
        await broadcast_presence()

@app.get("/")
async def index():
    return FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"))
