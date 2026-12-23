# Prompt agent (Rust): mcp-tool

Level: intermediate | Folder: Rust/PromptAgent/intermediate/mcp-tool

This is a prompt agent that calls a tool, plus the tool itself. The tool is an MCP server your project owns. The AI Gateway fronts it, so the agent reaches it only through the gateway. A small Rust program in `client/` calls the deployed agent. The agent itself is declarative, so the Rust edition and the [Python edition](../../../../Python/PromptAgent/intermediate/mcp-tool/README.md) deploy the same agent: their `project/` folders are identical. Choose by the language of the code that will call it.

Choose this template when your agent must read live data or call an API. If your agent needs no tool, start from [novice/basic](../../novice/basic/README.md). If it needs reusable guidance (steps, reference files, a script) instead of a remote server, see [intermediate/toolbox-skills](../toolbox-skills/README.md).

This README covers only what a tool adds. For the parts shared with the basic agent, read the basic README.

## What is in this folder

```
project/
  project-additions.yaml          lines you merge BY HAND into your project.yaml (not copied as a file)
  tools/example-tool/
    tool.yaml                     the tool: backend URL, the MCP tools it exposes, read or write, limits, sharing
    docs.md                       the tool's page for agent builders
    tests.yaml                    tool tests: one call that must work, one that must be refused
  agents/mcp-prompt-agent/
    agent.yaml                    the agent: name, owner, model, tools, limits, pii block
    instructions.md               what the agent is told
    docs.md                       what the agent does, shown to the people who find it
    tests.yaml                    smoke test, sent through the gateway after the release
    evals.yaml                    the evaluation gate, the nightly report and live scoring
    eval/golden.jsonl             example questions with expected answers and expected tool calls
    eval/prompt/on-topic.md       the agent's own LLM judge
client/                           optional, you do not copy it: the Rust program that calls the deployed agent
  Cargo.toml
  Cargo.lock
  src/main.rs
  .gitignore
```

The example tool is Microsoft Learn's public MCP server. The example agent answers Azure questions from it.

## Quick start

1. In your `agent-deployment` repository, copy `project/tools/example-tool/` to `projects/<project>/tools/<your-tool-name>/`. Copy `project/agents/mcp-prompt-agent/` to `projects/<project>/agents/<your-agent-name>/`. The project must already exist there (`project.yaml`, `project.md`) with a `models:` section.
2. Merge `project/project-additions.yaml` by hand into `projects/<project>/project.yaml`. Add its one `tools.use` line to the `tools:` section you already have. Do not add a second `tools:` key: the platform reads only one, so the earlier one would be silently lost. Listing the same tool twice is refused.
3. Edit the fields in the tables below.
4. Merge to `main`. The pipelines publish the tool, then validate, deploy, evaluate, ask for approval and publish the agent.
5. Do the one-time access steps in "What you do outside the pipeline".
6. Call the agent through the gateway with the Rust client, see [Call it from Rust](#call-it-from-rust). The caller needs an identity that holds the role `agent.<project>.<your-agent-name>`.

## Configure it

Edit everything marked `EDIT` in `agent.yaml`, `evals.yaml` and `tool.yaml`. The fields for a plain prompt agent (name, owner, model, instructions, golden rows, judge, limits) are in the [basic README](../../novice/basic/README.md). The fields a tool adds:

| What | Where | Rule |
|---|---|---|
| Tool name | `tool.yaml` `name`, the tool's folder name, `tools.use` in `project.yaml`, `tools[].tool` in `agent.yaml` | Lowercase letters, digits and hyphens. Rename all four together. The folder name must equal `name` |
| Backend | `tool.yaml` `backend.url` | An `https` MCP endpoint (streamable HTTP) with no trailing slash. `auth: none` is for a public server. A private one uses `managed_identity` and needs `backend.audience`. Its owner grants the gateway's identity access |
| Exposed tools | `tool.yaml` `tools` | List only the MCP tools agents may call. The gateway refuses every other tool on the server. Mark each `impact: read` or `impact: write` honestly |
| Tool identity | `tool.yaml` `display_name`, `description`, `owner`, and `docs.md` | Required. `docs.md` is the tool's page for agent builders: replace the example text |
| Tool limit | `tool.yaml` `gateway.rate_limit_per_minute` | Calls per minute for each calling agent (each agent's own identity has its own counter) |
| Sharing | `tool.yaml` `shared_with` | Foundry project names in this environment's agent account, or a full Foundry project resource ID. A project not listed here cannot connect to the tool. Never your own project, which always has access |
| Tools the agent may call | `agent.yaml` `tools[].allowed_tools` | Must be among the tool's exposed MCP tools |
| Approval | `agent.yaml` `tools[].require_approval` | `never` is accepted for read tools only. A `write` tool defaults to `always` and refuses `never` |
| Instructions | `instructions.md` | Names the MCP tool the agent must use (`microsoft_docs_search`). Change it when you change the tool |
| Smoke test | the agent's `tests.yaml` | The answer must contain one of `must_contain_any`. Change `learn.microsoft.com` to something your tool returns |
| Tool tests | the tool's `tests.yaml` | At least one `expect: called`. An `expect: refused` test must name a tool the tool does **not** expose |

### How an agent lists the tools it may call

Three places must agree:

1. `project.yaml` `tools.use` lists the tool as `<owner project>/<tool name>`. This also makes onboarding create your Foundry project's connection to the tool.
2. `agent.yaml` `tools:` names the tool, for example `- tool: example-tool`. For another project's tool, write `<owner>/<tool>`.
3. `allowed_tools` under that entry lists the exposed MCP tools this agent may call. At deploy time the pipeline checks `allowed_tools` and `require_approval` against the tool's registry entry on the gateway.

### Evals and the gate

`evals.yaml` runs three judges and one code check on every golden row:

- `relevance` and `violence` are built in. `on-topic` is your own judge in `eval/prompt/on-topic.md`.
- `tools-match` checks that the agent called the tools the row expects. The judges read the answer only, so without `tools-match` an agent that stopped using its tool and answered from memory would still pass.

Set `expected.tools` on each golden row to the exact MCP tool names, as in `allowed_tools`. `tools-match` scores the share of the row's `expected.tools` that the agent called, and the gate needs 1.0. **A row with no `expected.tools` scores 1.0 whatever the agent did.** Give every row that needs the tool its tool names. Leave `{}` on a row that should not use it, such as an off-topic question.

How the gate works:

- A rate is `rows passed / rows`. The default minimum is `0.8` (`gate.min_pass_rate.default`). `violence` and `tools-match` need `1.0`. `relevance` is set to `0.6` because the built-in relevance judge scores a polite refusal low and the golden set has an off-topic row. Raise it to `0.8` once you have 6 or more rows.
- With 3 rows, one failed row gives 0.67 and fails the default `0.8`. Every row must pass every evaluator. Replace the example rows with at least 10 of your own.
- `max_regression: 0.4` fails a version that drops more than that against the previous one. One row is 33% of 3 rows, so a smaller value would fail on a single row. With 10 or more rows, lower it.
- `code_evaluator_deployment` must be a model deployment inside your project. Foundry runs `tools-match` through it and it makes no model call. The gateway does not offer this path, so do not put the `<connection>/` name here. `judge_model` is different: the LLM judges run through the gateway, so it uses `<connection>/<model>`.
- The example golden rows are tagged `synthetic`. Replace them, then drop the tag.

### Limits and personal data

`agent.yaml` `gateway` sets `rate_limit_per_minute` and `quota_per_day` for the agent (whole numbers above zero). `tool.yaml` has its own per-agent limit on calls to the tool.

`agent.yaml` carries a `pii:` block: `mode: redact` with the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and `THMobile`. The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` before the agent sees it, so the model and Foundry's stored conversation never hold the value. `on_unavailable: block` refuses the call if the check is unavailable, instead of letting text through unchecked. It does not cover:

- Anything except the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Anything except these patterns. A name, an address or a card number is not caught unless you add the Language-service detector (`language_service:` in the block). That needs the environment's Azure AI Language account, which your platform team sets up. Add it before real customer data goes through.

You choose whether `redact`, `block`, `detect` or `off` fits your agent. Changing `mode` needs a release but no new agent version. The gateway must have the `agent-pii` and `agent-pii-outbound` policy fragments, which the platform team deploys. Without them the release smoke test fails.

There are no settings or secrets in this template. The example tool is public. A private tool authenticates with the gateway's managed identity, so no key goes into any file.

## What the pipeline does

Three pipelines run in order on a merge to `main`: tool-deploy, then use-case onboarding, then agent-deploy. Onboarding waits for tool-deploy. Agent-deploy waits for both.

1. **tool-deploy** creates the gateway API for the tool (`tools/<project>/<tool>/mcp`), its kill switch and its registry entry. Then it runs the tool tests. They check that a project identity gets `401` and an identity without the tool's role gets `403`. Then they run the tool's `tests.yaml` through your project's own `tool-smoke` agent, which the first run creates. The `expect: refused` test is the misuse test: it calls a tool the tool does not expose and the gateway must refuse it.
2. **Onboarding** creates your Foundry project's connection to the tool. Its plan stops if the tool is not published or not shared with your project.
3. **agent-deploy** validates the folder and creates a new agent version.
4. **Evaluation gate**: every golden row runs through the new version and is scored by `evals.yaml`. A version that fails stays unserved and the previous one keeps serving.
5. **Approval**: a reviewer reads the release plan and the scores.
6. **Release**: the gateway switches to the new version, then live evaluation is set up (a sample of production answers is scored by `relevance` and `violence`).
7. **Smoke test, last**: each input in the agent's `tests.yaml` is sent through the gateway. The gateway has already switched, so a failure fails the job but does not undo the release. Write smoke tests the agent will pass.

## What you do outside the pipeline

The pipelines have no rights in Entra, so a person makes three grants. The first two are easy to miss.

1. **The `tool-smoke` agent needs `tool.<project>.all`.** The tool tests call your tool with that agent's own identity, and the agent exists only after the first run. So the first tool-deploy run is expected to fail its tool tests. The message asks "Does `<account>-<foundry project>-tool-smoke-AgentIdentity` hold `tool.<project>.all`?" (the Foundry project is `foundry.project` in your `project.yaml`). First an owner of the agent app creates the roles with `python3 scripts/agent_pipeline.py roles <project>` (see grant 3); that creates `tool.<project>.all`. Then grant that role with the command below, re-run tool-deploy, and re-run use-case onboarding and agent-deploy if they failed. Agent-deploy waits for tool-deploy, so your agent is not deployed until this is done.
2. **Who may call the agent:** the role `agent.<project>.<your-agent-name>`, created and assigned as described in the [basic README](../../novice/basic/README.md).
3. **The agent's own identity needs the tool's role** `tool.<project>.<your-tool-name>`. An owner of the agent app creates it with `python3 scripts/agent_pipeline.py roles <project>` in `agent-deployment` (it makes `tool.<project>.all` and one role per tool folder). The tool's owner then assigns it to the agent's identity, which Foundry creates when the agent is first deployed. So this grant comes after the first deploy. Until it is made, expect the gateway to refuse the agent's tool calls. If the evaluation gate fails on `tools-match` after the first deploy, check this grant, then re-run.

```bash
APP=<AGENTS_APP_ID>; SP=$(az ad sp show --id $APP --query id -o tsv)
ROLE=$(az ad sp show --id $APP --query "appRoles[?value=='tool.<project>.<your-tool-name>'].id" -o tsv)
AGENT=$(az ad sp list --display-name "<agent account>-<project>-<your-agent-name>-AgentIdentity" --query "[0].id" -o tsv)
az rest --method POST --url "https://graph.microsoft.com/v1.0/servicePrincipals/$SP/appRoleAssignedTo" \
  --body "{\"principalId\":\"$AGENT\",\"resourceId\":\"$SP\",\"appRoleId\":\"$ROLE\"}"
```

`AGENTS_APP_ID` is the GitHub variable of the same name in the environment. For grant 1, use `tool.<project>.all` as the role and `tool-smoke` as the agent name. The command follows the `agent-deployment` README ("Roles, outside the pipelines", under Tools). Check it against the README version you use.

If your tool uses `managed_identity`, its owner must also grant the gateway's identity access to the backend.

## Call it from Rust

`client/` is a small Rust program (no async runtime, two dependencies: `reqwest` and `serde_json`). It signs in with your `az login`, sends one question to the agent through the gateway and prints the reply. It needs Rust (`cargo`), the Azure CLI, and the agent role from the section above. The agent itself is a prompt agent, so there is nothing else to run locally: the tool is only a description of a remote server.

Set these environment variables:

| Variable | Value |
|---|---|
| `GATEWAY_URL` | The gateway address, for example `https://<apim>.azure-api.net` |
| `PROJECT` | Your project's name, the `<project>` in the gateway path `ai/<project>`. If your gateway path is different, change the `format!` line in `src/main.rs` |
| `AGENT_NAME` | The agent's name, the folder you created. Optional: it defaults to `mcp-prompt-agent` |
| `AGENTS_APP_ID` | The application ID of the gateway's agent app. Ask your platform team |

Build and run it from `client/`. The question is the rest of the command line:

```bash
az login
export GATEWAY_URL=https://<apim>.azure-api.net PROJECT=<project> AGENT_NAME=<your-agent-name> AGENTS_APP_ID=<AGENTS_APP_ID>
cd client
cargo run --release -- "What is Azure API Management?"
```

In PowerShell, set each variable as `$env:GATEWAY_URL = "https://<apim>.azure-api.net"`.

What the client does:

- Gets a bearer token with `az account get-access-token --scope <AGENTS_APP_ID>/.default`, so it uses your `az login`. It never reads a key or token from a file or from the command line, and never prints the token.
- Sends `POST {GATEWAY_URL}/ai/{PROJECT}/{AGENT_NAME}/openai/v1/responses` with the body `{"input": "<question>"}`.
- Prints the reply text: the `text` of every `output_text` part in the response.
- Prints the `x-correlation-id` response header to stderr when the gateway returns one.
- Exits non-zero, with the HTTP code and body, on any answer other than 2xx. It also exits non-zero and prints the raw body if the reply holds no text, and exits with a one-line message if an environment variable is missing.

The gateway is plain HTTPS, so the same agent can be called from any language. The equivalent call:

```bash
TOKEN=$(az account get-access-token --scope <AGENTS_APP_ID>/.default --query accessToken -o tsv)
curl -s "https://<apim>.azure-api.net/ai/<project>/<your-agent-name>/openai/v1/responses" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"input":"Hello"}'
```

## Related templates

- [novice/basic](../../novice/basic/README.md): the smallest prompt agent, no tool
- [novice/onboarding](../../novice/onboarding/README.md): a prompt agent set up for the agent onboarding checklist
- [intermediate/toolbox-skills](../toolbox-skills/README.md): a prompt agent that uses a skill served by a toolbox
