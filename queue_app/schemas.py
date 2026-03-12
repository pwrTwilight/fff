from enum import Enum
from typing import Optional, List, Dict
from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class QueueMode(str, Enum):
    managed = "managed"
    auto = "auto"


class QueueStatus(str, Enum):
    active = "active"
    stopped = "stopped"
    closed = "closed"


class ParticipantStatus(str, Enum):
    waiting = "waiting"
    serving = "serving"
    finished = "finished"
    cancelled = "cancelled"


class ParticipantPriority(str, Enum):
    normal = "normal"
    low = "low"


class WindowStatus(str, Enum):
    idle = "idle"
    busy = "busy"
    paused = "paused"


class SwapStatus(str, Enum):
    pending = "pending"
    confirmed = "confirmed"
    rejected = "rejected"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class UserCreate(BaseModel):
    username: str
    password: str


class UserRead(BaseModel):
    id: str
    username: str
    is_active: bool


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------------------------------------------------------------------------
# Teacher
# ---------------------------------------------------------------------------

class TeacherCreate(BaseModel):
    name: str
    subject: str


class TeacherRead(BaseModel):
    id: int
    name: str
    subject: str


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------

class QueueCreate(BaseModel):
    name: str
    teacher_ids: List[int]
    window_count: int = 1


class QueueCreateResponse(BaseModel):
    queue_id: str
    access_token: str


class QueueRead(BaseModel):
    id: str
    name: str
    mode: QueueMode
    status: QueueStatus
    teachers: List[TeacherRead]
    window_count: int


class QueueStatusUpdate(BaseModel):
    status: QueueStatus


# ---------------------------------------------------------------------------
# Key auth (вход по ключу — оператор или преподаватель)
# ---------------------------------------------------------------------------

class KeyAuthRequest(BaseModel):
    queue_id: str
    key: str                        # operator_key или teacher_key


class KeyAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str                       # "operator" или "teacher"
    queue_id: str
    window_number: Optional[int]    # для преподавателя — номер его окна


# ---------------------------------------------------------------------------
# Participant (студент)
# ---------------------------------------------------------------------------

class ParticipantJoin(BaseModel):
    queue_id: str
    nickname: str
    priority: ParticipantPriority = ParticipantPriority.normal


class ParticipantRead(BaseModel):
    id: str
    nickname: str
    priority: ParticipantPriority
    position: int
    status: ParticipantStatus
    estimated_wait_sec: Optional[int] = None


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

class WindowRead(BaseModel):
    id: int
    number: int
    status: WindowStatus
    assigned_teacher_name: Optional[str] = None
    current_participant: Optional[ParticipantRead] = None


class WindowStatusUpdate(BaseModel):
    status: WindowStatus


class WindowAssignTeacher(BaseModel):
    teacher_name: str


# ---------------------------------------------------------------------------
# Swap
# ---------------------------------------------------------------------------

class SwapRequestCreate(BaseModel):
    to_participant_id: str


class SwapRequestRead(BaseModel):
    id: str
    from_participant_id: str
    to_participant_id: str
    status: SwapStatus