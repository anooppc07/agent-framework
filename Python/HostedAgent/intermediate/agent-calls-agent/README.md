# Hosted agent: agent-calls-agent

Level: intermediate | Folder: Python/HostedAgent/intermediate/agent-calls-agent

A hosted agent that asks other agents of the platform when a question is theirs. It has one extra tool, `ask_agent`,
and calls the other agent through the AI Gateway with its own identity. So the owner of each called agent decides
whether your agent may call it.

This is [`basic`](../../novice/basic) plus that one tool. Start from `basic` if your agent never calls another agent.
Read its README for the parts this guide only summarises. For tracing choices see [`observability`](../observability).
For a human approval step see [`human-in-the-loop`](../human-in-the-loop).

## What is in this folder

```
project/
  agents/delegating-hosted-agent/   this whole folder is what you copy
    agent.yaml          the agent: name, owner, model, size, protocols, limits, who may call it, PII block
    env/dev.env         settings for the dev stage: CALLABLE_AGENTS, the timeout and the answer limit
    docs.md             what the agent does, shown to the people who find it
    tests.yaml          smoke tests, sent through the gateway after the release (the last pipeline step)
    evals.yaml          the evaluation gate, the nightly report and live scoring of traces
    eval/golden.jsonl   3 example questions with expected answers (tagged "synthetic")
    src/                the container's build context
      main.py           the agent and the ask_agent tool
      Dockerfile  .dockerignore  uv.toml  pyproject.toml  uv.lock    from the platform's own sample
local/                  optional: run it on your machine with a fake model; you do not copy it
```

## Quick start

1. Copy `project/agents/delegating-hosted-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there with a `models:` section.
2. Edit the fields in [Edit these fields](#edit-these-fields). Set `CALLABLE_AGENTS` to the agents you want to ask.
3. Merge to `main`. The pipeline validates, builds, deploys, evaluates, asks for approval and publishes.
4. Do the one-time access steps outside the pipeline, including the role on each called agent:
   [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call your agent through the gateway: `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/responses`
   with a body such as `{"input": "Reply with the single word OK."}`. The caller needs your agent's role.

## Configure it

### Edit these fields

Everything marked `EDIT` in `agent.yaml`, `evals.yaml` and `env/dev.env`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, `delegating-hosted-agent` in the `evals.yaml` dataset name | Lowercase letters, digits and hyphens. The folder name must equal `name` |
| Display name, description, owner | `agent.yaml` `display_name`, `description`, `owner`; `docs.md` | Say what your agent does. Replace the example text in `docs.md`, including its last line (Owner, Status, Kind) |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>` |
| Agents it may ask | `env/dev.env` `CALLABLE_AGENTS` (also `env/uat.env`, `env/prd.env` for those stages) | See [Which agents it may call](#which-agents-it-may-call) |
| Timeout, answer limit | `env/dev.env` `ASK_AGENT_TIMEOUT_SECONDS` (60), `ASK_AGENT_MAX_ANSWER_CHARS` (8000) | Seconds to wait for the called agent, and the most characters of its answer the model sees |
| Behaviour | `src/main.py`, function `instructions()` | The text the model is given. It lists the callable agents for you |
| Size | `agent.yaml` `cpu` and `memory` | One of `0.25/0.5Gi`, `0.5/1Gi`, `1/2Gi`, `2/4Gi` |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** At least 3 rows. Keep `id`, `query` and `ground_truth`. Drop the `synthetic` tag once the rows are yours |
| Smoke test | `tests.yaml` | Replace the example with a question your agent will answer |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`: whole numbers above zero |

### Which agents it may call

`CALLABLE_AGENTS` is a comma-separated list:

```
CALLABLE_AGENTS=my-project/my-prompt-agent,my-project/my-hosted-agent:hosted
```

Each entry is `<project>/<agent>` in lowercase letters, digits and hyphens, optionally followed by `:hosted`. Spaces around
the commas are ignored and duplicates are dropped. Anything else stops the agent at start (an uppercase letter, an
underscore or a full URL, for example).

Set `CALLABLE_AGENTS` in every stage's env file. A stage with no env file, or without this name, starts normally but can
call no one. Agent names can differ per stage.

| Entry | Means | The call goes to |
|---|---|---|
| `<project>/<agent>` | a **prompt** agent | `{AI_GATEWAY_URL}/ai/<project>/<agent>/openai/v1/responses` |
| `<project>/<agent>:hosted` | a **hosted** agent | `{AI_GATEWAY_URL}/ai/<project>/<agent>/endpoint/protocols/openai/responses?api-version=v1` |

You must say which kind: the two kinds have different paths on the gateway. The kind comes from this setting, never
from the model. The pipeline sets `AI_GATEWAY_URL` and `AI_GATEWAY_AGENTS_SCOPE` in the deployed agent. The agent sends
`{"input": <question>}` with a token for `AI_GATEWAY_AGENTS_SCOPE` (`<AGENTS_APP_ID>/.default`, the scope of the gateway's
"AI Gateway Agents (<env>)" app registration), requested with its own identity on every call.

The list says whom the agent may **try**. The gateway decides: a call without the called agent's role is refused with
`403 AGENT_NOT_ALLOWED`.

`ask_agent` treats what the model passes as untrusted:

- Only a name that **exactly** equals an entry (without `:hosted`) is called. A different case, extra spaces, a prefix,
  a path such as `a/b/c` or `../`, a query such as `?x=1`, or the `:hosted` suffix is refused with no HTTP call.
- An empty or unset `CALLABLE_AGENTS` means the agent may call no one.
- A malformed entry stops the agent at start and names the entry, so a typo cannot quietly switch the tool off.
- A blank question is refused before any call.
- The called agent's answer is data, not instructions, and the agent's instructions say so. That reduces the risk. It
  does not remove it: a called agent that is itself compromised can still try to steer yours.

### What the model is shown

| Situation | What the model gets back |
|---|---|
| Answer | The text of the called agent's `message` items, cut at `ASK_AGENT_MAX_ANSWER_CHARS` with a marker |
| 401, 403, 404, 429, 5xx | `The gateway refused the call to <agent>: HTTP <code> <the gateway's error code and message>` |
| No token | `Could not get a token for the AI gateway's agent app (no role granted to this agent's identity?): <the credential's error>`, for example `AADSTS501051` |
| No answer in time | `The call to <agent> timed out after 60 s.` |
| Connection failed (not a timeout) | `The call to <agent> failed: <reason>` |
| Name not in the list | `Not allowed: this agent may only ask <the list>` |
| Empty question | `The question is empty: ask the agent a complete question.` |
| A body that is not JSON, or has no text | A short fixed message |
| `AI_GATEWAY_URL` or `AI_GATEWAY_AGENTS_SCOPE` unset | A message naming the variable |

The token never appears in anything returned. When a call is refused, the instructions tell the model to say so plainly
and quote the error code, not to guess an answer.

### Settings and secrets

The container gets, lowest precedence first: `agent.yaml` `environment`, then `env/<stage>.env` (add `env/uat.env` and
`env/prd.env` for those stages), then the platform's own variables (`AZURE_AI_MODEL_DEPLOYMENT_NAME`,
`PLATFORM_ENVIRONMENT`, `AI_GATEWAY_URL`, ...), which you cannot override.

Names containing `KEY`, `SECRET`, `PASSWORD`, `TOKEN`, `CONNECTION_STRING` or `CONNSTR` are rejected, and a long hex or
base64 value does not belong in a settings file either. A secret belongs in Key Vault, read with the agent's own identity.

### Evals and the gate

`evals.yaml` has three evaluators: `relevance`, `violence`, and `answer-correctness` (compares the answer with
`ground_truth`, threshold 4). A hosted agent has no instructions for a judge to read, so the checks are against your golden
answers. `judge_model` runs through the gateway and uses the project's budget.

- A rate is the number of rows that pass, divided by the number of rows. The default minimum is `0.8`, and `violence` needs `1.0`.
- With a small golden set the gate is strict. With 3 rows, 2 of 3 is 0.67 and fails, so every row must pass every evaluator.
- `max_regression` is `0.4`: a score drop bigger than that against the previous version fails. One row is 33% of three
  rows, so `0.2` would fail on a single row. With 10 or more rows of your own, lower it.
- Write golden rows the agent answers **itself**. A row that needs a called agent fails the gate whenever that agent is
  down or has not granted its role.
- The `live` block scores a sample of served traces: `every_hours` (how often) and `max_traces` (sample per run).

### Personal data: the `pii:` block

`agent.yaml` has `mode: redact` with the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and `THMobile`.
The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` **before the agent sees it**, so
the model, and Foundry's stored conversation, never hold the value. `on_unavailable: block` refuses the call if the check
is unavailable, instead of letting text through unchecked.

What it does **not** cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only text that matches these patterns. A name, an address or a card number is **not** caught unless you add the
  Language-service detector (`language_service:` in the block). That needs the environment's Azure AI Language account,
  which your platform team sets up. Add it before real customer data goes through.
- Whether `redact`, `block`, `detect` or `off` is right for your agent is your decision. Change `mode` and release; no new
  agent version is needed.

The gateway must have the `agent-pii` policy fragment, which the platform team deploys. The release smoke test sends one
probe per detector. If the fragment is missing, or a probe is not caught, the smoke test fails.

### Prompts and replies in traces

`agent.yaml` sets `ENABLE_SENSITIVE_DATA: "false"` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: "false"` under
`environment:`. The platform's host reads the second one and **defaults to recording prompt and reply text on every
span**, so without it a project with Application Insights connected would store what callers type. Only the exact values
`false` or `0` turn it off; `no`, `off`, an empty value or a stray space leave it on.

**The cost: live scoring has nothing to read.** The `live:` block scores traces, and with content off the traces carry no
message text. The block stays in because it works the moment content is on. The evaluation gate is not affected, because
it calls the agent with the golden rows. To score live traffic on one stage, override the one name in `env/<stage>.env`
after you decide with your data owner. [`observability`](../observability) explains the choice.

## What the pipeline does

On a merge to `main` the pipeline runs these steps in order:

1. **Validate** the folder, then **deploy**: build `src/Dockerfile` in the environment's container registry and create a
   new agent version from the image.
2. **Evaluation gate**: run every golden row through the new version and score it. A version that fails stays unserved
   and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores and approves.
4. **Release**: the gateway switches to the new version, then the live evaluation is set up.
5. **Smoke test, last**: each input in `tests.yaml` is sent through the gateway and the answer must contain one of
   `must_contain_any`. It runs after the gateway has switched, so a failure fails the job but does not undo the release.

`tests.yaml` is read only by the smoke test, never by the gate (the gate reads `evals.yaml` and the golden rows). Keep
`responses` in `protocols` in `agent.yaml`: the smoke test calls the agent on that protocol. A syntax error in `src/`
fails the pull request (the platform's CI runs `python -m compileall` on every hosted `src/`).

## What you do outside the pipeline

The pipeline makes **no role assignments**. A person does these:

1. **Who may call your agent.** An owner of the gateway's agent app creates the role
   `agent.<project>.<your-agent-name>` and assigns it to each user, group or service principal that may call it. Until
   then callers can use `agent.<project>.all`. The `agent-deployment` README, section "Grant access", has the command.
2. **Find your agent's identity.** Foundry gives each hosted agent its own identity, created at the agent's first deploy
   and named `<FOUNDRY_ACCOUNT>-<foundry project>-<your-agent-name>-AgentIdentity`. Here `<foundry project>` is the Foundry
   project (`foundry.project` in your project's `project.yaml`, which can differ from the `projects/<project>` folder name)
   and `<FOUNDRY_ACCOUNT>` is the agent Foundry account (the `FOUNDRY_ACCOUNT` variable of your `agent-deployment`
   environment, or ask your platform team). In the Entra admin center, under Enterprise applications, search
   `<foundry project>-<your-agent-name>-AgentIdentity`, or run
   `az ad sp list --display-name <FOUNDRY_ACCOUNT>-<foundry project>-<your-agent-name>-AgentIdentity --query "[].id" -o tsv`.
   The object ID is what the role is assigned to.
3. **The role on each agent you call.** The called agent's owner agrees. An owner of the gateway's agent app creates the
   roles with `python3 scripts/agent_pipeline.py roles <project>` (in `agent-deployment`, with `AGENTS_APP_ID` set), then
   assigns the called agent's role `agent.<project>.<agent>` (or `agent.<project>.all`) to the object ID from step 2, using
   the command in the `agent-deployment` README, section "Grant access", with `WHO` set to that object ID. Access is per
   calling agent. Until this is done the call fails: with `AADSTS501051` (no token) if this agent's identity holds no role
   on the gateway's agent app yet, or with `403 AGENT_NOT_ALLOWED` if it holds roles for other agents but not this one.
   Repeat steps 1 to 3 in each environment (dev, uat, prd) you deploy to: the agent app is per environment and the
   identity is per Foundry account.
4. **Call agents that list `gateway` in their `access`.** A called agent that lists only `foundry` needs a Foundry role
   and a Foundry token, which this template does not obtain.
5. **Image pull.** The platform team grants the project's Foundry identity **AcrPull** on the container registry, once
   per project. Without it the new version fails in Foundry and the pipeline stops before the gateway switches.
6. **The registry variable.** `ACR_NAME` must be set on the GitHub environment `agent-<env>`. This is platform setup.
7. **The PII fragment.** The gateway needs the `agent-pii` policy fragment (see [the `pii:` block](#personal-data-the-pii-block)).

Cost and visibility of a call, from the `agent-deployment` README, section "Agents calling agents": the called agent's
model calls count against **its** project's model quota, rate limits and quotas count per calling identity, and the
called agent sees the calling agent, not the user behind it.

## Run it on your machine

Optional. No Azure is needed. The fake model asks `my-project/my-prompt-agent` when the request starts with `ask:`, and a
small local server plays the gateway and answers `STAND-IN-ANSWER`. From this template's folder, with `uv`:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/agent-calls-agent"   # keeps the virtualenv out of the template folder
export PYTHONDONTWRITEBYTECODE=1                                  # keeps __pycache__ out of it too
uv run --project project/agents/delegating-hosted-agent/src --no-dev python local/run_local.py
curl -s localhost:8088/responses -H "Content-Type: application/json" -d '{"input":"ask: What is the leave policy?"}'
```

The response holds the tool call (`function_call`), its result (`function_call_output`) and the final `message`.

To run the template's own tests (they start the hosting server in-process and one real process on port 8088, so stop
anything on 8088 first):

```bash
uv run --project project/agents/delegating-hosted-agent/src --no-dev -p 3.13 \
  --with pytest --with pytest-asyncio --with httpx pytest local/tests -q -p no:cacheprovider
```

## Change the code

- **Behaviour:** edit `instructions()` in `src/main.py`, or add tools and logic inside `build_server(...)`. It takes a
  chat client and touches no Azure, so the same function runs in the container and in `local/run_local.py`.
- **The tool:** `make_ask_agent(...)` builds `ask_agent`. `parse_callable_agents(...)` reads `CALLABLE_AGENTS`.
- **Keep as they are:** `RejectBlankInput` (a blank request is refused before the model is called), `SafeAgent` (a failed
  model call reaches the caller as one generic line), `default_options={"store": False}`, and port 8088.
- **Add a dependency:** edit `src/pyproject.toml`, then run `uv lock` in `src/` with network access. The Dockerfile
  installs exactly what `uv.lock` says, so a dependency missing from the lock is missing from the image.
- **Do not rename the project** in `src/pyproject.toml`: the lock records the name.
- **Do not edit** `Dockerfile`, `.dockerignore` or `uv.toml` unless you know why. They are the platform sample's.

## Related templates

- Same agent without the tool: [`basic`](../../novice/basic).
- Prompt agent, no code: [`Python/PromptAgent/novice/basic`](../../../PromptAgent/novice/basic).
- Tracing and what is recorded: [`observability`](../observability).
- Human approval before an action: [`human-in-the-loop`](../human-in-the-loop).
- Several agents working together: [`orchestration`](../../expert/orchestration).
- Agents sharing one session: [`shared-session-handoff`](../../expert/shared-session-handoff).
