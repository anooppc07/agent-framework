## Drafter and reviewer

A hosted agent: Python code built with Microsoft Agent Framework, run by Foundry. Two agents, a drafter and a reviewer, work
on a request in turn. `ORCHESTRATION_PATTERN` in `env/<environment>.env` picks how: `sequential` (the reviewer improves the
drafter's text and the caller gets that final text) or `group-chat` (the two take turns for four rounds and the caller gets
every turn). A blank request is refused without a model call.

**Owner:** your team · **Status:** example (replace) · **Kind:** hosted
