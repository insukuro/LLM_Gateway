"""Контрольные суммы для российских идентификаторов."""

from __future__ import annotations


def luhn_ok(number: str) -> bool:
    """Проверка Луна (карты, частично полисы)."""
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) < 13:
        return False
    checksum = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def snils_ok(number: str) -> bool:
    """СНИЛС: 11 цифр, контрольное число."""
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) != 11:
        return False
    body = digits[:9]
    checksum = digits[9] * 10 + digits[10]
    total = sum(d * (9 - i) for i, d in enumerate(body))
    if total < 100:
        expected = total
    elif total in (100, 101):
        expected = 0
    else:
        expected = total % 101
        if expected == 100:
            expected = 0
    return checksum == expected


def inn_ok(number: str) -> bool:
    """ИНН 10 или 12 цифр."""
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) == 10:
        coeffs = [2, 4, 10, 3, 5, 9, 4, 6, 8]
        total = sum(c * d for c, d in zip(coeffs, digits[:9], strict=True))
        return total % 11 % 10 == digits[9]
    if len(digits) == 12:
        coeffs1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        coeffs2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        n11 = sum(c * d for c, d in zip(coeffs1, digits[:10], strict=True)) % 11 % 10
        n12 = sum(c * d for c, d in zip(coeffs2, digits[:11], strict=True)) % 11 % 10
        return n11 == digits[10] and n12 == digits[11]
    return False


def ogrnip_ok(number: str) -> bool:
    """ОГРНИП: 15 цифр."""
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) != 15:
        return False
    body = int("".join(map(str, digits[:14])))
    return body % 13 % 10 == digits[14]
