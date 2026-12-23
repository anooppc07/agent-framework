# Prompt agent (Rust): toolbox-skills

Level: intermediate | Folder: Rust/PromptAgent/intermediate/toolbox-skills

A prompt agent (no code) that uses a **skill** served by a **toolbox**. A skill is reusable guidance: steps, reference
files and a small script. Several agents can share it, and it is released on its own, with its own tests and approval. A
small Rust program in `client/` calls the deployed agent. The agent itself is declarative, so the Rust edition and the
[Python edition](../../../../Python/PromptAgent/intermediate/toolbox-skills/README.md) deploy the same agent: their
`project/` folders are identical. Choose by the language of the code that will call it.

Choose this when the agent needs shared, versioned guidance or a small script. If instructions alone are enough, start
from [Prompt agent (Rust): basic](../../novice/basic/README.md). If the agent needs to call an HTTP tool server, use
[Prompt agent (Rust): mcp-tool](../mcp-tool/README.md). A hosted agent does not use this template: it reads a toolbox from
its own code.

> **A prompt agent uses a toolbox's skills only through the Copilot harness (preview).** `agent.yaml` therefore carries
> `harness: microsoft_copilot_preview`, the only value accepted, and `validate` refuses a prompt agent that has
> `toolboxes:` without it. Do not add `shell:` to the toolbox file: this platform does not accept that key.
> The harness must also be **enabled for your Azure subscription**, or the deploy fails
> (see [Before you merge](#before-you-merge)).

## What is in this folder

You copy three folders from `project/`:

```
project/
  skills/example-skill/
    SKILL.md                  front matter (name, description) and the steps the agent follows
    references/limits.md      a table the skill reads when a step needs it
    scripts/check_booking.py  a small offline script the agent can run
    tests.yaml                release tests for the skill: behaviour tests and script tests
  toolboxes/example-toolbox.yaml   the set of skills an agent connects to
  agents/skills-prompt-agent/
    agent.yaml                the agent: name, owner, model, limits, `toolboxes:`, `harness:`, `pii:`
    instructions.md           what the agent is told
    docs.md                   what the agent does, shown to the people who find it
    tests.yaml                smoke tests, sent through the gateway after the release
    evals.yaml                the evaluation gate, the nightly report and live scoring
    eval/golden.jsonl         3 example questions with expected answers (tagged "synthetic")
    eval/prompt/on-topic.md   the agent's own LLM judge
client/                       optional, you do not copy it: the Rust program that calls the deployed agent
  Cargo.toml
  Cargo.lock
  src/main.rs
  .gitignore
```

## Quick start

1. In your `agent-deployment` repository, copy:
   - `project/skills/example-skill/` to `projects/<project>/skills/<your-skill-name>/`
   - `project/toolboxes/example-toolbox.yaml` to `projects/<project>/toolboxes/<your-toolbox-name>.yaml`
   - `project/agents/skills-prompt-agent/` to `projects/<project>/agents/<your-agent-name>/`

   The project must already exist (`project.yaml`, `project.md`) with a `models:` section. Skills and toolboxes are not
   listed in `project.yaml`.
2. Edit the fields in [Configure it](#configure-it).
3. Check [Before you merge](#before-you-merge), then merge to `main`. The pipelines validate, deploy, evaluate, ask for approval and publish
   ([What the pipelines do](#what-the-pipelines-do)). On the first release, a reviewer must approve skills-release
   before agent-deploy can finish.
4. Do the one-time access steps in [What you do outside the pipeline](#what-you-do-outside-the-pipeline).
5. Call the agent through the gateway with the Rust client, see [Call it from Rust](#call-it-from-rust). Your platform
   team gives you the gateway address and the app ID.

## Before you merge

- **The Copilot harness must be enabled for your Azure subscription.** It is a preview feature. If it is not, Foundry
  refuses to create the agent ("not enabled for this subscription"): `validate` still passes and the deploy job then
  fails with Foundry's message. Ask your platform team to confirm it is enabled, or to enable it, before you merge.
- **The agent's own identity needs the role Foundry User on the Foundry project**, so it can read its toolbox. The
  pipeline makes no role assignments. When the role is missing, deploy stops and prints the exact command for an owner
  to run ([What you do outside the pipeline](#what-you-do-outside-the-pipeline)). Re-run the job after that.
- **A skill release does not reach the agent by itself.** A prompt agent's skill versions are fixed in the agent version
  (see [What the pipelines do](#what-the-pipelines-do)).

## Configure it

Everything marked `EDIT` in `agent.yaml`, `evals.yaml` and the toolbox file. The fields you must change:

| What | Where | Rule |
|---|---|---|
| Agent name | `agent.yaml` `name`, the agent folder name, the `skills-prompt-agent-` prefix of the evaluator `ref` in `evals.yaml` | Lowercase letters, digits and hyphens. The folder name must equal `name`. The evaluator `ref` must start with the agent name. Rename all of them together |
| Display name, description | `agent.yaml` `display_name`, `description` | Say what your agent does |
| Owner | `agent.yaml` `owner` | Your team |
| Access | `agent.yaml` `access: [gateway]` | Leave as is: callers reach the agent through the gateway, and the agent role `agent.<project>.<your-agent-name>` decides who may call it |
| Docs | `docs.md` | What the agent does, who may call it (the role `agent.<project>.<your-agent-name>`), what it must never do |
| Model | `agent.yaml` `model`, `evals.yaml` `judge_model` | `<your project's models.connection>/<a model in its models.allowed>`. Replace the `<connection>` placeholder |
| Instructions | `instructions.md` | This is the agent. At least 20 characters. Put every must-follow rule here: the agent decides when to load a skill, so a rule that lives only in a skill may be skipped |
| Golden rows | `eval/golden.jsonl` | **Replace all three.** They are synthetic examples. At least 3 rows. Keep `id`, `query` and `ground_truth`. Drop the `synthetic` tag once the rows are yours |
| Judge | `eval/prompt/on-topic.md` | Describe what a good answer is for your agent. Keep `{{response}}` and the JSON output format |
| Limits | `agent.yaml` `gateway` | `rate_limit_per_minute` and `quota_per_day`: whole numbers above zero |
| Skill name | the skill folder, `name:` in `SKILL.md`, `skills:` in the toolbox file | Lowercase letters, digits and single hyphens, at most 64. The folder name must equal the front-matter `name`. Rename all three together |
| Skill description | `SKILL.md` front matter | At most 1024 characters. The agent uses it to choose the skill, so say **when** to use it |
| Files the skill uses | `SKILL.md` | **Name every file in `references/` and `scripts/` in `SKILL.md`.** The agent only finds files the skill points to. Only `SKILL.md`, `tests.yaml`, `references/`, `scripts/` and `assets/` are allowed at the top level of a skill. At most 1 MB per file and 5 MB per skill |
| Scripts | `scripts/` | `.py`, `.sh`, `.js` or `.ps1`. **No network calls** (`scan` stops them), no process execution, no `eval`. Anything a skill needs from outside goes through a tool |
| Skill content | `references/limits.md` and the table in `scripts/check_booking.py` | The booking limits are examples. Replace both and keep them the same: nothing checks that they agree |
| Skill tests | the skill's `tests.yaml` | At least one. `scripts:` tests (`run`, `expect_contains`, `expect_exit`) run offline in a copy of the skill. `tests:` behaviour tests need a model, so they run only in the pipeline |
| Toolbox name | the toolbox file name, `name:` inside it, `toolboxes:` in `agent.yaml` | The file name must equal `name`. The toolbox lists skills of **this** project only |
| Toolbox description | `description:` in the toolbox file | What the skills are for |
| Harness | `agent.yaml` `harness:` | Keep `microsoft_copilot_preview`. It is required for a prompt agent with `toolboxes:`, and no other value is accepted. Never set it on a hosted agent |

### The pii block

`agent.yaml` carries `pii:` with `mode: redact` and the shared Thai patterns `THBankAccount`, `THBankAccountKeyword`
and `THMobile`. The gateway replaces each match in what a caller sends with a tag such as `[THMobile]` **before the
agent sees it**, so the model and Foundry's stored conversation never hold the value. `on_unavailable: block` refuses
the call when the check is unavailable, instead of letting text through unchecked.

What it does **not** cover:

- Only the caller's own text. Not the agent's answers, tool results, instructions or traces.
- Only text that matches these patterns. A name, an address or a card number is **not** caught unless you add the
  Language-service detector (`language_service:` in the block). That needs the environment's Azure AI Language account,
  which your platform team sets up. Add it before real customer data goes through.
- Whether `redact`, `block`, `detect` or `off` is right for your agent is your decision. Change `mode` and release; no
  new agent version is needed.

The gateway must have the `agent-pii` policy fragment, which the platform team deploys. Without it the release smoke
test fails. The smoke test sends one probe per detector and fails if a probe is not caught.

### Evaluation and the gate

`evals.yaml` holds the gate (a new version must pass before it goes live), a nightly report on the served version, and
live scoring of a sample of production answers.

- **Rate** = rows passed / rows. The default minimum is `0.8` (`gate.min_pass_rate.default`). `violence` needs `1.0`.
- **`relevance` is set to `0.6`.** With 3 rows, 2 of 3 passing is 67%. The example off-topic row is refused on purpose,
  and the built-in relevance judge scores a refusal low. Raise it to `0.8` once you have 6 or more rows.
- **`max_regression: 0.4`.** A drop bigger than this against the previous version fails. One row is 33% of 3 rows, so
  `0.2` would fail on a single row. With 10 or more rows, lower it again.
- A small golden set is strict: one failing row can fail the gate. Replace the examples with at least 10 rows of your own.
- `on-topic` is your own judge (`eval/prompt/on-topic.md`, threshold 4). Its `ref` must start with the agent name.
- `live:` scores `sampling_rate: 10` percent of completed responses, at most `max_hourly_runs: 20` per hour, with
  `relevance` and `violence` (judges of the answer alone, because live answers have no ground truth).
- The judges run through the AI gateway and use the project's budget.

### Smoke test

`tests.yaml` (in the agent folder) is read only by the smoke test, never by the gate. Each input is sent through the
gateway and the answer must contain one of `must_contain_any`. Write smoke tests the agent will pass.

## What the pipelines do

Skills are released by **skills-release**, not by agent-deploy. agent-deploy does not trigger on changes in `skills/` or
`toolboxes/`.

**skills-release** (when a skill or toolbox changes):

1. Validates the skills, then scans them for secrets, personal data and prompt-injection text.
2. Runs the script tests (`scripts:` in the skill's `tests.yaml`).
3. Publishes each changed skill as a **new version that is not yet the default**.
4. Tests a candidate toolbox, including the behaviour tests (`tests:`).
5. **Asks a reviewer to approve** a release plan (environment `agent-<env>-release`).
6. Makes the new versions the defaults.

**agent-deploy** (when the agent folder changes), in order:

1. **Validate** the folder, then **deploy**: create a new agent version in your Foundry project with the Copilot
   harness and the toolbox's skills, each at its **current default version**. agent-deploy waits for the skills-release
   run of the same commit, so a reviewer must approve that release first. Deploy stops if the harness is not enabled
   for the subscription, or if the agent's identity lacks Foundry User on the project.
2. **Evaluation gate**: run every golden row through the new version and score it with `evals.yaml`. A version that
   fails stays unserved and the previous one keeps serving.
3. **Approval**: a reviewer reads the release plan and the scores.
4. **Release**: the gateway switches to the new version, then the live-evaluation rules are set.
5. **Smoke test, last.** It runs after the gateway has switched, so a failing smoke test fails the job but does not undo
   the release.

The agent gets each skill at its **default version as of its last agent-deploy run**, and Foundry stores that version
in the agent version. Releasing or rolling back a skill therefore does **not** change a running agent. agent-deploy
does not trigger on changes in `skills/` or `toolboxes/`, so after a skill release run agent-deploy by hand, or change
anything in the project's agents. The new agent version is then evaluated and approved like any other change. The
skill's scripts run in Foundry's sandbox, not on your machine.

## What you do outside the pipeline

The pipelines make no role assignments, so these steps are yours.

1. **Decide who may call the agent.** The pipeline cannot do it. An owner of the gateway's agent app creates the role
   `agent.<project>.<your-agent-name>` (`python3 scripts/agent_pipeline.py roles <project>` in `agent-deployment`, run
   after `az login`, with `AGENTS_APP_ID` set), then assigns it to each user, group or service principal that may call
   the agent. Until the role exists, callers can use `agent.<project>.all`. The assignment commands are in
   [Prompt agent (Rust): basic](../../novice/basic/README.md#what-you-do-outside-the-pipeline).
2. Confirm your gateway has the `agent-pii` policy fragment (see [The pii block](#the-pii-block)).

3. **Give the agent's identity access to its toolbox.** Each agent has its own Entra agent identity, which reads the
   toolbox. If deploy stops with "Toolbox access missing", it prints an
   `az role assignment create ... --role "Foundry User"` command with the identity and the project filled in. Ask an
   owner to run exactly that command, then re-run the job.

## Call it from Rust

`client/` is a small Rust program (no async runtime, two dependencies: `reqwest` and `serde_json`). It signs in with
your `az login`, sends one question to the agent through the gateway and prints the reply. It needs Rust (`cargo`), the
Azure CLI, and the agent role from the section above.

Set these environment variables:

| Variable | Value |
|---|---|
| `GATEWAY_URL` | The gateway address, for example `https://<apim>.azure-api.net` |
| `PROJECT` | Your project's name, the `<project>` in the gateway path `ai/<project>`. If your gateway path is different, change the `format!` line in `src/main.rs` |
| `AGENT_NAME` | The agent's name, the folder you created. Optional: it defaults to `skills-prompt-agent` |
| `AGENTS_APP_ID` | The application ID of the gateway's agent app. Ask your platform team |

Build and run it from `client/`. The question is the rest of the command line:

```bash
az login
export GATEWAY_URL=https://<apim>.azure-api.net PROJECT=<project> AGENT_NAME=<your-agent-name> AGENTS_APP_ID=<AGENTS_APP_ID>
cd client
cargo run --release -- "Can I book the small room for 3 hours for 2 people?"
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

The gateway is plain HTTPS, so the same agent can be called from any language. The equivalent call:

```bash
TOKEN=$(az account get-access-token --scope <AGENTS_APP_ID>/.default --query accessToken -o tsv)
curl -s "https://<apim>.azure-api.net/ai/<project>/<your-agent-name>/openai/v1/responses" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"input":"Hello"}'
```

## Try the skill's script

A prompt agent has no code to start locally. You can run the skill's script by hand to see its output (no network). It is
a Python script that belongs to the skill, so this step needs Python and is independent of the Rust client:

```bash
python project/skills/example-skill/scripts/check_booking.py --room small --hours 3 --people 2
```

The skill's script tests are in `project/skills/example-skill/tests.yaml` (`scripts:`). They use the same commands.

## Related templates

- [Prompt agent (Rust): basic](../../novice/basic/README.md): instructions and a model only.
- [Prompt agent (Rust): onboarding](../../novice/onboarding/README.md): the basic agent plus a `pii` block and live scoring, laid out for the agent onboarding checklist.
- [Prompt agent (Rust): mcp-tool](../mcp-tool/README.md): a prompt agent that calls an MCP tool server.
- [Hosted agent: basic](../../../../Python/HostedAgent/novice/basic/README.md): your own code in a container, when a prompt agent is not enough.
