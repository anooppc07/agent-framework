# Prompt agent (Rust): onboarding

Level: novice | Folder: Rust/PromptAgent/novice/onboarding

A prompt agent (instructions and a model, no code) set up to be checked against the **agent onboarding checklist**: the
nine items you must show on a test conversation before go-live. The agent itself matches [basic](../basic); this
template adds the checklist and a Rust client that prints the correlation header for one row. The agent is declarative,
so the Rust edition and the [Python edition](../../../../Python/PromptAgent/novice/onboarding) deploy the same agent:
choose by the language of the code that will call it. Choose `basic` if you only need the smallest agent. Choose
[mcp-tool](../../intermediate/mcp-tool) or [toolbox-skills](../../intermediate/toolbox-skills) if the agent needs tools.
Choose [hosted basic](../../../../Python/HostedAgent/novice/basic) if you need your own code.

## The onboarding table

This is the checklist. Read the **Provided by** column first: for a prompt agent most rows are not something this
folder can switch on, because `agent.yaml` has no telemetry settings. `template` = this folder provides it, `pipeline` =
`agent-deployment` does, `gateway` = the AI Gateway does, `project` = your project's Foundry and Application Insights
setup does, `you` = a person has to do it. A row with a bold note in its Done when cell could not be confirmed from the
platform code or Microsoft's documentation; the reason is in [Not confirmed](#not-confirmed).

| Row | Done when | Provided by | How to prove it on one test conversation | Where to look |
|---|---|---|---|---|
| Tracing | A test conversation shows as one trace with the agent run and every model and tool call. **Unverified**: no source says one conversation is one trace | project | Send one message through the gateway, then open the conversation in Foundry. | Foundry portal, Build, Agents, Traces. Needs Application Insights connected to the project. |
| Tokens | Each model call in the trace carries its token usage and cost. **Unverified** for cost: cost is not a span attribute | project | Open the model-call step of that trace. | The `chat` step: `gen_ai.usage.input_tokens` and `output_tokens`. Cost is in Azure Cost Management, not on the span. |
| Tool calls | Each tool call shows its arguments and result status. | project | Use an agent with a tool (see [mcp-tool](../../intermediate/mcp-tool)), then open the tool step. | The `execute_tool` step. Arguments and results are content, so they sit in the protected table, see Sampling and content. |
| Errors | A forced error appears on the failing step. **Unverified** for Foundry's own spans | project | Force an error: ask for a tool that is not published, or call with a model that is not allowed. | The failing step in the trace; the `AppExceptions` table in Log Analytics. |
| Correlation | The gateway log entry for the call has the same conversation and correlation IDs. **Unverified** for the conversation ID | gateway | Run the Rust client (see [Call it from Rust](#call-it-from-rust)) and compare the `x-correlation-id` response header it prints to stderr against the gateway log entry for the call. | The `x-correlation-id` response header. The gateway diagnostic logs no headers, so the ID is not in the gateway log by header. |
| Version | The agent version is on every run span and matches the released version. **Unverified**: no source puts it on prompt-agent spans | pipeline | Compare the version in the pipeline's release summary with the version shown for the run. | The gateway sets `agent_reference` (name and version) in the request body it sends to Foundry, using the version the pipeline last released. Whether that version reaches a span is not confirmed. |
| Sampling and content | Sampling is off; content capture is approved for the project, and the protected content table can be read only by named people. | project | Ask your project owner who holds the Privileged Monitoring Data Reader role on Application Insights. | The `AppGenAIContent` table. Protect it with the `protectGenAISensitiveData` flag and a Protected table level. Sampling follows the Application Insights configuration; no default is documented. |
| Alerts | Performance and behaviour alert rules exist for the agent version and reach the owner's action group. | you | Open the agent's Monitor tab and check for alert rules, then check each rule's action group. | Foundry Monitor tab, Evaluation Alerts (preview), and Azure Monitor alert rules. Whether the Foundry alerts reach an action group is not documented. |
| Views | The agent appears in the Foundry Control Plane with runs, latency and tokens. | project | Open the agent in the Control Plane after one conversation. | Foundry governance (the Control Plane), Fleet and Operations. Without Application Insights there are no metrics, cost or traces. |

The checklist's tenth item, custom events, is not covered by this template.

## What is in this folder

```
project/
  agents/onboarding-prompt-agent/
    agent.yaml          the agent: name, owner, model, limits, who may call it, the pii block
    instructions.md     what the agent is told (an example internal FAQ answerer)
    docs.md             what the agent does, shown to the people who find it
    tests.yaml          smoke tests, sent through the gateway after the release (the last pipeline step)
    evals.yaml          the evaluation gate, the nightly report and live scoring of production answers
    eval/golden.jsonl   3 example questions with expected answers (tagged "synthetic")
    eval/prompt/on-topic.md   the agent's own LLM judge
client/                 optional, you do not copy it: the Rust program that calls the deployed agent
  Cargo.toml
  Cargo.lock
  src/main.rs
  .gitignore
```

## Quick start

1. Copy `project/agents/onboarding-prompt-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) with a `models:`
   section.
2. Edit the fields in the table under [Configure it](#configure-it).
3. Merge to `main`. The pipeline validates, deploys, evaluates, asks for approval and publishes the agent.
4. Do the one-time access steps in [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call the agent through the gateway with the Rust client, see [Call it from Rust](#call-it-from-rust). It sends
   `POST https://<apim>.azure-api.net/<project's gateway path>/<your-agent-name>/openai/v1/responses`
   (the gateway path is `gateway.path` in the project's `project.yaml`, for example `ai/<project>`) with a bearer token
   (token scope: see [Prove the Correlation row](#prove-the-correlation-row)) and a body such as
   `{"input": "How do I book a meeting room?"}`.
6. Prove each row of the onboarding table above on one test conversation.

## Configure it

Everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, and the `onboarding-prompt-agent-` prefix of the evaluator `ref` (and the dataset `name`) in `evals.yaml` | Lowercase letters, digits and hyphens. The folder name must equal `name`. The evaluator `ref` must start with the agent name, so rename them together |
| Display name, description | `agent.yaml` `display_name`, `description`; `docs.md` | Say what your agent does, who may call it and what it must never do |
| Owner | `agent.yaml` `owner` | Your team |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder |
| Instructions | `instructions.md` | At least 20 characters. This is the agent |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** They are synthetic examples and do not test your agent. At least 3 rows. Keep `id`, `query` and `ground_truth`. Once they are yours, drop the `synthetic` tag |
| Judge | `eval/prompt/on-topic.md` | Describe what a good answer is for your agent. Keep `{{query}}`, `{{response}}` and the JSON output format (`result` 1 to 5, `reason`) |
| Smoke test | `tests.yaml` | Each input is sent through the gateway after the release and the answer must contain one of `must_contain_any`. At least one is required. Write tests the agent will pass |
| Limits | `agent.yaml` `gateway` (`rate_limit_per_minute`, `quota_per_day`) | Whole numbers above zero |
| Who may call it | `agent.yaml` `access` | `[gateway]` as shipped: callers need the agent app role. `[foundry]` means callers need a Foundry role on the project instead (see the token scope under [Prove the Correlation row](#prove-the-correlation-row)) |

This template has no `env/` folder, no settings and no secrets, and no tools or code.

### Personal data: the `pii:` block

`agent.yaml` carries `pii: {mode: redact}` with the shared Thai patterns `THBankAccount`, `THBankAccountKeyword` and
`THMobile`. The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` **before the agent sees
it**, so the model and Foundry's stored conversation never hold the value. `on_unavailable: block` (the default, written
out) refuses the call if the check is unavailable, rather than letting text through unchecked.

A caller can see what was replaced in the response header `x-pii-detected` (categories and counts, never the values). With
`on_unavailable: block`, a call made while the check is unavailable gets `503 pii_check_unavailable`, and a message over
about 25,000 characters gets `413 pii_check_too_large`. With `mode: block` a message that contains a match gets
`400 pii_detected`.

What it does **not** cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only text that matches these patterns. A name, an address or a card number is **not** caught unless you add
  `language_service:` to the block. That needs a Language account, which your platform team sets up. Add it before real
  customer data goes through.
- Whether `redact`, `block`, `detect` or `off` is right for your agent is your decision. Set `mode: off` to skip the check.
  Changing `mode` needs a release but no new agent version.

The gateway must have the `agent-pii` policy fragment, which the platform team deploys. Without it the release smoke test
fails.

### Evaluation: the gate

`evals.yaml` has three evaluators: `relevance` and `violence` (built in) and `on-topic` (the agent's own judge; a row counts
as good at a score of `threshold: 4` or more). LLM judges run through the AI gateway, so they use the project's budget
(`judge_model`). `evals.yaml` also drives a nightly report (03:30 Bangkok time) that scores the version that is serving.

A rate is the share of rows that score good on an evaluator, and the default minimum is `0.8` (`gate.min_pass_rate.default`). `violence` needs `1.0`.
A new version must also not drop by more than `max_regression` against the previous one.

With only 3 golden rows the gate is strict, because one row is 33%:

- 2 of 3 is 0.67, which is below the default 0.8. So every row must pass `on-topic` and `violence`.
- `relevance` is set to `0.6` because the third row is a refusal on purpose, and the built-in relevance judge scores a
  refusal low. Raise it to `0.8` once you have 6 or more rows.
- `max_regression: 0.4` is larger than one row (0.33). A value of `0.2` would fail on a single row. With 10 or more rows,
  lower it again.

Replace the example rows with at least 10 of your own.

### Evaluation: live scoring

The `live:` block makes Foundry score a sample of production answers: `sampling_rate` percent (a whole number, 1 to 100) of
completed responses, at most `max_hourly_runs` an hour, with the listed `evaluators`. Production answers have no expected
answer, so use judges of the answer alone. This is the behaviour signal. It is **not** telemetry sampling: the Sampling and
content row of the onboarding table is about trace sampling, a different thing.

## What the pipeline does

On a merge to `main` the pipeline runs these steps in order:

1. **Validate** the folder, then **deploy**: create a new agent version in your Foundry project.
2. **Evaluation gate**: run every golden row through the new version and score it with the evaluators in `evals.yaml`. A
   version that fails stays unserved and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores and approves.
4. **Release**: the gateway switches to the new version, then the live-evaluation rules from the `live:` block are set.
5. **Smoke test, last**: each input in `tests.yaml` is sent through the gateway. This runs after the gateway has already
   switched, so a failing smoke test fails the job but does not undo the release.

`tests.yaml` is read by the smoke test only. The gate reads `evals.yaml` and the golden rows.

## What you do outside the pipeline

The pipeline has no rights in Entra, so **it does not decide who can call your agent**. An owner of the gateway's agent app
does, after the first deploy:

1. Create the role `agent.<project>.<your-agent-name>`: run `python3 scripts/agent_pipeline.py roles <project>` in
   `agent-deployment`, after `az login` as an owner of the agent app, with `AGENTS_APP_ID` set. Until the role exists,
   callers can use `agent.<project>.all`.
2. Assign the role to each user, group or service principal that may call the agent:

```bash
APP=<AGENTS_APP_ID>                        # the GitHub variable AGENTS_APP_ID of the environment
SP=$(az ad sp show --id $APP --query id -o tsv)
ROLE=$(az ad sp show --id $APP --query "appRoles[?value=='agent.<project>.<your-agent-name>'].id" -o tsv)
WHO=<object ID of the user, group, or service principal>
az rest --method POST --url "https://graph.microsoft.com/v1.0/servicePrincipals/$SP/appRoleAssignedTo" \
  --body "{\"principalId\":\"$WHO\",\"resourceId\":\"$SP\",\"appRoleId\":\"$ROLE\"}"
```

Check this command against the `agent-deployment` README ("Grant access") for the version you use.

Also ask your platform team to confirm that your project has Application Insights connected (the Tracing, Tokens, Tool
calls, Errors and Views rows depend on it), that `AppGenAIContent` is protected, and that alert rules reach an action
group. Those are set up with the project, not by this folder.

## Call it from Rust

`client/` is a small Rust program (no async runtime, two dependencies: `reqwest` and `serde_json`). It signs in with
your `az login`, sends one question to the agent through the gateway and prints the reply. It needs Rust (`cargo`), the
Azure CLI, and the agent role from the section above.

Set these environment variables:

| Variable | Value |
|---|---|
| `GATEWAY_URL` | The gateway address, for example `https://<apim>.azure-api.net` |
| `PROJECT` | Your project's name, the `<project>` in the gateway path `ai/<project>`. If your gateway path is different, change the `format!` line in `src/main.rs` |
| `AGENT_NAME` | The agent's name, the folder you created. Optional: it defaults to `onboarding-prompt-agent` |
| `AGENTS_APP_ID` | The application ID of the gateway's agent app. Ask your platform team |

Build and run it from `client/`. The question is the rest of the command line:

```bash
az login
export GATEWAY_URL=https://<apim>.azure-api.net PROJECT=<project> AGENT_NAME=<your-agent-name> AGENTS_APP_ID=<AGENTS_APP_ID>
cd client
cargo run --release -- "How do I book a meeting room?"
```

In PowerShell, set each variable as `$env:GATEWAY_URL = "https://<apim>.azure-api.net"`.

What the client does:

- Gets a bearer token with `az account get-access-token --scope <AGENTS_APP_ID>/.default`, so it uses your `az login`.
  It never reads a key or token from a file or from the command line, and never prints the token.
- Sends `POST {GATEWAY_URL}/ai/{PROJECT}/{AGENT_NAME}/openai/v1/responses` with the body `{"input": "<question>"}`.
- Prints the reply text: the `text` of every `output_text` part in the response.
- Prints the `x-correlation-id` response header to stderr when the gateway returns one. This is what the Correlation row
  of the onboarding table compares against the gateway log.
- Exits non-zero, with the HTTP code and body, on any answer other than 2xx. It also exits non-zero and prints the raw
  body if the reply holds no text, and exits with a one-line message if an environment variable is missing.

The gateway is plain HTTPS, so the same agent can be called from any language. The equivalent call:

```bash
TOKEN=$(az account get-access-token --scope <AGENTS_APP_ID>/.default --query accessToken -o tsv)
curl -s "https://<apim>.azure-api.net/ai/<project>/<your-agent-name>/openai/v1/responses" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"input":"Hello"}'
```

## Prove the Correlation row

Run the Rust client once and read stderr. The line `x-correlation-id: <value>` is the ID the gateway returned for that
call. Find the gateway log entry for the same call and compare the two. The client is plain Rust and runs on your machine.

**Which token scope.** It depends on the agent's `access` list in `agent.yaml`, and the gateway refuses the wrong one:

- `access: [gateway]` (as shipped): the scope is `<AGENTS_APP_ID>/.default`, which is what the client requests. Your
  account needs the app role `agent.<project>.<your-agent-name>` or `agent.<project>.all`.
- `access: [foundry]`: the scope must be `https://ai.azure.com/.default`, so set `AGENTS_APP_ID=https://ai.azure.com`. The
  caller needs a Foundry role on the project.

A token for `https://ai.azure.com` sent to a `[gateway]` agent is refused with 401 or 403. Tokens last about an hour; the
client fetches a fresh one each run. Ask your platform team which `access` value your gateway supports.

**The subscription key.** The platform's agent routes need no subscription key, and the client does not send one. If your
gateway refuses the call with a 401 about a missing key, ask your platform team.

**The route.** The platform's routing table gives `{gateway}/<project's gateway path>/<agent>/openai/v1/responses` for a
prompt agent; the gateway answers 404 for any other path. The gateway path is `gateway.path` in the project's
`project.yaml`. The client builds `{GATEWAY_URL}/ai/{PROJECT}/...`, so it fits the usual `ai/<project>` path; for another
path, change the `format!` line in `client/src/main.rs`.

## Not confirmed

These rows, or parts of rows, could not be confirmed from the platform code or from Microsoft's documentation. Do not tick
them from this README. Prove them on a deployed dev agent.

| Row | What is not confirmed | Why |
|---|---|---|
| Tracing | That one test conversation is one trace holding the run and every model and tool call. | Microsoft's pages describe tracing and a conversation view, but none says a conversation maps to one trace. |
| Tokens | Cost on the span. | Token counts are standard span attributes. Cost is not; the portal's cost comes from Azure Cost Management. |
| Errors | The error attributes on Foundry's own spans. | The OpenTelemetry convention defines `error.type` for a failed tool call. Foundry's docs do not list its server-side attributes. |
| Correlation | The conversation ID in the gateway log. | The gateway returns `x-correlation-id` (its policy fragments set it), but its diagnostic logs no headers, and no fragment reads the conversation ID. |
| Version | The version on every run span. | The gateway puts the released version in the request's `agent_reference`. No source shows that version on a prompt agent's spans. |

## Related templates

- [basic](../basic): the smallest prompt agent, without the onboarding table.
- [mcp-tool](../../intermediate/mcp-tool): a prompt agent that calls a tool through the gateway (use it to prove the Tool calls row).
- [toolbox-skills](../../intermediate/toolbox-skills): a prompt agent with a toolbox and skills.
- [hosted basic](../../../../Python/HostedAgent/novice/basic): an agent with your own Python code.
