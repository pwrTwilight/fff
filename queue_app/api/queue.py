from typing import List, Optional
from queue_app.dependencies import get_current_user, require_operator, require_teacher_or_operator
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from queue_app import schemas
from queue_app.db.database import get_db
from queue_app.services import QueueService, TeacherService

from sqlalchemy.orm import selectinload
from queue_app.db.models import Queue, QueueStatus, QueueTeacher, Window
from queue_app.services import _queue_to_read

router = APIRouter()
queue_service = QueueService()
teacher_service = TeacherService()


@router.get("/teachers", response_model=List[schemas.TeacherRead])
async def list_teachers(db: AsyncSession = Depends(get_db)):
    """Список всех преподавателей — доступен всем"""
    return await teacher_service.list_teachers(db)

@router.post("/teachers", response_model=schemas.TeacherRead, status_code=201)
async def create_teacher(
    payload: schemas.TeacherCreate,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Создать преподавателя — оператор или преподаватель комнаты"""
    return await teacher_service.create_teacher(db, payload)

@router.post("/queues", response_model=schemas.QueueCreateResponse, status_code=201)
async def create_queue(
    payload: schemas.QueueCreate,
    db: AsyncSession = Depends(get_db),
):
    """Создать очередь — доступно всем (гость или оператор)"""
    return await queue_service.create_queue(db=db, payload=payload)

@router.delete("/queues/{queue_id}", status_code=204)
async def delete_queue(
    queue_id: str,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Queue).where(Queue.id == queue_id))
    queue = result.scalar_one_or_none()
    if not queue:
        raise HTTPException(status_code=404, detail="Queue not found")
    await db.delete(queue)
    await db.flush()

@router.get("/queues", response_model=List[schemas.QueueRead])
async def list_queues(db: AsyncSession = Depends(get_db)):
    """Список всех активных очередей"""
    result = await db.execute(
        select(Queue)
        .where(Queue.status != QueueStatus.closed)
        .options(
            selectinload(Queue.queue_teachers).selectinload(QueueTeacher.teacher),
            selectinload(Queue.windows),
        )
    )
    queues = result.scalars().all()
    return [_queue_to_read(q) for q in queues]

@router.get("/queues/{queue_id}", response_model=schemas.QueueRead)
async def get_queue(queue_id: str, db: AsyncSession = Depends(get_db)):
    return await queue_service.get_queue(db, queue_id)


# ДОБАВИТЬ это:
@router.post("/queues/auth", response_model=schemas.KeyAuthResponse)
async def auth_with_key(
    payload: schemas.KeyAuthRequest,
    db: AsyncSession = Depends(get_db),
):
    """Вход по ключу — оператор или преподаватель"""
    return await queue_service.auth_with_key(db, payload)

@router.get("/queues/{queue_id}/windows", response_model=List[schemas.WindowRead])
async def get_windows(
    queue_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Список окон комнаты с их статусами"""
    result = await db.execute(
        select(Window).where(Window.queue_id == queue_id).order_by(Window.number)
    )
    windows = result.scalars().all()
    return [
        schemas.WindowRead(
            id=w.id,
            number=w.number,
            status=w.status,
            assigned_teacher_name=w.assigned_teacher_name,
        )
        for w in windows
    ]

@router.post("/queues/{queue_id}/windows/{window_number}/occupy", response_model=schemas.KeyAuthResponse)
async def occupy_window(
    queue_id: str,
    window_number: int,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Преподаватель занимает окно — получает новый токен с window_number"""
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    return await queue_service.occupy_window(db, queue_id, window_number)

@router.post("/queues/{queue_id}/windows/{window_number}/assign", response_model=schemas.WindowRead)
async def assign_teacher(
    queue_id: str,
    window_number: int,
    payload: schemas.WindowAssignTeacher,
    db: AsyncSession = Depends(get_db),
):
    """Оператор назначает преподавателя на окно"""
    return await queue_service.assign_teacher_to_window(db, queue_id, window_number, payload.teacher_name)

@router.post("/queues/{queue_id}/windows/{window_number}/release", response_model=schemas.WindowRead)
async def release_window(
    queue_id: str,
    window_number: int,
    db: AsyncSession = Depends(get_db),
    room: dict = Depends(require_teacher_or_operator),
):
    """Преподаватель покидает окно"""
    if room["queue_id"] != queue_id:
        raise HTTPException(status_code=403, detail="Token is for a different queue")
    if room["role"] == "teacher" and room["window_number"] != window_number:
        raise HTTPException(status_code=403, detail="You can only release your own window")
    return await queue_service.release_window(db, queue_id, window_number)

@router.patch("/queues/{queue_id}/status", response_model=schemas.QueueRead)
async def update_queue_status(
    queue_id: str,
    payload: schemas.QueueStatusUpdate,
    db: AsyncSession = Depends(get_db),
):
    return await queue_service.update_status(db, queue_id, payload)

