"""The approved permission table, written out in full so that a change to it has to be deliberate."""

import pytest

from app.auth.permissions import Action, Role, allowed

FULL = {Action.VIEW, Action.EDIT, Action.CREATE, Action.ASSIGN, Action.ARCHIVE, Action.MANAGE_MEMBERS}
MANAGER = {Action.VIEW, Action.EDIT, Action.CREATE, Action.ASSIGN}

EXPECTED = {
    # role: (rights without an assignment, rights when assigned to the project)
    Role.OWNER: (FULL, FULL),
    Role.ADMIN: (FULL, FULL),
    Role.PROJECT_MANAGER: (MANAGER, MANAGER),
    Role.DESIGNER: (set(), {Action.VIEW, Action.EDIT}),
    Role.ANALYST: (set(), {Action.VIEW}),
    Role.VIEWER: (set(), {Action.VIEW}),
}


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("assigned", [False, True])
def test_table(role, assigned):
    expected = EXPECTED[role][1 if assigned else 0]
    assert {a for a in Action if allowed(role, a, assigned=assigned)} == expected
