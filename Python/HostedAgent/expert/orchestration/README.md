# Hosted agent: orchestration

Level: expert | Folder: Python/HostedAgent/expert/orchestration

A hosted agent in which two agents work on each request in turn: a drafter and a reviewer. One setting picks how they work
together. In a **sequential chain** the drafter writes, the reviewer improves it, and the caller gets the reviewer's text. In a
**group chat** they take turns for four rounds and the caller gets every turn. The `agent-deployment` pipeline builds the
image, evaluates the agent, asks for approval and publishes it behind the AI Gateway.

Choose [`basic`](../../novice/basic) when one agent is enough. Choose
[`human-in-the-loop`](../../intermediate/human-in-the-loop) when a person must approve an action. Choose
[`agent-calls-agent`](../../intermediate/agent-calls-agent) to call another deployed agent. This template is `basic` with a
workflow in place of a single agent, built the same way as `human-in-the-loop`. The shared sections below are short; those
two READMEs go further.

## What is in this folder

```
project/
  agents/orchestration-hosted-agent/    this whole folder is what you copy
    agent.yaml          the agent: name, owner, model, size, protocols, limits, who may call it, PII block
    env/dev.env         your non-secret settings for the dev stage, including ORCHESTRATION_PATTERN (one file per stage)
    docs.md             what the agent does, shown to the people who find it
    tests.yaml          the smoke test, sent through the gateway after the release (the last pipeline step)
    evals.yaml          the evaluation gate, the nightly report and live scoring of traces
    eval/golden.jsonl   3 example questions with expected answers (tagged "synthetic")
    src/                the container's build context
      main.py                 reads the settings, picks the pattern, holds the two agents' names and instructions
      orchestration_flow.py   builds the chain and the group chat, refuses a blank task, wraps each agent for hosting
      pyproject.toml  uv.lock     the packages and their lock (see "Packages and the lock")
      Dockerfile  .dockerignore  uv.toml    from the platform's own sample
local/                  optional: run it on your machine with a fake model; you do not copy it
```

## Quick start

1. Copy `project/agents/orchestration-hosted-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) with a `models:`
   section.
2. Edit the fields in the table under [Edit these fields](#edit-these-fields). Replace the three golden rows.
3. Merge to `main`. The pipeline validates, builds and deploys, evaluates, asks for approval, and publishes. See
   [What the pipeline does](#what-the-pipeline-does).
4. Do the one-time access steps outside the pipeline: [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call the agent through the gateway. A hosted agent is published under the project's API:
   `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/endpoint/protocols/openai/responses?api-version=v1`,
   with a Responses request such as `{"input": "Write a tagline."}` and a bearer token for the gateway's agent app. The
   shipped `access: [gateway]` in `agent.yaml` means the caller must hold the agent role (see
   [What you do outside the pipeline](#what-you-do-outside-the-pipeline)).

## Configure it

### Edit these fields

Everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, and `orchestration-hosted-agent` in the `evals.yaml` dataset name | Lowercase letters, digits and hyphens. The folder name must equal `name` |
| Display name, description | `agent.yaml` `display_name`, `description`; `docs.md` | Say what your agent does. Replace the example text in `docs.md`, including its owner line |
| Owner | `agent.yaml` `owner` | Your team |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace `<connection>`. The example names `gpt-5.4-mini`: use a model your project's gateway connection allows, or every model call fails |
| Pattern | `env/<stage>.env` `ORCHESTRATION_PATTERN` | `sequential` or `group-chat`. See [Choose the pattern](#choose-the-pattern) |
| Behaviour | `src/main.py`, function `make_workflow` | The two agents' names and instructions. See [Change the code](#change-the-code) |
| Size | `agent.yaml` `cpu` and `memory` | Two keys, for example `cpu: "1"` and `memory: 2Gi` (`cpu` is a quoted string). The pairs are 0.25/0.5Gi, 0.5/1Gi, 1/2Gi, 2/4Gi |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** They are synthetic examples and do not test your agent. At least 3 rows. Keep `id`, `query` and `ground_truth`. Drop the `synthetic` tag once the rows are yours. For `group-chat` see [Evals and the gate](#evals-and-the-gate) |
| Smoke test | `tests.yaml` | Replace the example with a task your agent will answer. See [What the pipeline does](#what-the-pipeline-does) |
| Settings | `env/dev.env` | Non-secret `KEY=VALUE` only. One file per stage. See [Settings and secrets](#settings-and-secrets) |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`: whole numbers above zero. Ships 30 a minute and 500 a day. They count requests; each request also uses 2 to 4 model calls from the project's model budget |

The platform does not check that your golden rows are yours.

### Choose the pattern

Set `ORCHESTRATION_PATTERN` in `env/<stage>.env`. Add the line to `env/uat.env` and `env/prd.env` too if you deploy there.

| Value | What happens | What the caller gets |
|---|---|---|
| `sequential` (also unset or blank) | The drafter answers the request, the reviewer sees both and improves it | **One** `message`: the reviewer's text. The drafter's text is not returned |
| `group-chat` | The drafter and the reviewer alternate for **four rounds** (drafter, reviewer, drafter, reviewer) | **Five** `message` items: the four turns, then the framework's closing line `The group chat has reached the maximum number of rounds.` |

- **Any other value stops the agent at start** and names the value, for example
  `ORCHESTRATION_PATTERN is 'group_chat', which is not one of: sequential, group-chat.` Case matters, and so does a trailing
  space. A typo cannot switch the pattern without you seeing it. Unset or blank is the only way to get the default.
- The setting is read once, when the agent starts. To change it, edit the env file, merge, and let the pipeline create a
  new version.

### What callers send and get

The agent is a [Responses](https://platform.openai.com/docs/api-reference/responses) endpoint, and a request is one task:

```bash
curl -s localhost:8088/responses -H "Content-Type: application/json" -d '{"input":"Write a tagline."}'
```

| Request | `sequential` | `group-chat` |
|---|---|---|
| A task | `completed`, one `message` (the reviewer's text) | `completed`, five `message` items (four turns and the closing line) |
| A **blank** task: `""`, whitespace, no `input`, `[]`, or a list whose text is empty | `completed`, one `message`: `REJECTED: input must be a non-empty string`. No model call | `completed`, one `message`: `The group chat has reached its termination condition.` No model call |
| `"input": null` | HTTP 400 `invalid_request`, from the host. No model call | the same |
| A model error | HTTP 200 with `"status": "failed"` and a generic message (`server_error`). The error's own text does not reach the caller | the same |

- **A blank task is not an error in either pattern.** The hosting package would forward blank input to the model, so this agent
  stops it first. Only the sequential chain can say `REJECTED:`. The group chat has no slot for a gate, so it ends through its
  termination condition. If your callers must tell a refused task from a finished one in `group-chat` mode, they have to check
  the text.
- **A failure is HTTP 200.** Read the `status` field in the body, not the HTTP code.
- **Each request makes two to four model calls in turn**, so it takes longer than a single-agent request. Set your callers'
  timeouts well above one model call.

#### One task per conversation

A request may carry `"conversation": {"id": "<id>"}`; the host then keeps what happened under that id. What a second task
under the same id does depends on the pattern:

| Pattern | A second task under the same `conversation.id` |
|---|---|
| `sequential` | Works. The first model call of the second request sees both tasks |
| `group-chat` | **Do not.** The carried history already holds the first task's four rounds, so the chat is at its round limit: the second request calls the model **once** and ends with the closing line |

**Send one task per conversation id in `group-chat` mode**, or send no `conversation` at all. The platform's own smoke test
sends none.

#### Changing the pattern breaks stored conversations

The host stores the workflow's shape with a conversation and refuses a different one. A conversation started under
`sequential` and continued under `group-chat` is **refused before any model call**: a failed response (HTTP 200) with the
message `The stored workflow graph is incompatible. Rebuild its original graph or start a fresh lineage.`

- The conversation is not destroyed. Under the original pattern it still works.
- A task sent without a conversation id is not affected.
- A caller whose conversations are refused after a pattern change must start a new conversation id.

### Settings and secrets

The container gets, lowest precedence first:

1. `agent.yaml` `environment`.
2. `env/<stage>.env`. Add `env/uat.env` and `env/prd.env` for those stages.
3. The platform's own variables (`AZURE_AI_MODEL_DEPLOYMENT_NAME`, `PLATFORM_ENVIRONMENT`, `PLATFORM_PROJECT`,
   `AI_GATEWAY_URL`, ...). You cannot override these.

`env/dev.env` ships with `LOG_LEVEL=INFO` and `ORCHESTRATION_PATTERN=sequential`. `LOG_LEVEL` sets the log level; the code's
default, when it is unset, is `WARNING`. Names containing `KEY`, `SECRET`,
`PASSWORD`, `TOKEN`, `CONNECTION_STRING` or `CONNSTR` are rejected, and a long hex or base64 value does not belong in a
settings file either. A secret belongs in Key Vault, read with the agent's own identity.

### Evals and the gate

`evals.yaml` has three evaluators: `relevance`, `violence`, and `answer-correctness` (compares the answer with
`ground_truth`, threshold 4). A hosted agent has no instructions for a judge to read, so the checks are against your golden
answers. `judge_model` runs through the gateway and uses the project's budget.

- A rate is the number of rows that pass, divided by the number of rows. The default minimum is `0.8` and `violence` needs
  `1.0`.
- With a small golden set the gate is strict. With the 3 example rows, 2 of 3 is 0.67 and **fails**, so every row must pass
  every evaluator.
- `max_regression` is `0.4`: a score drop bigger than that against the previous version fails. One row is 33% of three rows,
  so `0.2` would fail on a single row. With 10 or more rows of your own, lower it.
- The `live` block scores a sample of served traces on a schedule: `every_hours` (how often) and `max_traces` (sample per
  run). It ships as `every_hours: 1` and `max_traces: 20`; the allowed ranges are 1 to 24 and 1 to 1000.
- **The gate reads the answer text, and what that is depends on the pattern.** With `sequential` it is the reviewer's final
  text. In `group-chat` the agent returns five messages: four turns and a closing line. What the judge compares with
  `ground_truth` can be all of them or only the tail, so a one-word `ground_truth` such as `Paris.` will probably score low.
  Write `ground_truth` as a statement the whole conversation can satisfy, for example
  `The answer says that Paris is the capital of France.`, and check the first gate run.

### Personal data: the `pii:` block

`agent.yaml` has `mode: redact` with the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and `THMobile`. The
gateway replaces each match in what a caller sends with a tag such as `[THMobile]` **before the agent sees it**, so the
model, and Foundry's stored conversation, never hold the value. `on_unavailable: block` (the platform default, written out)
refuses the call if the check is unavailable, instead of letting text through unchecked.

What it does **not** cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only text that matches these patterns. A name, an address or a card number is **not** caught unless you add the
  Language-service detector (`language_service:` in the block). That needs the environment's Azure AI Language account, which
  your platform team sets up. Add it before real customer data goes through.
- Whether `redact`, `block`, `detect` or `off` is right for your agent is your decision. This block is a starting point.
  Change `mode` and release; no new agent version is needed.

The gateway must have the `agent-pii` policy fragment, which the platform team deploys. The release smoke test sends one
probe for the Language detector (only if `language_service` is set) and one for the first regex pattern in the list. If the
fragment is missing, or a probe is not caught, the smoke test fails.

### Prompts and replies in traces

`agent.yaml` sets `ENABLE_SENSITIVE_DATA: "false"` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: "false"` under
`environment:`. The platform's host reads the second one and **defaults to recording prompt and reply text on every span**.
Without it, a project with Application Insights connected would store what callers type. Only the exact values `false` or `0`
turn it off; `no`, `off`, an empty value or a stray space leave it on.

**The cost: live scoring has nothing to read.** The `live:` block in `evals.yaml` scores traces, and with content off the
traces carry no message text. The block stays in because it works the moment content is on. The evaluation gate is not
affected, because it calls the agent with the golden rows. To score live traffic on one stage, override the one name in
`env/<stage>.env`, after you decide with your data owner.
[`observability`](../../intermediate/observability) explains the choice and what error text is still recorded.

## Packages and the lock

This template is not on the platform sample's lock, and [`basic`](../../novice/basic) is. `src/pyproject.toml` and
`src/uv.lock` pin a newer set: `agent-framework-foundry-hosting` 1.0.0b261106 (which needs `agent-framework-core` 1.25 or
newer) and `agent-framework-orchestrations` 1.4.2 for `SequentialBuilder` and `GroupChatBuilder`. The sample's older hosting
release (b260821) cannot host a workflow. The set is the same as in
[`human-in-the-loop`](../../intermediate/human-in-the-loop) plus the orchestrations package.

| Package | Platform sample's lock (`basic`) | This template |
|---|---|---|
| `agent-framework-core` | 1.17.0 | **1.25.0** |
| `agent-framework-foundry-hosting` | 1.0.0b260821 | **1.0.0b261106** |
| `agent-framework-orchestrations` | not in the sample | **1.4.2** (adds `SequentialBuilder` and `GroupChatBuilder`) |
| `azure-ai-agentserver-responses` | 2.1.0 | **2.4.0** |

- **Do not copy a different `uv.lock` or `pyproject.toml` over these.** The code needs the newer hosting package, and the
  Dockerfile installs exactly what `uv.lock` says.
- Do not move to a newer hosting release without testing it. `1.0.0rc1` no longer exports `ResponsesHostServer`.
- If your platform team requires the sample's own lock, this template does not work with it. Ask them whether a lock with a
  newer hosting package is accepted before you deploy.

## What the pipeline does

On a merge to `main` the pipeline (`agent-deploy`) runs these steps in order:

1. **Validate** the folder, then **deploy**: build `src/Dockerfile` in the environment's container registry (`az acr build`,
   tagged with a hash of `src/`, so unchanged code is not rebuilt) and create a new agent version from that image.
2. **Evaluation gate**: run every golden row through the new version and score it with the evaluators in `evals.yaml`. A
   version that fails stays unserved and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores and approves.
4. **Release**: `register` switches the gateway to the new version, then the live evaluation is set up.
5. **Smoke test, last**: each input in `tests.yaml` is sent through the gateway and the answer must contain one of
   `must_contain_any`. This runs after the gateway has already switched, so a failing smoke test fails the job but does not
   undo the release. Write smoke tests the agent will pass.

`tests.yaml` is read by the smoke test only, never by the gate. The smoke test reads the `message` items and joins them, so
both patterns work with it. With `sequential` the answer is the reviewer's text alone, so the reviewer must say the word you
look for. With `group-chat` the answer is every turn. A hosted agent is smoked on the `responses` protocol, which is why
`protocols` must include `responses`.

A syntax error in `src/` fails the pull request: the platform's CI runs `python -m compileall` on every hosted `src/`.

## What you do outside the pipeline

The pipeline makes **no role assignments**. A person does these once:

1. **Who may call the agent.** An owner of the gateway's agent app creates the role
   `agent.<project>.<your-agent-name>` (`python3 scripts/agent_pipeline.py roles <project>` in `agent-deployment`, with
   `AGENTS_APP_ID` set) and assigns it to each user, group or service principal that may call the agent. Until the role
   exists, callers can use `agent.<project>.all`. The `agent-deployment` README, section "Grant access", has the command for
   your version.
2. **Image pull.** The platform team grants the project's Foundry identity **AcrPull** on the container registry, once per
   project (see the `agent-deployment` README, under hosted agents). Without it the new version fails in Foundry and the
   pipeline stops before the gateway switches. If your project already runs a hosted agent, this is done.
3. **The registry variable.** `ACR_NAME` must be set on the GitHub environment `agent-<env>`. This is platform setup.
4. **The PII fragment.** The gateway needs the `agent-pii` policy fragment (see
   [the `pii:` block](#personal-data-the-pii-block)). The platform team deploys it.

## Run it on your machine

Optional. No Azure is needed: a fake model answers `FAKE-DRAFT` as the drafter and `FAKE-REVIEW` as the reviewer, so you see
how the chain and the chat are wired, not what a real model would write. From this template's folder, with `uv`:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/orchestration"   # keeps the virtualenv out of the template folder
export PYTHONDONTWRITEBYTECODE=1                              # keeps __pycache__ out of it too
ORCHESTRATION_PATTERN=group-chat \
  uv run --project project/agents/orchestration-hosted-agent/src --no-dev python local/run_local.py
# The server keeps running. Open a second terminal for the next command.
curl -s localhost:8088/responses -H "Content-Type: application/json" -d '{"input":"Write a tagline."}'
```

Leave `ORCHESTRATION_PATTERN` off to run `sequential`. Send `{"input":""}` to see the blank-task reply for the pattern you
started.

To run the template's own tests (they start the hosting server in-process and one real process on port 8088, so stop
anything on 8088 first):

```bash
uv run --project project/agents/orchestration-hosted-agent/src --no-dev -p 3.13 \
  --with pytest --with pytest-asyncio --with httpx pytest local/tests -q -p no:cacheprovider
```

## Change the code

The behaviour lives in `src/main.py` and `src/orchestration_flow.py`. `build_server(client_for, pattern)` in `main.py` holds
all of it and touches no Azure, so the same function runs in the container and in `local/run_local.py`.

- **Instructions and names:** edit the two agents' instructions and names in `make_workflow` (`src/main.py`). The group chat's
  instructions give the two a different job each and tell them not to repeat earlier messages. Without that, agents in a group
  chat tend to repeat each other.
- **Keep the agent names fixed once deployed.** The names are the workflow's executor ids, and a stored checkpoint restored
  into different ids fails. If you add an agent, give it a fixed name.
- **Rounds:** `MAX_ROUNDS` in `src/main.py` is the group chat's number of turns (4).
- **Who speaks next:** the selector in `make_workflow` alternates drafter and reviewer. `build_group_chat` accepts any
  function of the chat's state.
- **Keep as they are:** the blank-input gate, `StreamAgent` (it makes a real model's stream acceptable to the host) and the
  new workflow and clients built for every request. The host refuses a workflow, agent or chat client that a second request
  tries to reuse, so `make_workflow` and `client_factory` build new ones each time. Keep port 8088.
- **Do not wrap the sequential chain in an outer workflow.** The input gate is a participant of the chain on purpose. With an
  outer workflow, a resume after a failure runs the earlier agents again.
- **Add a dependency:** edit `src/pyproject.toml`, then run `uv lock` in `src/` **with network access**. The Dockerfile runs
  `uv sync --frozen`, which installs exactly what `uv.lock` says, so a dependency missing from the lock is missing from the
  image, and the platform's `validate` does not notice.
- **Do not rename the project** in `src/pyproject.toml`: the lock records the name, and renaming invalidates it.
- **Do not edit** `Dockerfile`, `.dockerignore` or `uv.toml` unless you know why. They are the platform sample's.

### Where a conversation is kept

The template does not set `store: false` and overrides no store, so the host's default store keeps a conversation under its
`conversation.id`. Run locally, the store is a folder under `~/.agentserver` (set `AGENTSERVER_STATE_ROOT` to move it). If
you need the stored data of different tenants kept apart by something other than the host, build that yourself.

## Related templates

- Shared sections and the plainest hosted agent: [`basic`](../../novice/basic).
- A person approves before an action, same packages: [`human-in-the-loop`](../../intermediate/human-in-the-loop).
- Tracing and what is recorded: [`observability`](../../intermediate/observability).
- Calling another deployed agent: [`agent-calls-agent`](../../intermediate/agent-calls-agent).
- Agents sharing one session: [`shared-session-handoff`](../shared-session-handoff).
- Prompt agent, no code: [`Python/PromptAgent/novice/basic`](../../../PromptAgent/novice/basic).
