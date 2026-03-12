from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from queue_app import schemas
from queue_app.db.database import get_db
from queue_app.dependencies import get_auth_service, get_current_user
from queue_app.services import AuthService

router = APIRouter()


@router.post("/register", response_model=schemas.UserRead, status_code=201)
async def register_user(
    payload: schemas.UserCreate,
    db: AsyncSession = Depends(get_db),
    service: AuthService = Depends(get_auth_service),
):
    return await service.register_user(db=db, payload=payload)


@router.post("/login", response_model=schemas.TokenResponse)
async def login(
    payload: schemas.LoginRequest,
    db: AsyncSession = Depends(get_db),
    service: AuthService = Depends(get_auth_service),
):
    return await service.login(db=db, payload=payload)


@router.get("/me", response_model=schemas.UserRead)
async def read_me(
    user: schemas.UserRead = Depends(get_current_user),
):
    return user
