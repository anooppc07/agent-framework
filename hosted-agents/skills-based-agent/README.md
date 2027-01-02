# Skills-based agent

Follows shared, versioned procedures (skills): written steps, reference tables and small scripts that several agents can reuse.

## What this template covers

- A hosted agent that uses skills from a Foundry toolbox
- One example skill: the steps, a table of limits, a script that checks a request, and tests
- The skill's own release: `skills-release` tests it and asks for approval, separately from the agent
- A check of every skill file against the list in Foundry before the agent uses it

**Use it when** the same rules serve several agents, or the rule owner releases changes separately from the agent.

**Choose another when** one agent uses the rules (put them in [instruction-based](../../prompt-agents/instruction-based-agent)).

**Python only.**

## Controls included

Every template has the same controls. [`GO-LIVE-CHECKLIST.md`](../../GO-LIVE-CHECKLIST.md) lists what you decide before real users.

- **Access:** only callers with the role `agent.<project>.<your-agent-name>`, through the gateway, within limits per caller.
- **Personal data:** Thai bank account and mobile numbers in the caller's text are redacted before the agent sees them.
- **Fixed behaviour:** a caller sends text only. The model, the instructions and the tools come from your files.
- **Evaluation gate:** 12 test questions, including Thai, personal data, prompt injection and refusals. A version that
  misses a pass mark is not published.
- **Release approval:** a named reviewer approves each release. The kill switch stops the agent at once.

## How the skills reach the agent

1. `skills-release` tests a changed skill, waits for approval and publishes it in Foundry.
2. When the agent's container starts, it downloads the skills of its toolbox and checks every file.
3. The agent sees the name and description of each skill. It loads a skill when a question needs it, and runs the skill's script in its
   own container.

- **To give the agent a new skill version**, raise `SKILLS_REFRESH` in `env/dev.env` and merge. The agent is then evaluated with it.
- Foundry may also start a new container by itself. That container loads the newest approved skill, without a new evaluation of the
  agent. This is why each skill has its own tests and approval.
- The scripts run without the agent's settings and stop after 30 seconds. They need no network: a call to another system belongs in a
  tool.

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

cd C:\work\agent-deployment
git switch main
git pull
git switch -c "add-$AGENT"
New-Item -ItemType Directory -Force "projects\$PROJECT\agents" | Out-Null
Copy-Item -Recurse "$TEMPLATES\hosted-agents\skills-based-agent\python\project\agents\skills-based-agent" "projects\$PROJECT\agents\$AGENT"
Copy-Item -Recurse -Force "$TEMPLATES\hosted-agents\skills-based-agent\python\project\skills" "projects\$PROJECT"
Copy-Item -Recurse -Force "$TEMPLATES\hosted-agents\skills-based-agent\python\project\toolboxes" "projects\$PROJECT"
```

### Step 2. Change the example content

| File | What to change |
|---|---|
| `agent.yaml` | Every line marked `EDIT`: name, owner, model, limits |
| `evals.yaml` | `judge_model`, and any other line marked `EDIT` |
| `skills/request-rules/` | The steps in `SKILL.md`, the limits in `references/limits.md`, the same limits in `scripts/check_request.py`, and the skill tests. Name every file in `SKILL.md` |
| `toolboxes/` | The toolbox name and its skills |
| `src/instructions.md` | The scope. Put every must-follow rule here, because the agent decides when to load a skill |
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
| `skills-release` | Scans the skill, runs its tests, waits for approval, then releases it | The old skill version stays in use |
| `agent-deploy`: build | Builds the image from `src/Dockerfile`. The same code is not built twice | Read the build log |
| `agent-deploy`: deploy | Creates a new version of the agent in Foundry. Callers still get the old version | Read the error in the log |
| `agent-deploy`: evaluate | Asks the questions in `eval/golden.jsonl` and scores the answers with the checks in `evals.yaml` | The version missed a pass mark. The summary shows which questions failed. The old version stays live |
| `agent-deploy`: approve | Waits for a reviewer | Rejected: the old version stays live |
| `agent-deploy`: release | Switches the gateway to the new version, updates its Developer Portal page, starts live scoring and runs the smoke tests in `tests.yaml` | A smoke test failed. The new version is already live, so look at it at once |

`agent-deploy` waits until `skills-release` has finished, so approve the skill first.

**The first `agent-deploy` run stops, and that is expected.** It prints a command that gives the agent's identity the role Foundry User on
the project. An owner runs it. Then click **Re-run failed jobs**.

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
| `toolboxes` | **Yes** | The toolboxes whose skills the agent uses. Each is a file in `projects/<project>/toolboxes/` |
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
| `SKILLS_REFRESH` | If needed | Raise the number to give the agent the newest approved skills. That creates a new version, which is evaluated and approved like any other |

### `toolboxes/request-rules-toolbox.yaml`: the toolbox

A toolbox is a list of skills that agents can use.

| Field | Change it? | What it does |
|---|---|---|
| `name` | **Yes** | The toolbox's name. It must equal the file name |
| `description` | **Yes** | What the toolbox is for |
| `skills` | **Yes** | The skills in it, by folder name. They must be in the same project |

### `skills/<your-skill>/SKILL.md`: the top of the file

The lines between the two `---` marks.

| Field | Change it? | What it does |
|---|---|---|
| `name` | **Yes** | The skill's name. It must equal the folder name |
| `description` | **Yes** | What the skill does and **when to use it**. The agent reads this to decide if it needs the skill |

### `skills/<your-skill>/tests.yaml`: the skill's tests

`skills-release` runs them before it releases the skill.

| Field | Change it? | What it does |
|---|---|---|
| `tests[].input` | **Yes** | A question that needs the skill |
| `tests[].must_contain_any` | **Yes** | The answer must contain at least one of these texts |
| `scripts[].run` | **Yes** | A command that runs one of the skill's scripts |
| `scripts[].expect_contains` | **Yes** | Text that the output must contain |
| `scripts[].expect_exit` | If needed | The exit code to expect. Without this field it is `0` |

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
uv run call_agent.py "Can I submit a standard request with 12 items and 5 working days' notice?"

# Go
cd client/go
go run . "Can I submit a standard request with 12 items and 5 working days' notice?"
```

Add `--stream` (Python) or `-stream` (Go) to see the answer as it arrives.

## Try it on your machine

Python: runs the real agent with a fake model. No Azure, no cost.

```powershell
cd python/local
uv run --project ../project/agents/skills-based-agent/src pytest          # the tests
uv run --project ../project/agents/skills-based-agent/src python run_local.py   # then, in a second window:
Invoke-RestMethod http://localhost:8088/responses -Method Post -ContentType "application/json" -Body '{"input":"Hello"}'
```
