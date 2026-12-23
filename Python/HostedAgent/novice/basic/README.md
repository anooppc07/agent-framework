# Hosted agent: basic

Level: novice | Folder: Python/HostedAgent/novice/basic

The smallest hosted agent the platform can deploy: your own Python code (Microsoft Agent Framework) in a container,
answering short questions. You copy the agent folder, change a few fields, and merge. The `agent-deployment` pipeline
builds the image, evaluates the agent, asks for approval and publishes it behind the AI Gateway.

Choose a prompt agent ([`Python/PromptAgent/novice/basic`](../../../PromptAgent/novice/basic)) when instructions and a model
are enough. Choose a hosted agent when you need your own code: your own tools, calls to your own systems, or logic
around the model. For tracing choices see [`observability`](../../intermediate/observability). To call other agents see
[`agent-calls-agent`](../../intermediate/agent-calls-agent). For a human approval step see
[`human-in-the-loop`](../../intermediate/human-in-the-loop).

## What is in this folder

```
project/
  agents/basic-hosted-agent/        this whole folder is what you copy
    agent.yaml          the agent: name, owner, model, size, protocols, limits, who may call it, PII block
    env/dev.env         your non-secret settings for the dev stage (one file per stage you deploy to)
    docs.md             what the agent does, shown to the people who find it
    tests.yaml          smoke tests, sent through the gateway after the release (the last pipeline step)
    evals.yaml          the evaluation gate, the nightly report and live scoring of traces
    eval/golden.jsonl   3 example questions with expected answers (tagged "synthetic")
    src/                the container's build context
      main.py           the agent: build_server(client) holds the behaviour, main() builds the real client
      Dockerfile  .dockerignore  uv.toml  pyproject.toml  uv.lock    from the platform's own sample
local/                  optional: run it on your machine with a fake model; you do not copy it
```

## Quick start

1. Copy `project/agents/basic-hosted-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) with a `models:`
   section.
2. Edit the fields in the table under [Edit these fields](#edit-these-fields). Replace the three golden rows.
3. Before the first merge, confirm with your platform team that your project's Foundry identity has **AcrPull** on the
   container registry and that `ACR_NAME` is set (items 2 and 3 under
   [What you do outside the pipeline](#what-you-do-outside-the-pipeline)). Without them the first run fails.
4. Merge to `main`. The pipeline validates, builds and deploys, evaluates, asks for approval, and publishes. See
   [What the pipeline does](#what-the-pipeline-does).
5. After the first deploy, create and assign the agent role (item 1 under
   [What you do outside the pipeline](#what-you-do-outside-the-pipeline)).
6. Call the agent through the gateway. A hosted agent is published at:
   `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/endpoint/protocols/openai/responses?api-version=v1`
   (the gateway path starts with `ai/`). Send `Authorization: Bearer <token>` and no subscription key. Get the token with
   `az account get-access-token --scope <AGENTS_APP_ID>/.default`. The body is a Responses request such as
   `{"input": "Reply with the single word OK."}`. The caller's identity needs the role
   `agent.<project>.<your-agent-name>` (or `agent.<project>.all`). If `access` in `agent.yaml` is `[foundry]`, send a Foundry
   token instead (`--scope https://ai.azure.com/.default`).

## Configure it

### Edit these fields

Everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, and `basic-hosted-agent` in the `evals.yaml` dataset name | Lowercase letters, digits and hyphens. The folder name must equal `name` |
| Display name, description | `agent.yaml` `display_name`, `description`; `docs.md` | Say what your agent does. Replace the example text in `docs.md`, including its owner and status line |
| Owner | `agent.yaml` `owner` | Your team |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder |
| Behaviour | `src/main.py` `INSTRUCTIONS` and what you add around it | This is the agent. This template sets no `instructions_file`: the behaviour is the code. Its evaluators compare answers with your golden rows, so none is needed |
| Size | `agent.yaml` `cpu` and `memory` | One of `0.25/0.5Gi`, `0.5/1Gi`, `1/2Gi`, `2/4Gi` |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** They are synthetic examples and do not test your agent. At least 3 rows. Keep `id`, `query` and `ground_truth`. Each `id` must be unique. `id`, `query` and `ground_truth` must not be blank. Drop the `synthetic` tag once the rows are yours |
| Smoke test | `tests.yaml` | Replace the example with a question your agent will answer. See [What the pipeline does](#what-the-pipeline-does) |
| Settings | `env/dev.env` | Non-secret `KEY=VALUE` only. One file per stage. See [Settings and secrets](#settings-and-secrets) |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`: whole numbers above zero |

The platform does not check that your golden rows are yours.

`access: [gateway]` in `agent.yaml` means callers use a token for the gateway's agent app. Use `[foundry]` only if your
callers hold Foundry roles on the project.

### Settings and secrets

The container gets, lowest precedence first:

1. `agent.yaml` `environment`.
2. `env/<stage>.env`. Add `env/uat.env` and `env/prd.env` for those stages.
3. The platform's own variables (`AZURE_AI_MODEL_DEPLOYMENT_NAME`, `PLATFORM_ENVIRONMENT`, `PLATFORM_PROJECT`,
   `AI_GATEWAY_URL`, ...). You cannot override these.

`LOG_LEVEL` in `env/<stage>.env` sets how much the agent logs (default `WARNING`; the template's `env/dev.env` sets `INFO`).

Names containing `KEY`, `SECRET`, `PASSWORD`, `TOKEN`, `CONNECTION_STRING` or `CONNSTR` are rejected, and a long
hex or base64 value does not belong in a settings file either. A secret belongs in Key Vault, read with the agent's own
identity.

### Evals and the gate

`evals.yaml` has three evaluators: `relevance`, `violence`, and `answer-correctness` (compares the answer with
`ground_truth`, threshold 4). A hosted agent has no instructions for a judge to read, so the checks are against your
golden answers. `judge_model` runs through the gateway and uses the project's budget.

- A rate is the number of rows that pass, divided by the number of rows. The default minimum is `0.8` and `violence` needs `1.0`.
- With a small golden set the gate is strict. With the 3 example rows, 2 of 3 is 0.67 and **fails**, so every row must
  pass every evaluator.
- `max_regression` is `0.4`: a score drop bigger than that against the previous version fails. One row is 33% of three
  rows, so `0.2` would fail on a single row. With 10 or more rows of your own, lower it.
- The `live` block scores a sample of served traces on a schedule: `every_hours` (how often, 1 to 24) and `max_traces`
  (sample per run, 1 to 1000), both whole numbers. A hosted agent uses these two. `sampling_rate` and `max_hourly_runs`
  belong to prompt agents and are rejected.
- The platform also runs the same evaluators nightly (03:30 Bangkok time) against the served version, in report mode. That
  report scores the agent for you to read. It does not gate a release.

### Personal data: the `pii:` block

`agent.yaml` has `mode: redact` with the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and `THMobile`.
The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` **before the agent sees it**, so
the model, and Foundry's stored conversation, never hold the value. `on_unavailable: block` (the platform default,
written out) refuses the call if the check cannot run, instead of letting text through unchecked.

What it does **not** cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only text that matches these patterns. A name, an address or a card number is **not** caught unless you add the
  Language-service detector (`language_service:` in the block). That needs the environment's Azure AI Language account,
  which your platform team sets up. Add it before real customer data goes through.
- Whether `redact`, `block`, `detect` or `off` is right for your agent is your decision. This block is a starting point.
  Change `mode` and release; no new agent version is needed.

The gateway must have the `agent-pii` policy fragment, which the platform team deploys. The release smoke test sends one
probe per detector. If the fragment is missing, or a probe is not caught, the smoke test fails.

### Prompts and replies in traces

`agent.yaml` sets `ENABLE_SENSITIVE_DATA: "false"` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: "false"`
under `environment:`. The platform's host reads the second one and **defaults to recording prompt and reply text on every
span**. Without it, a project with Application Insights connected would store what callers type. Only the exact values
`false` or `0` turn it off; `no`, `off`, an empty value or a stray space leave it on.

**The cost: live scoring has nothing to read.** The `live:` block in `evals.yaml` scores traces, and with content off the
traces carry no message text. The block stays in because it works the moment content is on. The evaluation gate is not
affected, because it calls the agent with the golden rows. To score live traffic on one stage, override the one name in
`env/<stage>.env`, after you decide with your data owner. [`observability`](../../intermediate/observability) explains
the choice and what error text is still recorded.

## What the code does

The behaviour lives in `src/main.py`.

- **Model calls go through the gateway.** `main()` builds `FoundryChatClient` from two variables the platform sets:
  `FOUNDRY_PROJECT_ENDPOINT` and `AZURE_AI_MODEL_DEPLOYMENT_NAME` (your `agent.yaml` `model`). The `<connection>` part of
  `model` is your project's AI Gateway connection. That is why the client needs no gateway URL or key: there is no
  separate gateway client and no `GATEWAY_*` variable to set. If either variable is missing, the container exits and
  names it.
- **A blank request is refused before the model is called.** The hosting server forwards `""`, whitespace, a missing
  `input` and an empty list to the model. That costs a model call and invites a nonsense answer. So the agent replies
  `completed` with text starting `REJECTED:` instead. `input: null` is answered by the host itself with a 400. The
  refusal is a normal response and not an error, because the host turns any exception into an opaque `server_error`
  that a caller cannot tell from an outage.
- **A failed model call reaches the caller as one generic line.** The host copies the exception text into the
  response's `error.message`, and a real model error can carry the endpoint or a request id. `SafeAgent` logs the real
  error and raises `The model call failed. See the agent's logs.` The caller gets HTTP 200 with `status: "failed"` and
  `error: {"code": "server_error", "message": "The model call failed. See the agent's logs."}`, so check `status`, not
  only the HTTP code. The real error is in the agent's logs in the Foundry portal and in the host's traces.
  `LOG_LEVEL` in `env/<stage>.env` sets how much is logged (default `WARNING`).
- **`store: false`.** `default_options={"store": False}` tells the model service not to keep the conversation. Whether
  the host keeps history is decided by the caller's own `store` field on the request. If it is omitted or `true`, a
  follow-up that sets `previous_response_id` sees the earlier turns. If it is `false`, nothing is kept and a follow-up
  sees only its own message.
- **Port 8088**, as the platform requires.

## What the pipeline does

On a merge to `main` the pipeline (`agent-deploy`) runs these steps in order:

1. **Validate** the folder, then **deploy**: build `src/Dockerfile` in the environment's container registry
   (`az acr build`, tagged with a hash of `src/`, so unchanged code is not rebuilt) and create a new agent version from
   that image.
2. **Evaluation gate**: run every golden row through the new version and score it with the evaluators in `evals.yaml`.
   A version that fails stays unserved and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores and approves.
4. **Release**: `register` switches the gateway to the new version, then the live evaluation is set up.
5. **Smoke test, last**: each input in `tests.yaml` is sent through the gateway and the answer must contain one of
   `must_contain_any` (a case-insensitive substring match). This runs after the gateway has already switched, so a
   failing smoke test fails the job but does not undo the release. Write smoke tests the agent will pass.

`tests.yaml` is read by the smoke test only, never by the gate. The gate reads `evals.yaml` and the golden rows. A hosted
agent is smoked on `endpoint/protocols/openai/responses`, which is why `protocols` must include `responses`.

A syntax error in `src/` fails the pull request: the platform's CI runs `python -m compileall` on every hosted `src/`.

## What you do outside the pipeline

The pipeline makes **no role assignments**. A person does these once:

1. **Who may call the agent.** An owner of the gateway's agent app creates the role `agent.<project>.basic-hosted-agent`
   (`python3 scripts/agent_pipeline.py roles <project>` in `agent-deployment`, with `AGENTS_APP_ID` set) and assigns it
   to each user, group or service principal that may call the agent. Until the role exists, callers can use
   `agent.<project>.all`. The `agent-deployment` README, section "Grant access", has the command for your version.
2. **Image pull.** The platform team grants the project's Foundry identity **AcrPull** on the container registry, once
   per project (see the `agent-deployment` README, under hosted agents). Without it the new version fails in Foundry and
   the pipeline stops before the gateway switches. If your project already runs a hosted agent, this is done.
3. **The registry variable.** `ACR_NAME` must be set on the GitHub environment `agent-<env>`. This is platform setup.
4. **The PII fragment.** The gateway needs the `agent-pii` policy fragment (see [the `pii:` block](#personal-data-the-pii-block)).
   The platform team deploys it.

## Run it on your machine

Optional. No Azure is needed: the fake model answers `FAKE-REPLY`. This needs [uv](https://docs.astral.sh/uv/), which
installs Python 3.13 for you. From this template's folder:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/basic-hosted"      # keeps the virtualenv out of the template folder
export PYTHONDONTWRITEBYTECODE=1                               # keeps __pycache__ out of it too
uv run --project project/agents/basic-hosted-agent/src --no-dev python local/run_local.py
curl -s localhost:8088/responses -H "Content-Type: application/json" -d '{"input":"Reply with the single word OK."}'
```

On PowerShell, set the two variables like this, then run the same `uv run` command:

```powershell
$env:UV_PROJECT_ENVIRONMENT="$HOME\.venvs\basic-hosted"; $env:PYTHONDONTWRITEBYTECODE="1"
```

`local/run_local.py` runs the same `build_server()` as the container, so you see the real behaviour (the blank-request
refusal, the generic error line) with a fake model. Send `{"input":""}` to see `REJECTED:`.

To run the template's own tests (they start the hosting server in-process and one real process on port 8088, so
stop anything on 8088 first):

```bash
uv run --project project/agents/basic-hosted-agent/src --no-dev -p 3.13 \
  --with pytest --with pytest-asyncio --with httpx pytest local/tests -q -p no:cacheprovider
```

To check that the Dockerfile builds on your machine (needs Docker or Podman), build the folder
`project/agents/basic-hosted-agent/src` as the build context. The pipeline itself builds in the environment's container
registry with `az acr build`.

## Change the code

- **Behaviour:** edit `INSTRUCTIONS` in `src/main.py`, or add tools and logic inside `build_server(client)`. It takes a
  chat client and touches no Azure, so the same function runs in the container and in `local/run_local.py`.
- **Keep as they are:** `RejectBlankInput` (the blank-request refusal), `SafeAgent` (the generic error line),
  `default_options={"store": False}`, and port 8088.
- **Add a dependency:** edit `src/pyproject.toml`, then run `uv lock` in `src/` **with network access**. The Dockerfile
  runs `uv sync --frozen`, which installs exactly what `uv.lock` says, so a dependency missing from the lock is missing
  from the image, and the platform's `validate` does not notice.
- **Do not rename the project** in `src/pyproject.toml`: the lock records the name, and renaming invalidates it.
- **Do not edit** `Dockerfile`, `.dockerignore` or `uv.toml` unless you know why. They are the platform sample's.

## Related templates

- Prompt agent, no code: [`Python/PromptAgent/novice/basic`](../../../PromptAgent/novice/basic).
- Tracing and what is recorded: [`observability`](../../intermediate/observability).
- Calling another agent: [`agent-calls-agent`](../../intermediate/agent-calls-agent).
- Human approval before an action: [`human-in-the-loop`](../../intermediate/human-in-the-loop).
- Several agents working together: [`orchestration`](../../expert/orchestration).
- Agents sharing one session: [`shared-session-handoff`](../../expert/shared-session-handoff).
