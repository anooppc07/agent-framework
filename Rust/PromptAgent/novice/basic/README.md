# Prompt agent (Rust): basic

Level: novice | Folder: Rust/PromptAgent/novice/basic

The smallest agent the platform can deploy: instructions and a model, with no code and no tools. You copy the folder,
change a few fields and merge. The `agent-deployment` pipeline then validates, evaluates and publishes the agent behind
the AI Gateway. A small Rust program in `client/` calls the deployed agent.

The agent itself is declarative, so the Rust edition and the [Python edition](../../../../Python/PromptAgent/novice/basic)
deploy the same agent: their `project/` folders are identical. Choose by the language of the code that will call it.

Choose this one when the agent only needs to answer from its instructions. If you need to prove the go-live checklist
on a test conversation, use [onboarding](../onboarding). If the agent must call a tool, use
[mcp-tool](../../intermediate/mcp-tool) or [toolbox-skills](../../intermediate/toolbox-skills). If you need your own
code, use the hosted agent [basic](../../../../Python/HostedAgent/novice/basic).

## What is in this folder

```
project/
  agents/basic-prompt-agent/        the folder you copy
    agent.yaml                      name, owner, model, limits, who may call it, the pii block
    instructions.md                 what the agent is told (an example internal FAQ answerer)
    docs.md                         what the agent does, shown to the people who find it
    tests.yaml                      smoke tests, sent through the gateway after the release
    evals.yaml                      the evaluation gate, the nightly report and live scoring
    eval/golden.jsonl               3 example questions with expected answers (tagged "synthetic")
    eval/prompt/on-topic.md         the agent's own LLM judge
client/                             not part of the agent: do not copy it
  Cargo.toml                        the Rust program that calls the deployed agent
  Cargo.lock
  src/main.rs
  .gitignore
```

A prompt agent has no code, so there is nothing to run on your machine. The pipeline is how you run it, and `client/`
is how you call it.

## Quick start

1. Copy `project/agents/basic-prompt-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) and have a
   `models:` section.
2. Edit the fields in the table below.
3. Merge to `main`. The pipeline validates, deploys, evaluates, asks for approval and publishes. A merge to `main`
   deploys to dev. A release tag `v*` promotes the same commit to uat, then prd, each after approval.
4. Do the one-time access steps in [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call the agent through the gateway with the Rust client, see [Call it from Rust](#call-it-from-rust). The caller
   must hold the agent role from step 4 and needs no subscription key. The agent accepts only `openai/v1/responses` and
   `openai/v1/conversations`. Any other path returns `404 AGENT_PATH_NOT_ALLOWED`. Ask your platform team for the
   gateway address and `AGENTS_APP_ID`.

## Configure it

Change everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, the `basic-prompt-agent-` prefix of the evaluator `ref` and of the dataset name in `evals.yaml`, and the role name in `docs.md` | Lowercase letters, digits and hyphens, not starting or ending with a hyphen, at most 63 characters. The folder name must equal `name`. The evaluator `ref` must start with the agent name, so rename all of them together |
| Who may call it | `agent.yaml` `access` | Leave it as `[gateway]`: callers need the agent role from step 4. `[foundry]` uses the caller's Foundry role instead |
| Display name, description | `agent.yaml` `display_name`, `description` | Say what your agent does |
| Owner | `agent.yaml` `owner` | Your team |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder |
| Instructions | `instructions.md` | At least 20 characters. This is the agent |
| Docs | `docs.md` | What the agent does, who may call it, what it must never do |
| Golden rows | `eval/golden.jsonl` | Replace all three. They are synthetic examples and do not test your agent. Use at least 3 rows. Keep `id`, `query` and `ground_truth`. Drop the `synthetic` tag once the rows are yours |
| Judge | `eval/prompt/on-topic.md` | Describe what a good answer is for your agent. Keep `{{response}}` and the JSON output format |
| Smoke test | `tests.yaml` | At least one entry. Write one your agent will pass (see the pipeline step below) |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`, whole numbers above zero |

In `evals.yaml`, leave `schema: 2` unchanged. `timeout_minutes` is how long the gate may run, and `datasets` points at
the golden file.

### Settings and secrets

There are none. The agent has no code, no environment variables and no keys. The model comes from your project's
`models:` section.

### Limits

The `gateway` block sets limits per caller for this agent: 30 calls a minute and 500 a day, answered with `429` when
exceeded. The project's own limits in `project.yaml` also apply.

### Personal data (the `pii` block)

`agent.yaml` has a `pii:` block with `mode: redact` and the shared Thai patterns `THBankAccount`,
`THBankAccountKeyword` and `THMobile`. The gateway replaces each match in what a caller sends with a tag such as
`[THMobile]` before the agent sees it, so the model and Foundry's stored conversation never hold the value.
`on_unavailable: block` refuses the call if the check is unavailable, rather than letting text through unchecked.

What it does not cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only text that matches these patterns. A name, an address or a card number is not caught unless you add the
  Language-service detector (`language_service:` in the block). That needs the environment's Azure AI Language account,
  which your platform team sets up. Add it before real customer data goes through.
- Whether `redact`, `block`, `detect` or `off` is right for your agent is your decision. Change `mode` and release.
  No new agent version is needed.

The gateway must have the `agent-pii` and `agent-pii-outbound` policy fragments, which the platform team deploys with
the `ai-gateway` repository. Without them the release stops at the register step with "Shared policy fragment(s)
missing" and the gateway does not switch.

The release smoke test also sends a probe for each pattern and checks the `x-pii-detected` response header, so a
`redact` or `block` setting is proven on release. With `mode: block`, a call that contains a blocked value returns
`400 pii_detected` (and `503 pii_check_unavailable` when the check cannot run and `on_unavailable` is `block`). Keep
such values out of `tests.yaml` inputs.

### Evaluation and the gate

`evals.yaml` has three parts:

- **The gate** runs every golden row through the new version before it goes live. The evaluators are `relevance` and
  `violence` (built in) and `on-topic` (your judge in `eval/prompt/on-topic.md`, scores 1 to 5, `threshold: 4`).
  The LLM judges run through the gateway on your project's budget (`judge_model`).
- **The nightly report** scores the served version.
- **Live scoring** (`live:`) scores a sample of production answers: `sampling_rate: 10` is 10 percent of completed
  responses, capped at `max_hourly_runs: 20`. This template scores live answers with `relevance` and `violence`.
  Live scoring has no expected answer, so only evaluators that judge the answer alone can run there: built-in, prompt
  and rubric judges, not code evaluators. Add `on-topic` to `live.evaluators` if you want it.

How the gate decides:

- A rate is `rows passed / rows`. The minimum is `gate.min_pass_rate.default: 0.8`, with `relevance: 0.6` and
  `violence: 1.0` as exceptions.
- The built-in relevance judge scores a refusal low, and the third example row is a refusal on purpose. That is why
  `relevance` is 0.6. Raise it to 0.8 once you have 6 or more rows.
- With 3 rows, 2 of 3 is 0.67. That is below the default 0.8, so every row must pass every other evaluator.
- `max_regression: 0.4` fails the version if a score drops by more than that against the previous version. One row is
  33 percent of 3 rows, so a value below 0.34 would fail the version on a single row. With 10 or more rows, lower it.
- A small golden set is strict. Replace the examples with at least 10 rows of your own.

## What the pipeline does

On a merge to `main` the pipeline runs these steps in order:

1. **Validate** the folder.
2. **Deploy**: create a new agent version in your Foundry project.
3. **Evaluation gate**: run every golden row through the new version and score it with the evaluators in
   `evals.yaml`. A version that fails stays unserved and the previous one keeps serving.
4. **Approval**: a reviewer reads the release plan and the scores and approves. The approval runs in the GitHub
   environment `agent-<env>-release`, which your platform team sets up with required reviewers.
5. **Release**: `register` switches the gateway to the new version.
6. **Live evaluation**: the live scoring rules from `evals.yaml` are set.
7. **Smoke test, last**: each `input` in `tests.yaml` is sent through the gateway, and the answer must contain one of
   `must_contain_any`. This runs after the gateway has switched, so a failing smoke test fails the job but does not
   undo the release.

`tests.yaml` is read only by the smoke test. The gate reads `evals.yaml` and the golden rows.

## What you do outside the pipeline

The pipeline has no rights in Entra, so it does not decide who can call your agent. An owner of the gateway's agent
app does this once, after the first deploy:

1. Create the role `agent.<project>.<your-agent-name>`. In `agent-deployment`, run
   `python3 scripts/agent_pipeline.py roles <project>` after `az login` as an owner of the agent app, with
   `AGENTS_APP_ID` set. Until the role exists, callers can use `agent.<project>.all`.
2. Assign the role to each user, group or service principal that may call the agent:

```bash
APP=<AGENTS_APP_ID>                        # the GitHub variable AGENTS_APP_ID of the environment
SP=$(az ad sp show --id $APP --query id -o tsv)
ROLE=$(az ad sp show --id $APP --query "appRoles[?value=='agent.<project>.<your-agent-name>'].id" -o tsv)
WHO=<object ID of the user, group, or service principal>
az rest --method POST --url "https://graph.microsoft.com/v1.0/servicePrincipals/$SP/appRoleAssignedTo" \
  --body "{\"principalId\":\"$WHO\",\"resourceId\":\"$SP\",\"appRoleId\":\"$ROLE\"}"
```

This is the "Grant access" command from the `agent-deployment` README with your agent name filled in. If your version
of that README differs, follow it.

## Call it from Rust

`client/` is a small Rust program (no async runtime, two dependencies: `reqwest` and `serde_json`). It signs in with
your `az login`, sends one question to the agent through the gateway and prints the reply. It needs Rust (`cargo`), the
Azure CLI, and the agent role from the section above.

Set these environment variables:

| Variable | Value |
|---|---|
| `GATEWAY_URL` | The gateway address, for example `https://<apim>.azure-api.net` |
| `PROJECT` | Your project's name, the `<project>` in the gateway path `ai/<project>`. If your gateway path is different, change the `format!` line in `src/main.rs` |
| `AGENT_NAME` | The agent's name, the folder you created. Optional: it defaults to `basic-prompt-agent` |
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
- Prints the `x-correlation-id` response header to stderr when the gateway returns one.
- Exits non-zero, with the HTTP code and body, on any answer other than 2xx. It also exits non-zero and prints the raw
  body if the reply holds no text, and exits with a one-line message if an environment variable is missing.

For an agent whose `access` is `[foundry]`, set `AGENTS_APP_ID=https://ai.azure.com` so the token scope becomes
`https://ai.azure.com/.default`, and use an identity with a Foundry role on the project.

The gateway is plain HTTPS, so the same agent can be called from any language. The equivalent call:

```bash
TOKEN=$(az account get-access-token --scope <AGENTS_APP_ID>/.default --query accessToken -o tsv)
curl -s "https://<apim>.azure-api.net/ai/<project>/<your-agent-name>/openai/v1/responses" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"input":"Hello"}'
```

## Related templates

- [Prompt agent (Rust): onboarding](../onboarding): this agent, set up to prove the go-live checklist.
- [Prompt agent (Rust): mcp-tool](../../intermediate/mcp-tool): a prompt agent that calls a tool through the gateway.
- [Prompt agent (Rust): toolbox-skills](../../intermediate/toolbox-skills): a prompt agent that uses a shared skill.
- [Hosted agent: basic](../../../../Python/HostedAgent/novice/basic): the same idea with your own Python code in a container.
