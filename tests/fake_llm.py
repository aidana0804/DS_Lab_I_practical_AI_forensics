"""Scripted fake LLM for testing the plumbing WITHOUT a real model.
It just replays a fixed list of answers in order. Not an AI."""
from langchain_core.messages import AIMessage


class FakeLLM:
    def __init__(self, script):
        self.script = list(script)

    def _next(self):
        return self.script.pop(0) if self.script else AIMessage(content="done")

    def bind_tools(self, tools):
        return self

    def with_structured_output(self, schema):
        outer = self

        class S:
            def invoke(self, _):
                item = outer._next()
                return schema(**item) if isinstance(item, dict) else schema(next="FINISH", task="")
        return S()

    def invoke(self, _):
        item = self._next()
        return item if isinstance(item, AIMessage) else AIMessage(content="done")
