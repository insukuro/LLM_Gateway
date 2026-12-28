"""Ошибки прикладных проверок и их публичные сообщения."""

from uuid import UUID

ERRORS = {
    400: ("BAD_JSON", "Неверный JSON"),
    401: ("UNAUTHORIZED", "Требуется авторизация"),
    403: ("FORBIDDEN", "Доступ запрещён"),
    404: ("NOT_FOUND", "Объект не найден"),
    405: ("METHOD_NOT_ALLOWED", "Метод недоступен"),
    409: ("CONFLICT", "Запрос конфликтует с существующей операцией"),
    410: ("RESULT_EXPIRED", "Результат больше недоступен"),
    412: ("STALE_VERSION", "Порядок ролей изменился"),
    413: ("TOO_LARGE", "Превышен размер запроса"),
    415: ("INVALID_FILE", "Файл не поддерживается"),
    422: ("INVALID_INPUT", "Проверьте поля запроса"),
    429: ("RATE_LIMITED", "Слишком много попыток"),
    503: ("UNAVAILABLE", "Сервис временно недоступен"),
}


class AppError(Exception):
    """API преобразует отказ в единый формат ответа после отката транзакции."""

    def __init__(self, status: int, code: str | None = None) -> None:
        super().__init__(status, code)
        self.status = status
        self.code = code


def check(condition: object, status: int = 403) -> None:
    if not condition:
        raise AppError(status)


def identifier(value: str, status: int = 404) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise AppError(status) from None
