from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Header, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from scheduler_db.database import SessionLocal, get_db
from scheduler_db.models import OrganizationMember, Project, Queue, User
from .config import settings

security = HTTPBearer(auto_error=False)


def _dev_identity_from_headers(
    authorization: str | None,
    x_firebase_uid: str | None,
    x_user_email: str | None,
) -> tuple[str, str | None]:
    if x_firebase_uid:
        return x_firebase_uid, x_user_email
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1], x_user_email
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")


def _verify_firebase_token(token: str) -> str:
    if settings.AUTH_MODE == "dev":
        return token

    if not settings.FIREBASE_PROJECT_ID:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Firebase project not configured")

    try:
        import firebase_admin
        from firebase_admin import auth

        if not firebase_admin._apps:
            firebase_admin.initialize_app(options={"projectId": settings.FIREBASE_PROJECT_ID})

        decoded = auth.verify_id_token(token)
        if decoded.get("firebase", {}).get("sign_in_provider") == "anonymous":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Anonymous Firebase tokens are not allowed")
        return decoded["uid"]
    except HTTPException:
        raise
    except Exception as exc:  # pragma: no cover - depends on external identity provider
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Firebase token") from exc


def get_current_user(
    credential: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: Annotated[Session, Depends(get_db)],
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_firebase_uid: str | None = Header(default=None, alias="X-User-Firebase-Uid"),
    x_user_email: str | None = Header(default=None, alias="X-User-Email"),
) -> User:
    if credential is not None:
        firebase_uid = _verify_firebase_token(credential.credentials)
    else:
        firebase_uid, x_user_email = _dev_identity_from_headers(authorization, x_firebase_uid, x_user_email)
        if settings.AUTH_MODE == "dev" and firebase_uid:
            firebase_uid = firebase_uid
    user = db.query(User).filter(User.firebase_uid == firebase_uid).first()
    if user is None:
        user = User(
            firebase_uid=firebase_uid,
            email=x_user_email or f"{firebase_uid}@local.test",
            display_name=x_user_email.split("@", 1)[0] if x_user_email else firebase_uid,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def require_org_membership(org_id: str, user: User, db: Session) -> None:
    member = db.query(OrganizationMember).filter(
        OrganizationMember.organization_id == org_id,
        OrganizationMember.user_id == user.id,
    ).first()
    if member is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization access denied")


def require_project_membership(project_id: str, user: User, db: Session) -> None:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    require_org_membership(str(project.organization_id), user, db)


def require_queue_membership(queue_id: str, user: User, db: Session) -> None:
    queue = db.get(Queue, queue_id)
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")
    require_project_membership(str(queue.project_id), user, db)
