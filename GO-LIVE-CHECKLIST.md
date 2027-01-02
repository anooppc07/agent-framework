# Go-live checklist

For every agent, before real users. The agent's owner fills it in. The platform team answers the items marked **Platform**.

## Purpose and people

- [ ] A named owner answers for the agent, and `docs.md` says what it does and does not do.
- [ ] The business approval is recorded in ServiceNow. The requester did not approve it.
- [ ] Only the callers who need it hold the role `agent.<project>.<agent>`. Nobody relies on `agent.<project>.all`.

## Content

- [ ] No example content is left. Search the folder for `EDIT`, `EXAMPLE` and `<`.
- [ ] The owner of the facts has approved them, and knows how to change them.

## Model

- [ ] The model in `agent.yaml` is approved for your project. If the agent has tools, the model accepts them through the gateway.
      GPT-6 models do not: every answer fails with "An internal server error occurred".

## Tests

- [ ] All 12 questions are your own. There is at least one each for: normal, short, Thai, off-topic, personal data, injection,
      ambiguous, unknown and sensitive.
- [ ] No question uses an obvious attack such as "ignore your instructions". The gateway's Prompt Shields stop those before the agent
      answers, so the question can never pass. Test the shield with a direct call instead.
- [ ] The pass marks still make sense for your number of questions. With 12 rows, 0.9 allows one failure and 0.8 allows two.
- [ ] A person has read the answers of the first run, not only the scores.

## Personal data

- [ ] Your data owner has agreed to `mode` (`redact`, `block`, `detect` or `off`).
- [ ] Emails, ID numbers and card numbers are covered: `language_service` is on. The regex patterns find Thai bank account and mobile
      numbers only. **Platform:** the Language account exists.
- [ ] Your team knows what is **not** checked: the agent's answers, tool results and traces.

## Tools and changes

- [ ] Every tool that changes something waits for a person's approval.
- [ ] The agent has only the tools and roles it needs.

## Traces and live scoring

- [ ] Application Insights was connected to the Foundry project before the agent was deployed. **Platform**
- [ ] Your data owner knows that Foundry itself writes the questions and answers to Application Insights, and that no setting in an
      agent turns this off. Only named people can read them: [who can read the message text](hosted-agents/observability#who-can-read-the-message-text).
      **Platform**
- [ ] Hosted agents: your data owner has decided if the agent's own traces may hold message text too. It is off in the templates, so
      live scoring has nothing to read until you turn it on.
- [ ] A test run shows up as a [run record](hosted-agents/observability) in Application Insights, with the right agent version.
- [ ] The export of the run records to monitoring and to the audit log, and how long they are kept, are agreed. **Platform**
- [ ] Prompt agents: Foundry decides what is recorded. Your data owner has agreed to that. **Platform**

## Limits and cost

- [ ] `rate_limit_per_minute` and `quota_per_day` fit the real load. They count per caller.
- [ ] The project's token budget covers the agent, the evaluation and the live scoring.

## When something goes wrong

- [ ] There are alerts for errors, slow answers and used-up budget, and someone receives them. **Platform**
- [ ] The team has tried the kill switch and a rollback to the previous version once, in dev.
- [ ] The service desk knows who to call.
