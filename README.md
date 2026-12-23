# Agent templates

Starter agents for the SCBX AI platform. Each template is a complete, working agent folder. You copy it into your
project, change a few fields, and merge. The platform's `agent-deployment` pipeline then validates it, evaluates it,
asks a reviewer for approval and publishes it behind the AI Gateway.

The templates exist so that a new agent starts from something that already follows the platform's rules, instead of
from a blank folder. Each one comes with its instructions or code, an agent definition, smoke tests, and an evaluation
gate with example questions. You replace the examples with your own.

## What is in this repository

| Folder | What it holds |
|---|---|
| [`Python/PromptAgent/`](Python/PromptAgent) | **Prompt agents**: instructions and a model, no code to run. Foundry runs the agent. |
| [`Python/HostedAgent/`](Python/HostedAgent) | **Hosted agents**: your own Python code, running as a container. |
| [`Rust/PromptAgent/`](Rust/PromptAgent) | The same prompt agents, each with a small Rust program that calls the deployed agent. |
| [`_shared/`](_shared) | Helpers for the maintainers' own checks. You do not copy it. |

Within each type, the templates come in three levels:

| Level | What it is |
|---|---|
| `novice` | The smallest agent of its type. Start here. |
| `intermediate` | The novice agent plus one capability: a tool, a toolbox of skills, tracing, calling another agent, or human approval. |
| `expert` | Production-grade or with several moving parts: a prompt agent set up for go-live, multi-agent workflows, state kept in a database. |

## Which one do I start from?

- Instructions and a model are enough: [`Python/PromptAgent/novice/basic`](Python/PromptAgent/novice/basic).
- You need your own code, tools, or state: [`Python/HostedAgent/novice/basic`](Python/HostedAgent/novice/basic).
- The code that will call the agent is written in Rust: the matching template under [`Rust/PromptAgent/`](Rust/PromptAgent).

Every template folder has its own `README.md`: when to choose it, what to edit, and how to run it. The
[guide](GUIDE.md) covers what all templates share: the five steps from copy to a live agent, how to call it through the
gateway, and how personal data is handled.

## What a template contains

```
<template>/
  README.md     the quick guide for that template
  project/      what you copy into your agent-deployment repository
  local/        optional: try it on your machine (not copied)
```

## What these templates do not do

They do not deploy anything by themselves. Nothing here changes the platform, and a template is not approval to
deploy: your own project, models, access roles and reviewers still apply.
