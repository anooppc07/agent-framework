# Hosted agent: observability

Level: intermediate | Folder: Python/HostedAgent/intermediate/observability

A hosted agent (your Python code, built on Microsoft Agent Framework, in a container) with tracing switched on and
prompt and reply text kept out of the traces. It is the [basic hosted agent](../../novice/basic/README.md) plus one
example tool (`get_ticket_status`) and one added setting, `ENABLE_INSTRUMENTATION`, which creates the spans. Basic already
keeps prompt and reply text out of traces.

Choose it when you want the agent run and each tool call to appear as spans in Application Insights, and need to decide
what the traces hold. If you do not need that, start from the [basic hosted agent](../../novice/basic/README.md). If
instructions and a model are enough, use a [prompt agent](../../../PromptAgent/novice/basic/README.md). If your agent
must call another agent, see [agent-calls-agent](../agent-calls-agent/README.md). If a person must approve a step, see
[human-in-the-loop](../human-in-the-loop/README.md).

This guide covers what is different here. Everything else works as in the basic guide, and each topic below links to it.

## What is in this folder

```
project/
  agents/observability-hosted-agent/     copy this folder
    agent.yaml          the agent: name, owner, model, size, protocol, limits, tracing settings, pii block
    env/dev.env         non-secret settings for dev (one file per stage); has a commented-out line that turns content capture on
    docs.md             what the agent does, shown to the people who find it
    tests.yaml          smoke tests, sent through the gateway after the release
    evals.yaml          the evaluation gate and live scoring of traces
    eval/golden.jsonl   3 example questions with expected answers (tagged "synthetic")
    src/                the container build context
      main.py           the agent: build_server(client) holds the behaviour, main() builds the real client
      Dockerfile  .dockerignore  uv.toml  pyproject.toml  uv.lock    build files; edit only to add a dependency (see Change the code)
local/                  optional: run it on your machine with a fake model; you do not copy it
```

## Quick start

1. Copy `project/agents/observability-hosted-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) with a `models:`
   section.
2. Edit the fields in [Configure it](#configure-it).
3. Merge to `main`. The pipeline validates, builds the image, deploys, evaluates, asks for approval and publishes. See
   [What the pipeline does](#what-the-pipeline-does).
4. Do the one-time steps in [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call the agent through the gateway:
   `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/responses`.

## Configure it

Everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, and `observability-hosted-agent` in the `evals.yaml` dataset name | Lowercase letters, digits and hyphens. The folder name must equal `name` |
| Display name, description | `agent.yaml` `display_name`, `description`; `docs.md` | Say what your agent does. Replace the example text in `docs.md`, including its owner line |
| Owner | `agent.yaml` `owner` | Your team |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder. The example names `gpt-5.4-mini`: use a model your project allows, or every model call fails |
| Behaviour | `src/main.py` `INSTRUCTIONS` and the code around it | This is the agent. A hosted agent has no `instructions_file` |
| The tool | `src/main.py` `get_ticket_status`, and `tools=[...]` in `build_server` | An example that returns a fixed string. Replace it with a call to one of your project's tools, or delete the function and the `tools=` line |
| Size | `agent.yaml` `cpu` and `memory` | One of `0.25/0.5Gi`, `0.5/1Gi`, `1/2Gi`, `2/4Gi` |
| Golden rows | `eval/golden.jsonl` | Replace all three. They are synthetic examples and do not test your agent. At least 3 rows. Keep `id`, `query` and `ground_truth`. Drop the `synthetic` tag once the rows are yours |
| Smoke test | `tests.yaml` | `input` plus `must_contain_any`. Write a test the agent will pass |
| Settings | `env/dev.env` | Non-secret `KEY=VALUE` only. Add `env/uat.env` and `env/prd.env` for those stages. See [Settings and secrets](../../novice/basic/README.md#settings-and-secrets) |
| Limits | `agent.yaml` `gateway` (`rate_limit_per_minute: 30`, `quota_per_day: 500`) | Whole numbers above zero |
| Tracing | `agent.yaml` `environment` | See [Content in traces](#content-in-traces) |

These work as in the basic guide, with the paths of this folder:

- Settings and secrets: [basic](../../novice/basic/README.md#settings-and-secrets).
- The `pii:` block (`mode: redact`, the Thai patterns, what it does not cover):
  [basic](../../novice/basic/README.md#personal-data-the-pii-block).
- Evals, the gate and the `evals.yaml` thresholds: [basic](../../novice/basic/README.md#evals-and-the-gate).

### Content in traces

Tracing is on and prompt text is kept out. Foundry sends a hosted agent's traces to the Application Insights resource
connected to the **project**. When the project has one, Foundry puts `APPLICATIONINSIGHTS_CONNECTION_STRING` into the
container itself. The hosting library bundles OpenTelemetry, so the agent emits traces with no tracing code. The
pipeline sets no Application Insights variable and creates no Application Insights resource. If the project has none
connected, nothing is exported and the agent works normally.

Three settings in `agent.yaml` `environment` decide what a trace holds:

| Setting | Value | What it does |
|---|---|---|
| `ENABLE_INSTRUMENTATION` | `"true"` | Creates spans: the agent run and each tool call. This is the setting this template adds to basic |
| `ENABLE_SENSITIVE_DATA` | `"false"` | Agent Framework's own switch for message and tool text |
| `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` | `"false"` | The one that does the work on the platform's host |

**What stays recorded with content off.** A trace still shows that a request happened: the agent name, timing, each
tool call's name, and errors. It does not hold the prompt, the reply, or a tool call's arguments and results.

What the settings mean in practice:

- **The OTEL setting is the one that matters.** The host treats it as true when it is missing, and then records prompt
  and reply text (in `gen_ai.input.messages` and `gen_ai.output.messages`) whatever `ENABLE_SENSITIVE_DATA` says. Setting
  only `ENABLE_SENSITIVE_DATA=false` does not keep content out. Keep both lines.
- **Only `false` and `0` turn capture off.** `no`, `off`, an empty value or a value with a stray space leave it on,
  silently. Type it exactly. A typo here is a leak.
- **`ENABLE_SENSITIVE_DATA` adds only tool arguments and results**, and only when both settings are `true`.
- **Error text is still recorded.** When a model call fails, the exception text is recorded on the trace even with
  content off (as an exception event). The caller sees one generic line; the trace keeps the real error for the
  operator. It can hold a URL or a request id. It is not a prompt or an answer.
- **After you upgrade the hosting library**, re-check. These values describe the version locked in `src/uv.lock`.
  After you upgrade `agent-framework-foundry-hosting`, confirm that prompts are still absent from a trace before you
  release.
- **A hosted agent built from anything else** needs these same lines if you want content kept out.
- **Never set `APPLICATIONINSIGHTS_CONNECTION_STRING`.** Foundry injects it, and the pipeline rejects names containing
  `CONNECTION_STRING`.

**The cost: live scoring has nothing to read.** The platform's live evaluation of a hosted agent samples traces from
Application Insights and judges the message text in them. With content off, a live run has nothing to score. The
evaluation gate before release is not affected: it calls the agent with your golden rows.

| You want | Do this |
|---|---|
| Prompts never in traces, anywhere (the default here) | Nothing. Live scoring of this agent has nothing to read |
| Live scoring on dev only, with content in dev traces | In `env/dev.env`, remove the `#` from `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`. `env/<stage>.env` wins over `agent.yaml` for that stage, so `uat` and `prd` stay off |
| Live scoring on another stage, such as `uat` or `prd` | Decide with your data owner first. Then create `env/<stage>.env` (for example `env/uat.env`) containing the line `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`. Leave `ENABLE_SENSITIVE_DATA` as it is |
| A stage that holds real customer text | As above, and protect the table first (`protectGenAISensitiveData`, Protected table level). The traces then hold what callers typed, readable by anyone with the reader roles below. Tell the people who hold them |

### The `live:` block

A hosted agent uses `every_hours` and `max_traces`. `sampling_rate` and `max_hourly_runs` belong to prompt agents and are
rejected. The block scores `relevance` and `violence` on traces. With content off those traces carry no message text,
so a live run has nothing to judge. The block is left in because it works as soon as you turn content on for a stage. A
quiet hour is skipped.

### The example tool

`get_ticket_status` in `src/main.py` returns a fixed string, so you can see a tool call as its own span. It is passed to
the agent with `tools=[...]` in `build_server`. Replace the body with a call to one of your project's tools, or delete the
function and the `tools=` line. The span records the tool's name; its arguments and results appear only when content is on.

## What the pipeline does

The steps are the same as in [basic](../../novice/basic/README.md#what-the-pipeline-does): validate, build and deploy,
evaluation gate, approval, release, then the smoke test last. One difference to know here: the gate does not read
traces, so a tracing setting cannot make a version fail it.

## What you do outside the pipeline

The pipeline makes no role assignments and creates no Application Insights resource. Three steps belong to this
template:

1. **Connect Application Insights to the project**, once, in the Foundry portal (Build, Agents, Traces): connect an
   Application Insights resource to the project. Until you do, nothing exports, the agent runs normally, and its log says
   `appinsights_configured=False`. Read traces afterwards on the same Traces page, once readers hold the roles in step 2.
2. **Who reads traces.** Grant them **Log Analytics Reader** on the connected resource, plus **Privileged Monitoring
   Data Reader** if the tables are protected. Access to the agent alone does not grant it.
3. **If you turn content on for a stage**, protect the table first and tell the people who hold the reader roles what
   they will now be able to read.

The caller role, image pull, the registry variable and the PII fragment are set up as in
[basic](../../novice/basic/README.md#what-you-do-outside-the-pipeline).

## Run it on your machine

Optional. No Azure is needed: the fake model answers `FAKE-REPLY`. From this template's folder, with `uv`:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/observability-hosted"   # keeps the virtualenv out of the template folder
export PYTHONDONTWRITEBYTECODE=1                                    # keeps __pycache__ out of it too
uv run --project project/agents/observability-hosted-agent/src --no-dev python local/run_local.py
curl -s localhost:8088/responses -H "Content-Type: application/json" -d '{"input":"Reply with the single word OK."}'
```

It runs the same `build_server()` as the container. With no `APPLICATIONINSIGHTS_CONNECTION_STRING` nothing exports. More
in [basic](../../novice/basic/README.md#run-it-on-your-machine).

## Change the code

Changing `INSTRUCTIONS`, `build_server(client)`, the blank-request refusal, the generic error line and adding a
dependency work as in [basic](../../novice/basic/README.md#change-the-code). The one addition here is the example tool
(see [The example tool](#the-example-tool)). Editing `src/pyproject.toml` to add a dependency is the one reason to touch
the build files; run `uv lock` in `src/` afterwards.

## Related templates

- [Basic hosted agent](../../novice/basic/README.md): the same agent without the example tool and without
  `ENABLE_INSTRUMENTATION` (it already keeps content out of traces).
- [agent-calls-agent](../agent-calls-agent/README.md): a hosted agent that calls another agent.
- [human-in-the-loop](../human-in-the-loop/README.md): a hosted agent that waits for a person's approval.
- [orchestration](../../expert/orchestration/README.md): several agents coordinated by one.
- [shared-session-handoff](../../expert/shared-session-handoff/README.md): agents sharing one session.
- [Prompt agent, basic](../../../PromptAgent/novice/basic/README.md): no code, instructions and a model only.
