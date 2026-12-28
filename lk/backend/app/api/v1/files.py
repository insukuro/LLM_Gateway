"""Приём файлов и управление доступом. Документы разбирает только контейнер OCR."""

import codecs
from contextlib import suppress
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from redis import RedisError
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1.auth import Account, SessionRoute
from app.api.v1.common import authorize, error_responses
from app.api.v1.schemas import Attachment
from app.application import deletions
from app.application.authorization import require_owned_chat
from app.core.errors import check, identifier
from app.domain.models import ErrorBody

router = APIRouter(
    route_class=SessionRoute, prefix="/api/v1/chats/{chat_id}/attachments", tags=["Файлы"]
)
MAX_BYTES = 10 * 1024**2
FORMATS = {
    ".txt": ("text/plain", b""),
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        b"PK\x03\x04",
    ),
}


# Отдельный запас для заголовков и разделителей формы. Сам файл проверяется точно.
MAX_FORM_BYTES = MAX_BYTES + 16 * 1024


class UploadLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].endswith("/attachments"):
            await self.app(scope, receive, send)
            return
        size = 0

        async def limited_receive() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_FORM_BYTES:
                raise HTTPException(413)
            return message

        await self.app(scope, limited_receive, send)


def save_file(file: UploadFile, destination: Path) -> int:
    suffix = destination.suffix
    check(suffix in FORMATS, 415)
    mime, signature = FORMATS[suffix]
    check((file.content_type or "").split(";")[0] == mime, 415)
    # Символ UTF-8 может начинаться в одном блоке и заканчиваться в следующем.
    decoder = codecs.getincrementaldecoder("utf-8")() if suffix == ".txt" else None
    size = 0

    try:
        with destination.open("xb") as output:
            while chunk := file.file.read(64 * 1024):
                if size == 0:
                    check(chunk.startswith(signature), 415)

                size += len(chunk)
                check(size <= MAX_BYTES, 413)
                if decoder:
                    check("\0" not in decoder.decode(chunk), 415)

                output.write(chunk)

        if decoder:
            decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        raise HTTPException(415) from None

    check(size, 415)
    return size


def find_attachment(
    db: Connection, chat_id: UUID, attachment_id: UUID, owner: UUID
) -> RowMapping:
    query = text("""
        SELECT id, original_filename, state, error_code, internal_path FROM attachments
        WHERE id = :file AND owner_id = :owner AND chat_id = :chat AND expires_at > now()
    """)
    rows = db.execute(query, {"file": attachment_id, "owner": owner, "chat": chat_id})
    row = rows.mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return row


async def single_file(request: Request, user: Account) -> None:
    # FastAPI уже разобрал форму. Не допускаем второй файл или скрытые поля.
    form = await request.form()
    check(len(form.multi_items()) == 1 and "file" in form, 422)


@router.post(
    "",
    status_code=202,
    dependencies=[Depends(single_file)],
    responses=error_responses(400, 413, 415, 429),
)
def upload(request: Request, user: Account, chat_id: str, file: UploadFile) -> Attachment:
    chat = identifier(chat_id)
    attachment_id = uuid4()
    filename = file.filename or ""
    check(0 < len(filename) <= 255 and not any(c in filename for c in "/\\\0"), 415)
    suffix = Path(filename).suffix.lower()
    path = Path(request.app.state.settings.upload_dir) / (attachment_id.hex + suffix)
    cache = request.app.state.cache

    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        require_owned_chat(db, access, chat, "attachment.upload")

    # Защищаем очередь от всплесков. Окно начинается с первой загрузки.
    attempts = cache.eval(
        """
        local attempts = redis.call('INCR', KEYS[1])
        if attempts == 1 then
            redis.call('EXPIRE', KEYS[1], 60)
        end
        return attempts
        """,
        1,
        f"uploads:{access.user_id}",
    )
    check(attempts <= 20, 429)

    try:
        size = save_file(file, path)

        # Пока шла запись на диск, пользователь мог потерять доступ к чату.
        with request.app.state.engine.begin() as db:
            access = authorize(db, user, request)
            require_owned_chat(db, access, chat, "attachment.upload", lock=True)
            db.execute(
                text("""
                    INSERT INTO attachments (
                        id, chat_id, owner_id, original_filename,
                        internal_path, media_type, size
                    )
                    VALUES (:id, :chat, :owner, :filename, :path, :mime, :size)
                """),
                dict(
                    id=attachment_id,
                    chat=chat,
                    owner=access.user_id,
                    filename=filename,
                    path=path.name,
                    mime=FORMATS[suffix][0],
                    size=size,
                ),
            )
    except Exception:
        path.unlink(missing_ok=True)
        raise

    # После сбоя Redis координатор заберёт задание из PostgreSQL.
    with suppress(RedisError):
        cache.lpush("ocr:pending", str(attachment_id))
    return Attachment(
        attachment_id=str(attachment_id),
        chat_id=str(chat),
        filename=filename,
        status="pending",
        error=None,
    )


@router.get("/{attachment_id}")
def status(request: Request, user: Account, chat_id: str, attachment_id: str) -> Attachment:
    chat = identifier(chat_id)
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        require_owned_chat(db, access, chat, "attachment.upload")
        row = find_attachment(db, chat, identifier(attachment_id), access.user_id)
    error = None
    if row["error_code"]:
        error = ErrorBody(
            code=row["error_code"], message="Не удалось полностью извлечь текст"
        )
    return Attachment(
        attachment_id=str(row["id"]),
        chat_id=str(chat),
        filename=row["original_filename"],
        status=row["state"],
        error=error,
    )


@router.delete("/{attachment_id}", status_code=204, responses=error_responses(409))
def delete_file(request: Request, user: Account, chat_id: str, attachment_id: str) -> None:
    chat = identifier(chat_id)
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        require_owned_chat(db, access, chat, "attachment.delete", lock=True)
        check(access.can("chat.read_own", "chat", str(chat)))
        row = find_attachment(db, chat, identifier(attachment_id), access.user_id)
        busy = db.scalar(
            text("""
                SELECT 1 FROM request_attachments JOIN requests USING(request_id)
                WHERE attachment_id = :id AND delivery_state = 'pending'
            """),
            dict(id=row["id"]),
        )
        check(not busy, 409)
        db.execute(text("DELETE FROM attachments WHERE id = :id"), dict(id=row["id"]))
    deletions.flush(request.app.state.engine)
    (Path(request.app.state.settings.upload_dir) / row["internal_path"]).unlink(
        missing_ok=True
    )
