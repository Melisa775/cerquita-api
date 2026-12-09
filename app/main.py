import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.dictionary import spanish
from app.rooms import MAX_PLAYERS, RoomError, RoomManager
from app.spelling import cities

EMPTY_ROOM_TTL_SECONDS = 120  # grace period so a page reload doesn't lose the room
# The client pings every 15 s. A phone that sleeps or switches networks can leave
# a dead socket that never closes: without this the player kept a frozen board
# (both people saw "it's your partner's turn") and could not reconnect because
# their old connection still held the name.
IDLE_TIMEOUT_SECONDS = 45

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Load the dictionary and the city list in the background so the first
    # game doesn't have to wait for them.
    asyncio.get_running_loop().run_in_executor(None, lambda: (spanish(), cities()))
    yield


app = FastAPI(
    title="Cerquita API",
    description="Backend for Cerquita, Spanish-language games for long-distance couples. Built by Melisa Gomez Gomez.",
    contact={"name": "Melisa Gomez Gomez", "url": "https://github.com/Melisa775"},
    lifespan=lifespan,
)
manager = RoomManager()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/rooms")
async def create_room():
    room = manager.create()
    _schedule_cleanup(room.code)  # in case nobody ever joins
    return {"code": room.code}


@app.get("/api/rooms/{code}")
def get_room(code: str):
    room = manager.get(code)
    if not room:
        raise HTTPException(404, "Esa sala no existe")
    return {"code": room.code, "players": room.players, "full": len(room.players) >= MAX_PLAYERS}


@app.websocket("/ws/{code}")
async def room_socket(ws: WebSocket, code: str, name: str = ""):
    await ws.accept()
    room = manager.get(code)
    if not room:
        await ws.send_json({"type": "error", "message": "Esa sala no existe", "fatal": True})
        await ws.close()
        return
    try:
        await room.join(name, ws)
    except RoomError as exc:
        await ws.send_json({"type": "error", "message": str(exc), "fatal": True, "code": exc.code})
        await ws.close()
        return

    player = name.strip()[:20]
    try:
        while True:
            msg = await asyncio.wait_for(ws.receive_json(), IDLE_TIMEOUT_SECONDS)
            if isinstance(msg, dict) and msg.get("type") == "ping":
                await ws.send_json({"type": "pong"})
                continue
            try:
                await room.handle(player, msg)
            except RoomError as exc:
                await ws.send_json({"type": "error", "message": str(exc)})
    except (WebSocketDisconnect, ValueError, asyncio.TimeoutError):
        pass
    finally:
        await room.leave(player)
        if room.empty:
            _schedule_cleanup(room.code)


def _schedule_cleanup(code: str) -> None:
    async def later():
        await asyncio.sleep(EMPTY_ROOM_TTL_SECONDS)
        room = manager.get(code)
        if room:
            manager.discard_if_empty(room)

    try:
        asyncio.get_running_loop().create_task(later())
    except RuntimeError:
        pass  # no event loop (e.g. in some tests)
