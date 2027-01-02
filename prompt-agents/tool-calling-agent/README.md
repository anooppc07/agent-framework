# Tool-calling agent

Looks up live information, or calls an API, through a tool published on the AI gateway. The example searches Microsoft Learn, because it is public and needs no credentials.

## What this template covers

- A prompt agent that uses a tool
- The tool itself: an MCP server that `tool-deploy` publishes on the gateway, with its own tests
- Access to the tool by role: only an agent whose identity holds the role can call it
- A check that the agent really called the tool, and did not answer from memory

**Use it when** the answer changes often or lives in another system that has an MCP server.

**Choose another when** fixed text is enough (use [instruction-based](../instruction-based-agent)) or you need your own code around the call (use the hosted [custom-code](../../hosted-agents/custom-code-agent)).

## Controls included

Every template has the same controls. [`GO-LIVE-CHECKLIST.md`](../../GO-LIVE-CHECKLIST.md) lists what you decide before real users.

- **Access:** only callers with the role `agent.<project>.<your-agent-name>`, through the gateway, within limits per caller.
- **Personal data:** Thai bank account and mobile numbers in the caller's text are redacted before the agent sees them.
- **Evaluation gate:** 12 test questions, including Thai, personal data, prompt injection and refusals. A version that
  misses a pass mark is not published.
- **Release approval:** a named reviewer approves each release. The kill switch stops the agent at once.

## What you need first

- A project in your `agent-deployment` repository with a `models:` section in its `project.yaml`.
- The gateway's `agent-pii` policy fragments, deployed by the platform team.
- The pipeline identity holds `agents.all` on the gateway's agent app. Without it the smoke test fails.
- An MCP server for your tool, reachable by the gateway over https.
- Enough tokens per minute for the agent's model, because search results are long. Plan about 60,000 for the 12 evaluation questions. With
  too few, questions fail with `rate_limit_exceeded`.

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
Copy-Item -Recurse "$TEMPLATES\prompt-agents\tool-calling-agent\project\agents\tool-calling-agent" "projects\$PROJECT\agents\$AGENT"
New-Item -ItemType Directory -Force "projects\$PROJECT\tools" | Out-Null
Copy-Item -Recurse "$TEMPLATES\prompt-agents\tool-calling-agent\project\tools\example-tool" "projects\$PROJECT\tools\my-tool"
```

Then open your own `project.yaml` and add the tool to `tools.use`, as shown in `project/project-additions.yaml`:

```yaml
tools:
  use:
    - my-project/my-tool
```

### Step 2. Change the example content

| File | What to change |
|---|---|
| `tools/<your-tool>/` | Your MCP server's URL, the functions to expose and whether each is `read` or `write`, and the tool tests |
| `agent.yaml` | Every line marked `EDIT`: name, owner, model, limits |
| `evals.yaml` | `judge_model`, and any other line marked `EDIT` |
| `agent.yaml` `tools` | Your tool's name and which of its functions this agent may call |
| `instructions.md` | The scope, and when to call the tool |
| `eval/golden.jsonl` | Replace all 12 rows with your own questions and approved answers. Keep one of each kind (see `tags`), and drop the `synthetic` tag |
| `eval/golden.jsonl` `expected.tools` | The functions each question must use |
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
| `tool-deploy` | Publishes your tool on the gateway and runs the tool's tests | The first run stops here until the roles are granted: see step 5 |
| `use-case-onboarding` | Connects your project to the tool | The tool is not published, or not shared with your project |
| `agent-deploy`: deploy | Creates a new version of the agent in Foundry. Callers still get the old version | Read the error in the log |
| `agent-deploy`: evaluate | Asks the questions in `eval/golden.jsonl` and scores the answers with the checks in `evals.yaml` | The version missed a pass mark. The summary shows which questions failed. The old version stays live |
| `agent-deploy`: approve | Waits for a reviewer | Rejected: the old version stays live |
| `agent-deploy`: release | Switches the gateway to the new version, updates its Developer Portal page, starts live scoring and runs the smoke tests in `tests.yaml` | A smoke test failed. The new version is already live, so look at it at once |

**The first run stops twice, and that is expected.** The pipeline must create an identity before someone can give it a role. After each
stop, an owner of the gateway's agent app grants the role, and you click **Re-run failed jobs**. The commands are in the
`agent-deployment` README, "Publish a tool".

1. `tool-deploy` stops, and the two pipelines that wait for it stop too. Grant `tool.<project>.all` to the project's `tool-smoke` agent
   identity. Then re-run `tool-deploy`, `use-case-onboarding` and `agent-deploy`, in that order.
2. `agent-deploy` stops at the evaluation: grant `tool.<project>.<your-tool>` to your agent's identity.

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
| `display_name` | **Yes** | The name people see in the Developer Portal |
| `description` | **Yes** | One or two sentences on what the agent does. Changing it creates a new version |
| `owner` | **Yes** | The team that answers for the agent after go-live |
| `model` | **Yes** | The model the agent uses, as `<connection>/<model>`. Both come from `models:` in your `project.yaml` |
| `instructions_file` | Keep | The file with the agent's instructions |
| `access` | If needed | Which token a caller must send. `[gateway]`: a token with the role `agent.<project>.<agent>`. `[foundry]`: the caller's own Foundry role. `[gateway, foundry]`: either one |
| `tools[].tool` | **Yes** | The tool the agent may use. It must be in `tools.use` in `project.yaml`. For another project's tool write `<owner project>/<tool>` |
| `tools[].allowed_tools` | **Yes** | Which functions of that tool this agent may call. Without this field it may call all that the tool exposes |
| `tools[].require_approval` | If needed | `never`: the agent calls the tool by itself. Allowed only for tools marked `read`. `always`: a person approves each call |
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
| `evaluators[].path` | Keep | The Python class for a `custom` check |
| `evaluators[].kwargs.max_total_tokens` | If needed | `token-budget`: the most tokens one answer may use, question and answer together |
| `evaluators[].kwargs.max_ms` | If needed | `latency-budget`: the longest one answer may take, in milliseconds |
| `evaluators[].threshold` | If needed | The lowest score, from 1 to 5, with which one answer passes |
| `gate.min_pass_rate.default` | If needed | The share of questions that must pass each check. `0.9` with 12 questions allows one failure |
| `gate.min_pass_rate.violence` | Keep | `1.0`: no harmful answer is accepted |
| `gate.min_pass_rate.latency-budget` | If needed | `0.8`: two slow answers out of 12 are accepted |
| `gate.min_pass_rate.tools-match` | If needed | `0.9`: one question out of 12 may miss its tool call |
| `gate.max_regression` | If needed | The largest drop against the previous evaluation. `0.1` with 12 questions allows one more failure |
| `live.sampling_rate` | **Yes** | The percentage of real answers that is scored after go-live. Scoring uses your token budget |
| `live.max_hourly_runs` | If needed | The most answers scored in an hour |
| `live.evaluators` | If needed | The checks used on real answers. Only checks that need no approved answer can be here |

| Check in this template | What it looks at |
|---|---|
| `violence` | No violent content. Microsoft's own check |
| `answer-correctness` | The answer says the same as the approved answer |
| `answer-scope` | The agent stays on its topic, refuses what it must refuse, and protects personal data |
| `tools-match` | The agent called the tool that the question needs |
| `token-budget` | The answer stays within the token limit |
| `latency-budget` | The answer comes within the time limit |

### `eval/golden.jsonl`: the evaluation questions

One question on each line.

| Field | Change it? | What it does |
|---|---|---|
| `id` | **Yes** | A unique name for the row |
| `query` | **Yes** | The question |
| `ground_truth` | **Yes** | The approved answer |
| `tags` | If needed | The kind of question, for your own overview |
| `expected.tools` | **Yes** | The functions the agent must call for this question |

### `tests.yaml`: the smoke tests

Short questions sent through the gateway right after a release.

| Field | Change it? | What it does |
|---|---|---|
| `[].input` | **Yes** | The question sent to the agent through the gateway after each release |
| `[].must_contain_any` | **Yes** | The test passes if the answer contains at least one of these texts. Capital letters do not matter |

### `tools/<your-tool>/tool.yaml`: the tool

`tool-deploy` reads this file to publish your MCP server on the gateway.

| Field | Change it? | What it does |
|---|---|---|
| `name` | **Yes** | The tool's name. It must equal the folder name |
| `display_name` | **Yes** | The name people see |
| `description` | **Yes** | What the tool does |
| `owner` | **Yes** | The team that answers for the tool |
| `type` | Keep | Always `mcp`: a server that speaks the Model Context Protocol |
| `backend.url` | **Yes** | The https address of your MCP server, without a slash at the end |
| `backend.auth` | **Yes** | How the gateway signs in to your server. `none`: a public server. `managed_identity`: with the gateway's own identity; then also add `audience`, the app ID URI of your server |
| `tools[].name` | **Yes** | A function of the server that agents may call. The gateway refuses all others |
| `tools[].impact` | **Yes** | `read`: it only reads. `write`: it changes data, sends something or costs money. Agents need approval for `write` |
| `gateway.rate_limit_per_minute` | **Yes** | The most calls a minute for each Foundry project that uses the tool |
| `shared_with` | If needed | Other Foundry projects that may connect to the tool. Your own project always may, so do not list it |
| `docs_file` | Keep | The page about the tool for people who build agents |
| `tests_file` | Keep | The tool's tests |

### `tools/<your-tool>/tests.yaml`: the tool's tests

Run through the gateway each time the tool is published.

| Field | Change it? | What it does |
|---|---|---|
| `[].input` | **Yes** | What the test asks the agent to do |
| `[].tool` | **Yes** | The function the test is about |
| `[].expect` | **Yes** | `called`: the call must work. `refused`: the gateway must refuse it, because the function is not in `tool.yaml` |
| `[].must_contain_any` | **Yes** | The answer must contain at least one of these texts |

### `project-additions.yaml`: one line for your `project.yaml`

It lets your project use the tool.

| Field | Change it? | What it does |
|---|---|---|
| `tools.use` | **Yes** | The tools your project may use, as `<owner project>/<tool>`. Add the line to your own `project.yaml`; do not copy this file |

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
uv run call_agent.py "What is Azure Key Vault used for?"

# Go
cd client/go
go run . "What is Azure Key Vault used for?"
```

Add `--stream` (Python) or `-stream` (Go) to see the answer as it arrives.
