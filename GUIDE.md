# Using a template

The step-by-step guide. For what these templates are for, see the [README](README.md).

Starter agents for the SCBX AI platform. Each one is a complete agent folder: copy it into your project, change a few
fields, merge, and the `agent-deployment` pipeline validates it, evaluates it, asks for approval and publishes it
behind the AI Gateway. You do not need to touch the platform itself.

## Pick a template

First choose the **type** of agent, then the **level**.

| Type | Folder | Choose it when |
|---|---|---|
| **Prompt agent** | `Python/PromptAgent/` | Instructions and a model are enough. No code to write or run. Foundry runs the agent. |
| **Hosted agent** | `Python/HostedAgent/` | You need your own code: your own tools, calls to your own systems, workflows, or state. It runs as a container. |

| Level | Meaning |
|---|---|
| `novice` | The smallest agent of its type. Start here. |
| `intermediate` | One extra capability on top of the novice agent: a tool, tracing, calling another agent, human approval. |
| `expert` | Production-grade or several moving parts: a prompt agent set up for go-live, multi-agent workflows, state kept in a database. |

### Prompt agents

| Template | What it gives you |
|---|---|
| [`PromptAgent/novice/basic`](Python/PromptAgent/novice/basic) | Instructions and a model, nothing else. |
| [`PromptAgent/novice/onboarding`](Python/PromptAgent/novice/onboarding) | The basic agent plus the onboarding checklist you work through before go-live (tracing, tokens, errors, alerts and more). |
| [`PromptAgent/intermediate/mcp-tool`](Python/PromptAgent/intermediate/mcp-tool) | An agent that calls a tool exposed through the gateway (an MCP tool), and the tool's own folder. |
| [`PromptAgent/intermediate/toolbox-skills`](Python/PromptAgent/intermediate/toolbox-skills) | An agent that uses a toolbox and a skill. |
| [`PromptAgent/expert/production-grade`](Python/PromptAgent/expert/production-grade) | A prompt agent set up the way a production agent should be: hardened instructions, a larger golden set with refusal, personal-data and injection cases, several evaluators, both personal-data detectors, live scoring, and a go-live checklist. |

### Hosted agents

| Template | What it gives you |
|---|---|
| [`HostedAgent/novice/basic`](Python/HostedAgent/novice/basic) | The smallest hosted agent: your Python code in a container, answering short questions. **Read this README first**: the other hosted READMEs point back to it. |
| [`HostedAgent/intermediate/observability`](Python/HostedAgent/intermediate/observability) | Tracing on, with prompt and reply text kept out of the traces. |
| [`HostedAgent/intermediate/agent-calls-agent`](Python/HostedAgent/intermediate/agent-calls-agent) | An agent that asks other platform agents through the gateway. |
| [`HostedAgent/intermediate/human-in-the-loop`](Python/HostedAgent/intermediate/human-in-the-loop) | A draft that pauses for a person to approve, revise or reject it before anything is published. |
| [`HostedAgent/expert/orchestration`](Python/HostedAgent/expert/orchestration) | A drafter and a reviewer working in turn, as a sequential chain or a group chat. |
| [`HostedAgent/expert/shared-session-handoff`](Python/HostedAgent/expert/shared-session-handoff) | Several agents sharing one conversation, with a handoff between them and state kept in Cosmos DB. |

### Prompt agents in Rust

A prompt agent is declarative, so the agent you deploy is the same in every language. The `Rust/` edition has the same five
prompt templates, each with the identical `project/` folder plus a small `client/` crate that calls the deployed agent
through the gateway (it uses your `az login`; no key is stored). Choose by the language of the code that will call the agent.

| Template | Same as |
|---|---|
| [`Rust/PromptAgent/novice/basic`](Rust/PromptAgent/novice/basic) | `Python/PromptAgent/novice/basic` |
| [`Rust/PromptAgent/novice/onboarding`](Rust/PromptAgent/novice/onboarding) | `Python/PromptAgent/novice/onboarding` |
| [`Rust/PromptAgent/intermediate/mcp-tool`](Rust/PromptAgent/intermediate/mcp-tool) | `Python/PromptAgent/intermediate/mcp-tool` |
| [`Rust/PromptAgent/intermediate/toolbox-skills`](Rust/PromptAgent/intermediate/toolbox-skills) | `Python/PromptAgent/intermediate/toolbox-skills` |
| [`Rust/PromptAgent/expert/production-grade`](Rust/PromptAgent/expert/production-grade) | `Python/PromptAgent/expert/production-grade` |

## What is inside every template

```
<template>/
  README.md        the quick guide for that template: configure it, deploy it, run it
  project/         what you copy into your agent-deployment repository
    agents/<agent-name>/
      agent.yaml      name, owner, model, limits, who may call it, personal-data (pii) settings
      docs.md         what the agent does, shown to people who find it in the catalogue
      tests.yaml      smoke tests, sent through the gateway after a release
      evals.yaml      the evaluation gate: datasets, evaluators, pass marks
      eval/           the golden questions and any custom judge
  local/           optional: try it on your machine (not copied)
```

A prompt agent adds `instructions.md`. A hosted agent adds `src/` (the code and its Dockerfile) and `env/` (settings per
stage). Some templates add a `tools/`, `skills/` or `infra/` folder, described in their own README. A Rust template has a
`client/` folder in place of `local/`.

The `_shared/` folder at the top of this repository holds helpers used by the maintainers' own checks. You do not copy it.

## Use a template in five steps

The steps are the same for every template. Each template's README lists what is specific to it.

1. **Copy.** Copy the template's `project/agents/<agent-name>/` folder to `projects/<your-project>/agents/<your-agent-name>/`
   in your `agent-deployment` repository. The project must already exist there, with a `models:` section in its
   `project.yaml`. Rename the folder to your agent's name (lowercase letters, digits and hyphens); the `name` in
   `agent.yaml` must match it.
2. **Edit.** Change every line marked `EDIT` in `agent.yaml` and `evals.yaml`:
   - `owner`: your team.
   - `model` and `judge_model`: `<your project's models connection>/<a model your project allows>`. Replace the
     `<connection>` placeholder.
   - the instructions (`instructions.md` for a prompt agent, `src/main.py` for a hosted agent).
   - the golden questions in `eval/golden.jsonl`. They are examples; **replace all of them** with questions and expected
     answers for your agent.
   - the `gateway` limits, if the defaults do not suit you.
3. **Merge to `main`.** The pipeline then runs, in this order: validate, deploy a new agent version, **evaluation gate**
   (every golden question is scored; a version that misses a pass mark is not published and the previous version keeps
   serving), **approval** by a reviewer, **release** (the gateway switches to the new version), and last the **smoke
   tests** from `tests.yaml`. A smoke test runs after the switch, so a failing one fails the job but does not undo the
   release.
4. **Set up access, once.** The pipeline makes no role assignments. An owner of the gateway's agent app creates the role
   `agent.<project>.<agent-name>` and assigns it to each person, group or service that may call the agent. Until the
   role exists, callers can use `agent.<project>.all`. The commands are in the `agent-deployment` README under "Grant
   access". A hosted agent also needs the platform team to have given your project's Foundry identity **AcrPull** on the
   container registry, and `ACR_NAME` set on the GitHub environment. The template's own README says exactly what applies.
5. **Call it through the gateway.** Send the same request you would send to Foundry, to
   `<gateway URL>/ai/<project>/<agent-name>/...`, with a bearer token for the gateway's agent app (no subscription key):

   | Agent | Path after `/<agent-name>/` |
   |---|---|
   | Hosted | `endpoint/protocols/openai/responses?api-version=v1` |
   | Prompt | `openai/v1/responses` |

   ```bash
   TOKEN=$(az account get-access-token --scope <AGENTS_APP_ID>/.default --query accessToken -o tsv)
   # hosted agent
   curl -s "<gateway URL>/ai/<project>/<agent-name>/endpoint/protocols/openai/responses?api-version=v1" \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"input":"Hello"}'
   # prompt agent: same call, different path
   curl -s "<gateway URL>/ai/<project>/<agent-name>/openai/v1/responses" \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"input":"Hello"}'
   ```

   An agent whose `access` is `[foundry]` takes a Foundry token (`--scope https://ai.azure.com/.default`) instead.

## Personal data

Every template ships with a `pii:` block in `agent.yaml` (`mode: redact` with the shared Thai patterns for bank account
numbers and mobile numbers). The gateway replaces a match in what a caller sends with a tag such as `[THMobile]` before the
agent sees it. It covers the caller's own text only, not the agent's answers or traces, and only the patterns listed;
names, addresses and card numbers need the Language-service detector, which your platform team sets up. Whether `redact`,
`block`, `detect` or `off` is right is your decision. The gateway must have the `agent-pii` policy fragment, which the
platform team deploys; without it the release smoke test fails.

## Where to look next

- The platform's own README in `agent-deployment` covers pipelines, environments, access, hosted agents, tools and skills.
- Each template's README starts with when to choose it and ends with how to run and change it.
