import hmac

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings

security = HTTPBearer(auto_error=False)


def verify_worker_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> None:
    # Bajty, bo compare_digest nie przyjmuje tekstu ze znakami spoza ASCII.
    token = credentials.credentials.encode() if credentials else b""
    if not hmac.compare_digest(token, settings.WORKER_TOKEN.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Brak lub niepoprawny token autoryzacyjny",
            headers={"WWW-Authenticate": "Bearer"},
        )
