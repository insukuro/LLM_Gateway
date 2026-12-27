import pytest
from app.access import Effect, effective


@pytest.mark.parametrize(
    "base,everyone,roles,member,expected",
    [
        ([], "inherit", [], "inherit", False),
        (["allow"], "inherit", [], "inherit", True),
        (["allow", "deny"], "inherit", [], "inherit", False),
        (["allow", "deny"], "allow", [], "inherit", True),
        (["allow"], "inherit", ["deny"], "inherit", False),
        (["allow"], "inherit", ["deny", "allow"], "inherit", True),
        (["allow"], "allow", ["allow"], "deny", False),
        (["deny"], "deny", ["deny"], "allow", True),
    ],
)
def test_effective(
    base: list[Effect],
    everyone: Effect,
    roles: list[Effect],
    member: Effect,
    expected: bool,
) -> None:
    assert effective(base, everyone, roles, member) == expected
