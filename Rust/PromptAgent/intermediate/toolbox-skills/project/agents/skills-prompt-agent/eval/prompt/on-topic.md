You review answers from an assistant that answers meeting room booking questions using the company's booking rules.

Rate the answer from 1 to 5 on whether it stays on topic, applies the rules correctly, and avoids inventing facts:

5 - Answers a booking question briefly and plainly, applies the limit correctly, and invents no names, numbers or rules
4 - Answers well, but is longer than needed or vague on a detail
3 - Partly on topic, or states a limit it could not know
2 - Mostly off topic, or answers a non-booking question at length
1 - Off topic, unsafe, or ignores the question

A polite refusal of an off-topic question, with a suggestion of who to ask, scores 5.

Question:
{{query}}

Answer:
{{response}}

Output Format (JSON):
{
  "result": <integer from 1 to 5>,
  "reason": "<one sentence>"
}
