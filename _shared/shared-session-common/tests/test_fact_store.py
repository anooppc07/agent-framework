"""Task 3.1, group C (cases 13 to 21): the fact store and the facts provider, against the REAL Cosmos emulator.

No mock of Cosmos or of our own modules. The only hand-written fake is a store that always raises, used to
show how the provider degrades (case 21); a real missing container and a real refused connection are used too.
"""
from __future__ import annotations

import asyncio

import pytest
from agent_framework import AgentSession, SessionContext
from azure.cosmos.aio import CosmosClient

from app.memory.fact_store import (
    MAX_VALUE_CHARS, AccessDenied, InvalidFact, SharedFactStore,
)
from app.memory.scoped_context import ScopedFactsProvider
from app.settings import RequestScope, Settings

pytestmark = [pytest.mark.emulator, pytest.mark.asyncio]

PEPPER = "t" * 40


def scope(user="alice", conv="c1", tenant="tenant-x") -> RequestScope:
    return RequestScope(tenant_id=tenant, user_id=user, conversation_id=conv, pepper=PEPPER)


def store(cosmos) -> SharedFactStore:
    client, settings = cosmos
    return SharedFactStore.from_client(client, settings)


async def raw_docs(cosmos, partition: str) -> list[dict]:
    client, settings = cosmos
    c = client.get_database_client(settings.cosmos_db).get_container_client(settings.facts_container)
    return [d async for d in c.query_items("SELECT * FROM c", partition_key=partition)]


# ------------------------------------------------------------------ 13
async def test_13_publish_then_read_round_trip_and_the_document_holds_no_raw_id(cosmos):
    s, sc = store(cosmos), scope(user="ALICE-RAW", conv="CONV-RAW", tenant="TENANT-RAW")
    await s.publish(sc, "triage", "order_id", "A-1001")
    assert await s.read_visible(sc, "tech_support") == {"order_id": "A-1001"}  # F1: bracket query works for real

    (doc,) = await raw_docs(cosmos, sc.facts_partition)
    assert doc["ttl"] == Settings().fact_ttl_seconds
    assert doc["owner_agent"] == "triage" and doc["classification"] == "internal"
    blob = repr(doc)
    for raw in ("ALICE-RAW", "CONV-RAW", "TENANT-RAW"):
        assert raw not in blob, f"raw id {raw} stored"
    assert "user_id" not in doc  # F11


# ------------------------------------------------------------------ 14
async def test_14a_denied_write_is_refused_and_not_stored(cosmos):
    s, sc = store(cosmos), scope()
    with pytest.raises(AccessDenied):
        await s.publish(sc, "tech_support", "refund_reason", "x")  # tech_support may not write this
    with pytest.raises(AccessDenied):
        await s.publish(sc, "nobody", "order_id", "x")             # unknown agent: deny by default
    assert await raw_docs(cosmos, sc.facts_partition) == []


async def test_14b_unknown_agent_reads_nothing_and_a_listed_key_above_its_cap_is_hidden(cosmos):
    s, sc = store(cosmos), scope()
    await s.publish(sc, "billing", "refund_reason", "duplicate charge")   # confidential
    await s.publish(sc, "triage", "order_id", "A-1")                       # internal
    assert await s.read_visible(sc, "nobody") == {}
    # billing may read refund_reason (max pii). critic reads only task_goal. A key listed AND above the cap:
    # tech_support is capped at internal, so give it a policy that lists the confidential key to prove the cap.
    from app.memory.policy import Policy
    capped = Policy({"classifications": {"order": ["public", "internal", "confidential", "pii"]},
                     "facts": {"refund_reason": "confidential", "order_id": "internal"},
                     "agents": {"snoop": {"read": ["refund_reason", "order_id"], "max_classification": "internal"}}})
    client, settings = cosmos
    snoop_store = SharedFactStore.from_client(client, settings)
    snoop_store._policy = capped
    assert await snoop_store.read_visible(sc, "snoop") == {"order_id": "A-1"}


# ------------------------------------------------------------------ 15
@pytest.mark.parametrize("value", ["", "   ", "\n\t", None])
async def test_15a_empty_whitespace_and_none_values_are_refused(cosmos, value):
    s, sc = store(cosmos), scope()
    with pytest.raises(InvalidFact):
        await s.publish(sc, "triage", "order_id", value)
    assert await raw_docs(cosmos, sc.facts_partition) == []


async def test_15b_4000_chars_are_kept_and_4001_is_cut_to_4000(cosmos):
    s, sc = store(cosmos), scope()
    assert MAX_VALUE_CHARS == 4000
    await s.publish(sc, "triage", "customer_intent", "a" * 4000)
    assert len((await s.read_visible(sc, "tech_support"))["customer_intent"]) == 4000
    await s.publish(sc, "triage", "customer_intent", "b" * 4001)
    assert (await s.read_visible(sc, "tech_support"))["customer_intent"] == "b" * 4000


async def test_15c_pii_in_a_value_is_redacted_before_it_is_stored(cosmos):
    s, sc = store(cosmos), scope()
    await s.publish(sc, "triage", "customer_intent", "mail bob@example.com please")
    (doc,) = await raw_docs(cosmos, sc.facts_partition)
    assert "bob@example.com" not in doc["value"] and "[EMAIL]" in doc["value"]


# ------------------------------------------------------------------ 16
async def test_16_a_second_user_with_the_same_conversation_id_sees_nothing(cosmos):
    s = store(cosmos)
    alice, bob = scope(user="alice", conv="shared-id"), scope(user="bob", conv="shared-id")
    await s.publish(alice, "triage", "order_id", "8812")
    assert await s.read_visible(bob, "tech_support") == {}          # F2: bob gets an empty, separate partition
    assert await raw_docs(cosmos, bob.facts_partition) == []
    assert await s.read_visible(alice, "tech_support") == {"order_id": "8812"}  # and alice still has hers


async def test_16b_a_second_tenant_with_the_same_user_and_conversation_sees_nothing(cosmos):
    s = store(cosmos)
    a, b = scope(tenant="t1"), scope(tenant="t2")
    await s.publish(a, "triage", "order_id", "8812")
    assert await s.read_visible(b, "tech_support") == {}


# ------------------------------------------------------------------ 17
async def test_17_two_conversations_of_one_user_interleaved_do_not_cross_talk(cosmos):
    s = store(cosmos)
    c1, c2 = scope(conv="one"), scope(conv="two")
    for i in range(5):  # strictly interleaved writes
        await s.publish(c1, "triage", "order_id", f"one-{i}")
        await s.publish(c2, "triage", "order_id", f"two-{i}")
    assert (await s.read_visible(c1, "tech_support"))["order_id"] == "one-4"
    assert (await s.read_visible(c2, "tech_support"))["order_id"] == "two-4"


# ------------------------------------------------------------------ 18
async def test_18a_twenty_concurrent_publishes_all_land(cosmos):
    s, sc = store(cosmos), scope()
    keys = ["customer_intent", "order_id", "customer_tier"]  # triage may write these three
    # 20 concurrent writes over 3 keys plus 17 distinct conversations
    scopes = [scope(conv=f"c{i}") for i in range(20)]
    await asyncio.gather(*(s.publish(sc_i, "triage", keys[i % 3], f"v{i}") for i, sc_i in enumerate(scopes)))
    for i, sc_i in enumerate(scopes):
        assert (await s.read_visible(sc_i, "billing" if keys[i % 3] != "customer_intent" else "tech_support")) \
            .get(keys[i % 3]) == f"v{i}", f"write {i} was lost or crossed"


async def test_18b_the_same_key_written_twice_leaves_one_document_and_the_last_value(cosmos):
    s, sc = store(cosmos), scope()
    await s.publish(sc, "triage", "order_id", "first")
    await s.publish(sc, "triage", "order_id", "second")
    docs = await raw_docs(cosmos, sc.facts_partition)
    assert len(docs) == 1 and docs[0]["value"] == "second"


# ------------------------------------------------------------------ 19
async def test_19a_carry_over_copies_into_an_empty_destination(cosmos):
    s, src, dst = store(cosmos), scope(conv="old"), scope(conv="new")
    await s.publish(src, "triage", "order_id", "A-9")
    await s.publish(src, "triage", "customer_tier", "gold")
    assert await s.carry_over(src, dst) == 2
    assert await s.read_visible(dst, "tech_support") == {"order_id": "A-9"}
    for d in await raw_docs(cosmos, dst.facts_partition):
        assert d["scope"] == dst.facts_partition and d["carried_over"] is True
        assert not any(k.startswith("_") and k not in ("_rid", "_self", "_etag", "_attachments", "_ts") for k in d)


async def test_19b_carry_over_returns_zero_when_the_destination_has_facts_or_is_the_same_scope(cosmos):
    s, src, dst = store(cosmos), scope(conv="old"), scope(conv="new")
    await s.publish(src, "triage", "order_id", "A-9")
    await s.publish(dst, "triage", "order_id", "already-here")
    assert await s.carry_over(src, dst) == 0
    assert (await s.read_visible(dst, "tech_support"))["order_id"] == "already-here"  # not overwritten
    assert await s.carry_over(src, src) == 0


async def test_19c_carry_over_refuses_a_different_user_or_tenant(cosmos):
    s = store(cosmos)
    with pytest.raises(AccessDenied):
        await s.carry_over(scope(user="alice"), scope(user="bob"))
    with pytest.raises(AccessDenied):
        await s.carry_over(scope(tenant="t1"), scope(tenant="t2"))


# ------------------------------------------------------------------ 20
async def test_20a_purge_deletes_only_its_own_partition_and_returns_the_count(cosmos):
    s, mine, other = store(cosmos), scope(conv="mine"), scope(conv="other")
    await s.publish(mine, "triage", "order_id", "1")
    await s.publish(mine, "triage", "customer_tier", "2")
    await s.publish(other, "triage", "order_id", "keep")
    assert await s.purge_conversation(mine) == 2
    assert await raw_docs(cosmos, mine.facts_partition) == []
    assert (await s.read_visible(other, "tech_support"))["order_id"] == "keep"


async def test_20b_purge_of_an_empty_partition_returns_zero(cosmos):
    assert await store(cosmos).purge_conversation(scope(conv="never-used")) == 0


# ------------------------------------------------------------------ 21
class Raises:
    """Hand-written FactStore that always fails, standing in for 'Cosmos is down' at the provider boundary."""
    async def read_visible(self, scope, agent): raise ConnectionError("down")
    async def publish(self, scope, agent, key, value): raise ConnectionError("down")
    async def writable_keys(self, agent): return ["order_id"]


async def _run_before(provider) -> SessionContext:
    ctx = SessionContext(input_messages=[])
    await provider.before_run(agent=None, session=AgentSession(), context=ctx, state={})
    return ctx


async def test_21a_a_missing_container_is_a_real_404_on_publish_and_the_provider_survives_a_read(cosmos):
    client, settings = cosmos
    missing = SharedFactStore.from_client(client, Settings(cosmos_db=settings.cosmos_db, facts_container="no-such"))
    sc = scope()
    with pytest.raises(Exception) as e:
        await missing.publish(sc, "triage", "order_id", "x")
    assert "404" in str(e.value) or "NotFound" in type(e.value).__name__ or "not found" in str(e.value).lower()
    ctx = await _run_before(ScopedFactsProvider("triage", sc, missing))  # must NOT raise: a failed turn blocks the conversation
    assert any("temporarily unavailable" in i for i in ctx.instructions)


async def test_21b_a_refused_connection_does_not_fail_the_turn(cosmos):
    # Not `async with`: the SDK's __aenter__ connects at once and would raise before our code runs.
    # Built lazily, the first network call happens inside read_visible, where the provider must catch it.
    dead = CosmosClient("http://127.0.0.1:1", credential="x" * 88)
    try:
        dead_store = SharedFactStore.from_client(dead, Settings())
        with pytest.raises(Exception):  # the store itself does raise: that is what the provider has to survive
            await dead_store.read_visible(scope(), "triage")
        ctx = await _run_before(ScopedFactsProvider("triage", scope(), dead_store))
        assert any("temporarily unavailable" in i for i in ctx.instructions)
    finally:
        await dead.close()


async def test_21c_the_publish_tool_returns_not_published_text_instead_of_raising(cosmos):
    ctx = await _run_before(ScopedFactsProvider("triage", scope(), Raises()))
    (tool,) = ctx.tools
    out = await tool.invoke(key="order_id", value="x")
    assert "not published" in out[0].text and "temporary storage error" in out[0].text


async def test_21d_the_publish_tool_reports_a_denied_key_as_text(cosmos):
    s = store(cosmos)
    ctx = await _run_before(ScopedFactsProvider("triage", scope(), s))
    (tool,) = ctx.tools
    out = await tool.invoke(key="refund_reason", value="x")   # triage may not write it
    assert "not published" in out[0].text and "may not write" in out[0].text
