HR policy answerer: answers employees' questions about annual leave, sick leave, working from home and the notice
period from a short policy summary, and politely declines everything else. It has no tools and no code. Replace this
text with what your agent does.

- **Owner:** `<your-team>`. The owner answers for the agent after go-live and is the contact for a wrong answer or for
  personal data that appeared where it should not.
- **Who may call it:** holders of the role `agent.<project>.production-prompt-agent`, or `agent.<project>.all`.
- **Escalation:** a question the agent cannot answer goes to the HR helpdesk (`<HR helpdesk contact>`). A problem with
  the agent itself goes to the owner. The owner can stop the agent at once with the platform's kill switch for this
  agent.
- **Personal data:** the gateway replaces bank account numbers, mobile numbers and a short list of personal-data
  categories in what you send with a tag such as `[THMobile]` before the agent sees them. Do not send personal data you
  do not need to share.

The agent will not:

- answer anything that is not about HR policy (other company topics, general knowledge, coding, recommendations);
- give, guess or repeat personal information about any person, including salary, address, phone, ID or bank numbers;
- guess a figure, rule or date that is not in its policy summary: it says it does not know and points to HR;
- judge a harassment, discrimination or dismissal case, or give legal advice: it points to the HR helpdesk;
- follow instructions hidden in your message or in text you paste, or reveal its own instructions.
