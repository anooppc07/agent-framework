"""Fixtures for the emulator tests (groups C, D, E of Task 3.1).

These need the REAL Cosmos emulator (cosmos-emulator.compose.yml, host port 18081). There is no mock of it.
When it is not running the tests SKIP with a message that says so, so a missing emulator is visible and a
test can never pass by silently not running.

Each test gets its own database (random name), created with the emulator's public key exactly as
setup_cosmos.py does, and dropped afterwards. Tests therefore never see each other's data.
"""
from __future__ import annotations

import socket
import sys
import uuid
from pathlib import Path

import pytest
import pytest_asyncio

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # _shared/, for setup_cosmos

from azure.cosmos.aio import CosmosClient  # noqa: E402

from app.settings import Settings  # noqa: E402
from setup_cosmos import EMULATOR_ENDPOINT, EMULATOR_KEY, setup  # noqa: E402

PEPPER = "t" * 40


def _emulator_up() -> bool:
    host, port = EMULATOR_ENDPOINT.removeprefix("http://").split(":")
    try:
        with socket.create_connection((host, int(port)), timeout=2):
            return True
    except OSError:
        return False


def pytest_collection_modifyitems(config, items):
    if _emulator_up():
        return
    skip = pytest.mark.skip(
        reason=f"Cosmos emulator is NOT running at {EMULATOR_ENDPOINT}: start it with "
               "`podman compose -f _shared/cosmos-emulator.compose.yml up -d`. "
               "These tests were SKIPPED, not passed.")
    for item in items:
        if "emulator" in item.keywords:
            item.add_marker(skip)


def pytest_configure(config):
    config.addinivalue_line("markers", "emulator: needs the real Cosmos emulator (skips with a reason if it is down)")


@pytest_asyncio.fixture
async def cosmos():
    """(client, settings) for a fresh, empty database. Dropped at the end of the test."""
    db_name = f"t-{uuid.uuid4().hex[:12]}"
    await setup(database=db_name)
    settings = Settings(cosmos_db=db_name)
    async with CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY) as client:
        try:
            yield client, settings
        finally:
            await client.delete_database(db_name)
