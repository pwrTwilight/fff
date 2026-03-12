from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from queue_app import schemas
from queue_app.db.database import get_db
from queue_app.dependencies import require_operator, require_teacher_or_operator
from queue_app.services import ParticipantService, WindowService, SwapService

router = APIRouter()
participant_service = ParticipantService()
window_service = WindowService()
swap_service = SwapService()


# ---------------------------------------------------------------------------
# Студенты — открытые эндпоинты
# ---------------------------------------------------------------------------

@router.post("/join", response_model=schemas.ParticipantRead, status_code=201)
async def join_queue(
    payload: schemas.ParticipantJoin,
    db: AsyncSession = Depends(get_db),
):
    """Студент входит в очередь"""
    return await participant_service.join_queue(db, payload)


@router.get("/{participant_id}", response_model=schemas.ParticipantRead)
async def get_participant(participant_id: str, db: AsyncSession = Depends(get_db)):
    """Получить свою позицию и ETA"""
    return await participant_service.get_participant(db, participant_id)


@router.delete("/{participant_id}/leave", status_code=204)
async def leave_queue(participant_id: str, db: AsyncSession = Depends(get_db)):
    """Выйти из очереди"""
    await participant_service.leave_queue(db, participant_id)


@router.get("/queue/{queue_id}/list", response_model=List[schemas.ParticipantRead])
async def get_queue_list(queue_id: str, db: AsyncSession = Depends(get_db)):
    """Список всех ожидающих в очереди"""
    return await participant_service.get_queue_participants(db, queue_id)


# ---------------------------------------------------------------------------
# Управление окнами — оператор или преподаватель
# ---------------------------------------------------------------------------

@router.post("/queue/{queue_id}/windows/{window_number}/call-next", response_model=Optional[schemas.ParticipantRead])
async def call_next(
    queue_id: str,
    window_number: int,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Вызвать следующего — оператор (любое окно) или преподаватель (только своё)"""
    # Преподаватель может работать только со своим окном
    if room["role"] == "teacher" and room["window_number"] != window_number:
        raise HTTPException(status_code=403, detail="You can only manage your own window")
    # Токен должен быть от этой же комнаты
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    return await window_service.call_next(db, queue_id, window_number)


@router.post("/queue/{queue_id}/windows/{window_number}/finish", status_code=204)
async def finish(
    queue_id: str,
    window_number: int,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Завершить обслуживание"""
    if room["role"] == "teacher" and room["window_number"] != window_number:
        raise HTTPException(status_code=403, detail="You can only manage your own window")
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    await window_service.finish(db, queue_id, window_number)


@router.post("/queue/{queue_id}/windows/{window_number}/return", status_code=204)
async def return_to_queue(
    queue_id: str,
    window_number: int,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Вернуть участника в конец очереди"""
    if room["role"] == "teacher" and room["window_number"] != window_number:
        raise HTTPException(status_code=403, detail="You can only manage your own window")
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    await window_service.return_to_queue(db, queue_id, window_number)


@router.patch("/queue/{queue_id}/windows/{window_number}/status", response_model=schemas.WindowRead)
async def update_window_status(
    queue_id: str,
    window_number: int,
    payload: schemas.WindowStatusUpdate,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Изменить статус окна (пауза/стоп)"""
    if room["role"] == "teacher" and room["window_number"] != window_number:
        raise HTTPException(status_code=403, detail="You can only manage your own window")
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    return await window_service.update_window_status(db, queue_id, window_number, payload)


# ---------------------------------------------------------------------------
# Управление очередью — только оператор
# ---------------------------------------------------------------------------

@router.delete("/queue/{queue_id}/participants/{participant_id}", status_code=204)
async def remove_participant(
    queue_id: str,
    participant_id: str,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_operator),
):
    """Удалить студента из очереди — только оператор"""
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    await participant_service.leave_queue(db, participant_id)


# ---------------------------------------------------------------------------
# Swap — открытые эндпоинты (студенты между собой)
# ---------------------------------------------------------------------------

@router.post("/{participant_id}/swap", response_model=schemas.SwapRequestRead, status_code=201)
async def request_swap(
    participant_id: str,
    payload: schemas.SwapRequestCreate,
    db: AsyncSession = Depends(get_db),
):
    """Запросить обмен местами"""
    return await swap_service.request_swap(db, participant_id, payload)


@router.post("/swap/{swap_id}/confirm", response_model=schemas.SwapRequestRead)
async def confirm_swap(
    swap_id: str,
    participant_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Подтвердить обмен"""
    return await swap_service.confirm_swap(db, swap_id, participant_id)


@router.post("/swap/{swap_id}/reject", response_model=schemas.SwapRequestRead)
async def reject_swap(
    swap_id: str,
    participant_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Отклонить обмен"""
    return await swap_service.reject_swap(db, swap_id, participant_id)