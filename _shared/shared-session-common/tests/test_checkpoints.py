"""Task 3.1, group D (cases 22 to 28): scoped checkpoints on the REAL Cosmos emulator.

No mock of Cosmos or of our own modules. FoundryRequestScope and WorkflowCheckpoint are the real classes.
"""
from __future__ import annotations

import asyncio
import dataclasses
import uuid

import pytest
from agent_framework import Message, WorkflowCheckpoint, WorkflowEvent
from agent_framework.exceptions import WorkflowCheckpointException
from agent_framework_foundry_hosting import FoundryRequestScope

from app.memory.checkpoints import (
    ALLOWED_CHECKPOINT_TYPES, CosmosCheckpointStoreProvider, ScopedCheckpointStorage,
    cosmos_checkpoint_storage, scoped_checkpoints,
)
from app.settings import RequestScope

pytestmark = [pytest.mark.asyncio]  # the emulator marker is per test: some tests here need no emulator

emulator = pytest.mark.emulator

PEPPER = "t" * 40


def scope(user="alice", conv="c1", tenant="tenant-x") -> RequestScope:
    return RequestScope(tenant_id=tenant, user_id=user, conversation_id=conv, pepper=PEPPER)


_clock = [0]


def cp(name="wf", state=None, pending=None, previous=None) -> WorkflowCheckpoint:
    """A checkpoint with a strictly increasing timestamp, as real ones have. (A fixed timestamp makes
    'latest' undefined: get_latest orders by timestamp and only breaks ties through lineage.)"""
    _clock[0] += 1
    return WorkflowCheckpoint(workflow_name=name, graph_signature_hash="g", checkpoint_id=uuid.uuid4().hex,
                              previous_checkpoint_id=previous,
                              timestamp=f"2026-12-14T00:00:{_clock[0] % 60:02d}.{_clock[0]:06d}+00:00",
                              messages={}, state=state or {}, pending_request_info_events=pending or {},
                              iteration_count=1)


async def raw_checkpoints(cosmos) -> list[dict]:
    """Every checkpoint document in the container, read straight from Cosmos (not through our wrapper)."""
    client, settings = cosmos
    c = client.get_database_client(settings.cosmos_db).get_container_client(settings.checkpoint_container)
    return [d async for d in c.query_items("SELECT * FROM c")]


# ------------------------------------------------------------------ 22
@emulator
async def test_22_round_trip_save_load_latest_ids_delete(cosmos):
    client, settings = cosmos
    store = scoped_checkpoints(client, scope(), settings)
    a, b = cp(state={"n": 1}), cp(state={"n": 2})
    await store.save(a)
    await store.save(b)
    loaded = await store.load(a.checkpoint_id)
    assert loaded.state == {"n": 1} and loaded.workflow_name == "wf"      # the prefix is stripped on the way out
    assert (await store.get_latest(workflow_name="wf")).checkpoint_id == b.checkpoint_id
    assert set(await store.list_checkpoint_ids(workflow_name="wf")) == {a.checkpoint_id, b.checkpoint_id}
    assert {c.checkpoint_id for c in await store.list_checkpoints(workflow_name="wf")} == {a.checkpoint_id, b.checkpoint_id}
    assert await store.delete(a.checkpoint_id) is True
    assert set(await store.list_checkpoint_ids(workflow_name="wf")) == {b.checkpoint_id}


# ------------------------------------------------------------------ 23
@emulator
async def test_23_another_scope_cannot_load_delete_list_or_get_latest_and_it_looks_like_not_found(cosmos):
    client, settings = cosmos
    mine, theirs = scoped_checkpoints(client, scope(user="alice"), settings), scoped_checkpoints(client, scope(user="mallory"), settings)
    secret = cp(state={"secret": "alice-only"})
    await mine.save(secret)

    with pytest.raises(WorkflowCheckpointException) as missing:
        await theirs.load("no-such-id")
    with pytest.raises(WorkflowCheckpointException) as foreign:
        await theirs.load(secret.checkpoint_id)
    assert str(foreign.value).replace(secret.checkpoint_id, "ID") == str(missing.value).replace("no-such-id", "ID"), \
        "a foreign checkpoint must be indistinguishable from a missing one (no existence oracle)"

    assert await theirs.delete(secret.checkpoint_id) is False
    assert await theirs.get_latest(workflow_name="wf") is None
    assert await theirs.list_checkpoints(workflow_name="wf") == []
    assert await theirs.list_checkpoint_ids(workflow_name="wf") == []
    assert (await mine.load(secret.checkpoint_id)).state == {"secret": "alice-only"}  # and it was NOT deleted


@emulator
async def test_23b_a_second_tenant_and_a_second_conversation_are_separate_scopes_too(cosmos):
    client, settings = cosmos
    base = scoped_checkpoints(client, scope(), settings)
    await base.save(cp())
    for other in (scope(tenant="other-tenant"), scope(conv="other-conv")):
        assert await scoped_checkpoints(client, other, settings).get_latest(workflow_name="wf") is None


# ------------------------------------------------------------------ 24
@pytest.mark.parametrize("prefix", ["", "a/b", "a\\b", "a#b", "a?b"])
@emulator
async def test_24_an_empty_or_unsafe_prefix_is_refused(cosmos, prefix):
    client, settings = cosmos
    with pytest.raises(ValueError):
        ScopedCheckpointStorage(cosmos_checkpoint_storage(client, settings), prefix)


# ------------------------------------------------------------------ 25
@emulator
async def test_25_a_pending_list_of_messages_request_is_saved_and_loaded_F5(cosmos):
    client, settings = cosmos
    store = scoped_checkpoints(client, scope(), settings)
    event = WorkflowEvent.request_info(request_id="r1", source_executor_id="triage",
                                       request_data=[Message("assistant", ["what is your order id?"])],
                                       response_type=list[Message])
    c = cp(pending={"r1": event})
    await store.save(c)
    assert await raw_checkpoints(cosmos), "the checkpoint was silently NOT written (the F5 symptom)"
    back = await store.load(c.checkpoint_id)
    assert "r1" in back.pending_request_info_events
    assert back.pending_request_info_events["r1"].response_type == list[Message]


@emulator
async def test_25b_without_the_allow_listed_type_the_same_checkpoint_is_not_written(cosmos):
    # Shows WHY ALLOWED_CHECKPOINT_TYPES exists: the plain MAF store drops this checkpoint.
    from agent_framework_azure_cosmos import CosmosCheckpointStorage
    client, settings = cosmos
    container = client.get_database_client(settings.cosmos_db).get_container_client(settings.checkpoint_container)
    plain = CosmosCheckpointStorage(container_client=container, database_name=settings.cosmos_db,
                                    container_name=settings.checkpoint_container)
    event = WorkflowEvent.request_info(request_id="r1", source_executor_id="triage",
                                       request_data=[Message("assistant", ["q"])], response_type=list[Message])
    # Measured on core 1.25.0 / cosmos b261112: the plain store RAISES here. The verification note F5 describes the
    # host logging this and carrying on silently, which is the host's handling of the exception, not seen by a
    # direct save() call. Naming the exception and the type keeps this from passing on an unrelated error.
    with pytest.raises(WorkflowCheckpointException, match="blocked for type 'types:GenericAlias'"):
        await plain.save(cp(pending={"r1": event}))
    assert ALLOWED_CHECKPOINT_TYPES == ["types:GenericAlias"]  # widened by exactly one type, as the README says


# ------------------------------------------------------------------ 26
@emulator
async def test_26_the_stored_document_holds_no_raw_user_id(cosmos):
    client, settings = cosmos
    store = scoped_checkpoints(client, scope(user="USER-RAW-ID"), settings)
    state = {"_workflow_run_kwargs": {"client_kwargs": {"additional_function_arguments": {
        "user_id": "USER-RAW-ID", "session_id": "s-1"}}}}
    await store.save(cp(state=state))
    (doc,) = await raw_checkpoints(cosmos)
    assert "USER-RAW-ID" not in repr(doc), "the raw user id reached storage"
    assert "s-1" in repr(doc)  # only user_id is stripped, the rest of that dict is kept


# ------------------------------------------------------------------ 27
@emulator
async def test_27_two_scopes_saving_interleaved_each_see_only_their_own_latest(cosmos):
    client, settings = cosmos
    a, b = scoped_checkpoints(client, scope(user="a"), settings), scoped_checkpoints(client, scope(user="b"), settings)
    last_a = last_b = None
    for i in range(4):
        last_a, last_b = cp(state={"who": "a", "i": i}), cp(state={"who": "b", "i": i})
        await asyncio.gather(a.save(last_a), b.save(last_b))
    assert (await a.get_latest(workflow_name="wf")).state == {"who": "a", "i": 3}
    assert (await b.get_latest(workflow_name="wf")).state == {"who": "b", "i": 3}
    assert len(await a.list_checkpoint_ids(workflow_name="wf")) == 4
    assert len(await b.list_checkpoint_ids(workflow_name="wf")) == 4


# ------------------------------------------------------------------ 28
def hosted(user="u1", session="s1", is_hosted=True) -> FoundryRequestScope:
    return FoundryRequestScope(session_id=session, user_id=user, call_id=None, is_hosted=is_hosted)


@emulator
async def test_28a_the_provider_refuses_no_scope_a_hosted_scope_without_a_user_and_an_empty_tenant(cosmos):
    client, settings = cosmos
    p = CosmosCheckpointStoreProvider(client, tenant_id="t", pepper=PEPPER, settings=settings)
    with pytest.raises(RuntimeError, match="scope"):
        p.get_store_for_scope(scope=None, context_id="ctx", platform_context=None)
    with pytest.raises(RuntimeError, match="user"):
        p.get_store_for_scope(scope=hosted(user=None), context_id="ctx", platform_context=None)
    with pytest.raises(ValueError, match="TENANT_ID"):
        CosmosCheckpointStoreProvider(client, tenant_id="", pepper=PEPPER, settings=settings)


@emulator
async def test_28b_same_inputs_give_the_same_store_and_a_different_user_a_different_one(cosmos):
    client, settings = cosmos
    p = CosmosCheckpointStoreProvider(client, tenant_id="t", pepper=PEPPER, settings=settings)
    one = p.get_store_for_scope(scope=hosted(user="u1"), context_id="ctx", platform_context=None)
    again = p.get_store_for_scope(scope=hosted(user="u1"), context_id="ctx", platform_context=None)
    other_user = p.get_store_for_scope(scope=hosted(user="u2"), context_id="ctx", platform_context=None)
    other_ctx = p.get_store_for_scope(scope=hosted(user="u1"), context_id="ctx2", platform_context=None)
    assert one._prefix == again._prefix
    assert len({one._prefix, other_user._prefix, other_ctx._prefix}) == 3
    # and it really isolates through Cosmos, not just by name
    await one.save(cp(state={"v": 1}))
    assert (await again.get_latest(workflow_name="wf")).state == {"v": 1}
    assert await other_user.get_latest(workflow_name="wf") is None


@emulator
async def test_28d_two_tenants_with_the_same_platform_user_and_context_get_different_stores(cosmos):
    # Without the tenant in the hash, tenant A and tenant B would share one checkpoint partition.
    client, settings = cosmos
    a = CosmosCheckpointStoreProvider(client, tenant_id="tenant-a", pepper=PEPPER, settings=settings)
    b = CosmosCheckpointStoreProvider(client, tenant_id="tenant-b", pepper=PEPPER, settings=settings)
    sa = a.get_store_for_scope(scope=hosted(user="same"), context_id="same-ctx", platform_context=None)
    sb = b.get_store_for_scope(scope=hosted(user="same"), context_id="same-ctx", platform_context=None)
    assert sa._prefix != sb._prefix
    await sa.save(cp(state={"tenant": "a"}))
    assert await sb.get_latest(workflow_name="wf") is None


async def test_23c_the_list_filter_drops_a_foreign_checkpoint_even_if_the_inner_store_returns_one():
    # Not an emulator test: a hand-written inner store that ignores the requested name and returns another
    # scope's checkpoint, to show the ownership filter in list_checkpoints is real and not redundant.
    class LeakyInner:
        def __init__(self, rows): self.rows = rows
        async def list_checkpoints(self, *, workflow_name): return list(self.rows)

    prefix = "c.MINE."
    mine, foreign = cp(name=prefix + "wf"), cp(name="c.THEIRS.wf")
    got = await ScopedCheckpointStorage(LeakyInner([mine, foreign]), prefix).list_checkpoints(workflow_name="wf")
    assert [c.checkpoint_id for c in got] == [mine.checkpoint_id]
    assert [c.workflow_name for c in got] == ["wf"]


@emulator
async def test_28c_a_different_pepper_means_a_different_prefix_for_the_same_user(cosmos):
    client, settings = cosmos
    p1 = CosmosCheckpointStoreProvider(client, tenant_id="t", pepper="a" * 40, settings=settings)
    p2 = CosmosCheckpointStoreProvider(client, tenant_id="t", pepper="b" * 40, settings=settings)
    s1 = p1.get_store_for_scope(scope=hosted(), context_id="ctx", platform_context=None)
    s2 = p2.get_store_for_scope(scope=hosted(), context_id="ctx", platform_context=None)
    assert s1._prefix != s2._prefix


# ================================================================== group E: the host's restart integrity check (3.2 finding)
# On a restart the hosting layer re-reads the stored checkpoint and compares a hash of it with the hash it recorded at the
# pause. It asks the storage for `load_with_hash`; without one it re-hashes a decoded object, and that is NOT stable for
# message-bearing state (measured). These tests drive the host's own loader (`_CheckpointWrites.load_persisted`), the exact
# call it makes, so a pass means the host would accept the checkpoint, not only that our method exists.
import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from azure.cosmos.aio import CosmosClient  # noqa: E402

from setup_cosmos import EMULATOR_ENDPOINT, EMULATOR_KEY  # noqa: E402

from agent_framework_foundry_hosting._workflow_state import _CheckpointWrites  # noqa: E402


def host_view(store) -> _CheckpointWrites:
    """The host's wrapper around a store. `run` is only used by save/load, never by load_persisted."""
    return _CheckpointWrites(store, SimpleNamespace())


def handoff_like_state() -> dict:
    """What a real handoff pause holds: Message objects, a tuple and the host-injected raw user id (stripped on save)."""
    return {"history": [Message("user", ["I was charged twice"]), Message("assistant", ["Handing you to billing"])],
            "pair": (1, 2),
            "_workflow_run_kwargs": {"client_kwargs": {"additional_function_arguments": {"user_id": "alice", "session_id": "s"}}}}


@emulator
async def test_e1_load_with_hash_returns_the_unwrapped_checkpoint_and_a_sha256_hex(cosmos):
    client, settings = cosmos
    store = scoped_checkpoints(client, scope(), settings)
    saved = cp(state={"n": 1})
    await store.save(saved)
    loaded, digest = await store.load_with_hash(saved.checkpoint_id)
    assert loaded.checkpoint_id == saved.checkpoint_id and loaded.workflow_name == "wf" and loaded.state == {"n": 1}
    assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")


@emulator
async def test_e2_the_hash_is_the_same_on_every_read_and_from_a_fresh_client(cosmos):
    client, settings = cosmos
    saved = cp(state={"n": 1})
    await scoped_checkpoints(client, scope(), settings).save(saved)
    first = (await scoped_checkpoints(client, scope(), settings).load_with_hash(saved.checkpoint_id))[1]
    again = (await scoped_checkpoints(client, scope(), settings).load_with_hash(saved.checkpoint_id))[1]
    async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as fresh:        # a "new process"
        other = (await scoped_checkpoints(fresh, scope(), settings).load_with_hash(saved.checkpoint_id))[1]
    assert first == again == other


@emulator
async def test_e3_a_change_that_only_touches_cosmos_system_fields_does_not_change_the_hash(cosmos):
    client, settings = cosmos
    store = scoped_checkpoints(client, scope(), settings)
    saved = cp(state={"n": 1})
    await store.save(saved)
    before = (await store.load_with_hash(saved.checkpoint_id))[1]
    await store.save(saved)                      # an upsert of identical content rewrites _etag and _ts
    docs = await raw_checkpoints(cosmos)
    assert len(docs) == 1 and docs[0]["_ts"], "the re-save did not happen: this test would prove nothing"
    assert (await store.load_with_hash(saved.checkpoint_id))[1] == before


@emulator
async def test_e4_changing_one_character_of_the_stored_state_changes_the_hash(cosmos):
    client, settings = cosmos
    store = scoped_checkpoints(client, scope(), settings)
    saved = cp(state={"note": "approve order 8812"})
    await store.save(saved)
    before = (await store.load_with_hash(saved.checkpoint_id))[1]
    # Tamper with the stored document directly, as someone with write access to the container could.
    c = client.get_database_client(settings.cosmos_db).get_container_client(settings.checkpoint_container)
    doc = (await raw_checkpoints(cosmos))[0]
    text = json.dumps(doc)
    assert "8812" in text, "the stored document does not hold the note where the test expects: it would tamper with nothing"
    await c.upsert_item(json.loads(text.replace("8812", "8813")))
    assert (await store.load_with_hash(saved.checkpoint_id))[1] != before


@emulator
async def test_e5_message_bearing_state_has_the_same_hash_at_the_pause_and_after_a_restart(cosmos):
    """The case that fails today: the host's fallback re-hashes a decoded object, and Message state does not re-encode alike."""
    client, settings = cosmos
    saved = cp(state=handoff_like_state())
    store = scoped_checkpoints(client, scope(), settings)
    await store.save(saved)
    at_pause = (await host_view(store).load_persisted(saved.checkpoint_id))[1]      # what the host records at turn 1
    async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as fresh:   # the new process after kill -9
        after_restart = (await host_view(scoped_checkpoints(fresh, scope(), settings)).load_persisted(saved.checkpoint_id))[1]
    assert at_pause == after_restart


@emulator
async def test_e6_the_raw_user_id_is_still_not_stored_and_the_hash_still_matches_after_reload(cosmos):
    client, settings = cosmos
    saved = cp(state=handoff_like_state())
    store = scoped_checkpoints(client, scope(), settings)
    await store.save(saved)
    assert "alice" not in str(await raw_checkpoints(cosmos)), "the raw user id reached Cosmos"
    first = (await host_view(store).load_persisted(saved.checkpoint_id))[1]
    second = (await host_view(scoped_checkpoints(client, scope(), settings)).load_persisted(saved.checkpoint_id))[1]
    assert first == second


@emulator
async def test_e7_an_unknown_checkpoint_id_is_not_found(cosmos):
    client, settings = cosmos
    with pytest.raises(WorkflowCheckpointException, match="No checkpoint found"):
        await scoped_checkpoints(client, scope(), settings).load_with_hash("no-such-id")


@emulator
async def test_e8_another_scope_gets_the_same_not_found_and_no_hash(cosmos):
    client, settings = cosmos
    secret = cp(state={"secret": "alice-only"})
    await scoped_checkpoints(client, scope(user="alice"), settings).save(secret)
    theirs = scoped_checkpoints(client, scope(user="mallory"), settings)
    with pytest.raises(WorkflowCheckpointException) as missing:
        await theirs.load_with_hash("no-such-id")
    with pytest.raises(WorkflowCheckpointException) as foreign:
        await theirs.load_with_hash(secret.checkpoint_id)
    assert str(foreign.value).replace(secret.checkpoint_id, "ID") == str(missing.value).replace("no-such-id", "ID")
