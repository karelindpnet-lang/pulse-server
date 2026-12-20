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

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.post("/api/messages")
async def send_message(msg: Message):
    msg_id = str(uuid.uuid4())
    messages_db[msg_id] = {
        "id": msg_id,
        "sender": msg.sender,
        "recipient": msg.recipient,
        "content": msg.content,
        "timestamp": asyncio.get_event_loop().time()
    }
    return JSONResponse({"status": "sent", "message_id": msg_id})

@app.get("/api/messages/{recipient}")
async def get_messages(recipient: str):
    msgs = [m for m in messages_db.values() if m["recipient"] == recipient]
    return JSONResponse({"messages": msgs})

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    username = None
    users_online[websocket] = username
    try:
        while True:
            data = await websocket.receive_text()
            # Broadcast to other connected users
            for client in list(users_online.keys()):
                if client != websocket:
                    try:
                        await client.send_text(data)
                    except Exception:
                        pass
    except Exception as e:
        print(f"WebSocket error: {e}")
    finally:
        if websocket in users_online:
            del users_online[websocket]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
