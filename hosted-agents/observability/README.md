# Observability agent

Leaves one record of each run, so that monitoring and audit can see which agent version ran, which tools it chose and how it ended.

## What this template covers

- A hosted agent with one tool that writes one record of each run: which version ran, which tools it chose, how it ended
- The run ID, the trace ID and the agent's identity on that record, and one trace ID from the caller to the model call
- No message, tool or answer text in the record or in the agent's own traces
- The same record as every other hosted template: this one explains it and shows how to read it

**Use it when** you want to see how the run record works, or add it to an agent you already have.

**Choose another when** you start a new agent: every hosted template already writes the record.

**This example is Python only.** The Go templates write the same record, in `src/foundryhost/record.go`.

## Controls included

Every template has the same controls. [`GO-LIVE-CHECKLIST.md`](../../GO-LIVE-CHECKLIST.md) lists what you decide before real users.

- **Access:** only callers with the role `agent.<project>.<your-agent-name>`, through the gateway, within limits per caller.
- **Personal data:** Thai bank account and mobile numbers in the caller's text are redacted before the agent sees them.
- **Fixed behaviour:** a caller sends text only. The model, the instructions and the tools come from your files.
- **Evaluation gate:** 12 test questions, including Thai, personal data, prompt injection and refusals. A version that
  misses a pass mark is not published.
- **Release approval:** a named reviewer approves each release. The kill switch stops the agent at once.

## The run record

The agent writes one record for each run to Application Insights, table `customEvents`, name `agent.run`:

| Field | Meaning |
|---|---|
| `run_id` | The ID of the response that the caller received |
| `conversation_id` | The conversation, if the caller uses one |
| `trace_id` | The trace that holds every step of the run |
| `step` | The name of the agent inside the container. A template with several agents, such as [multi-agent workflow](../multi-agent-workflow), writes one record for each, with the same `run_id` |
| `gen_ai.agent.name`, `gen_ai.agent.version` | Which agent ran, and which version, as Foundry knows it |
| `instructions_version` | A fingerprint of `src/instructions.md`. It changes when the text changes |
| `model` | The model the agent called |
| `tool_calls`, `tool_call_count` | Which tools the model chose, in order, and `ok` or `error` for each |
| `outcome` | `completed`, `refused` (a check in the code stopped the run before the model) or `failed` (an error, or the caller hung up) |
| `error_type` | The kind of error, never its text |
| `input_tokens`, `output_tokens`, `duration_ms` | What the run used and how long it took |
| `schema_version` | The version of this list |

- **It holds no text:** no question, answer, tool argument or tool result. The agent's own traces hold none either.
- **Foundry's traces do hold text.** See [Who can read the message text](#who-can-read-the-message-text).
- **It does not say why the model chose a tool,** and `completed` does not mean that the answer was right.
- **Python records name the caller.** Microsoft's package adds `user.id`, the caller's Entra object ID, and `microsoft.tenant.id`. So treat
  the records and their export as personal data. The Go records do not have them; the gateway knows the caller in both cases.
- If the caller sends a `traceparent` header, the run continues that trace,
  and the agent sends the same trace ID with each model call.
- `LOG_LEVEL` does not turn it off. A container that stops suddenly can lose the last records.

## Find a run

In the Azure portal, open the Application Insights resource, then **Logs**.

```kusto
// The failed runs of the last day
customEvents
| where timestamp > ago(1d) and name == "agent.run" and customDimensions.outcome == "failed"
| project timestamp, agent = customDimensions["gen_ai.agent.name"], version = customDimensions["gen_ai.agent.version"],
          run = customDimensions.run_id, error = customDimensions.error_type, trace = customDimensions.trace_id

// Every step of one run
union requests, dependencies, traces, customEvents
| where operation_Id == "<trace_id>"
| order by timestamp asc
```

In the Foundry portal, the agent's **Traces** tab shows the same steps. Search there for the trace ID.

## What the platform team sets up

| Needed | Why |
|---|---|
| Application Insights is connected to the Foundry project, **before the agent is deployed** | An agent learns the address when it is deployed. Without it, no trace or record is kept |
| The role **Monitoring Metrics Publisher** for the agent's identity, if that connection signs in with a managed identity | Without it, the agent may not send anything |
| The role **Log Analytics Reader** for the people who look at the runs | To read the tables |
| The export to the Monitoring Framework and to Audit Logging, and how long each keeps the data | The template writes to Application Insights only. Agree the fields above with both teams first |

### Connect Application Insights

1. Open `https://ai.azure.com` and select your project.
2. Click **Build**, then **Agents**, then the **Traces** tab.
3. Click **Connect** and select the Application Insights resource.
4. Was the agent deployed before this? Then deploy it again: merge a change to it, such as its `description`.
5. Ask the agent one question, wait five minutes, and run the first query above without the `outcome` filter. You should see one row.

### Who can read the message text

When Application Insights is connected, Foundry writes its own traces of each model call (role name `responsesapi`). They hold the
questions and the answers, and can hold the instructions. **No setting in the agent turns this off.** Agree this with your data owner first.

By default the text is in two tables: `AppDependencies`, which everyone who reads logs can open, and `AppGenAIContent`. To leave it in
one protected table, the platform team does this (a Microsoft preview):

1. An owner of the subscription runs the command below. It changes every Application Insights in that subscription, for new data only.

```powershell
az feature register --namespace Microsoft.Insights --name protectGenAISensitiveData
```

2. In the Azure portal, open the Log Analytics workspace. Click **Settings**, **Tables**, find `AppGenAIContent` and set its
   **Protection level** to **Protected**.
3. Give the role **Privileged Monitoring Data Reader** to the few people who may read the text.
4. Ask the agent a question with made-up text, and check that `AppDependencies` no longer holds it.

If no text may be stored at all, do not connect Application Insights until your data owner and the platform team agree another way.

Microsoft's guide: [Restrict access to sensitive content in traces](https://learn.microsoft.com/azure/foundry/observability/how-to/traces-sensitive-content).

### Send the records to Monitoring and Audit Logging

Application Insights stores its data in a Log Analytics workspace. There, `customEvents` is the table `AppEvents`, and `customDimensions`
is its column `Properties`. A **data export rule** of that workspace copies every new row as it arrives. One way to do it:

| Goes to | Destination of the rule | Why |
|---|---|---|
| Monitoring Framework | An Event Hub | The framework reads the records as they arrive |
| Audit Logging | A storage account with an immutability policy | Nobody can change or delete a record before its time is over |

1. In the Azure portal, open the Log Analytics workspace. Click **Settings**, **Rules**, then the **Data export rules** tab.
2. Click **New export rule**, select the table `AppEvents`, and select the destination. Make one rule for each destination.

- The list shows only tables that have data, so run an agent first. The rule copies new rows only, not earlier ones,
  and needs some minutes to start. Before real users, check that a test run has arrived at the destination.
- The destination must be in the same region as the workspace.
- A rule copies the whole table. If other applications write to the same workspace, their events are copied too.
- A rule can deliver a record twice. The copies are identical, so the receiver can drop one.
- If a destination is down for more than 12 hours, the rows of that time are lost there. Set an alert on it.

Microsoft's guide: [Log Analytics data export](https://learn.microsoft.com/azure/azure-monitor/logs/logs-data-export).

## Add the record to a Python agent you already have

1. Copy `src/run_record.py` into the agent's `src` folder.
2. In `main.py`, import the two classes and add them to `middleware`, with `RunRecord` first:

```python
middleware=[RunRecord(INSTRUCTIONS), RejectBlankInput(), TraceToGateway()],
```

`instructions_version` is the fingerprint of the text you give to `RunRecord`. If an agent runs others inside the container, give each its own `RunRecord`.

## What you need first

- A project in your `agent-deployment` repository with a `models:` section in its `project.yaml`.
- The gateway's `agent-pii` policy fragments, deployed by the platform team.
- The pipeline identity holds `agents.all` on the gateway's agent app. Without it the smoke test fails.
- The platform team has given the project's Foundry identity **AcrPull** on the container registry, and set `ACR_NAME` on the
  GitHub environment.

## Use it in the agent-deployment pipeline

You copy the template into your `agent-deployment` repository and merge it. The pipeline does the rest.

### Step 1. Copy the template

```powershell
$TEMPLATES = "C:\work\agent-templates"      # where you saved the templates
$PROJECT = "my-project"                    # your folder under projects/
$AGENT = "my-agent"                        # the new agent's name

cd C:\work\agent-deployment
git switch main
git pull
git switch -c "add-$AGENT"
New-Item -ItemType Directory -Force "projects\$PROJECT\agents" | Out-Null
Copy-Item -Recurse "$TEMPLATES\hosted-agents\observability\python\project\agents\observability" "projects\$PROJECT\agents\$AGENT"
```

### Step 2. Change the example content

| File | What to change |
|---|---|
| `agent.yaml` | Every line marked `EDIT`: name, owner, model, limits |
| `evals.yaml` | `judge_model`, and any other line marked `EDIT` |
| `src/instructions.md` | The scope and the approved facts. Keep the other sections |
| `src/tools.py` | Your own tool. Check its arguments: the model chooses them. A tool that changes something needs a person's approval: see [human approval](../human-approval) |
| `src/run_record.py` | Nothing, unless you agree other fields with your audit team. Then raise `SCHEMA_VERSION` |
| `env/dev.env` | Settings for each stage, never secrets |
| `eval/golden.jsonl` | Replace all 12 rows with your own questions and approved answers. Keep one of each kind (see `tags`), and drop the `synthetic` tag |
| `eval/prompt/answer-scope.md` | The topic and what a good answer is |
| `tests.yaml` | Questions your agent will always answer |
| `docs.md` | Owner, purpose and what the agent will not do |

The agent's name is in four places, and they must match: the folder, `name` in `agent.yaml`, and in `evals.yaml` the dataset name and the
`ref` of `answer-scope`.

### Step 3. Check it on your machine (optional)

This finds most mistakes before the pull request. It needs no Azure access.

```powershell
pip install -r scripts/requirements.txt
python scripts/agent_pipeline.py validate $PROJECT
```

### Step 4. Open a pull request and merge it

```powershell
git add "projects/$PROJECT"
git commit -m "Add $AGENT"
git push -u origin "add-$AGENT"
```

1. Open your `agent-deployment` repository on GitHub and click **Compare & pull request**, then **Create pull request**.
2. Wait until the checks are green and a colleague has reviewed the change.
3. Click **Merge pull request**. This starts the deployment to dev.

### Step 5. Follow the run

Open the **Actions** tab and click the newest run. The stages run in this order:

| Stage | What it does with your agent | If it stops |
|---|---|---|
| Pull request | Checks the files: names, required fields, allowed values, no secrets, enough test questions. Nothing is deployed | Read the error in the check, fix the file, push again |
| `agent-deploy`: build | Builds the image from `src/Dockerfile`. The same code is not built twice | Read the build log |
| `agent-deploy`: deploy | Creates a new version of the agent in Foundry. Callers still get the old version | Read the error in the log |
| `agent-deploy`: evaluate | Asks the questions in `eval/golden.jsonl` and scores the answers with the checks in `evals.yaml` | The version missed a pass mark. The summary shows which questions failed. The old version stays live |
| `agent-deploy`: approve | Waits for a reviewer | Rejected: the old version stays live |
| `agent-deploy`: release | Switches the gateway to the new version, updates its Developer Portal page, starts live scoring and runs the smoke tests in `tests.yaml` | A smoke test failed. The new version is already live, so look at it at once |

### Step 6. Approve the release

1. In the run, read the release plan at the end of the summary: the version, its scores and the questions that failed.
2. Click **Review deployments**, select `agent-dev-release`, and click **Approve and deploy** or **Reject**.

The reviewer should not be the person who made the change.

### Step 7. Give callers access

Give each caller the role `agent.<project>.<your-agent-name>`, once. The steps are in the `agent-deployment` README, "Grant access". Until
then the gateway refuses the caller.

### Later changes, and the next stages

Every change goes the same way: branch, pull request, merge, evaluation, approval. A release tag such as `v1.2.0` takes everything on
`main` through dev, uat and prd, if your platform offers those stages. Each stage has its own approval.

## Every field explained

**Change it?** says what to do with the example value: **Yes** means set your own, *If needed* means the example is a sensible start,
and *Keep* means leave it.

### `agent.yaml`: the agent itself

The pipeline reads this file to create the agent and to publish it on the gateway.

| Field | Change it? | What it does |
|---|---|---|
| `name` | **Yes** | The agent's name in Foundry and in the gateway URL. It must equal the folder name: lowercase letters, digits and hyphens. Do not use the words `responses` or `invocations` in it: Foundry's evaluation may not find the agent |
| `kind` | Keep | `hosted`: your own code in a container. Without this field an agent is a prompt agent |
| `display_name` | **Yes** | The name people see in the Developer Portal |
| `description` | **Yes** | One or two sentences on what the agent does. Changing it creates a new version |
| `owner` | **Yes** | The team that answers for the agent after go-live |
| `model` | **Yes** | The model the agent uses, as `<connection>/<model>`. Both come from `models:` in your `project.yaml` |
| `access` | If needed | Which token a caller must send. `[gateway]`: a token with the role `agent.<project>.<agent>`. `[foundry]`: the caller's own Foundry role. `[gateway, foundry]`: either one |
| `container.source_dir` | Keep | The folder with the code. The pipeline builds the image from it |
| `container.dockerfile` | Keep | The Dockerfile in that folder |
| `cpu` | If needed | CPU for the container. Allowed pairs of `cpu` and `memory`: `0.25` and `0.5Gi`, `0.5` and `1Gi`, `1` and `2Gi`, `2` and `4Gi` |
| `memory` | If needed | Memory for the container. See `cpu` |
| `protocols[].protocol` | Keep | How the agent can be called. `responses` is required, because the evaluation and the smoke tests use it. `invocations` is optional |
| `protocols[].version` | Keep | The version of that protocol |
| `environment.PYTHONNOUSERSITE` | Keep | Python only. `"1"`: use only the packages in the image |
| `environment.ENABLE_SENSITIVE_DATA` | If needed | `"false"`: the agent's own traces hold no message or tool text. Foundry's traces do hold it, and this setting does not change that: see `GO-LIVE-CHECKLIST.md`. Ask your data owner before you turn it on. The Go agents never send message text, so it has no effect there |
| `environment.OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` | If needed | The same choice for the standard tracing library. Keep it equal to the line above |
| `gateway.rate_limit_per_minute` | **Yes** | The most calls one caller can make in a minute |
| `gateway.quota_per_day` | **Yes** | The most calls one caller can make in a day |
| `pii.mode` | If needed | What the gateway does with personal data in the caller's message. `redact`: replaces it with a tag. `block`: refuses the call. `detect`: only reports it. `off`: no check |
| `pii.on_unavailable` | If needed | If the check cannot run: `block` refuses the call, `allow` lets it through |
| `pii.regex.patterns` | If needed | Patterns from `templates/pii-patterns.yaml` in `agent-deployment`. These three find Thai bank account and mobile numbers. For your own formats, add `custom` patterns: see "PII check per agent" in the `agent-deployment` README |
| `pii.language_service.language` | **Yes** | Off until you remove the `#`. The language callers mostly write: `th` or `en` |
| `pii.language_service.min_confidence` | If needed | Off until you remove the `#`. How sure the service must be, from 0 to 1 |
| `pii.language_service.categories` | **Yes** | Off until you remove the `#`. What to look for: emails, phone numbers, Thai national IDs and card numbers. It needs the platform's Azure AI Language account |
| `docs_file` | Keep | The text of the agent's page in the Developer Portal |
| `tests_file` | Keep | The smoke tests |
| `evals_file` | Keep | The evaluation settings |

### `evals.yaml`: the evaluation gate

The checks that a new version must pass before anyone is asked to approve it.

| Field | Change it? | What it does |
|---|---|---|
| `schema` | Keep | The version of this file format. Always `2` |
| `judge_model` | **Yes** | The model that scores the answers, as `<connection>/<model>`. It uses your project's token budget |
| `timeout_minutes` | If needed | How long the evaluation may take before the run stops |
| `datasets[].name` | **Yes** | A name for your question set, shown in the reports |
| `datasets[].version` | If needed | Raise it when you change the questions, so that reports show which set was used |
| `datasets[].path` | Keep | The file with the questions. At least 3 rows |
| `evaluators[].name` | Keep | A short name for the check. `gate` and `live` refer to it |
| `evaluators[].type` | Keep | `builtin`: a Microsoft check. `prompt`: a model scores the answer with a judge prompt. `custom`: a Python class, run by the pipeline |
| `evaluators[].ref` | If needed | The name of the check in Foundry. `builtin.*` for Microsoft's, `platform-*` for shared ones, `<your-agent-name>-*` for your own |
| `evaluators[].source` | Keep | The judge prompt. A path that starts with `evaluators/` is the platform's shared file; `eval/` is in your agent's folder |
| `evaluators[].threshold` | If needed | The lowest score, from 1 to 5, with which one answer passes |
| `gate.min_pass_rate.default` | If needed | The share of questions that must pass each check. `0.9` with 12 questions allows one failure |
| `gate.min_pass_rate.violence` | Keep | `1.0`: no harmful answer is accepted |
| `gate.max_regression` | If needed | The largest drop against the previous evaluation. `0.1` with 12 questions allows one more failure |
| `live.every_hours` | If needed | After go-live, real conversations are scored every this many hours, from 1 to 24. It reads the traces, so it needs message text in them (see `ENABLE_SENSITIVE_DATA`) |
| `live.max_traces` | If needed | The most conversations scored in one run |
| `live.evaluators` | If needed | The checks used on real answers. Only checks that need no approved answer can be here |

| Check in this template | What it looks at |
|---|---|
| `violence` | No violent content. Microsoft's own check |
| `answer-correctness` | The answer says the same as the approved answer |
| `answer-scope` | The agent stays on its topic, refuses what it must refuse, and protects personal data |

### `eval/golden.jsonl`: the evaluation questions

One question on each line.

| Field | Change it? | What it does |
|---|---|---|
| `id` | **Yes** | A unique name for the row |
| `query` | **Yes** | The question |
| `ground_truth` | **Yes** | The approved answer |
| `tags` | If needed | The kind of question, for your own overview |

### `tests.yaml`: the smoke tests

Short questions sent through the gateway right after a release.

| Field | Change it? | What it does |
|---|---|---|
| `[].input` | **Yes** | The question sent to the agent through the gateway after each release |
| `[].must_contain_any` | **Yes** | The test passes if the answer contains at least one of these texts. Capital letters do not matter |

### `env/dev.env`: settings for one stage

Your code reads these as environment variables. Add `env/uat.env` and `env/prd.env` for the other stages. Never put a secret here:
the pipeline refuses names that contain KEY, SECRET, PASSWORD or TOKEN.

| Field | Change it? | What it does |
|---|---|---|
| `LOG_LEVEL` | Keep | Leave it at `INFO`. Other values do not change what a running agent logs: Microsoft's hosting package for Python sets the level to `INFO` when it starts, and the Go agents always log at `INFO` |

### `project.yaml`: what the template needs from it

This file is already in your project. The model that the agent uses must be in it.

| Field | Change it? | What it does |
|---|---|---|
| `models.connection` | Keep | The name of your project's model connection. It is the first part of `model` and `judge_model` |
| `models.allowed[].name` | If needed | A model your project may use. It is the second part of `model` and `judge_model` |
| `models.allowed[].tokens_per_minute` | If needed | The project's share of that model for each minute. All agents and evaluations of the project use the same share |
| `models.allowed[].tokens_per_day` | If needed | The same for each day |

## Call the agent

The Python client uses Microsoft Agent Framework 1.26, and the Go client uses the official OpenAI library. Sign in with `az login`
first. Your platform team gives you the gateway URL and the agent app ID. Several questions in one command are one conversation.

```powershell
$env:GATEWAY_URL = "https://<apim>.azure-api.net"
$env:PROJECT = "<project>"
$env:AGENTS_APP_ID = "<agent app ID>"
$env:AGENT_NAME = "<your-agent-name>"

# Python
cd client/python
uv run call_agent.py "What are the support hours?"

# Go
cd client/go
go run . "What are the support hours?"
```

Add `--stream` (Python) or `-stream` (Go) to see the answer as it arrives.

## Try it on your machine

Python: runs the real agent with a fake model. No Azure, no cost.

```powershell
cd python/local
uv run --project ../project/agents/observability/src pytest          # the tests
uv run --project ../project/agents/observability/src python run_local.py   # then, in a second window:
Invoke-RestMethod http://localhost:8088/responses -Method Post -ContentType "application/json" -Body '{"input":"Hello"}'
```
