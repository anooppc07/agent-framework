"""Task 3.1, groups A (pepper) and B (scope, blank input). No emulator needed.

Run from _shared/shared-session-common/ with that folder on the path (see README of the template).
The fake vault is hand-written: no mock library, no network.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_framework import Content, Message  # noqa: E402

from app.blank_input import is_blank_user_turn  # noqa: E402
from app.settings import (  # noqa: E402
    MIN_PEPPER_CHARS, PepperError, RequestScope, load_pepper, scope_hash,
)

GOOD = "p" * 40
VAULT = "https://vault.example"
NAME = "scope-pepper"


class FakeVault:
    """Hand-written stand-in for azure.keyvault.secrets.SecretClient. Records what was asked."""

    def __init__(self, value=GOOD, error: Exception | None = None):
        self.value, self.error, self.asked = value, error, []

    def get_secret(self, name: str):
        self.asked.append(name)
        if self.error:
            raise self.error

        class Secret:  # what SecretClient returns: an object with .value
            pass

        s = Secret()
        s.value = self.value
        return s


def pepper(env, vault=None, url=VAULT, name=NAME):
    return load_pepper(env, vault, vault_url=url, pepper_name=name)


# ------------------------------------------------------------------ A. pepper
@pytest.mark.parametrize("env", ["dev", "local"])
def test_01_dev_and_local_without_a_vault_return_the_documented_dev_value(env):
    value = pepper(env, None, url="", name="")
    assert value == "dev-only-pepper-not-secret"


@pytest.mark.parametrize("env", ["uat", "prd"])
def test_02_deployed_environments_read_the_named_secret_from_the_vault(env):
    vault = FakeVault()
    assert pepper(env, vault) == GOOD
    assert vault.asked == [NAME]


def test_03_boundary_31_chars_refused_32_accepted():
    # Literal numbers on purpose: deriving them from MIN_PEPPER_CHARS would move with the constant
    # and could never fail if someone changed it (a mutation run showed exactly that).
    with pytest.raises(PepperError, match="32"):
        pepper("prd", FakeVault("x" * 31))
    assert pepper("prd", FakeVault("x" * 32)) == "x" * 32
    assert MIN_PEPPER_CHARS == 32  # the README and the error message both say 32


@pytest.mark.parametrize("secret", ["", "   ", None, " " * 40, "\n" * 40])
def test_04_empty_blank_or_missing_secret_is_refused_in_prd(secret):
    # " " * 40 is long enough to pass a raw length check: only stripping first refuses it.
    with pytest.raises(PepperError):
        pepper("prd", FakeVault(secret))


def test_04b_padding_does_not_count_towards_the_32():
    # 31 real characters plus a trailing newline (typical when a secret is set from a file) is 32 raw
    # characters but only 31 real ones.
    with pytest.raises(PepperError):
        pepper("prd", FakeVault("x" * 31 + "\n"))


def test_05_vault_error_refuses_to_start_names_the_vault_and_never_falls_back():
    with pytest.raises(PepperError, match="VAULT_URL"):
        pepper("prd", FakeVault(error=ConnectionError("vault down")))


@pytest.mark.parametrize("url,name,missing", [("", NAME, "VAULT_URL"), (VAULT, "", "PEPPER_NAME")])
def test_06_prd_without_vault_url_or_pepper_name_is_refused_naming_the_setting(url, name, missing):
    with pytest.raises(PepperError, match=missing):
        pepper("prd", FakeVault(), url=url, name=name)


@pytest.mark.parametrize("env", ["prod", "production", "", "DEV ", "Dev"])
def test_07_unknown_environment_is_treated_as_deployed_and_fails_closed(env):
    # No vault and no settings: an unknown name must NOT get the public dev value.
    with pytest.raises(PepperError):
        pepper(env, None, url="", name="")


def test_08_a_different_pepper_changes_the_hash_and_the_same_pepper_does_not():
    a1 = scope_hash("t", "u", "c", pepper="a" * 40)
    a2 = scope_hash("t", "u", "c", pepper="a" * 40)
    b = scope_hash("t", "u", "c", pepper="b" * 40)
    assert a1 == a2
    assert a1 != b


def test_08b_a_scope_with_a_different_pepper_lands_in_every_different_partition():
    # The README warning "changing the pepper orphans stored data" is only true if ALL THREE
    # storage names move, not just the facts one.
    a, b = _scope(pepper="a" * 40), _scope(pepper="b" * 40)
    assert a.facts_partition != b.facts_partition
    assert a.private_session_id("billing") != b.private_session_id("billing")
    assert a.checkpoint_prefix != b.checkpoint_prefix
    assert _scope(pepper="a" * 40).facts_partition == a.facts_partition  # and it is stable


def test_09_framing_keeps_dotted_parts_apart():
    p = "a" * 40
    assert scope_hash("a.b", "c", pepper=p) != scope_hash("a", "b.c", pepper=p)


# ------------------------------------------------------------------ B. scope
def _scope(**kw):
    base = dict(tenant_id="tenant", user_id="user-1", conversation_id="conv-1", pepper=GOOD)
    base.update(kw)
    return RequestScope(**base)


def test_10_partitions_are_prefixed_hex_and_hold_no_raw_id():
    s = _scope(tenant_id="TENANT-RAW", user_id="USER-RAW", conversation_id="CONV-RAW")
    parts = [s.facts_partition, s.private_session_id("billing"), s.checkpoint_prefix]
    assert [p[:2] for p in parts] == ["f.", "h.", "c."]
    for p in parts:
        assert not any(raw in p for raw in ("TENANT-RAW", "USER-RAW", "CONV-RAW")), p
        assert "/" not in p
    assert s.private_session_id("billing") != s.private_session_id("tech_support")
    assert s.private_session_id("billing") != s.facts_partition


@pytest.mark.parametrize("field", ["tenant_id", "user_id", "conversation_id"])
@pytest.mark.parametrize("bad", ["", "   "])
def test_11_empty_or_blank_ids_are_refused(field, bad):
    with pytest.raises(ValueError, match=field):
        _scope(**{field: bad})


def _text(t):
    return Message("user", [t])


@pytest.mark.parametrize("messages", [
    [_text("")], [_text("   ")], [_text("\n\t")], [Message("user", [])],
])
def test_12a_blank_user_turns_are_blank(messages):
    assert is_blank_user_turn(messages) is True


def test_12b_these_are_not_blank():
    call = Content.from_function_call(call_id="c1", name="refund", arguments="{}")
    approval = Message("user", [Content.from_function_approval_response(True, "a1", call)])
    assert is_blank_user_turn([_text("hi")]) is False
    assert is_blank_user_turn([]) is False                       # empty list: nothing to answer
    assert is_blank_user_turn([_text("hi"), Message("assistant", [""])]) is False  # assistant last
    assert is_blank_user_turn([approval]) is False               # approval has no text but is not blank


def test_12c_pepper_check_is_not_async_so_it_can_run_before_the_server_starts():
    assert not asyncio.iscoroutinefunction(load_pepper)
