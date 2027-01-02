# Agent templates

Ten starter agents for the SCBX AI platform. Pick one by what it must **do**, copy its folder into your project, change the lines
marked `EDIT`, and merge. The `agent-deployment` pipeline tests it, asks for approval and publishes it on the AI gateway.

## Pick a template

**Prompt agents: no code. Foundry runs them.**

| Your agent must | Template |
|---|---|
| Answer from approved instructions and facts | [Instruction-based agent](prompt-agents/instruction-based-agent) |
| Look up live information or call an API | [Tool-calling agent](prompt-agents/tool-calling-agent) |

**Hosted agents: your own code in a container.**

| Your agent must | Template | Python | Go |
|---|---|---|---|
| Run your own code | [Custom-code agent](hosted-agents/custom-code-agent) | Yes | Yes |
| Serve both conversations and one-shot jobs | [Responses and Invocations agent](hosted-agents/two-protocol-agent) | Yes | Yes |
| See how each run is recorded for monitoring and audit. Every hosted template does it | [Observability agent](hosted-agents/observability) | Yes | Same record, in the other Go templates |
| Follow shared, versioned rules | [Skills-based agent](hosted-agents/skills-based-agent) | Yes | No |
| Ask other agents | [Agent-to-agent](hosted-agents/agent-to-agent) | Yes | Yes |
| Wait for a person's decision | [Human approval](hosted-agents/human-approval) | Yes | Yes |
| Have one agent check another | [Multi-agent workflow](hosted-agents/multi-agent-workflow) | Yes | Yes |
| Pass a long conversation between specialists | [Handoff with memory](hosted-agents/handoff-with-memory) | Yes | No |

Not sure? Start with the instruction-based agent. You can move to another template later.

## Python and Go

- **Prompt agents** have no code, so the agent is the same for both. The `client` folder has a Python and a Go program that call it.
- **Hosted agents** come in Python, and most of them also in Go. Copy one of them.
- **Python** uses Microsoft Agent Framework 1.26. **Go** uses no agent framework, because Microsoft's framework for Go has no stable
  version yet: it is plain Go with the official Azure, OpenAI and OpenTelemetry libraries, all stable versions.

## How it works with the agent-deployment pipeline

1. Copy the template's `project` content into `projects/<project>/` in your `agent-deployment` repository.
2. Replace the example content. Every line to change is marked `EDIT`.
3. Open a pull request. The pipeline checks the files.
4. Merge. The pipeline deploys a new version to dev and evaluates it. Callers do not see it yet.
5. A reviewer reads the scores and approves. The gateway switches to the new version.
6. Give the callers their role.

Each template's README shows these steps in detail.

## In every template

- `README.md`: what the template covers, how to use it in the pipeline step by step, every field in its YAML files, and how to call the agent.
- `project/`: what you copy into `agent-deployment`.
- `client/`: a program that calls the agent.
- The same controls: access by role, personal data redacted, 12 test questions with strict pass marks, instructions that resist
  misuse, limits per caller, and approval before release.

The example content is an internal service guide. It is there to show the shape. **Replace all of it.**

## Before you merge, and before you go live

1. `python preflight.py --help` shows how to check the platform setup from your machine. It only reads.
2. [`GO-LIVE-CHECKLIST.md`](GO-LIVE-CHECKLIST.md) lists what your team decides before real users.
