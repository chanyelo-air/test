import asyncio
import json
from collections import defaultdict


class PipelineWSManager:
    def __init__(self) -> None:
        self._connections: dict[int, set] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, run_id: int, websocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[run_id].add(websocket)

    async def disconnect(self, run_id: int, websocket) -> None:
        async with self._lock:
            conns = self._connections.get(run_id)
            if conns and websocket in conns:
                conns.remove(websocket)
            if conns is not None and len(conns) == 0:
                self._connections.pop(run_id, None)

    async def broadcast(self, run_id: int, event: str, data: dict) -> None:
        payload = json.dumps({"event": event, "data": data}, ensure_ascii=False)
        async with self._lock:
            conns = list(self._connections.get(run_id, set()))
        dead = []
        for ws in conns:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.disconnect(run_id, ws)


pipeline_ws_manager = PipelineWSManager()
