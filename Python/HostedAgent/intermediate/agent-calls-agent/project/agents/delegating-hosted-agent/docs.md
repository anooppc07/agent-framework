## Agent that calls agents

A hosted agent: Python code built with Microsoft Agent Framework, run by Foundry. It answers short questions itself and
asks other agents of the platform, through the AI gateway, when a question belongs to one of them. It calls them with its
own identity, so each called agent's owner decides whether this agent may call it. A blank request is refused without a
model call, and a failed model call reaches the caller as one generic line.

**Owner:** your team · **Status:** example (replace) · **Kind:** hosted
