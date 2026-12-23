## Observability hosted agent

A hosted agent: Python code built with Microsoft Agent Framework, run by Foundry. It answers short questions. Its model
calls go through the AI gateway like every other agent's. A blank request is refused without a model call (the reply
starts with `REJECTED:`), and a failed model call reaches the caller as one generic line (the details are in the logs).

**Owner:** your team · **Status:** example (replace) · **Kind:** hosted
