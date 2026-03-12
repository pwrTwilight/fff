import uuid
from datetime import datetime
from enum import Enum as PyEnum
from typing import Optional
from sqlalchemy import (
    Boolean, DateTime, Enum, ForeignKey,
    Integer, String, func, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from queue_app.db.database import Base


def gen_uuid() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class QueueMode(str, PyEnum):
    managed = "managed"   # оператор онлайн — вызывает вручную
    auto = "auto"         # студент подтверждает готовность сам


class QueueStatus(str, PyEnum):
    active = "active"
    stopped = "stopped"   # стоп-запись (новые не входят)
    closed = "closed"


class ParticipantStatus(str, PyEnum):
    waiting = "waiting"
    serving = "serving"
    finished = "finished"
    cancelled = "cancelled"


class ParticipantPriority(str, PyEnum):
    normal = "normal"
    low = "low"


class WindowStatus(str, PyEnum):
    idle = "idle"
    busy = "busy"
    paused = "paused"


class SwapStatus(str, PyEnum):
    pending = "pending"
    confirmed = "confirmed"
    rejected = "rejected"


# ---------------------------------------------------------------------------
# User (операторы — авторизованные пользователи)
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(256), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    queues: Mapped[list["Queue"]] = relationship("Queue", back_populates="operator")


# ---------------------------------------------------------------------------
# Teacher (преподаватель — создаёт только оператор)
# ---------------------------------------------------------------------------

class Teacher(Base):
    __tablename__ = "teachers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)

    queue_teachers: Mapped[list["QueueTeacher"]] = relationship("QueueTeacher", back_populates="teacher")


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------

class Queue(Base):
    __tablename__ = "queues"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # MATH-101
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    mode: Mapped[QueueMode] = mapped_column(Enum(QueueMode), default=QueueMode.auto, nullable=False)
    status: Mapped[QueueStatus] = mapped_column(Enum(QueueStatus), default=QueueStatus.active, nullable=False)
    operator_key_hash: Mapped[str] = mapped_column(String(256), nullable=False)

    # Если создал оператор — заполняется, если гость — NULL
    operator_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    operator: Mapped[Optional[User]] = relationship("User", back_populates="queues")
    queue_teachers: Mapped[list["QueueTeacher"]] = relationship("QueueTeacher", back_populates="queue", passive_deletes=True)
    participants: Mapped[list["Participant"]] = relationship("Participant", back_populates="queue", passive_deletes=True)
    windows: Mapped[list["Window"]] = relationship("Window", back_populates="queue", passive_deletes=True)


# ---------------------------------------------------------------------------
# QueueTeacher (многие-ко-многим Queue <-> Teacher)
# ---------------------------------------------------------------------------

class QueueTeacher(Base):
    __tablename__ = "queue_teachers"
    __table_args__ = (UniqueConstraint("queue_id", "teacher_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    queue_id: Mapped[str] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), nullable=False)

    queue: Mapped[Queue] = relationship("Queue", back_populates="queue_teachers")
    teacher: Mapped[Teacher] = relationship("Teacher", back_populates="queue_teachers")


# ---------------------------------------------------------------------------
# Participant (студент в очереди — без аккаунта)
# ---------------------------------------------------------------------------

class Participant(Base):
    __tablename__ = "participants"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    queue_id: Mapped[str] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False, index=True)
    nickname: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[ParticipantPriority] = mapped_column(
        Enum(ParticipantPriority), default=ParticipantPriority.normal, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ParticipantStatus] = mapped_column(
        Enum(ParticipantStatus), default=ParticipantStatus.waiting, nullable=False
    )
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    called_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    queue: Mapped[Queue] = relationship("Queue", back_populates="participants")
    swap_requests_sent: Mapped[list["SwapRequest"]] = relationship(
        "SwapRequest", back_populates="from_participant", foreign_keys="SwapRequest.from_participant_id"
    )
    swap_requests_received: Mapped[list["SwapRequest"]] = relationship(
        "SwapRequest", back_populates="to_participant", foreign_keys="SwapRequest.to_participant_id"
    )


# ---------------------------------------------------------------------------
# Window (окно оператора)
# ---------------------------------------------------------------------------

class Window(Base):
    __tablename__ = "windows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    queue_id: Mapped[str] = mapped_column(ForeignKey("queues.id", ondelete="CASCADE"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    teacher_key_hash: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    assigned_teacher_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    status: Mapped[WindowStatus] = mapped_column(Enum(WindowStatus), default=WindowStatus.idle, nullable=False)
    current_participant_id: Mapped[Optional[str]] = mapped_column(ForeignKey("participants.id"), nullable=True)

    queue: Mapped[Queue] = relationship("Queue", back_populates="windows")
    current_participant: Mapped[Optional[Participant]] = relationship("Participant", foreign_keys=[current_participant_id])

    __table_args__ = (UniqueConstraint("queue_id", "number"),)


# ---------------------------------------------------------------------------
# SwapRequest (обмен местами)
# ---------------------------------------------------------------------------

class SwapRequest(Base):
    __tablename__ = "swap_requests"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    from_participant_id: Mapped[str] = mapped_column(ForeignKey("participants.id"), nullable=False)
    to_participant_id: Mapped[str] = mapped_column(ForeignKey("participants.id"), nullable=False)
    status: Mapped[SwapStatus] = mapped_column(Enum(SwapStatus), default=SwapStatus.pending, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    from_participant: Mapped[Participant] = relationship(
        "Participant", back_populates="swap_requests_sent", foreign_keys=[from_participant_id]
    )
    to_participant: Mapped[Participant] = relationship(
        "Participant", back_populates="swap_requests_received", foreign_keys=[to_participant_id]
    )
