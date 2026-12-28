"""Данные отправки. Все операции выполняются внутри транзакции чата."""

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

DEMO_CHAR_LIMIT = 100_000


def previous_request(db: Connection, request_id: str) -> RowMapping | None:
    # Один ID могут одновременно прислать в разных чатах. Блокировки чата недостаточно.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))"), {"id": request_id}
    )
    # Повтору команды не нужен снимок с историей и текстом документов.
    query = text("""
        SELECT request_id, user_id, chat_id, delivery_state, result,
               payload_hmac_version, client_payload_hmac
        FROM requests WHERE request_id = :id
    """)
    return db.execute(query, {"id": request_id}).mappings().one_or_none()


def charge_demo(db: Connection, user_id: UUID, characters: int) -> bool:
    # Проверка остатка и списание выполняются под одной блокировкой пользователя.
    used = db.scalar(
        text("""
            INSERT INTO demo_usage VALUES (:user_id, :amount)
            ON CONFLICT (user_id) DO UPDATE
            SET used_chars = demo_usage.used_chars + :amount
            WHERE demo_usage.used_chars + :amount <= :maximum
            RETURNING used_chars
        """),
        dict(user_id=user_id, amount=characters, maximum=DEMO_CHAR_LIMIT),
    )
    return used is not None


def save_request(
    db: Connection,
    *,
    request_id: str,
    chat_id: UUID,
    user_id: UUID,
    fingerprint: str,
    version: int,
    server_id: UUID,
    snapshot: str,
    attachments: list[dict[str, str]],
) -> None:
    db.execute(
        text("""
            INSERT INTO requests (
                request_id, chat_id, user_id, client_payload_hmac, payload_hmac_version,
                router_request_id, snapshot
            )
            VALUES (:id, :chat, :owner, :mac, :version, :server, CAST(:snapshot AS jsonb))
        """),
        dict(
            id=request_id,
            chat=chat_id,
            owner=user_id,
            mac=fingerprint,
            version=version,
            server=server_id,
            snapshot=snapshot,
        ),
    )
    for attachment in attachments:
        db.execute(
            text("""
                INSERT INTO request_attachments VALUES (:request, :file)
                ON CONFLICT DO NOTHING
            """),
            dict(request=request_id, file=attachment["attachment_id"]),
        )


def append_message(
    db: Connection, chat_id: UUID, request_id: str, role: str, content: str
) -> None:
    # Вызывающий код уже заблокировал чат, поэтому номер сообщения будет уникальным.
    db.execute(
        text("""
            INSERT INTO messages (id, chat_id, request_id, role, content, seq)
            SELECT :id, :chat_id, :request_id, :role, :content, coalesce(max(seq), 0) + 1
            FROM messages
            WHERE chat_id = :chat_id
        """),
        dict(
            id=uuid4(), chat_id=chat_id, request_id=request_id, role=role, content=content
        ),
    )
    db.execute(
        text("UPDATE chats SET updated_at = clock_timestamp() WHERE id = :id"),
        {"id": chat_id},
    )


def load_context(db: Connection, chat_id: UUID) -> list[dict[str, str]]:
    """В контекст попадают только сообщения с успешно доставленным ответом."""
    rows = db.execute(
        text("""
            SELECT m.role, m.content
            FROM messages AS m
            JOIN requests AS r USING (request_id)
            WHERE m.chat_id = :chat_id
              AND r.processing_state = 'done'
              AND r.delivery_state = 'delivered'
            ORDER BY m.seq DESC
            LIMIT 20
        """),
        {"chat_id": chat_id},
    )

    # Из базы взяли последние сообщения. Модель читает их от старого к новому.
    messages = [dict(row) for row in rows.mappings()]
    messages.reverse()
    return messages
