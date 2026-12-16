import hmac

from fastapi import Header, HTTPException, status

from app.config import get_settings


def verify_approver_token(
    authorization: str | None = Header(default=None),
    x_approver_token: str | None = Header(default=None),
    x_approver_id: str | None = Header(default=None),
) -> str:
    """Authenticate an approver via Bearer or X-Approver-Token without logging secrets."""
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_approver_token:
        token = x_approver_token.strip()

    expected = get_settings().approver_token
    if not expected or not token or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing approver token.",
        )

    actor = (x_approver_id or "approver").strip()
    return actor[:120] if actor else "approver"
