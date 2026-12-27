"""Учётные записи, проверка паролей и сессии Redis."""

import secrets
import unicodedata
from hashlib import sha256
from typing import cast

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from redis import Redis
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

hasher = PasswordHasher()
COOKIE = "gateway_session"
IDLE = 30 * 60
MAX_AGE = 8 * 60 * 60


def normalize(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip().casefold()


def acceptable(password: str) -> bool:
    return 12 <= len(password) <= 256 and bool(password.strip())


def matches(encoded: str, password: str) -> bool:
    try:
        return hasher.verify(encoded, password)
    except VerifyMismatchError:
        return False


def find_active_user(
    db: Connection, *, uid: str | None = None, name: str | None = None
) -> RowMapping | None:
    condition = "u.id = :uid" if uid else "u.username = :name"
    query = text(f"""
        SELECT u.*, ARRAY(
            SELECT role_id FROM user_roles WHERE user_id = u.id ORDER BY role_id
        ) AS roles
        FROM users AS u
        WHERE {condition} AND u.active
    """)
    result = db.execute(query, {"uid": uid, "name": name})
    return result.mappings().one_or_none()


def session_key(token: str) -> str:
    return "session:" + sha256(token.encode()).hexdigest()


def login_allowed(cache: Redis, name: str, ip: str) -> bool:
    bucket = sha256(f"{ip}\0{name}".encode()).hexdigest()
    # Все процессы используют часы Redis и один лимит на пару IP и логин.
    script = """
        local time = redis.call('TIME')
        local now = time[1] * 1000000 + time[2]
        redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - 60000000)

        if redis.call('ZCARD', KEYS[1]) >= 5 then
            return 0
        end

        redis.call('ZADD', KEYS[1], now, ARGV[1])
        redis.call('EXPIRE', KEYS[1], 60)
        return 1
    """
    return bool(cache.eval(script, 1, "login:" + bucket, secrets.token_hex(16)))


def create_session(cache: Redis, uid: str, version: int) -> str:
    token = secrets.token_urlsafe(32)
    now = int(cast(tuple[int, int], cache.time())[0])
    with cache.pipeline() as pipe:
        pipe.hset(
            session_key(token),
            mapping={
                "uid": uid,
                "version": version,
                "csrf": secrets.token_urlsafe(32),
                "expires": now + MAX_AGE,
            },
        )
        pipe.expire(session_key(token), IDLE)
        pipe.execute()
    return token


def read_session(cache: Redis, token: str) -> list[str] | None:
    # Продлеваем сессию при активности, но только до абсолютного срока её действия.
    script = """
        local data = redis.call('HMGET', KEYS[1], 'uid', 'version', 'csrf', 'expires')
        if not data[1] then
            return nil
        end

        local remaining = tonumber(data[4]) - tonumber(redis.call('TIME')[1])
        if remaining <= 0 then
            redis.call('DEL', KEYS[1])
            return nil
        end

        redis.call('EXPIRE', KEYS[1], math.min(remaining, tonumber(ARGV[1])))
        return {data[1], data[2], data[3]}
    """
    return cast(list[str] | None, cache.eval(script, 1, session_key(token), str(IDLE)))
