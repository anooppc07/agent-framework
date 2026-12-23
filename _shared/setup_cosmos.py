"""Create the database and three containers in the LOCAL Cosmos emulator.

Stands in for Terraform (templates/hosted-agent/shared-session/infra/cosmos/main.tf), which is what creates
them for real. The app itself never creates anything: with Entra-only data-plane auth a create call is
refused, so production code only ever binds to containers that already exist.

    uv run --no-project --with azure-cosmos --with aiohttp python -I _shared/setup_cosmos.py

Safe to run twice: existing databases and containers are left as they are.
The key below is the emulator's public, fixed key. It is not a secret and must never go in env/.
"""
from __future__ import annotations

import asyncio
import os

from azure.cosmos import PartitionKey
from azure.cosmos.aio import CosmosClient

EMULATOR_ENDPOINT = "http://127.0.0.1:18081"  # host port from cosmos-emulator.compose.yml
EMULATOR_KEY = "C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw=="

# Same names and defaults as the shared-session settings; same shape as infra/cosmos/main.tf.
# (A second copy on purpose: Terraform has its own, and this file stands in for Terraform.)
CONTAINERS = {
    os.environ.get("COSMOS_HISTORY_CONTAINER", "chat-history"):
        ("/session_id", int(os.environ.get("HISTORY_TTL_SECONDS", "2592000"))),
    os.environ.get("COSMOS_FACTS_CONTAINER", "shared-facts"):
        ("/scope", int(os.environ.get("FACT_TTL_SECONDS", "86400"))),
    os.environ.get("COSMOS_CHECKPOINT_CONTAINER", "workflow-checkpoints"):
        ("/workflow_name", int(os.environ.get("CHECKPOINT_TTL_SECONDS", "604800"))),
}


async def setup(endpoint: str = EMULATOR_ENDPOINT, key: str = EMULATOR_KEY,
                database: str | None = None) -> dict[str, dict]:
    """Create what is missing and return what the emulator reports for each container."""
    database = database or os.environ.get("AZURE_COSMOS_DATABASE_NAME", "agent-framework")
    report: dict[str, dict] = {}
    async with CosmosClient(endpoint, credential=key) as client:
        db = await client.create_database_if_not_exists(database)
        for name, (pk_path, ttl) in CONTAINERS.items():
            container = await db.create_container_if_not_exists(
                id=name, partition_key=PartitionKey(path=pk_path), default_ttl=ttl)
            props = await container.read()  # what is really there, not what we asked for
            report[name] = {"partition_key": props["partitionKey"]["paths"],
                            "default_ttl": props.get("defaultTtl")}
    return report


if __name__ == "__main__":
    for container, info in asyncio.run(setup()).items():
        print(f"{container}: partition_key={info['partition_key']} default_ttl={info['default_ttl']}")
