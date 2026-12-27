"""Общий интерфейс находки для всех детекторов."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Finding:
    """
    Единый формат находки.

    type   — тип сущности (email, phone, ...)
    start  — индекс начала в исходном тексте
    length — длина совпадения в исходном тексте
    value  — найденное значение (только для внутренней обработки,
             никогда не пишется в логи)
    """
    type: str
    start: int
    length: int
    value: str = field(repr=False)

    @property
    def end(self) -> int:
        return self.start + self.length
