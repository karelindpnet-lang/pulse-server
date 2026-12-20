import os
from fastapi import FastAPI, WebSocket, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
import uuid
import asyncio

app = FastAPI(title="Pulse Messenger API")

# In-memory store (for demo purposes)
messages_db = {}
users_online = {}


class Message(BaseModel):
    sender: str
    recipient: str
    content: str


@app.get("/")
async def root():
    return FileResponse("static/index.html")


@app.post("/api/messages")
async def send_message(msg: Message):
    msg_id = str(uuid.uuid4())
    messages_db[msg_id] = {
        "id": msg_id,
        "sender": msg.sender,
        "recipient": msg.recipient,
        "content": msg.content,
        "timestamp": asyncio.get_event_loop().time(),
    }
    # Broadcast to recipient if online
    if msg.recipient in users_online:
        ws = users_online[msg.recipient]
        await ws.send_json({
            "type": "message",
            "data": messages_db[msg_id],
        })
    return {"status": "sent", "id": msg_id}


@app.websocket("/ws/{username}")
async def websocket_endpoint(websocket: WebSocket, username: str):
    await websocket.accept()
    users_online[username] = websocket
    print(f"[WS] {username} connected. Online: {list(users_online.keys())}")

    try:
        while True:
            data = await websocket.receive_text()
            # Handle ping/pong or commands
            if data == "ping":
                await websocket.send_text("pong")
            elif data.startswith("join:"):
                channel = data.split(":")[1]
                print(f"[WS] {username} joined channel {channel}")
            elif data.startswith("send:"):
                # Format: send:<recipient>:<content>
                parts = data.split(":", 2)
                if len(parts) == 3:
                    _, recipient, content = parts
                    msg_id = str(uuid.uuid4())
                    messages_db[msg_id] = {
                        "id": msg_id,
                        "sender": username,
                        "recipient": recipient,
                        "content": content,
                        "timestamp": asyncio.get_event_loop().time(),
                    }
                    if recipient in users_online:
                        await users_online[recipient].send_json({
                            "type": "message",
                            "data": messages_db[msg_id],
                        })
                    await websocket.send_json({"type": "ack", "id": msg_id})
            else:
                await websocket.send_json({"type": "error", "message": "Unknown command"})
    except Exception as e:
        print(f"[WS] Error: {e}")
    finally:
        users_online.pop(username, None)
        print(f"[WS] {username} disconnected. Online: {list(users_online.keys())}")


@app.get("/api/online")
async def get_online_users():
    return {"users": list(users_online.keys())}


# Mount static files LAST so it doesn't override API routes
if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
