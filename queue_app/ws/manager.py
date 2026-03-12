import json
from typing import Dict, List
from fastapi import WebSocket


# ---------------------------------------------------------------------------
# Типы событий
# ---------------------------------------------------------------------------

class WSEvent:
    USER_JOINED = "USER_JOINED"
    USER_LEFT = "USER_LEFT"
    CALL_CLIENT = "CALL_CLIENT"
    SWAP_REQUEST = "SWAP_REQUEST"
    SWAP_CONFIRMED = "SWAP_CONFIRMED"
    SWAP_REJECTED = "SWAP_REJECTED"
    WORKER_STATUS_CHANGED = "WORKER_STATUS_CHANGED"
    QUEUE_STATUS_CHANGED = "QUEUE_STATUS_CHANGED"
    AI_INSIGHT = "AI_INSIGHT"
    POSITION_UPDATED = "POSITION_UPDATED"


# ---------------------------------------------------------------------------
# Connection Manager
# ---------------------------------------------------------------------------

class ConnectionManager:
    def __init__(self):
        # queue_id -> list of websockets (все подключённые к очереди)
        self._queue_connections: Dict[str, List[WebSocket]] = {}
        # participant_id -> websocket (персональные соединения студентов)
        self._participant_connections: Dict[str, WebSocket] = {}

    async def connect_to_queue(self, queue_id: str, websocket: WebSocket):
        await websocket.accept()
        if queue_id not in self._queue_connections:
            self._queue_connections[queue_id] = []
        self._queue_connections[queue_id].append(websocket)

    async def connect_participant(self, participant_id: str, websocket: WebSocket):
        await websocket.accept()
        self._participant_connections[participant_id] = websocket

    def disconnect_from_queue(self, queue_id: str, websocket: WebSocket):
        if queue_id in self._queue_connections:
            self._queue_connections[queue_id].remove(websocket)
            if not self._queue_connections[queue_id]:
                del self._queue_connections[queue_id]

    def disconnect_participant(self, participant_id: str):
        if participant_id in self._participant_connections:
            del self._participant_connections[participant_id]

    async def broadcast_to_queue(self, queue_id: str, event: str, data: dict):
        """Отправить событие всем подключённым к очереди"""
        message = json.dumps({"event": event, "data": data})
        connections = self._queue_connections.get(queue_id, [])
        dead = []
        for ws in connections:
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        # Чистим мёртвые соединения
        for ws in dead:
            connections.remove(ws)

    async def send_to_participant(self, participant_id: str, event: str, data: dict):
        """Отправить событие конкретному студенту"""
        ws = self._participant_connections.get(participant_id)
        if ws:
            try:
                message = json.dumps({"event": event, "data": data})
                await ws.send_text(message)
            except Exception:
                self.disconnect_participant(participant_id)

    def get_queue_connections_count(self, queue_id: str) -> int:
        return len(self._queue_connections.get(queue_id, []))


# Глобальный синглтон
manager = ConnectionManager()
