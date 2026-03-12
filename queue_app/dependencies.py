from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from jose import JWTError

from queue_app import schemas
from queue_app.core.security import decode_token
from queue_app.db.database import get_db
from queue_app.services import AuthService

bearer_scheme = HTTPBearer()
auth_service = AuthService()


async def get_auth_service() -> AuthService:
    return auth_service


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
    auth: AuthService = Depends(get_auth_service),
) -> schemas.UserRead:
    """Для системных операторов (JWT из /auth/login)"""
    return await auth.get_current_user(db=db, token=credentials.credentials)


async def get_room_access(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict:
    """
    Для входа по ключу комнаты (operator_key или teacher_key).
    Возвращает: {"queue_id": "...", "role": "operator"/"teacher", "window_number": 1/None}
    """
    try:
        payload = decode_token(credentials.credentials)
        if payload.get("type") != "room_access":
            raise HTTPException(status_code=403, detail="Not a room access token")
        return {
            "queue_id": payload.get("sub"),
            "role": payload.get("role"),
            "window_number": payload.get("window_number"),
        }
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")


async def require_operator(room: dict = Depends(get_room_access)) -> dict:
    """Только оператор комнаты"""
    if room["role"] != "operator":
        raise HTTPException(status_code=403, detail="Operator access required")
    return room


async def require_teacher_or_operator(room: dict = Depends(get_room_access)) -> dict:
    """Преподаватель или оператор"""
    if room["role"] not in ("operator", "teacher"):
        raise HTTPException(status_code=403, detail="Access denied")
    return room