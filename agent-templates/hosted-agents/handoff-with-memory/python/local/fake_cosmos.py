"""A small in-memory stand-in for the Cosmos client, for local runs and tests. It knows only the queries this template uses."""
import copy
import re

from azure.cosmos.exceptions import CosmosResourceNotFoundError

PARTITION = {"chat-history": "session_id", "shared-facts": "scope", "workflow-checkpoints": "workflow_name"}


class FakeContainer:
    def __init__(self, name):
        self._pk, self._docs = PARTITION[name], {}

    async def upsert_item(self, body, **_):
        doc = {**copy.deepcopy(body), "_etag": "x", "_ts": len(self._docs)}
        self._docs[(doc[self._pk], doc["id"])] = doc
        return doc

    async def delete_item(self, item, partition_key, **_):
        if self._docs.pop((partition_key, item), None) is None:
            raise CosmosResourceNotFoundError(status_code=404, message="not found")

    async def query_items(self, query, parameters=(), partition_key=None, **_):
        values = {p["name"]: p["value"] for p in parameters}
        docs = [d for (pk, _), d in self._docs.items() if partition_key is None or pk == partition_key]
        if equals := re.search(r"WHERE c\.(\w+) = (@\w+)", query):
            docs = [d for d in docs if d.get(equals[1]) == values[equals[2]]]
        elif "ARRAY_CONTAINS(@keys" in query:
            docs = [d for d in docs if d["key"] in values["@keys"]]
        elif "WHERE" in query:
            raise NotImplementedError(query)
        if order := re.search(r"ORDER BY c\.(\w+) (ASC|DESC)", query):
            docs = sorted(docs, key=lambda d: d[order[1]], reverse=order[2] == "DESC")
        if "TOP 1" in query:
            docs = docs[:1]
        for doc in docs:
            yield copy.deepcopy(doc)


class FakeCosmosClient:
    def __init__(self):
        self._containers = {name: FakeContainer(name) for name in PARTITION}

    def get_database_client(self, _name):
        return self

    def get_container_client(self, name):
        return self._containers[name]
