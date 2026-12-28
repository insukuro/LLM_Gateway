from uuid import uuid4

from app.domain.permissions import Permissions, effective


def test_base_permissions() -> None:
    # По умолчанию доступ закрыт. В базовых ролях запрет сильнее разрешения.
    assert not effective([])
    assert effective(["allow"])
    assert not effective(["allow", "deny"])


def test_resource_overrides() -> None:
    # Исключение для роли сильнее общего правила на ресурсе.
    assert effective(["allow", "deny"], everyone="allow")
    assert not effective(["allow"], roles=["deny"])
    assert not effective([], everyone="allow", roles=["deny"])
    assert effective(["allow"], roles=["deny", "allow"])


def test_personal_override_has_priority() -> None:
    assert not effective(["allow"], everyone="allow", roles=["allow"], member="deny")
    assert effective(["deny"], everyone="deny", roles=["deny"], member="allow")


def test_chat_override_limits_sending_and_uploads() -> None:
    # Исключение действует только в выбранном чате, даже при общих правах на отправку.
    permissions = Permissions(uuid4())
    for action in ("chat.read_own", "chat.send", "attachment.upload"):
        permissions.base[action] = ["allow"]

    chat = uuid4()
    permissions.overrides["chat", str(chat), "chat.read_own"] = {"user": ["deny"]}
    assert permissions.chat_read_exceptions(default=True) == [chat]
    assert not permissions.can("chat.send", "chat", str(chat))
    assert not permissions.can("attachment.upload", "chat", str(chat))
    assert permissions.can("attachment.upload", "chat", str(uuid4()))
