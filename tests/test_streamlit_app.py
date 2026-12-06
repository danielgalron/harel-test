"""The Streamlit page, driven headlessly with a fake reviewer. No API key or network needed."""
from pathlib import Path

import pytest
from conftest import DOCS, FakeReviewer, make_pdf
from streamlit.testing.v1 import AppTest

import prior_auth

APP = str(Path(prior_auth.__file__).with_name("streamlit_app.py"))


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    (tmp_path / "cases").mkdir()
    for name, pages in DOCS.items():
        make_pdf(tmp_path / "cases" / name, pages)
    return tmp_path


def test_review_needs_a_key(workdir):
    at = AppTest.from_file(APP).run()
    assert "Paste a key" in at.sidebar.warning[0].value
    assert all(b.disabled for b in at.button)


def test_pasted_key_starts_the_review(workdir, monkeypatch):
    keys = []
    monkeypatch.setattr("prior_auth.reviewer.ClaudeReviewer",
                        lambda client=None, **kw: (keys.append(client.api_key), FakeReviewer())[1])
    at = AppTest.from_file(APP).run()
    at.sidebar.text_input[0].input("sk-ant-test-key").run()
    local = next(b for b in at.button if b.label == "Review local cases/ folder")
    assert not local.disabled
    local.click().run()
    assert not at.exception
    assert keys == ["sk-ant-test-key"]
    assert any(s.value.startswith("**APPROVE**") for s in at.success)
    assert len(at.expander) == 5  # four criteria and the full JSON
