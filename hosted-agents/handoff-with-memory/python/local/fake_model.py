"""Hand-written fake model boundary (no mocks, no network). Records every call it receives."""
import asyncio

from agent_framework import (Agent, BaseChatClient, ChatResponse, ChatResponseUpdate, Content,
                             InMemoryHistoryProvider, Message, ResponseStream)
from agent_framework._tools import FunctionInvocationLayer


def _text(m):
    """A message's text. A tool message has no text of its own: its content is the function result(s), so use those."""
    if m.role == "tool":
        return " ".join(str(c.result) for c in m.contents if c.type == "function_result")
    return m.text or ""


class Models:
    def __init__(self, answers=None, errors=None, delays=None, real_shape=2, unfinished=False, tagged_text=None):
        # real_shape = how many EMPTY updates tagged with a continuation_token open each streamed answer, as a real model's
        # stream does (2 of them, then untagged text, then finish_reason=stop).
        # 2 is the default, because an agent can pass with 0 (one plain update) and fail with every real model. unfinished=True cuts a real-shaped stream off while its last update is STILL tagged.
        # tagged_text: None = the text rides on an untagged update (what a real model does). "then_untagged" = the text rides on a
        # TAGGED update and an untagged text update follows it. "cut" = the text rides on a tagged update and the stream ends.
        self.tagged_text = tagged_text
        self.real_shape = real_shape
        self.unfinished = unfinished
        self.answers = answers or {}
        self.errors = errors or {}   # role -> exception raised on that role's call
        self.delays = delays or {}   # role -> seconds to wait inside the call (forces interleaving)
        self.calls = []              # (role, [(msg_role, text)])
        self.options = []            # the options of each model call: model, instructions, tools, ...
        self.tool_results = []       # (role, [result of each tool call the model was shown]), one entry per model call

    def client(self, role):
        outer = self

        class Client(FunctionInvocationLayer, BaseChatClient):
            def _inner_get_response(self, *, messages, stream, options, **kw):
                outer.options.append(dict(options))

                async def reply():
                    outer.calls.append((role, [(m.role, _text(m)) for m in messages]))
                    outer.tool_results.append((role, [str(c.result) for m in messages for c in m.contents
                                                      if c.type == "function_result"]))
                    await asyncio.sleep(outer.delays.get(role, 0))
                    if outer.errors.get(role) is not None:
                        raise outer.errors[role]
                    answer = outer.answers.get(role)
                    if callable(answer):   # a function of the messages, e.g. an echo: a crossed answer then shows
                        return answer([(m.role, _text(m)) for m in messages])
                    return answer or f"{role}-reply"

                def contents(r):  # a string is text; a Content or a list of Content (e.g. a tool call) is used as it is
                    return [Content.from_text(r)] if isinstance(r, str) else (r if isinstance(r, list) else [r])

                if not stream:  # workflow.run() is non-streaming
                    async def go():
                        return ChatResponse(messages=Message("assistant", contents(await reply())))
                    return go()

                async def updates():  # the hosted server runs executors in streaming mode
                    if not outer.real_shape:
                        yield ChatResponseUpdate(role="assistant", contents=contents(await reply()))
                        return
                    answer = await reply()
                    for _ in range(outer.real_shape):   # what a real model sends first: empty, and tagged as unfinished
                        yield ChatResponseUpdate(role="assistant", contents=[],
                                                 continuation_token={"response_id": "resp-in-progress"})
                    if outer.tagged_text:
                        yield ChatResponseUpdate(role="assistant", contents=contents(answer),
                                                 continuation_token={"response_id": "resp-in-progress"})
                        if outer.tagged_text == "then_untagged":
                            yield ChatResponseUpdate(role="assistant", contents=[Content.from_text("+UNTAGGED")], finish_reason="stop")
                        return
                    last = ChatResponseUpdate(role="assistant", contents=contents(answer),
                                              finish_reason=None if outer.unfinished else "stop")
                    if outer.unfinished:
                        last.continuation_token = {"response_id": "resp-in-progress"}
                    yield last

                return ResponseStream(updates(), finalizer=ChatResponse.from_updates)

        return Client()

    def agent(self, role):
        return Agent(client=self.client(role), instructions=f"You are {role}.", name=role,
                     context_providers=[InMemoryHistoryProvider()])

    def roles(self):
        return [c[0] for c in self.calls]

    def texts_seen_by(self, role):
        return [[t for _, t in c[1]] for c in self.calls if c[0] == role]
