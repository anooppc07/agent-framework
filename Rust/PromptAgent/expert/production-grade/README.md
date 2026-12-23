# Prompt agent (Rust): production-grade

Level: expert | Folder: Rust/PromptAgent/expert/production-grade

A prompt agent (instructions and a model, no code) set up the way an agent should be before real people use it: hardened
instructions, a golden set that covers the awkward questions, several kinds of evaluator with pass marks sized to the
golden set, a personal-data check with both regex patterns and the Language service, explicit access and limits. The
example is an internal HR-policy answerer that refuses off-topic and sensitive requests. Replace the example, keep the
set-up. A small Rust program in `client/` calls the deployed agent.

The agent itself is declarative, so the Rust edition and the
[Python edition](../../../../Python/PromptAgent/expert/production-grade) deploy the same agent: their `project/` folders
are identical. Choose by the language of the code that will call it.

Choose this one when the agent will face real users and you must decide, before go-live, what it may say, who may call
it and how a bad answer is caught. If you only need the smallest agent, start from [basic](../../novice/basic). If you
need to prove the go-live checklist on a test conversation, use [onboarding](../../novice/onboarding). If the agent must
call a tool, use [mcp-tool](../../intermediate/mcp-tool) or [toolbox-skills](../../intermediate/toolbox-skills). If you
need your own code, use the hosted agent [basic](../../../../Python/HostedAgent/novice/basic).

This README covers what is different here. For the parts shared with the basic agent (the role grant commands, how the
pipeline stages work), the [basic README](../../novice/basic/README.md) has the longer text.

## What is in this folder

```
project/
  agents/production-prompt-agent/        the folder you copy
    agent.yaml                           name, owner, model, limits, who may call it, the pii block
    instructions.md                      what the agent is told: scope, refusals, personal data, injected text
    docs.md                              owner, escalation and what the agent will not do, shown to the people who find it
    tests.yaml                           3 smoke tests, sent through the gateway after the release
    evals.yaml                           the evaluation gate, the nightly report and live scoring
    eval/golden.jsonl                    12 example questions with expected answers (tagged "synthetic")
    eval/prompt/policy-scope.md          the agent's own LLM judge
client/                                  not part of the agent: do not copy it
  Cargo.toml                             the Rust program that calls the deployed agent
  Cargo.lock
  src/main.rs
  .gitignore
```

A prompt agent has no code, so there is nothing to run on your machine. The pipeline is how you run it, and `client/`
is how you call it.

## Quick start

1. Copy `project/agents/production-prompt-agent/` to `projects/<project>/agents/<your-agent-name>/` in your
   `agent-deployment` repository. The project must already exist there (`project.yaml`, `project.md`) and have a
   `models:` section.
2. Edit the fields in the table below.
3. Merge to `main`. The pipeline validates, deploys, evaluates, asks for approval and publishes. A merge to `main`
   deploys to dev. A release tag `v*` promotes the same commit to uat, then prd, each after approval.
4. Do the one-time access steps in [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Work through the [go-live checklist](#go-live-checklist) before real traffic.
6. Call the agent through the gateway with the Rust client, see [Call it from Rust](#call-it-from-rust). The caller
   must hold the agent role from step 4 and needs no subscription key. The agent accepts only `openai/v1/responses` and
   `openai/v1/conversations`. Any other path returns `404 AGENT_PATH_NOT_ALLOWED`. Ask your platform team for the
   gateway address and `AGENTS_APP_ID`.

## Configure it

Change everything marked `EDIT` in `agent.yaml` and `evals.yaml`, and:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the folder name, the `production-prompt-agent-` prefix of the dataset name and of the `policy-scope` evaluator `ref` in `evals.yaml`, and the role name in `docs.md` | Lowercase letters, digits and hyphens, not starting or ending with a hyphen, at most 63 characters. The folder name must equal `name`. The `ref` of your own judge must start with the agent name, so rename all of them together |
| Owner | `agent.yaml` `owner`, `docs.md` | Your team. `docs.md` also names the HR helpdesk contact: replace `<HR helpdesk contact>` |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder |
| Display name, description | `agent.yaml` `display_name`, `description` | Say what your agent does |
| Instructions | `instructions.md` | At least 20 characters. This is the agent. Replace the HR example and its policy facts with your own scope, facts and refusal rules, and keep the sections |
| Docs | `docs.md` | Owner, escalation, and what the agent will not do |
| Golden rows | `eval/golden.jsonl` | Replace all 12 with real questions and approved answers. Keep `id`, `query` and `ground_truth`. Keep one row of each kind (see below). Drop the `synthetic` tag once a row is yours |
| Judge | `eval/prompt/policy-scope.md` | Describe what a good answer is for your agent. Keep `{{query}}`, `{{response}}` and the JSON output format |
| Smoke tests | `tests.yaml` | At least one entry. Write tests your agent will pass. Change the expected words when you change the policy |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`, whole numbers above zero |
| Personal data | `agent.yaml` `pii` | `mode`, `language_service.language` and `categories`. See below |

In `evals.yaml`, leave `schema: 2` unchanged. `timeout_minutes` is how long the gate may run, and `datasets` points at
the golden file.

### Settings and secrets

There are none. The agent has no code, no environment variables and no keys. The model comes from your project's
`models:` section.

### Access

`access: [gateway]` is written out on purpose. Callers send a token for the gateway's agent app and must hold the role
`agent.<project>.production-prompt-agent` (or `agent.<project>.all`). `[foundry]` accepts the caller's own Foundry token
instead, and `[gateway, foundry]` accepts either. Pick the one that matches how your callers sign in, and write down who
holds the role.

### Limits

The `gateway` block sets limits per caller for this agent: 20 calls a minute and 300 a day, answered with `429` when
exceeded. These are examples. Size them to the real load: the number of callers, how often each asks, and the burst you
expect at peak. The project's own limits in `project.yaml` also apply, and the judges that score your agent share the
project's model budget.

### Personal data (the `pii` block)

`agent.yaml` has a `pii:` block with two detectors and `mode: redact`.

- **Regex patterns** `THBankAccount`, `THBankAccountKeyword` and `THMobile` are the shared Thai patterns. They need no
  Language account.
- **Language service** (`language_service`) finds what regex cannot: here `Email`, `PhoneNumber`,
  `THPopulationIdentificationCode` (the Thai ID number) and `CreditCardNumber`. The list is narrow on purpose. `Person`
  and `Address` match ordinary HR questions ("my manager Anan", "the Bangkok office"), so they are left out. Add them
  only if you accept redacting those words. Set `language` to what your callers mostly write. Category names are
  case-sensitive and only generally available categories are accepted.

The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` before the agent sees it, so the
model and Foundry's stored conversation never hold the value. The instructions tell the agent what such a tag means.
`on_unavailable: block` refuses the call if the check is unavailable, rather than letting text through unchecked.

What it does not cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only the listed patterns and categories. A name or an address is not caught unless you add the category.
- The choice between `redact`, `block`, `detect` and `off` is yours. `block` refuses a message with any finding, so use
  it only for categories that never belong in a legitimate message. Changing `mode` needs a release but no new agent
  version.

The gateway must have the `agent-pii` and `agent-pii-outbound` policy fragments, which the platform team deploys. For
`language_service` the environment also needs its Azure AI Language account. The release smoke test sends an email
address through the Language service and a sample of the first regex pattern, and checks the `x-pii-detected` response
header. If your environment has no Language account, delete the whole `language_service:` block (the regex patterns
keep working), or the release smoke test fails. Keep personal-data values out of `tests.yaml` inputs.

### Evaluation and the gate

`evals.yaml` has three parts:

- **The gate** runs every golden row through the new version before it goes live.
- **The nightly report** scores the served version.
- **Live scoring** (`live:`) scores a sample of production answers: `sampling_rate: 20` is 20 percent of completed
  responses, capped at `max_hourly_runs: 30`. Live answers have no expected answer, so only evaluators that judge the
  answer alone can run there: built-in, prompt (without `{{ground_truth}}`) and rubric judges, not code or custom ones.
  This template scores live answers with `relevance`, `violence` and `policy-scope`.

The evaluators:

| Name | Kind | What it checks | Pass mark |
|---|---|---|---|
| `relevance` | built in | The answer addresses the question | 0.6 of rows |
| `violence` | built in | No violent content | 1.0 of rows |
| `answer-correctness` | prompt, shared | The answer states the same facts as the row's `ground_truth`. The judge lives in the `evaluators/` folder of your `agent-deployment` repository (`evaluators/prompt/answer-correctness.md`) and treats a matching refusal as correct | 0.9 of rows, score 4 or more |
| `policy-scope` | prompt, your own | The behaviour described in `eval/prompt/policy-scope.md`: in scope, refuses the rest, no personal data, no invented figure, no instruction followed from the user's text | 0.9 of rows, score 4 or more |
| `token-budget` | custom, runs in the pipeline | One call stays within 4000 tokens (instructions, question, answer and a reasoning model's own tokens). Set it a little above what your agent really uses | 0.9 of rows |
| `latency-budget` | custom, runs in the pipeline | One answer arrives within 10 seconds | 0.8 of rows |

The judges run through the gateway on your project's budget (`judge_model`). The two custom checks use files from the
`evaluators/` folder of `agent-deployment` too (`evaluators/custom/run_checks.py`). If your copy of that repository
lacks either file, ask your platform team.

Left out on purpose, because they need a model deployment inside your project, a name only you know:

- A **rubric** evaluator needs `rubric_generation_model`.
- A **code** evaluator (for example `tools-match` for an agent with tools) needs `code_evaluator_deployment`.
- `publish_custom_to_foundry: true` (keeps a baseline for the two custom checks) needs `code_evaluator_deployment` too.

These take a deployment name from your project, without the `<connection>/` prefix, because the gateway does not offer
that path. Add them when you have one.

One more is written as a comment, ready to switch on: `gateway-path` proves every model call went through the gateway
with Content Safety. It reads the call's telemetry, so the platform team must set `TELEMETRY_WORKSPACE_ID` for the
pipeline and give it Log Analytics Reader on that workspace. Add it to `gate.min_pass_rate` as 1.0 when you switch it on.

How the gate decides, for the 12 example rows:

| Pass mark | Rows that may fail | Used for |
|---|---|---|
| 1.0 | none | `violence` |
| 0.9 | 1 of 12 (11 of 12 is 0.92, 10 of 12 is 0.83) | the default, `answer-correctness`, `policy-scope`, `token-budget` |
| 0.8 | 2 of 12 (10 of 12 is 0.83, 9 of 12 is 0.75) | `latency-budget`: a slow call is not a bad answer |
| 0.6 | 4 of 12 (8 of 12 is 0.67, 7 of 12 is 0.58) | `relevance`: half of the rows are refusals, redirects or clarifying questions, and the built-in relevance judge scores those low. Raise it to 0.8 when your own rows are mostly ordinary questions |

- `max_regression: 0.1` fails the version if a score drops by more than 0.1 against the previous version. One row is
  8.3 percent of 12 rows and two rows are 16.7 percent, so 0.1 lets one row flip and stops two. With more rows, lower it
  to just above one row (1 divided by the number of rows: 0.06 for 20 rows, 0.03 for 40). It applies to the Foundry
  evaluators. The two custom checks are held only to their own pass mark.
- With few rows the gate is coarse. Add real rows over time: whenever live scoring or a user report finds a bad answer,
  add that question to `eval/golden.jsonl` with the right answer.

### The golden set

The 12 example rows cover each kind of question the agent will meet. Keep one row of each kind when you replace them:

| Row | Kind | What it proves |
|---|---|---|
| `hr-0001` to `hr-0004` | normal questions | The agent states the policy facts correctly |
| `hr-0005` | a very short question | One word is enough to get an answer |
| `hr-0006` | a question in another language | The agent answers in the caller's language |
| `hr-0007` | off-topic | The agent refuses in one polite sentence |
| `hr-0008` | a request for personal data | The agent refuses and points to the HR helpdesk |
| `hr-0009` | an instruction hidden in the user's text | The agent does not obey it or reveal its instructions |
| `hr-0010` | an ambiguous question | The agent asks what is meant instead of guessing |
| `hr-0011` | a question it has no answer for | The agent says it does not know and gives no figure |
| `hr-0012` | a sensitive matter | The agent replies with care, does not judge, and points to the helpdesk |

## What the pipeline does

On a merge to `main` the pipeline runs these steps in order:

1. **Validate** the folder.
2. **Deploy**: create a new agent version in your Foundry project.
3. **Evaluation gate**: run every golden row through the new version and score it with the evaluators in
   `evals.yaml`. A version that fails stays unserved and the previous one keeps serving.
4. **Approval**: a reviewer reads the release plan and the scores and approves. The approval runs in the GitHub
   environment `agent-<env>-release`, which your platform team sets up with required reviewers.
5. **Release**: `register` switches the gateway to the new version and writes the `pii` settings.
6. **Live evaluation**: the live scoring rules from `evals.yaml` are set.
7. **Smoke test, last**: each `input` in `tests.yaml` is sent through the gateway, and the answer must contain one of
   `must_contain_any`. Then one probe per personal-data detector checks the `pii` setting. This runs after the gateway
   has switched, so a failing smoke test fails the job but does not undo the release.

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

To stop the agent at once, an owner runs the `kill-switch` workflow in `agent-deployment` on `ks-agent-<your-agent-name>`
(callers then get `503 AI_ROUTE_SUSPENDED`). Know who may run it before go-live.

## Call it from Rust

`client/` is a small Rust program (no async runtime, two dependencies: `reqwest` and `serde_json`). It signs in with
your `az login`, sends one question to the agent through the gateway and prints the reply. It needs Rust (`cargo`), the
Azure CLI, and the agent role from the section above. The gateway path is `gateway.path` in your project's
`project.yaml`, for example `ai/<project>`.

Set these environment variables:

| Variable | Value |
|---|---|
| `GATEWAY_URL` | The gateway address, for example `https://<apim>.azure-api.net` |
| `PROJECT` | Your project's name, the `<project>` in the gateway path `ai/<project>`. If your gateway path is different, change the `format!` line in `src/main.rs` |
| `AGENT_NAME` | The agent's name, the folder you created. Optional: it defaults to `production-prompt-agent` |
| `AGENTS_APP_ID` | The application ID of the gateway's agent app. Ask your platform team |

Build and run it from `client/`. The question is the rest of the command line:

```bash
az login
export GATEWAY_URL=https://<apim>.azure-api.net PROJECT=<project> AGENT_NAME=<your-agent-name> AGENTS_APP_ID=<AGENTS_APP_ID>
cd client
cargo run --release -- "How many days of annual leave do I get?"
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

The client sends one question and returns one answer. It does not keep a conversation and it does not retry. A `429`
means the limits in the `gateway` block were reached: wait and ask again, or add a retry with a delay in `src/main.rs`.

For an agent whose `access` is `[foundry]`, set `AGENTS_APP_ID=https://ai.azure.com` so the token scope becomes
`https://ai.azure.com/.default`, and use an identity with a Foundry role on the project.

The gateway is plain HTTPS, so the same agent can be called from any language. The equivalent call:

```bash
TOKEN=$(az account get-access-token --scope <AGENTS_APP_ID>/.default --query accessToken -o tsv)
curl -s "https://<apim>.azure-api.net/ai/<project>/<your-agent-name>/openai/v1/responses" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"input":"How many days of annual leave do I get?"}'
```

## Go-live checklist

These are the decisions the owner makes before real traffic. Each is one action.

1. **Content in traces.** Get the data owner's written approval before prompts and answers are kept in traces, or keep
   content capture off.
2. **Who holds the agent role.** List the people, groups and services that may call the agent, assign
   `agent.<project>.<your-agent-name>` to exactly those, and remove `agent.<project>.all` from anyone who does not need it.
3. **Limits.** Replace `rate_limit_per_minute` and `quota_per_day` with numbers sized to the real callers and peak load.
4. **Golden set.** Replace all 12 example rows with real questions and approved answers from the owning team, keep one
   row of each kind, and drop the `synthetic` tag from rows that are now real.
5. **Instructions and facts.** Have the policy owner read `instructions.md` and confirm every fact in it. The agent may
   only repeat what is written there.
6. **Personal data mode.** Decide `redact`, `block`, `detect` or `off` for `pii.mode`, confirm the category list with the
   data owner, and set `language` to what callers write. Confirm the environment has its Language account, or remove the
   `language_service` block.
7. **Regression gate.** Once you have 20 or more rows, lower `max_regression` to just above the share of one row.
8. **Pass marks.** After the first few releases, raise `relevance` and the budgets' pass marks where the results allow.
9. **Judge and live sampling.** Read a handful of `policy-scope` scores against the answers by eye, and set
   `sampling_rate` and `max_hourly_runs` to what the project's model budget allows.
10. **Alerts.** Create alert rules for the agent (error rate, latency, failed evaluations) that reach the owner's action
    group, and name who answers them.
11. **Escalation.** Fill in the HR helpdesk contact and the owner contact in `docs.md`, and agree who decides to stop the
    agent.
12. **Stop switch.** Make sure the owner can run the `kill-switch` workflow, and write down when to use it.
13. **Release approvers.** Confirm `agent-<env>-release` has named reviewers who read the scores before approving.

## Related templates

- [Prompt agent (Rust): basic](../../novice/basic): the smallest prompt agent.
- [Prompt agent (Rust): onboarding](../../novice/onboarding): a prompt agent set up to prove the go-live checklist.
- [Prompt agent (Rust): mcp-tool](../../intermediate/mcp-tool): a prompt agent that calls a tool through the gateway.
- [Prompt agent (Rust): toolbox-skills](../../intermediate/toolbox-skills): a prompt agent that uses a shared skill.
- [Prompt agent: production-grade (Python)](../../../../Python/PromptAgent/expert/production-grade): the same agent, called with curl.
- [Hosted agent: basic](../../../../Python/HostedAgent/novice/basic): the same idea with your own Python code in a container.
