from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from queue_app.db.database import get_db
from queue_app.db.models import Participant, ParticipantStatus
from queue_app.ws.manager import manager, WSEvent

router = APIRouter()


@router.websocket("/queue/{queue_id}")
async def queue_websocket(queue_id: str, websocket: WebSocket, db: AsyncSession = Depends(get_db)):
    await manager.connect_to_queue(queue_id, websocket)
    try:
        # Сразу отправляем текущее состояние очереди
        result = await db.execute(
            select(Participant).where(
                Participant.queue_id == queue_id,
                Participant.status == ParticipantStatus.waiting,
            ).order_by(Participant.position)
        )
        participants = result.scalars().all()

        await websocket.send_json({
            "event": "CONNECTED",
            "data": {
                "queue_id": queue_id,
                "online": manager.get_queue_connections_count(queue_id),
                "participants": [
                    {
                        "id": p.id,
                        "nickname": p.nickname,
                        "priority": p.priority.value,
                        "position": p.position,
                    }
                    for p in participants
                ],
            }
        })
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect_from_queue(queue_id, websocket)


@router.websocket("/participant/{participant_id}")
async def participant_websocket(participant_id: str, websocket: WebSocket):
    """
    Персональное подключение студента — получает личные события.
    
    События: CALL_CLIENT, SWAP_REQUEST, SWAP_CONFIRMED,
              SWAP_REJECTED, POSITION_UPDATED
    """
    await manager.connect_participant(participant_id, websocket)
    try:
        await websocket.send_json({
            "event": "CONNECTED",
            "data": {"participant_id": participant_id}
        })
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect_participant(participant_id)
