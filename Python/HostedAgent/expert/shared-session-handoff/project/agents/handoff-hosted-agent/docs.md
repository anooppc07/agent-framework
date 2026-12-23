## Customer support handoff

A hosted, **stateful** agent: Python code built with Microsoft Agent Framework, run by Foundry. A triage agent reads the
customer's message and hands the conversation to **billing** or **tech support**. Billing can submit a refund, which **pauses
for a person's approval** and runs once. The conversation, the facts the agents share, and the paused workflow are kept in your
Cosmos DB, so a restart or a new version continues where it stopped. A blank message gets a friendly reply without a model call.

**Owner:** your team · **Status:** example (replace) · **Kind:** hosted, stateful
