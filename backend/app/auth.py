import json
import hashlib
import secrets
import time

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from . import analysis
from .models import LoginSession, Profile, User
from .schemas import Access, Account, Credentials, Registration, Student


def password_hash(password: str, salt: str) -> str:
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1,
                         maxmem=64 * 1024 * 1024)
    return f"scrypt-v1${salt}${key.hex()}"


def issue(db, user: User) -> Access:
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    db.add(LoginSession(digest=hashlib.sha256(token.encode()).hexdigest(),
                        user_id=user.id, expires_at=now + 8 * 3600))
    db.commit()
    return Access(access_token=token)


def register(db, data: Registration):
    if data.password != data.confirm_password:
        raise HTTPException(422, "两次输入的密码不一致")
    user = User(username=data.username, password_hash=password_hash(
        data.password.get_secret_value(), secrets.token_hex(16)))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "账号已存在") from error
    db.add(Profile(user_id=user.id, nickname=""))
    return issue(db, user)


def login(db, data: Credentials):
    user = db.scalar(select(User).where(User.username == data.username))
    salt = user.password_hash.split("$")[1] if user else secrets.token_hex(16)
    candidate = password_hash(data.password.get_secret_value(), salt)
    if not user or not secrets.compare_digest(candidate, user.password_hash):
        raise HTTPException(401, "账号或密码错误")
    return issue(db, user)


def authenticate(db, token):
    if token:
        session = db.get(LoginSession, hashlib.sha256(token.encode()).hexdigest())
        if session and session.expires_at > time.time():
            return session
    raise HTTPException(401, "请重新登录")


def account(db, uid, changes: Student | None = None):
    profile = db.get(Profile, uid)
    if changes is not None:
        for name, value in changes.model_dump().items():
            if name == "interests":
                if name in changes.model_fields_set:
                    profile.interests_json = json.dumps(list(dict.fromkeys(value)), ensure_ascii=False)
            else:
                setattr(profile, name, value)
        analysis.refresh_profile(db,uid)
        db.commit()
    return Account(username=db.get(User, uid).username,
                   interests=json.loads(profile.interests_json),
                   **{key: getattr(profile, key) or "" for key in Student.model_fields if key!="interests"})
