import os

# Tests never use the database named in .env (load_env does not override this).
os.environ["DATABASE_URL"] = ""

from datetime import date

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda

from finmate.store import Store, seed_demo

TODAY = date(2026, 12, 5)   # demo data covers Sep, Oct, Nov 2026


@pytest.fixture
def store() -> Store:
    s = Store(today=TODAY)
    seed_demo(s)
    return s


class ScriptedLLM(BaseChatModel):
    """Stands in for the OpenAI model: replays scripted messages and intents,
    and records what it was shown, so graph behaviour is tested without a network."""
    script: list = []
    intents: list = []
    seen: list = []
    bound_tools: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        return ChatResult(generations=[ChatGeneration(message=self.script.pop(0))])

    def bind_tools(self, tools, **kwargs):
        self.bound_tools.append(sorted(t.name for t in tools))
        return self

    def with_structured_output(self, schema, **kwargs):
        return RunnableLambda(lambda _msgs: schema(intent=self.intents.pop(0)))


def tool_call(name: str, args: dict, i: int = 1) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{i}", "type": "tool_call"}])
