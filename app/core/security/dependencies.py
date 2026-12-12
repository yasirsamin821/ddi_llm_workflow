from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.models.user import User
from app.models.revoked_token import RevokedToken
from app.core.security.jwt import decode_access_token


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        # Decode and verify JWT
        payload = decode_access_token(token)

        # Extract token ID
        token_jti = payload.get("jti")

        if not token_jti:
            raise credentials_exception

        # Check whether token has been revoked
        revoked_token = db.execute(
            select(RevokedToken).where(
                RevokedToken.token_jti == token_jti
            )
        ).scalar_one_or_none()

        if revoked_token:
            raise credentials_exception

        # Extract user ID
        user_id = int(payload.get("sub"))

        if user_id <= 0:
            raise credentials_exception

    except Exception:
        raise credentials_exception

    # Find authenticated user
    user = db.get(User, user_id)

    if user is None:
        raise credentials_exception

    return user