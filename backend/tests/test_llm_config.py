import pytest

from finmate.copilot.graph import get_llm
from finmate.env import load_env

VARS = ("GROQ_API_KEY", "OPENAI_API_KEY", "FINMATE_MODEL", "FINMATE_MAX_TOKENS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in VARS:
        monkeypatch.setenv(name, "")   # registers restore, even for vars load_env adds
        monkeypatch.delenv(name)


def test_offline_without_keys():
    assert get_llm() is None


def test_groq_key_selects_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    llm = get_llm()
    assert llm.model_name == "openai/gpt-oss-120b"
    assert llm.openai_api_base == "https://api.groq.com/openai/v1"


def test_openai_still_works(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    assert get_llm().model_name == "gpt-4.1-mini"


def test_env_file_fills_gaps_only(tmp_path, monkeypatch):
    monkeypatch.setenv("FINMATE_MODEL", "from-shell")
    f = tmp_path / ".env"
    f.write_text("# comment\nGROQ_API_KEY='abc'\nFINMATE_MODEL=from-file\nOPENAI_API_KEY=\n", encoding="utf-8")
    load_env(f)
    import os
    assert os.environ["GROQ_API_KEY"] == "abc"
    assert os.environ["FINMATE_MODEL"] == "from-shell"
    assert "OPENAI_API_KEY" not in os.environ
