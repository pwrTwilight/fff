import random
import string
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import HTTPException
from jose import JWTError
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from queue_app import schemas
from queue_app.core.security import (
    hash_password, verify_password,
    create_access_token, decode_token
)
from queue_app.db.models import (
    User, Queue, Teacher, QueueTeacher,
    Participant, Window, SwapRequest,
    QueueMode, QueueStatus, ParticipantStatus,
    ParticipantPriority, WindowStatus, SwapStatus
)
from queue_app.ws.manager import manager, WSEvent


# ---------------------------------------------------------------------------
# AuthService
# ---------------------------------------------------------------------------

class AuthService:
    async def register_user(self, db: AsyncSession, payload: schemas.UserCreate) -> schemas.UserRead:
        result = await db.execute(select(User).where(User.username == payload.username))
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Username already taken")
        user = User(username=payload.username, hashed_password=hash_password(payload.password))
        db.add(user)
        await db.flush()
        await db.refresh(user)
        return schemas.UserRead(id=user.id, username=user.username, is_active=user.is_active)

    async def login(self, db: AsyncSession, payload: schemas.LoginRequest) -> schemas.TokenResponse:
        result = await db.execute(select(User).where(User.username == payload.username))
        user = result.scalar_one_or_none()
        if not user or not verify_password(payload.password, user.hashed_password):
            raise HTTPException(status_code=401, detail="Invalid username or password")
        if not user.is_active:
            raise HTTPException(status_code=403, detail="User is inactive")
        token = create_access_token(data={"sub": user.id, "type": "operator"})
        return schemas.TokenResponse(access_token=token)

    async def get_current_user(self, db: AsyncSession, token: str) -> schemas.UserRead:
        try:
            payload = decode_token(token)
            user_id: str = payload.get("sub")
            if not user_id:
                raise HTTPException(status_code=401, detail="Invalid token")
        except JWTError:
            raise HTTPException(status_code=401, detail="Invalid token")
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return schemas.UserRead(id=user.id, username=user.username, is_active=user.is_active)


# ---------------------------------------------------------------------------
# TeacherService
# ---------------------------------------------------------------------------

class TeacherService:
    async def create_teacher(self, db: AsyncSession, payload: schemas.TeacherCreate) -> schemas.TeacherRead:
        teacher = Teacher(name=payload.name, subject=payload.subject)
        db.add(teacher)
        await db.flush()
        await db.refresh(teacher)
        return schemas.TeacherRead(id=teacher.id, name=teacher.name, subject=teacher.subject)

    async def list_teachers(self, db: AsyncSession) -> List[schemas.TeacherRead]:
        result = await db.execute(select(Teacher))
        teachers = result.scalars().all()
        return [schemas.TeacherRead(id=t.id, name=t.name, subject=t.subject) for t in teachers]


# ---------------------------------------------------------------------------
# QueueService
# ---------------------------------------------------------------------------

def _generate_queue_id() -> str:
    letters = random.choices(string.ascii_uppercase, k=3)
    digits = random.choices(string.digits, k=3)
    return f"{''.join(letters)}-{''.join(digits)}"


def _generate_key(length: int = 12) -> str:
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))


def _queue_to_read(queue: Queue) -> schemas.QueueRead:
    teachers = [
        schemas.TeacherRead(id=qt.teacher.id, name=qt.teacher.name, subject=qt.teacher.subject)
        for qt in queue.queue_teachers if qt.teacher
    ]
    return schemas.QueueRead(
        id=queue.id,
        name=queue.name,
        mode=queue.mode,
        status=queue.status,
        teachers=teachers,
        window_count=len(queue.windows),
    )


class QueueService:
    async def create_queue(
        self, db: AsyncSession, payload: schemas.QueueCreate, operator_id: Optional[str] = None
    ) -> schemas.QueueCreateResponse:
        from queue_app.config import settings

        for _ in range(10):
            queue_id = _generate_queue_id()
            exists = await db.execute(select(Queue).where(Queue.id == queue_id))
            if not exists.scalar_one_or_none():
                break

        mode = QueueMode.managed if operator_id else QueueMode.auto

        queue = Queue(
            id=queue_id,
            name=payload.name,
            mode=mode,
            operator_key_hash=hash_password(settings.OPERATOR_KEY),
            operator_id=operator_id,
        )
        db.add(queue)
        await db.flush()

        for teacher_id in payload.teacher_ids:
            teacher = await db.get(Teacher, teacher_id)
            if not teacher:
                raise HTTPException(status_code=404, detail=f"Teacher {teacher_id} not found")
            db.add(QueueTeacher(queue_id=queue_id, teacher_id=teacher_id))

        for i in range(1, payload.window_count + 1):
            db.add(Window(
                queue_id=queue_id,
                number=i,
                teacher_key_hash=hash_password(settings.TEACHER_KEY),
            ))

        await db.flush()

        access_token = create_access_token(
            data={"sub": queue_id, "role": "operator", "type": "room_access"},
            expires_delta=timedelta(hours=8),
        )

        return schemas.QueueCreateResponse(
            queue_id=queue_id,
            access_token=access_token,
        )


    async def release_window(
        self, db: AsyncSession, queue_id: str, window_number: int
    ) -> schemas.WindowRead:
        """Преподаватель покидает окно"""
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window:
            raise HTTPException(status_code=404, detail="Window not found")

        window.assigned_teacher_name = None
        window.status = WindowStatus.idle
        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.WORKER_STATUS_CHANGED, {
            "window_number": window_number,
            "status": "idle",
            "assigned_teacher": None,
        })

        return schemas.WindowRead(
            id=window.id,
            number=window.number,
            status=window.status,
            assigned_teacher_name=None,
        )

    async def occupy_window(
        self, db: AsyncSession, queue_id: str, window_number: int
    ) -> schemas.KeyAuthResponse:
        """Преподаватель занимает окно и получает новый токен с window_number"""
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window:
            raise HTTPException(status_code=404, detail="Window not found")
        if window.assigned_teacher_name == "occupied":
            raise HTTPException(status_code=400, detail="Window is already occupied")

        window.assigned_teacher_name = "occupied"
        await db.flush()

        token = create_access_token(
            data={
                "sub": queue_id,
                "role": "teacher",
                "type": "room_access",
                "window_number": window_number,
            },
            expires_delta=timedelta(hours=8),
        )

        await manager.broadcast_to_queue(queue_id, WSEvent.WORKER_STATUS_CHANGED, {
            "window_number": window_number,
            "status": "occupied",
        })

        return schemas.KeyAuthResponse(
            access_token=token,
            role="teacher",
            queue_id=queue_id,
            window_number=window_number,
        )

    async def get_queue(self, db: AsyncSession, queue_id: str) -> schemas.QueueRead:
        result = await db.execute(
            select(Queue).where(Queue.id == queue_id)
            .options(
                selectinload(Queue.queue_teachers).selectinload(QueueTeacher.teacher),
                selectinload(Queue.windows),
            )
        )
        queue = result.scalar_one_or_none()
        if not queue:
            raise HTTPException(status_code=404, detail="Queue not found")
        return _queue_to_read(queue)

    async def auth_with_key(
        self, db: AsyncSession, payload: schemas.KeyAuthRequest
    ) -> schemas.KeyAuthResponse:
        """
        Универсальный вход по ключу.
        Проверяет operator_key или teacher_key и выдаёт JWT с нужной ролью.
        """
        result = await db.execute(select(Queue).where(Queue.id == payload.queue_id))
        queue = result.scalar_one_or_none()
        if not queue:
            raise HTTPException(status_code=404, detail="Queue not found")

        # Проверяем operator_key
        if verify_password(payload.key, queue.operator_key_hash):
            token = create_access_token(
                data={"sub": queue.id, "role": "operator", "type": "room_access"},
                expires_delta=timedelta(hours=8),
            )
            return schemas.KeyAuthResponse(
                access_token=token,
                role="operator",
                queue_id=queue.id,
                window_number=None,
            )

        # Проверяем teacher_key по всем окнам
        windows_result = await db.execute(
            select(Window).where(Window.queue_id == payload.queue_id)
        )
        windows = windows_result.scalars().all()

        for window in windows:
            if window.teacher_key_hash and verify_password(payload.key, window.teacher_key_hash):
                # Токен без window_number — окно выбирается позже
                token = create_access_token(
                    data={
                        "sub": queue.id,
                        "role": "teacher",
                        "type": "room_access",
                    },
                    expires_delta=timedelta(hours=8),
                )
                return schemas.KeyAuthResponse(
                    access_token=token,
                    role="teacher",
                    queue_id=queue.id,
                    window_number=None,
                )

        raise HTTPException(status_code=403, detail="Invalid key")

    async def assign_teacher_to_window(
        self, db: AsyncSession, queue_id: str, window_number: int, teacher_name: str
    ) -> schemas.WindowRead:
        """Оператор назначает преподавателя на окно"""
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window:
            raise HTTPException(status_code=404, detail="Window not found")

        window.assigned_teacher_name = teacher_name
        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.WORKER_STATUS_CHANGED, {
            "window_number": window_number,
            "assigned_teacher": teacher_name,
        })

        return schemas.WindowRead(
            id=window.id,
            number=window.number,
            status=window.status,
            assigned_teacher_name=window.assigned_teacher_name,
        )

    async def update_status(
        self, db: AsyncSession, queue_id: str, payload: schemas.QueueStatusUpdate
    ) -> schemas.QueueRead:
        result = await db.execute(
            select(Queue).where(Queue.id == queue_id)
            .options(
                selectinload(Queue.queue_teachers).selectinload(QueueTeacher.teacher),
                selectinload(Queue.windows),
            )
        )
        queue = result.scalar_one_or_none()
        if not queue:
            raise HTTPException(status_code=404, detail="Queue not found")
        queue.status = payload.status
        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.QUEUE_STATUS_CHANGED, {
            "queue_id": queue_id,
            "status": payload.status.value,
        })

        return _queue_to_read(queue)


# ---------------------------------------------------------------------------
# ParticipantService
# ---------------------------------------------------------------------------

class ParticipantService:
    async def join_queue(self, db: AsyncSession, payload: schemas.ParticipantJoin) -> schemas.ParticipantRead:
        result = await db.execute(select(Queue).where(Queue.id == payload.queue_id))
        queue = result.scalar_one_or_none()
        if not queue:
            raise HTTPException(status_code=404, detail="Queue not found")
        if queue.status != QueueStatus.active:
            raise HTTPException(status_code=400, detail="Queue is not accepting participants")

        if payload.priority == ParticipantPriority.normal:
            result_pos = await db.execute(
                select(func.count()).where(
                    Participant.queue_id == payload.queue_id,
                    Participant.status == ParticipantStatus.waiting,
                    Participant.priority == ParticipantPriority.normal,
                )
            )
            normal_count = result_pos.scalar()
            position = normal_count + 1
            low_participants = await db.execute(
                select(Participant).where(
                    Participant.queue_id == payload.queue_id,
                    Participant.status == ParticipantStatus.waiting,
                    Participant.priority == ParticipantPriority.low,
                ).order_by(Participant.position)
            )
            for p in low_participants.scalars().all():
                p.position += 1
        else:
            result_pos = await db.execute(
                select(func.count()).where(
                    Participant.queue_id == payload.queue_id,
                    Participant.status == ParticipantStatus.waiting,
                )
            )
            position = result_pos.scalar() + 1

        participant = Participant(
            queue_id=payload.queue_id,
            nickname=payload.nickname,
            priority=payload.priority,
            position=position,
            status=ParticipantStatus.waiting,
        )
        db.add(participant)
        await db.flush()
        await db.refresh(participant)

        eta = await self._calculate_eta(db, payload.queue_id, position)

        await manager.broadcast_to_queue(payload.queue_id, WSEvent.USER_JOINED, {
            "participant_id": participant.id,
            "nickname": participant.nickname,
            "priority": participant.priority.value,
            "position": position,
        })

        return schemas.ParticipantRead(
            id=participant.id, nickname=participant.nickname,
            priority=participant.priority, position=participant.position,
            status=participant.status, estimated_wait_sec=eta,
        )

    async def get_participant(self, db: AsyncSession, participant_id: str) -> schemas.ParticipantRead:
        result = await db.execute(select(Participant).where(Participant.id == participant_id))
        p = result.scalar_one_or_none()
        if not p:
            raise HTTPException(status_code=404, detail="Participant not found")
        eta = await self._calculate_eta(db, p.queue_id, p.position)
        return schemas.ParticipantRead(
            id=p.id, nickname=p.nickname, priority=p.priority,
            position=p.position, status=p.status, estimated_wait_sec=eta,
        )

    async def leave_queue(self, db: AsyncSession, participant_id: str) -> None:
        result = await db.execute(select(Participant).where(Participant.id == participant_id))
        p = result.scalar_one_or_none()
        if not p:
            raise HTTPException(status_code=404, detail="Participant not found")
        if p.status != ParticipantStatus.waiting:
            raise HTTPException(status_code=400, detail="Cannot leave — not in waiting status")

        old_position = p.position
        queue_id = p.queue_id
        p.status = ParticipantStatus.cancelled

        others = await db.execute(
            select(Participant).where(
                Participant.queue_id == queue_id,
                Participant.status == ParticipantStatus.waiting,
                Participant.position > old_position,
            )
        )
        for other in others.scalars().all():
            other.position -= 1

        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.USER_LEFT, {
            "participant_id": participant_id,
            "nickname": p.nickname,
        })

    async def get_queue_participants(self, db: AsyncSession, queue_id: str) -> List[schemas.ParticipantRead]:
        result = await db.execute(
            select(Participant).where(
                Participant.queue_id == queue_id,
                Participant.status == ParticipantStatus.waiting,
            ).order_by(Participant.position)
        )
        return [
            schemas.ParticipantRead(
                id=p.id, nickname=p.nickname, priority=p.priority,
                position=p.position, status=p.status,
            )
            for p in result.scalars().all()
        ]

    async def _calculate_eta(self, db: AsyncSession, queue_id: str, position: int) -> Optional[int]:
        windows_result = await db.execute(
            select(func.count()).where(
                Window.queue_id == queue_id,
                Window.status != WindowStatus.paused,
            )
        )
        active_windows = windows_result.scalar() or 1
        avg_service_time = 300
        return int((position / active_windows) * avg_service_time)


# ---------------------------------------------------------------------------
# WindowService
# ---------------------------------------------------------------------------

class WindowService:
    async def call_next(
        self, db: AsyncSession, queue_id: str, window_number: int
    ) -> Optional[schemas.ParticipantRead]:
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window:
            raise HTTPException(status_code=404, detail="Window not found")

        next_result = await db.execute(
            select(Participant).where(
                Participant.queue_id == queue_id,
                Participant.status == ParticipantStatus.waiting,
            ).order_by(Participant.position).limit(1)
        )
        participant = next_result.scalar_one_or_none()
        if not participant:
            return None

        participant.status = ParticipantStatus.serving
        participant.called_at = datetime.now(timezone.utc)
        window.status = WindowStatus.busy
        window.current_participant_id = participant.id
        await db.flush()

        await manager.send_to_participant(participant.id, WSEvent.CALL_CLIENT, {
            "window_number": window_number,
            "message": f"Вас ждут в окне №{window_number}",
        })
        await manager.broadcast_to_queue(queue_id, WSEvent.WORKER_STATUS_CHANGED, {
            "window_number": window_number,
            "status": "busy",
            "serving": participant.nickname,
        })

        return schemas.ParticipantRead(
            id=participant.id, nickname=participant.nickname,
            priority=participant.priority, position=participant.position,
            status=participant.status,
        )

    async def finish(self, db: AsyncSession, queue_id: str, window_number: int) -> None:
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window or not window.current_participant_id:
            raise HTTPException(status_code=400, detail="No active participant in this window")

        participant = await db.get(Participant, window.current_participant_id)
        old_position = participant.position
        participant.status = ParticipantStatus.finished
        participant.finished_at = datetime.now(timezone.utc)
        window.status = WindowStatus.idle
        window.current_participant_id = None

        others = await db.execute(
            select(Participant).where(
                Participant.queue_id == queue_id,
                Participant.status == ParticipantStatus.waiting,
                Participant.position > old_position,
            )
        )
        for other in others.scalars().all():
            other.position -= 1

        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.POSITION_UPDATED, {
            "window_number": window_number,
            "finished_participant": participant.nickname,
        })
        await manager.broadcast_to_queue(queue_id, WSEvent.WORKER_STATUS_CHANGED, {
            "window_number": window_number,
            "status": "idle",
        })

    async def return_to_queue(self, db: AsyncSession, queue_id: str, window_number: int) -> None:
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window or not window.current_participant_id:
            raise HTTPException(status_code=400, detail="No active participant in this window")

        count_result = await db.execute(
            select(func.count()).where(
                Participant.queue_id == queue_id,
                Participant.status == ParticipantStatus.waiting,
            )
        )
        count = count_result.scalar()

        participant = await db.get(Participant, window.current_participant_id)
        participant.status = ParticipantStatus.waiting
        participant.position = count + 1
        participant.called_at = None
        window.status = WindowStatus.idle
        window.current_participant_id = None
        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.USER_JOINED, {
            "participant_id": participant.id,
            "nickname": participant.nickname,
            "position": participant.position,
            "message": "returned to queue",
        })

    async def update_window_status(
        self, db: AsyncSession, queue_id: str, window_number: int, payload: schemas.WindowStatusUpdate
    ) -> schemas.WindowRead:
        result = await db.execute(
            select(Window).where(Window.queue_id == queue_id, Window.number == window_number)
        )
        window = result.scalar_one_or_none()
        if not window:
            raise HTTPException(status_code=404, detail="Window not found")

        window.status = payload.status
        await db.flush()

        await manager.broadcast_to_queue(queue_id, WSEvent.WORKER_STATUS_CHANGED, {
            "window_number": window_number,
            "status": payload.status.value,
        })

        return schemas.WindowRead(
            id=window.id,
            number=window.number,
            status=window.status,
            assigned_teacher_name=window.assigned_teacher_name,
        )


# ---------------------------------------------------------------------------
# SwapService
# ---------------------------------------------------------------------------

class SwapService:
    async def request_swap(
        self, db: AsyncSession, from_participant_id: str, payload: schemas.SwapRequestCreate
    ) -> schemas.SwapRequestRead:
        from_p = await db.get(Participant, from_participant_id)
        to_p = await db.get(Participant, payload.to_participant_id)

        if not from_p or not to_p:
            raise HTTPException(status_code=404, detail="Participant not found")
        if from_p.queue_id != to_p.queue_id:
            raise HTTPException(status_code=400, detail="Participants are in different queues")
        if from_p.status != ParticipantStatus.waiting or to_p.status != ParticipantStatus.waiting:
            raise HTTPException(status_code=400, detail="Both participants must be waiting")

        swap = SwapRequest(
            from_participant_id=from_participant_id,
            to_participant_id=payload.to_participant_id,
            status=SwapStatus.pending,
        )
        db.add(swap)
        await db.flush()
        await db.refresh(swap)

        await manager.send_to_participant(payload.to_participant_id, WSEvent.SWAP_REQUEST, {
            "swap_id": swap.id,
            "from_nickname": from_p.nickname,
            "from_position": from_p.position,
            "to_position": to_p.position,
        })

        return schemas.SwapRequestRead(
            id=swap.id, from_participant_id=swap.from_participant_id,
            to_participant_id=swap.to_participant_id, status=swap.status,
        )

    async def confirm_swap(
        self, db: AsyncSession, swap_id: str, participant_id: str
    ) -> schemas.SwapRequestRead:
        from sqlalchemy import update, case

        result = await db.execute(select(SwapRequest).where(SwapRequest.id == swap_id))
        swap = result.scalar_one_or_none()
        if not swap:
            raise HTTPException(status_code=404, detail="Swap request not found")
        if swap.to_participant_id != participant_id:
            raise HTTPException(status_code=403, detail="Only the target participant can confirm")
        if swap.status != SwapStatus.pending:
            raise HTTPException(status_code=400, detail="Swap is not pending")

        swap_query = update(Participant).where(
            Participant.id.in_([swap.from_participant_id, swap.to_participant_id])
        ).values(
            position=case(
                (Participant.id == swap.from_participant_id,
                 select(Participant.position).where(Participant.id == swap.to_participant_id).scalar_subquery()),
                (Participant.id == swap.to_participant_id,
                 select(Participant.position).where(Participant.id == swap.from_participant_id).scalar_subquery())
            )
        ).execution_options(synchronize_session=False)

        await db.execute(swap_query)

        swap.status = SwapStatus.confirmed
        await db.flush()

        from_p = await db.get(Participant, swap.from_participant_id)
        to_p = await db.get(Participant, swap.to_participant_id)

        await manager.send_to_participant(from_p.id, WSEvent.SWAP_CONFIRMED, {
            "new_position": from_p.position,
        })
        await manager.send_to_participant(to_p.id, WSEvent.SWAP_CONFIRMED, {
            "new_position": to_p.position,
        })
        await manager.broadcast_to_queue(from_p.queue_id, WSEvent.POSITION_UPDATED, {
            "reason": "swap",
        })

        return schemas.SwapRequestRead(
            id=swap.id, from_participant_id=swap.from_participant_id,
            to_participant_id=swap.to_participant_id, status=swap.status,
        )

    async def reject_swap(
        self, db: AsyncSession, swap_id: str, participant_id: str
    ) -> schemas.SwapRequestRead:
        result = await db.execute(select(SwapRequest).where(SwapRequest.id == swap_id))
        swap = result.scalar_one_or_none()
        if not swap:
            raise HTTPException(status_code=404, detail="Swap request not found")
        if swap.to_participant_id != participant_id:
            raise HTTPException(status_code=403, detail="Only the target participant can reject")

        swap.status = SwapStatus.rejected
        await db.flush()

        await manager.send_to_participant(swap.from_participant_id, WSEvent.SWAP_REJECTED, {
            "swap_id": swap_id,
            "message": "Swap request was rejected",
        })

        return schemas.SwapRequestRead(
            id=swap.id, from_participant_id=swap.from_participant_id,
            to_participant_id=swap.to_participant_id, status=swap.status,
        )