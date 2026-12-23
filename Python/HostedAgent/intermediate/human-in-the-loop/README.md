# Hosted agent: human-in-the-loop

Level: intermediate | Folder: Python/HostedAgent/intermediate/human-in-the-loop

An agent that drafts something and then waits for a person. A caller sends a task, the agent writes a draft and pauses,
and a person approves it, asks for a revision with feedback, or rejects it. Only an approved draft is returned as the
answer. Choose it when a person must see the result before it is used. Without a person in the loop, start from
[`basic`](../../novice/basic); this template extends it, and that README covers the shared parts in more detail. To call
other agents, see [`agent-calls-agent`](../agent-calls-agent). For tracing choices, see
[`observability`](../observability).

## What is in this folder

```
project/agents/approval-hosted-agent/     this whole folder is what you copy
  agent.yaml          the agent: name, owner, model, size, protocols, limits, who may call it, PII block
  env/dev.env         your non-secret settings for the dev stage (LOG_LEVEL only; the review rules are in the code)
  docs.md             what the agent does, shown to the people who find it
  tests.yaml          smoke test, sent through the gateway after the release (the last pipeline step)
  evals.yaml          the evaluation gate, the nightly report and live scoring of traces
  eval/golden.jsonl   3 example tasks (tagged "synthetic")
  src/
    main.py           hosts the workflow and tells a reply from a new task
    review_flow.py    the workflow: draft, pause, then approve | revise | reject
    pyproject.toml  uv.lock    the packages: NOT the platform sample's lock, see "Packages and the lock"
    Dockerfile  .dockerignore  uv.toml    from the platform's own sample
local/                optional: run it on your machine with a fake model; you do not copy it
```

## Quick start

1. Copy `project/agents/approval-hosted-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) with a `models:`
   section.
2. Edit the fields in the table under [Edit these fields](#edit-these-fields). Replace the three golden rows.
3. Merge to `main`. The pipeline validates, builds and deploys, evaluates, asks for approval, and publishes. See
   [What the pipeline does](#what-the-pipeline-does).
4. Do the one-time access steps outside the pipeline: [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call the agent through the gateway. It is published as an operation of the project's API:
   `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/responses`. The caller needs the agent
   role. How a caller sends a task and a decision is in [How a caller uses it](#how-a-caller-uses-it).

## Configure it

### Edit these fields

Everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, and `approval-hosted-agent` in the `evals.yaml` dataset name | Lowercase letters, digits and hyphens. The folder name must equal `name` |
| Display name, description | `agent.yaml` `display_name`, `description`; `docs.md` | Say what your agent drafts. Replace the example text in `docs.md`, including its owner line |
| Owner | `agent.yaml` `owner` | Your team |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder |
| What it drafts | `src/review_flow.py` `DRAFT_INSTRUCTIONS` | The instructions the model gets for every draft |
| Revision limit | `src/review_flow.py` `MAX_REVISIONS` (5) | The model is called at most `MAX_REVISIONS + 1` times for one task |
| Size | `agent.yaml` `cpu` and `memory` | One of `0.25/0.5Gi`, `0.5/1Gi`, `1/2Gi`, `2/4Gi` |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** They are synthetic examples. At least 3 rows. Keep `id`, `query` and `ground_truth`, and use a non-blank `query`. Set every row's `ground_truth` to the preview line the agent returns for a new task: `PREVIEW: a draft is ready for your review (round 1). Answer the pending request_info.` Only `query` changes (see [the gate judges the preview](#evals-and-the-gate)). Drop the `synthetic` tag once the rows are yours |
| Smoke test | `tests.yaml` | Replace the example task. Keep `PREVIEW` in `must_contain_any` (see [Why a new task also returns a message](#why-a-new-task-also-returns-a-message)) |
| Settings | `env/dev.env` | Non-secret `KEY=VALUE` only. One file per stage |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`: whole numbers above zero |

### Settings and secrets

The container gets, lowest precedence first: `agent.yaml` `environment`, then `env/<stage>.env` (add `env/uat.env` and
`env/prd.env` for those stages), then the platform's own variables (`AZURE_AI_MODEL_DEPLOYMENT_NAME`,
`PLATFORM_ENVIRONMENT`, `PLATFORM_PROJECT`, `AI_GATEWAY_URL`, ...), which you cannot override. This agent needs no
setting of its own. Names containing `KEY`, `SECRET`, `PASSWORD`, `TOKEN`, `CONNECTION_STRING` or `CONNSTR` are rejected,
and a long hex or base64 value does not belong in a settings file. A secret belongs in Key Vault, read with the agent's
own identity.

### Evals and the gate

`evals.yaml` has two evaluators: `violence` and `answer-correctness` (compares the answer with `ground_truth`, threshold
4). `judge_model` runs through the gateway and uses the project's budget.

- A rate is the number of rows that pass, divided by the number of rows. The default minimum is `0.8` and `violence`
  needs `1.0`.
- With a small golden set the gate is strict. With 3 rows, 2 of 3 is 0.67 and **fails**, so every row must pass every
  evaluator.
- `max_regression` is `0.4`: a score drop bigger than that against the previous version fails. One row is 33% of three
  rows, so `0.2` would fail on a single row. With 10 or more rows of your own, lower it.
- The `live` block scores a sample of served traces on a schedule: `every_hours` and `max_traces`.
- **The gate judges the preview, not your drafts.** The gate sends each golden row as a new task and scores the answer
  text. A new task always ends in a pause, so that text is the one-line `PREVIEW` message, and the draft is inside the
  pending review, which the gate does not read. That is why every row's `ground_truth` is the preview line: a
  `ground_truth` that describes a good draft fails `answer-correctness` on every row and stops the release. The rows
  check that a task ends in a waiting review. They do not check how good the drafts are. To judge drafts, add rows and an evaluator on a path that reaches the approved text, for
  example a second hosted agent in your project that calls this one.

### Personal data: the `pii:` block

`agent.yaml` has `mode: redact` with the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and `THMobile`.
The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` **before the agent sees it**, so
the model, and Foundry's stored conversation, never hold the value. `on_unavailable: block` (the platform default,
written out) refuses the call if the check is unavailable, instead of letting text through unchecked.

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
`env/<stage>.env`, after you decide with your data owner. [`observability`](../observability) explains the choice and
what error text is still recorded.

## How a caller uses it

The agent is a [Responses](https://platform.openai.com/docs/api-reference/responses) endpoint. A review is a pending
`function_call` item named `request_info`, and the caller answers it with a `function_call_output` item.

| Step | What the caller sends | What comes back |
|---|---|---|
| New task | `{"input": "<task>", "conversation": {"id": "<id>"}}` | Two items: a `message` (`PREVIEW: ...`) and the `function_call`. Its `arguments` are `{"request_id": <call_id>, "request": {"draft": "...", "round": 1}}` |
| Approve | a `function_call_output` with `{"action": "approve"}` | One `message`: the draft, exactly |
| Revise | `{"action": "revise", "feedback": "..."}` | Two items again, with `round` 2 and a new draft that applies the feedback |
| Reject | `{"action": "reject"}` | One `message`: `REJECTED: no draft was published.` The response is `completed`, not an error |

The decision is the `Decision` JSON in `src/review_flow.py`: `action` is `approve`, `revise` or `reject`, and `feedback`
is used only with `revise`. Send it as a JSON string in `output`, with the same `conversation.id` as the task and the
`call_id` of the pause:

```json
{"conversation": {"id": "c1"},
 "input": [{"type": "function_call_output", "call_id": "<call_id>", "output": "{\"action\":\"approve\"}"}]}
```

Each pause has its own `call_id`. After a revise, answer with the `call_id` of the new `function_call`; the earlier one
is refused. `action` must be exactly `approve`, `revise` or `reject` in lower case: `Approve` fails.

Answer only with `function_call_output`. An `mcp_approval_response` item is treated as a reply and refused, because the
pause is a `function_call`. Anything else is read as a new task.

**What a new task means.** A task sent to a conversation with no unanswered review starts its own workflow. A decision
belongs to the pause it answers, which is identified by the conversation id and the `call_id`. You cannot replay a
decision on an old workflow lineage: a second copy of an answered reply is refused, and a `call_id` from one
conversation cannot be answered under another. Send a `conversation.id` on every task you mean to answer, and answer with
the conversation id, not with `previous_response_id`. Treat a task sent without a conversation id as one you will not
answer (the platform's smoke test sends its task this way).

Do not send a new task in a conversation that still has an unanswered review: it fails (HTTP 200 with `"status":
"failed"`). Answer the review first, or use a new `conversation.id` for each task.

### Rules the agent enforces

- A blank task (empty, whitespace, no `input`, an empty list) is answered with `REJECTED: the task is empty.` and no model
  call. The hosting package would otherwise pass blank input to the model.
- A revise with blank feedback, and the sixth revise, are treated as a reject. `MAX_REVISIONS` is 5, so the model is
  called at most six times for one task.
- These replies are refused and the model is not called: an unknown `call_id`, an unknown or missing `action`, text that is
  not JSON, a second copy of an answered reply, and a reply to a conversation that never started. The pending review stays
  answerable. A refusal comes back as HTTP 200 with `"status": "failed"` and the host's generic message, so read `status`.
- Two replies sent at once to one pause: one completes and the other is refused.
- A model error on the first draft or on a redraft is a failed response without the error's text. After a failed redraft
  that review cannot be resumed: resending the revise and answering the original pause both fail with "start a fresh
  workflow lineage". Start a new task in a new conversation.
- `input: null` is answered by the host with a 400.

### Why a new task also returns a message

The pipeline's smoke test builds the answer only from `message` items, and the evaluation gate scores the answer text. A
pause on its own has no message, so the agent yields a one-line `PREVIEW: a draft is ready for your review (round N)...`
before it. The preview does not repeat the draft: the draft is in the pause's arguments. `tests.yaml` looks for `PREVIEW`,
and the smoke test does not answer the review. The gate also cannot take a golden row with a blank `query`, so keep every
`query` non-blank.

## Packages and the lock

This template's `src/uv.lock` is **not** the platform sample's lock. [`basic`](../../novice/basic),
[`observability`](../observability) and [`agent-calls-agent`](../agent-calls-agent) use the sample's lock;
[`orchestration`](../../expert/orchestration) and [`shared-session-handoff`](../../expert/shared-session-handoff) use the
same newer lock as this template. The workflow hosting here (`WorkflowTurn`, `ResponsesHostServer(workflow=,
parse_response=)`) is not in the sample's hosting package (`1.0.0b260821`). This template pins
`agent-framework-foundry-hosting` `==1.0.0b261106`, which needs `agent-framework-core` 1.25 or newer; `pyproject.toml`
pins core `>=1.25.0,<1.26`.

| Package | Platform sample's lock | This template's lock |
|---|---|---|
| agent-framework-core | 1.17.0 | 1.25.0 |
| agent-framework-foundry-hosting | 1.0.0b260821 | 1.0.0b261106 |
| azure-ai-agentserver-responses | 2.1.0 | 2.4.0 |
| azure-ai-agentserver-core | 2.1.0 | 2.3.0 |

When you add a dependency, edit `src/pyproject.toml`, keep the two pins, and run `uv lock` in `src/` **with network
access**. Do not replace `uv.lock` with the platform sample's lock: it would take the workflow code back to a hosting
package that lacks the workflow API. The Dockerfile runs `uv sync --frozen`, which installs exactly what `uv.lock` says, so a
dependency missing from the lock is missing from the image, and the platform's `validate` does not notice. Do not rename
the project in `pyproject.toml`: the lock records the name.

## Where a pause is kept

The host stores each pause in a checkpoint store. Run on your machine, it is a folder under `~/.agentserver` (set
`AGENTSERVER_STATE_ROOT` to move it), so a pause survives stopping and starting the local agent. Hosted on Foundry, the
host's default is Foundry's own checkpoint store.

- **Do not set `store: false`.** A review needs the store. The host refuses `store: false` with a conversation id, and a
  one-shot `store: false` task fails after the model call. [`basic`](../../novice/basic) sets it; do not copy that line
  from there.
- **`ALLOWED_CHECKPOINT_TYPES` in `src/main.py`** lists `Job`, `ReviewRequest` and `Decision`. The host refuses to store
  an application type that is not listed, and checkpoints are pickled, so add a type only if it is yours.
- **How long a pause waits.** The host creates its checkpoint store with the hosting library's default item lifetime of
  30 days, counted from the item's last write, and this template does not change it. Treat 30 days as the longest a
  review stays answerable, answer well inside it, and start a new task after it.
- **Who may answer.** The agent does not check who answers a review, or that the person who answers is not the person
  who asked. If the same user must not approve their own task, enforce that outside this agent.

## What the pipeline does

On a merge to `main` the pipeline (`agent-deploy`) runs these steps in order:

1. **Validate** the folder, then **deploy**: build `src/Dockerfile` in the environment's container registry (tagged with
   a hash of `src/`, so unchanged code is not rebuilt) and create a new agent version from that image.
2. **Evaluation gate**: run every golden row through the new version and score it with the evaluators in `evals.yaml`.
   A version that fails stays unserved and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores and approves.
4. **Release**: `register` switches the gateway to the new version, then the live evaluation is set up.
5. **Smoke test, last**: each input in `tests.yaml` is sent through the gateway and the answer must contain one of
   `must_contain_any`. This runs after the gateway has switched, so a failing smoke test fails the job but does not undo
   the release. Write smoke tests the agent will pass.

`tests.yaml` is read by the smoke test only, never by the gate. A syntax error in `src/` fails the pull request: the
platform's CI runs `python -m compileall` on every hosted `src/`.

## What you do outside the pipeline

The pipeline makes **no role assignments**. A person does these once:

1. **Who may call the agent.** An owner of the gateway's agent app creates the role
   `agent.<project>.approval-hosted-agent` (`python3 scripts/agent_pipeline.py roles <project>` in `agent-deployment`,
   with `AGENTS_APP_ID` set) and assigns it to each user, group or service principal that may call the agent. Until the
   role exists, callers can use `agent.<project>.all`. The `agent-deployment` README, section "Grant access", has the
   command for your version. The role covers both sending a task and answering a review: the agent does not separate the
   two.
2. **Image pull.** The platform team grants the project's Foundry identity **AcrPull** on the container registry, once
   per project. Without it the new version fails in Foundry and the pipeline stops before the gateway switches. If your
   project already runs a hosted agent, this is done.
3. **The registry variable.** `ACR_NAME` must be set on the GitHub environment `agent-<env>`. This is platform setup.
4. **The PII fragment.** The gateway needs the `agent-pii` policy fragment (see
   [the `pii:` block](#personal-data-the-pii-block)). The platform team deploys it.

## Run it on your machine

Optional. No Azure is needed: a fake model writes the draft. From this template's folder, with `uv`:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/human-in-the-loop"   # keeps the virtualenv out of the template folder
export PYTHONDONTWRITEBYTECODE=1                                  # keeps __pycache__ out of it too
uv run --project project/agents/approval-hosted-agent/src --no-dev python local/run_local.py
curl -s localhost:8088/responses -H "Content-Type: application/json" \
     -d '{"input":"Write a launch email","conversation":{"id":"c1"}}'
```

The response holds a `message` and a `function_call` named `request_info`. Reply with its `call_id`:

```bash
curl -s localhost:8088/responses -H "Content-Type: application/json" \
     -d '{"conversation":{"id":"c1"},"input":[{"type":"function_call_output","call_id":"<call_id>","output":"{\"action\":\"approve\"}"}]}'
```

To run the template's own tests (they start the hosting server in-process and one real process on port 8088, so stop
anything on 8088 first):

```bash
uv run --project project/agents/approval-hosted-agent/src --no-dev -p 3.13 \
  --with pytest --with pytest-asyncio --with httpx pytest local/tests -q -p no:cacheprovider
```

## Change the code

- **Behaviour:** the workflow is in `src/review_flow.py`. Edit `DRAFT_INSTRUCTIONS` for what the agent drafts and
  `MAX_REVISIONS` for how many revisions a reviewer may ask for. `make_workflow(client)` and `build_server(client)` take
  a chat client and touch no Azure, so the same code runs in the container and in `local/run_local.py`.
- **Keep as they are:** the blank-task check in `Drafter`, the `PREVIEW` message in `Reviewer` (the smoke test and the
  gate need it), and the `ALLOWED_CHECKPOINT_TYPES` list unless you add a type of your own.
- **If you add a field to `Job`:** also add it to `on_checkpoint_save` and `on_checkpoint_restore` in `Reviewer`, so it
  survives a restart between the pause and the reply.
- **Add a dependency:** see [Packages and the lock](#packages-and-the-lock).
- **Do not edit** `Dockerfile`, `.dockerignore` or `uv.toml` unless you know why. They are the platform sample's.

## Related templates

- Prompt agent, no code: [`Python/PromptAgent/novice/basic`](../../../PromptAgent/novice/basic).
- The smallest hosted agent, with the shared sections in full: [`basic`](../../novice/basic).
- Tracing and what is recorded: [`observability`](../observability).
- Calling another agent: [`agent-calls-agent`](../agent-calls-agent).
- Several agents working together: [`orchestration`](../../expert/orchestration).
- Agents sharing one session: [`shared-session-handoff`](../../expert/shared-session-handoff).
