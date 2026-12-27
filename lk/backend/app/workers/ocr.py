"""Координатор OCR. Оригиналы хранятся отдельно от каталога текущего задания."""

import os
import shutil
import time
from pathlib import Path

from redis import Redis
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, RowMapping

from app.settings import FileSettings

JOBS = Path("/jobs")
LEASE_SECONDS = 75


def claim(engine: Engine, preferred: str | None) -> RowMapping | None:
    # Redis ускоряет выдачу. Проверка аренды в БД исключает повторную обработку.
    query = text("""
        WITH candidate AS (
            SELECT id FROM attachments
            WHERE state = 'pending' AND lease_until <= now() AND expires_at > now()
            ORDER BY (id::text = :preferred) DESC, lease_until
            LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE attachments
        SET generation = generation + 1,
            lease_until = now() + :seconds * interval '1 second'
        WHERE id IN (SELECT id FROM candidate)
        RETURNING *
    """)
    with engine.begin() as db:
        rows = db.execute(query, {"preferred": preferred, "seconds": LEASE_SECONDS})
        return rows.mappings().one_or_none()


def read_result(result: Path) -> str:
    """Ждём ответ изолированного контейнера в пределах срока аренды."""
    deadline = time.monotonic() + 67
    while not result.exists():
        if time.monotonic() >= deadline:
            return ""
        time.sleep(0.2)

    # Не следуем ссылкам из каталога, доступного парсеру документов.
    limit = 10 * 1024**2
    with os.fdopen(os.open(result, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        raw = stream.read(limit + 1)
    return raw.decode() if len(raw) <= limit else ""


def recognize(engine: Engine, job: RowMapping, uploads: Path) -> None:
    source = uploads / job["internal_path"]
    prefix = f"{job['id'].hex}-{job['generation']}"
    ticket = JOBS / (prefix + ".ticket")
    result = ticket.with_suffix(".result")
    try:
        # Публикуем задание только после полной записи исходного файла.
        shutil.copyfile(source, ticket.with_suffix(source.suffix))
        ticket.with_suffix(".new").write_text(source.suffix)
        ticket.with_suffix(".new").replace(ticket)
        content = read_result(result)

    except (OSError, UnicodeError):
        content = ""
    finally:
        for path in JOBS.glob(prefix + ".*"):
            path.unlink(missing_ok=True)

    # Удаление файла и повторная аренда делают прежний результат недействительным.
    with engine.begin() as db:
        changed = db.execute(
            text("""
                UPDATE attachments
                SET state = :state, extracted_text = :content, error_code = :error
                WHERE id = :id AND generation = :generation AND state = 'pending'
            """),
            dict(
                state="ready" if content else "failed",
                content=content or None,
                error=None if content else "EXTRACTION_FAILED",
                id=job["id"],
                generation=job["generation"],
            ),
        )
    if changed.rowcount:
        source.unlink(missing_ok=True)


def cleanup(engine: Engine, uploads: Path) -> None:
    with engine.connect() as db:
        pending = set(
            db.scalars(
                text("SELECT internal_path FROM attachments WHERE state = 'pending'")
            )
        )
    for directory in (uploads, JOBS):
        for path in directory.iterdir():
            if directory == uploads and path.name in pending:
                continue
            try:
                if (
                    path.is_file()
                    and time.time() - path.stat().st_mtime > 2 * LEASE_SECONDS
                ):
                    path.unlink(missing_ok=True)
            except FileNotFoundError:
                # Обработчик или пользователь уже удалил файл.
                continue


def main() -> None:
    settings = FileSettings()
    uploads = Path(settings.upload_dir)
    engine = create_engine(
        str(settings.database_url), pool_pre_ping=True, hide_parameters=True
    )
    cache = Redis.from_url(str(settings.redis_url), decode_responses=True, socket_timeout=5)
    next_cleanup = 0.0
    while True:
        if time.monotonic() >= next_cleanup:
            cleanup(engine, uploads)
            next_cleanup = time.monotonic() + 60
        item = cache.brpop(["ocr:pending"], timeout=1)
        preferred = item[1] if isinstance(item, (list, tuple)) else None
        job = claim(engine, preferred)
        if job is not None:
            recognize(engine, job, uploads)


if __name__ == "__main__":
    main()
