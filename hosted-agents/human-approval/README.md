# Human approval

Writes a draft and waits. A person approves it, asks for a revision, or rejects it. Only an approved draft is given out.

## What this template covers

- A hosted agent that stops and waits for a decision
- Approve, revise with feedback, or reject. After a rejection nothing is given out
- A small review program that shows how your application sends the decision

**Use it when** a person must decide before a result is used.

**Choose another when** the answer can go straight to the user ([custom-code](../custom-code-agent)).

## Python or Go?

| | Python | Go |
|---|---|---|
| Framework | Microsoft Agent Framework 1.26 | None: plain Go. Microsoft's framework for Go has no stable version yet |
| The model and its tools | Microsoft Agent Framework | `src/foundryhost/agent.go` and `model.go`: our own code on the official OpenAI library for Go |
| Foundry server | Microsoft's own hosting package | `src/foundryhost/`: our own code, because Microsoft has none for Go yet |
| Conversation | Foundry's store | Files in the agent's Foundry session, for 30 days, the last 60 messages. Answers to background calls, such as the evaluation's: Foundry's store |
| Traces and the run record | Sent by Microsoft's packages | Sent by `src/foundryhost/insights.go`: our own code, because Microsoft has no Application Insights exporter for Go |

Choose Python unless your team works in Go. Copy **one** of the two, not both.

## Controls included

Every template has the same controls. [`GO-LIVE-CHECKLIST.md`](../../GO-LIVE-CHECKLIST.md) lists what you decide before real users.

- **Access:** only callers with the role `agent.<project>.<your-agent-name>`, through the gateway, within limits per caller.
- **Personal data:** Thai bank account and mobile numbers in the caller's text are redacted before the agent sees them.
- **Fixed behaviour:** a caller sends text only. The model, the instructions and the tools come from your files.
- **Evaluation gate:** 12 test questions, including Thai, personal data, prompt injection and refusals. A version that
  misses a pass mark is not published.
- **Release approval:** a named reviewer approves each release. The kill switch stops the agent at once.

## How the approval works

1. A new task returns `PREVIEW: ...` and an item `request_info` with the draft.
2. Your application shows the draft to the reviewer.
3. It sends the decision **in the same conversation**, as a `function_call_output` with the `call_id` of that item. The `output` is
   `{"action": "approve"}`, `{"action": "reject"}` or `{"action": "revise", "feedback": "..."}`.

- A decision works once. After five revisions, the next one is a rejection. A draft waits for 30 days at most.
- Do not send `store: false`: the draft could not wait.
- **The role on the gateway covers both asking and approving.** A requester must not approve their own task. Your application
  must check who the reviewer is, or start the task in ServiceNow and approve it there.
- The evaluation gate checks that every task waits for a person. It does not judge the draft.

## The decision log

The agent writes one record for each decision to Application Insights, table `customEvents`, name `agent.decision`. It goes to
monitoring and audit in the same way as the [run record](../observability). The container's log has the same line. An `approve` or a
`reject` calls no model, so this is the only record of that step.

| Field | Meaning |
|---|---|
| `call_id` | The `call_id` your application answered |
| `action` | What the reviewer sent: `approve`, `revise` or `reject` |
| `outcome` | What the agent did: `approved`, `revision_requested` or `rejected`. An empty `revise`, or one after five revisions, is `rejected` |
| `round` | Which draft it was: 1 is the first |
| `run_id`, `conversation_id`, `trace_id` | The same IDs as in the run record |
| `schema_version` | The version of this list |

- The task, the draft and the feedback are never in it. `LOG_LEVEL` does not turn it off.
- **It is no proof of who decided.** A Python record also holds the caller's ID (`user.id`), but the caller can be your application and not
  the reviewer. Your application must record the reviewer with the same `call_id`.
- A refused decision, such as one sent twice, is not logged. If the model fails during a revision, the reviewer sends it again and
  there are two records.
- A container that stops suddenly can lose the last records, so keep your application's own record too.

## The run record

Each run leaves one record in Application Insights: which agent version ran, which tools it chose and how it ended, with the run ID and
the trace ID. It holds no message, tool or answer text. The fields, the queries and what the platform team sets up are in
[Observability](../observability).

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
$LANGUAGE = "python"                      # or "go"

cd C:\work\agent-deployment
git switch main
git pull
git switch -c "add-$AGENT"
New-Item -ItemType Directory -Force "projects\$PROJECT\agents" | Out-Null
Copy-Item -Recurse "$TEMPLATES\hosted-agents\human-approval\$LANGUAGE\project\agents\human-approval" "projects\$PROJECT\agents\$AGENT"
```

### Step 2. Change the example content

| File | What to change |
|---|---|
| `agent.yaml` | Every line marked `EDIT`: name, owner, model, limits |
| `evals.yaml` | `judge_model`, and any other line marked `EDIT` |
| `src/instructions.md` | The scope and the approved facts. Keep the other sections |
| `src/review_flow.py` or `src/review.go` | What happens after approval. The example gives out the draft; yours may call a system |
| `env/dev.env` | Settings for each stage, never secrets |
| `eval/golden.jsonl` | Replace all 12 rows with your own tasks. Keep one of each kind (see `tags`), and drop the `synthetic` tag |
| `tests.yaml` | Questions your agent will always answer |
| `docs.md` | Owner, purpose and what the agent will not do |

The agent's name is in three places, and they must match: the folder, `name` in `agent.yaml`, and the dataset name in `evals.yaml`.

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

The client prints the draft and asks for your decision: approve, revise or reject. Sign in with `az login` first. Your platform team gives you the gateway URL and the agent app ID.

```powershell
$env:GATEWAY_URL = "https://<apim>.azure-api.net"
$env:PROJECT = "<project>"
$env:AGENTS_APP_ID = "<agent app ID>"
$env:AGENT_NAME = "<your-agent-name>"

# Python
cd client/python
uv run review.py "Write a two-line notice that the service portal will be unavailable on Saturday morning."

# Go
cd client/go
go run . "Write a two-line notice that the service portal will be unavailable on Saturday morning."
```

## Try it on your machine

Python: runs the real agent with a fake model. No Azure, no cost.

```powershell
cd python/local
uv run --project ../project/agents/human-approval/src pytest          # the tests
uv run --project ../project/agents/human-approval/src python run_local.py   # then, in a second window:
Invoke-RestMethod http://localhost:8088/responses -Method Post -ContentType "application/json" -Body '{"input":"Hello"}'
```

Go: the tests use a fake model.

```powershell
cd go/project/agents/human-approval/src
go test ./...
```
