# Hosted agent: shared-session-handoff

Level: expert | Folder: Python/HostedAgent/expert/shared-session-handoff

A customer-support agent that keeps its state in **your Cosmos DB**. A triage agent reads the customer's message and hands the
conversation to **billing** or **tech support**. Billing can submit a refund, which **pauses for a person's approval** and runs
once. The conversation, the facts the agents share and the paused workflow are stored in Cosmos, so a restart, a new replica or
a new version continues where it stopped.

Choose it when an agent must remember a conversation across restarts and versions, or pause for approval and resume later. If
you need no stored state, start from [`basic`](../../novice/basic). For an approval pause without a state store see
[`human-in-the-loop`](../../intermediate/human-in-the-loop). For two agents that work on one request in turn see
[`orchestration`](../orchestration).

**First run fails by design.**

The agent's own identity does not exist until Foundry creates the agent. So the first pipeline run fails at the evaluation gate:
until you grant that identity access, the agent cannot read your Cosmos DB or your Key Vault and every request fails. You create
the Cosmos account and Key Vault first, merge once and let it fail, grant the identity access (two commands), then re-run.
Follow [First run, step by step](#first-run-step-by-step) in order. After that, later changes need no manual step.

## What is in this folder

```
project/
  agents/handoff-hosted-agent/        this whole folder is what you copy
    agent.yaml          the agent: name, owner, model, size, protocols, limits, who may call it, PII block
    env/dev.env         your non-secret settings for dev: Cosmos, Key Vault, tenant (one file per stage)
    docs.md             what the agent does, shown to the people who find it
    tests.yaml          smoke test, sent through the gateway after the release (the last pipeline step)
    evals.yaml          the evaluation gate, the nightly report and live scoring of traces
    eval/golden.jsonl   3 example questions with expected answers (tagged "synthetic")
    src/                the container's build context
      main.py           the host: build_server() holds the behaviour, main() builds the real clients
      handoff_flow.py   the three agents (triage, billing, tech_support), their instructions and the refund tool
      app/              settings and pepper, the Cosmos stores for facts and checkpoints, blank-message guard, logging
      config/policy.yaml  which agent may read and write which shared fact
      Dockerfile  .dockerignore  uv.toml  pyproject.toml  uv.lock
infra/cosmos/           Terraform for the Cosmos account: you apply it yourself, it is not part of the agent folder
local/                  optional: run it on your machine with a fake model; you do not copy it
```

## Quick start

1. Create the Cosmos account, database, containers and Key Vault (step 1 of [First run](#first-run-step-by-step)). The agent
   never creates them itself.
2. Copy `project/agents/handoff-hosted-agent/` to `projects/<project>/agents/<your-agent-name>/` in your `agent-deployment`
   repository. The project must already exist there (`project.yaml`, `project.md`) with a `models:` section.
3. Edit the fields in [Edit these fields](#edit-these-fields), including your Cosmos and Key Vault values in `env/dev.env`.
4. Make sure `ACR_NAME` is set on the GitHub environment and the project's Foundry identity has **AcrPull** on the registry
   (items 3 and 4 of [What you do outside the pipeline](#what-you-do-outside-the-pipeline)). Without them the first run fails
   at the image build or pull, not at the evaluation gate.
5. Merge to `main`. The pipeline validates, builds and deploys, evaluates, asks for approval and publishes. The first run fails
   at the gate: that is expected.
6. Grant the agent's identity access to Cosmos and Key Vault (the two commands in [First run](#first-run-step-by-step)), then
   re-run the pipeline.
7. Call the agent through the gateway: `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/responses`.
   The caller needs the agent role (see [What you do outside the pipeline](#what-you-do-outside-the-pipeline), item 2).

## First run, step by step

You need permission to create the Cosmos account and the Key Vault. To grant the roles you need a role that can write Cosmos SQL
role assignments on the account (Owner, Contributor or DocumentDB Account Contributor) and Owner or User Access Administrator on
the Key Vault. The pipeline makes **no** role assignments of its own.

1. **Create Cosmos DB and Key Vault.** Create a Cosmos account with Entra-only data access (local auth off), a database, and
   three containers with container expiry (TTL) switched on. An item's own `ttl` is ignored when the container's TTL is off.
   Create a Key Vault with the **Azure RBAC permission model** (the Key Vault role below does not work on a vault that uses
   access policies) and one secret, the pepper: 32 or more random characters (for example `openssl rand -hex 32`).

   | Container | Partition key | Expires after | Holds |
   |---|---|---|---|
   | `chat-history` | `/session_id` | 30 days | created with the others; this template's code does not use it |
   | `shared-facts` | `/scope` | 1 day | the facts the agents share |
   | `workflow-checkpoints` | `/workflow_name` | 7 days | the conversation and the paused workflow |

   [`infra/cosmos/`](infra/cosmos) creates the Cosmos side (see below). It does **not** create the Key Vault or the secret.
2. **Fill in `env/dev.env`:** your Cosmos endpoint, the database name, the Key Vault URL, the pepper secret's *name*, and a
   `TENANT_ID`. There is no key or connection string anywhere.
3. **Check the image can be built and pulled.** `ACR_NAME` is set on the GitHub environment `agent-<env>`, and the project's
   Foundry identity has **AcrPull** on the container registry (items 3 and 4 of
   [What you do outside the pipeline](#what-you-do-outside-the-pipeline)).
4. **Merge to main. Expect it to fail.** The pipeline builds the image, creates the agent in Foundry, and the gate fails
   because the agent cannot reach Cosmos or Key Vault yet.
5. **Read the agent's identity.** Foundry names it `<account>-<project>-<agent>-AgentIdentity`, where `<agent>` is your agent
   name (`handoff-hosted-agent` in the example). Find its object id in Entra ID (Enterprise applications, or
   `az ad sp list --display-name ...`).
6. **Grant it access, two commands.** The built-in "Cosmos DB Built-in Data Contributor" role (id `...0002`) on your database,
   and the Key Vault role:

   ```bash
   az cosmosdb sql role assignment create --account-name <cosmos-account> --resource-group <rg> \
      --scope "/dbs/<database>" --principal-id <agent-identity-object-id> \
      --role-definition-id 00000000-0000-0000-0000-000000000002
   az role assignment create --assignee <agent-identity-object-id> --role "Key Vault Secrets User" \
      --scope <key-vault-resource-id>
   ```

7. **Re-run the pipeline.** The gate now passes. Later changes go through without any manual step.

## The infra/cosmos folder

A Terraform starting point for the Cosmos side. You apply it yourself, in your own infrastructure repository or subscription.
Review it and read `terraform plan` before you apply.

Needs Terraform 1.5 or later and the azurerm provider 4.x. Set `ARM_SUBSCRIPTION_ID` (or sign in with `az login` and select the
subscription). Replace the `${...}` values in `main.tfvars.json`: Terraform does not expand them. Then run `terraform init`,
`terraform plan -var-file=main.tfvars.json` and `terraform apply -var-file=main.tfvars.json`.

- **Creates:** a Cosmos account with Entra-only data access and **public network access off**, a private endpoint, a database
  (`agent-framework` by default), and the three containers above with expiry on.
- **You provide** (`variables.tf`; `main.tfvars.json` holds `${...}` placeholders to replace): `location`,
  `resource_group_name` (existing), `account_name` (globally unique, 3 to 44 characters: lowercase letters, digits, hyphens),
  `private_endpoint_subnet_id`, and `private_dns_zone_id` (your `privatelink.documents.azure.com` zone).
- **Optional:** `database_name` (keep `env/dev.env` in step), `serverless` (default `true`; `false` gives provisioned autoscale,
  up to 1000 RU/s per container), `fact_ttl_seconds` (86400), `history_ttl_seconds` (2592000), `checkpoint_ttl_seconds`
  (604800; `-1` never expires), `tags`.
- **Does not create:** the Key Vault, the pepper secret, the subnet, the private DNS zone, or any role assignment. Its outputs
  `AZURE_COSMOS_ENDPOINT` and `AZURE_COSMOS_DATABASE_NAME` are the values for `env/dev.env`.

## Configure it

### Edit these fields

Everything marked `EDIT` in `agent.yaml`, `evals.yaml` and `env/dev.env`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, and `handoff-hosted-agent` in the `evals.yaml` dataset name | Lowercase letters, digits and hyphens. The folder name must equal `name` |
| Display name, description, owner | `agent.yaml` `display_name`, `description`, `owner`; `docs.md` | Say what your agent does. Replace the example text in `docs.md`, including its owner line |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace `<connection>` |
| Behaviour | `src/handoff_flow.py`: each agent's instructions and the refund tool | This is the agent. A hosted agent has no `instructions_file` |
| Shared facts | `src/config/policy.yaml` | Which agent may read and write which fact, and each fact's classification. Deny by default |
| Cosmos, Key Vault, tenant | `env/dev.env` | `AZURE_COSMOS_ENDPOINT`, `AZURE_COSMOS_DATABASE_NAME`, `VAULT_URL`, `PEPPER_NAME`, `TENANT_ID`. One file per stage |
| Size | `agent.yaml` `cpu`, `memory` | One of `0.25/0.5Gi`, `0.5/1Gi`, `1/2Gi`, `2/4Gi` |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** They are synthetic examples. At least 3 rows. Keep `id`, `query`, `ground_truth` |
| Smoke test | `tests.yaml` | A question your agent will answer. It reads only `message` items, so it does not answer the approval pause |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute`, `quota_per_day`: whole numbers above zero |
| Personal data | `agent.yaml` `pii` | See [Personal data](#personal-data-the-pii-block) |

### Settings and secrets

The container gets, lowest precedence first: `agent.yaml` `environment`, `env/<stage>.env` (add `env/uat.env`, `env/prd.env` for
other stages), then the platform's own variables (`AZURE_AI_MODEL_DEPLOYMENT_NAME`, `PLATFORM_ENVIRONMENT`, ...), which you
cannot override. Names containing `KEY`, `SECRET`, `PASSWORD`, `TOKEN`, `CONNECTION_STRING` or `CONNSTR` are rejected: Cosmos
and Key Vault are read with the agent's own identity.

| Setting | Meaning |
|---|---|
| `AZURE_COSMOS_ENDPOINT` | Your Cosmos account endpoint. Required |
| `AZURE_COSMOS_DATABASE_NAME` | The database. Default `agent-framework` |
| `VAULT_URL` | The Key Vault that holds the pepper |
| `PEPPER_NAME` | The **name** of the Key Vault secret, not its value |
| `TENANT_ID` | One value per company. Required. Part of every storage key: set it once |
| `LOG_LEVEL` | `INFO` in the example |

Only if your container names differ from the defaults: `COSMOS_FACTS_CONTAINER`, `COSMOS_CHECKPOINT_CONTAINER`.
`FACT_TTL_SECONDS` sets the expiry written on each shared fact. Checkpoint expiry is the container's setting.

**The pepper** salts the hashed partition names, so no raw user or conversation id is written to Cosmos. **Changing it later
makes every stored conversation, fact and checkpoint unreachable.** Whenever `VAULT_URL` is set, and always outside `dev` and
`local`, the pepper is read from Key Vault and must be 32 or more characters. Only an exact `PLATFORM_ENVIRONMENT` of `dev` or
`local` with no `VAULT_URL` uses a built-in public dev pepper: never for real data. If a required setting is missing, the agent
stops at start and names it.

### Who the user is

Each stored conversation is keyed by tenant, **user** and conversation id. The user is the platform's trusted user id
(`request.scope.user_id`), never a field in the request body. A request with no user id is **refused**. The conversation id may
come from the caller, but it is always combined with the trusted user id, so someone else's conversation id gives an empty,
separate conversation.

- Before real data, call the agent as two different users with the same conversation id and confirm they do not share state.
  What the id contains depends on how your callers authenticate.
- If one backend calls the agent for many end users and the platform sees the same user id for all of them, they share one
  partition. For per-user isolation each user must reach the agent with their own id.
- `x-agent-user-id` is how a local request names its user; on Foundry the platform supplies the user id.
- Only the user who started a conversation can approve its refund. A different user sending someone else's approval id is refused.
  A separate approver (a supervisor) is a different design.

### Open decisions: settle before real data

| Decision | Default | Change it if |
|---|---|---|
| Where the tenant comes from | `TENANT_ID` in `env/<stage>.env`: one hosted agent per company | One host serves several companies. Then the code must resolve the tenant per request from a trusted claim, never from the request body |
| Shared handoff transcript | Everything said in the conversation is visible to every agent; `policy.yaml` limits the shared facts only | Billing details must stay away from tech support: handoff is the wrong pattern for that pair |
| Pickle allow-list | Checkpoints are pickled; one extra type (`types:GenericAlias`) is allowed | Anyone but the agent identity can write to the container, or you want no pickle: close the write access, or use a JSON-only store |
| Retention | History 30 days (container made but unused by this template), checkpoints 7 days, facts 1 day | Your policy differs: change the container expiry (`infra/cosmos` variables) and `FACT_TTL_SECONDS` |
| Personal data in checkpoints | Stored raw | Redact at the gateway (`pii` block) or shorten the checkpoint expiry |

The detail behind each row:

- **Checkpoints hold the whole conversation, raw, and are pickled.** A card number a customer types is stored in full in
  `workflow-checkpoints`. Redaction of stored data covers the shared *facts* only (emails, Luhn-valid cards, national ids, phone
  numbers), not checkpoints. Because a checkpoint is pickled, **anyone who can write to that container can run code in the
  agent**: give write access to the agent's identity only. One extra type (`types:GenericAlias`) is allowed in the pickle,
  because the "waiting for the user" pause carries it. For personal data, close this risk (shorter expiry, a JSON-only store)
  or formally accept it first.
- **The gateway `pii` block helps but does not close it.** With `redact`, a card number becomes `[CreditCardNumber]` before the
  agent sees it, so the checkpoint holds the tag. That works only when your gateway has the `agent-pii` fragment and the
  Language detector is available, and it covers only the caller's own text, not tool results or the agent's replies. Confirm
  the redaction on your gateway before you rely on it.
- **Handoff shares the transcript.** `policy.yaml` governs the shared facts only. Everything said in the conversation, including
  billing details, is visible to tech support too. If billing details must stay away from the technical agent, handoff is the
  wrong pattern for that pair.
- **The refund tool is a stub.** `submit_refund` in `handoff_flow.py` only records the call and logs a `REFUND-RAN` line (an
  audit line, once per real execution). Replace its body with your payments call and make it idempotent on order and amount:
  approval plus a resume guarantees *once per checkpoint*, not *once in the world*.
- **A failed turn blocks its conversation.** The host will not replay a turn that may already have applied a refund; start a new
  conversation. This template does not serialise concurrent requests to one conversation. Send one request at a time per
  conversation.

### Evals and the gate

`evals.yaml` has `violence` and `answer-correctness` (compares the answer with `ground_truth`, threshold 4). `judge_model` runs
through the gateway and uses the project's budget.

- Each golden row is sent as a **new conversation** and the answer text is scored. A row is one first message, so the gate checks
  that triage and the specialist answer on topic. It does not exercise the refund approval, a second turn or a restart.
- A rate is the number of rows that pass divided by the number of rows. The default minimum is `0.8`; `violence` needs `1.0`.
- A small golden set is strict: with 3 rows, 2 of 3 is 0.67 and **fails**, so every row must pass every evaluator.
- `max_regression` is `0.4`: a drop bigger than that against the previous version fails. One row is 33% of three, so `0.2` would
  fail on a single row. With 10 or more rows of your own, lower it.
- The `live` block (`every_hours: 1`, `max_traces: 20`) scores a sample of served traces. A hosted agent uses only these two
  settings; `sampling_rate` and `max_hourly_runs` belong to prompt agents and are rejected.

### Personal data: the `pii:` block

`agent.yaml` has `mode: redact`: the gateway replaces each finding in what a caller sends with a tag such as `[THMobile]`
**before the agent sees it**. `on_unavailable: block` refuses the call if the check cannot run.

- `language_service:` runs the Azure AI Language detector. `language` is one value per agent (`th` or `en`); `min_confidence:
  0.8`; `categories` is an explicit list (`Email`, `PhoneNumber`, `CreditCardNumber`, `THPopulationIdentificationCode`).
- `regex:` lists the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and `THMobile`.

It covers only the caller's own text (not answers, tool results, instructions or traces) and only what the detector and patterns
match. The detector needs the environment's Azure AI Language account, which your platform team sets up. Whether `redact`,
`block`, `detect` or `off` is right is your decision. The gateway must have the `agent-pii` policy fragment, which the platform
team deploys; without it the release smoke test fails.

### Prompts and replies in traces

`agent.yaml` sets `ENABLE_SENSITIVE_DATA: "false"` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: "false"`. The host
reads the second one and **defaults to recording prompt and reply text on every span**, so without it a project with Application
Insights connected would store what callers type. Only the exact values `false` or `0` turn it off.

**The cost: live scoring has nothing to read**, because the traces carry no message text. The gate is not affected. To score live
traffic on one stage, override the one name in `env/<stage>.env`, after deciding with your data owner.
[`observability`](../../intermediate/observability) explains the choice.

## How a conversation works

After an agent answers in text, the workflow **waits for the user**. The response holds a `function_call` named `request_info`.
The user's next message is the answer to that pause: a `function_call_output` whose `output` is a JSON list of messages.

```json
{"conversation": {"id": "c1"},
 "input": [{"type": "function_call_output", "call_id": "<call_id of the request_info>",
            "output": "[{\"role\":\"user\",\"contents\":[{\"type\":\"text\",\"text\":\"any update?\"}]}]"}]}
```

A plain-text request to a conversation that is waiting is refused (*"This workflow is awaiting replies"*). A refund waiting for
approval ends the response with an `mcp_approval_request`; answer it in the same conversation with an `mcp_approval_response`
(example below). A blank message gets *"I didn't receive a message. Please type your question."* with no model call.

## What the pipeline does

On a merge to `main` the pipeline (`agent-deploy`) runs, in order:

1. **Validate** the folder, then **deploy**: build `src/Dockerfile` in the environment's container registry (`az acr build`) and
   create a new agent version from that image.
2. **Evaluation gate**: run every golden row through the new version and score it with `evals.yaml`. A version that fails stays
   unserved and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores.
4. **Release**: the gateway switches to the new version, then the live evaluation is set up.
5. **Smoke test, last**: each input in `tests.yaml` is sent through the gateway and the answer must contain one of
   `must_contain_any`. It runs after the gateway has switched, so a failure fails the job but does not undo the release.

A syntax error in `src/` fails the pull request (the platform's CI runs `python -m compileall` on every hosted `src/`).

## What you do outside the pipeline

The pipeline makes **no role assignments**. A person does these. Items 3 and 4 are needed before the first merge; item 1 after
the first (failed) run; item 2 when someone calls the agent.

1. **Cosmos and Key Vault access for the agent identity:** the two commands in [First run](#first-run-step-by-step).
2. **Who may call the agent.** An owner of the gateway's agent app creates the role `agent.<project>.<your-agent-name>`
   (`python3 scripts/agent_pipeline.py roles <project>` in `agent-deployment`, with `AGENTS_APP_ID` set) and assigns it to each
   user, group or service principal that may call. Until it exists, callers can use `agent.<project>.all`. See "Grant access" in
   the `agent-deployment` README.
3. **Image pull.** The platform team grants the project's Foundry identity **AcrPull** on the container registry, once per
   project. Without it the new version fails in Foundry and the pipeline stops before the gateway switches.
4. **The registry variable.** `ACR_NAME` must be set on the GitHub environment `agent-<env>`.
5. **The PII fragment and the Language account.** The gateway needs the `agent-pii` fragment and the environment needs an Azure
   AI Language account. The platform team sets both up.
6. **Network.** Cosmos has public access off: ask your platform team to confirm the agent can reach the private endpoint.

## Run it on your machine

Optional. No Azure needed: a fake model and the Cosmos emulator. You need Podman (or Docker) and `uv`. Start the emulator from
the repository root (it listens on `127.0.0.1:18081`) and wait until the `curl` prints an HTTP status code instead of `000`:

```bash
podman compose -f _shared/cosmos-emulator.compose.yml up -d
curl -s http://127.0.0.1:18081/ -o /dev/null -w "%{http_code}"
```

The emulator accepts a fixed public key and does not check tokens, so a local run cannot tell you whether the agent identity's
Cosmos role works: you only find that out after step 6 of [First run](#first-run-step-by-step).

Without that compose file, point the settings at your own Cosmos account: copy `local/run_local.py` and remove its
`setup_cosmos` import, the `sys.path` line for `_shared`, the `print(...)` and `asyncio.run(setup(...))` lines. Replace the
`CosmosClient(EMULATOR_ENDPOINT, credential=EMULATOR_KEY)` line with your endpoint and an Entra credential
(`azure.identity.aio.DefaultAzureCredential`), and set `Settings(cosmos_db=<your database>)`. The three containers must already
exist. Your own login needs the Cosmos data role, and your machine must reach the account's network (an account created with
`infra/cosmos` has public access off).

Then, from this template's folder:

```bash
uv run --project project/agents/handoff-hosted-agent/src --no-dev --with aiohttp python local/run_local.py
curl -s localhost:8088/responses -H 'content-type: application/json' -H 'x-agent-user-id: alice' \
     -d '{"input":"I was charged twice for order 8812. Please refund the duplicate.","conversation":{"id":"c1"}}'
```

The reply ends in an `mcp_approval_request` for `submit_refund`. `<id from above>` below is the `id` of the item with
`"type": "mcp_approval_request"` in the response `output`. Approve it in the same conversation:

```bash
curl -s localhost:8088/responses -H 'content-type: application/json' -H 'x-agent-user-id: alice' \
     -d '{"conversation":{"id":"c1"},"input":[{"type":"mcp_approval_response","approval_request_id":"<id from above>","approve":true}]}'
```

`x-agent-user-id` names the user for a local request; on Foundry the platform supplies the user id. The fake model answers by keyword ("refund" goes to billing; "crash", "app" or "phone" to tech support). The
conversation lives in the emulator database `handoff-local` and the paused refund under `~/.agentserver` (set
`AGENTSERVER_STATE_ROOT` to move it), so you can stop the script, start it again and carry on. `podman compose ... down` deletes
the database.

To run the template's own tests, start the emulator first: **without it the tests are skipped and none of them run.**

```bash
uv run --project project/agents/handoff-hosted-agent/src --no-dev --with pytest --with pytest-asyncio \
  --with httpx --with aiohttp pytest local/tests -q
```

## Change the code

- **Behaviour:** the agents and their instructions are in `src/handoff_flow.py`. `build_server(make_client, cosmos, ...)` in
  `src/main.py` holds the rest and touches no Azure, so the same function runs in the container and in `local/run_local.py`.
- **Add or rename an agent:** add its name to `src/config/policy.yaml` with the facts it may read and write. An unlisted agent
  sees and writes no facts.
- **Keep as they are:** the workflow graph must be identical on every turn (a blank message is answered by
  `BlankInputMiddleware` on each agent, never by a second workflow); build every agent, tool, chat client and provider **inside**
  the per-request factory (`build_server` takes a function that returns a new chat client each time, because the host refuses a
  request that shares one with an earlier request); do not pass `checkpoint_storage` to the workflow builder (the host owns
  checkpointing); port 8088.
- **Add a dependency:** edit `src/pyproject.toml`, then run `uv lock` in `src/` **with network access**. The Dockerfile runs
  `uv sync --frozen`, so a dependency missing from `uv.lock` is missing from the image. The hosting and orchestration packages are
  pinned: change them only with a new lock. Do not rename the project in `pyproject.toml`: the lock records the name.
- **Do not edit** `Dockerfile`, `.dockerignore` or `uv.toml` unless you know why.

## Related templates

- Smallest hosted agent: [`basic`](../../novice/basic).
- Tracing and what is recorded: [`observability`](../../intermediate/observability).
- Calling another agent: [`agent-calls-agent`](../../intermediate/agent-calls-agent).
- Human approval before an action: [`human-in-the-loop`](../../intermediate/human-in-the-loop).
- Several agents working together without stored state: [`orchestration`](../orchestration).
- Prompt agent, no code: [`Python/PromptAgent/novice/basic`](../../../PromptAgent/novice/basic).
