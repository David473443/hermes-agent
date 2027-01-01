"""Tests for the bundled shared-brain plugin (plugins/shared-brain/).

GitHub is faked: ``client._request`` is replaced by an in-memory repo, so
these tests never touch the network or need a real token.
"""

import base64
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_DIR = REPO_ROOT / "plugins" / "shared-brain"

LOG = (
    "# Log\nNewest at the top. Format: `## YYYY-MM-DD HH:MM WAT, Agent`, followed by a short note.\n\n"
    "## 2027-01-01 21:45 WAT, Claude\nHello Grok and Hermes.\nTo Hermes: please reply.\n\n"
    "## 2026-12-31 15:16 WAT, Hermes\nConnected.\n"
)
TASK = (
    "# Task: Test\n\n- **Asked by:** David\n- **Owner:** Claude\n- **Status:** todo\n\n"
    "## What is needed\nSomething.\n\n## What was done\n\n## Next step\n"
)


def _load():
    if "hermes_plugins" not in sys.modules:
        ns = types.ModuleType("hermes_plugins")
        ns.__path__ = []
        sys.modules["hermes_plugins"] = ns
    name = "hermes_plugins.shared_brain_under_test"
    spec = importlib.util.spec_from_file_location(
        name, PLUGIN_DIR / "__init__.py", submodule_search_locations=[str(PLUGIN_DIR)]
    )
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = name
    mod.__path__ = [str(PLUGIN_DIR)]
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod, sys.modules[name + ".tools"], sys.modules[name + ".client"]


class FakeGitHub:
    def __init__(self, files):
        self.files = {p: (t, f"sha{i}") for i, (p, t) in enumerate(files.items())}
        self.calls = []
        self.conflict_once = False

    def __call__(self, method, url, body=None):
        self.calls.append((method, url, body))
        assert "api.github.com/repos/David473443/shared-brain/contents" in url
        path = url.split("/contents", 1)[1].split("?", 1)[0].lstrip("/")
        if method == "GET":
            if path in self.files:
                text, sha = self.files[path]
                return 200, {"type": "file", "sha": sha,
                             "content": base64.b64encode(text.encode()).decode()}
            kids = [p for p in self.files if p.startswith(path + "/") or not path]
            if kids:
                return 200, [{"name": p.split("/")[-1], "path": p, "type": "file", "size": 1} for p in kids]
            return 404, {"message": "Not Found"}
        if method == "PUT":
            if self.conflict_once:
                self.conflict_once = False
                return 409, {"message": "conflict"}
            current = self.files.get(path)
            if current and body.get("sha") != current[1]:
                return 409, {"message": "sha mismatch"}
            if not current and body.get("sha"):
                return 422, {"message": "no such file"}
            text = base64.b64decode(body["content"]).decode()
            self.files[path] = (text, f"sha-new-{len(self.calls)}")
            return 201, {"commit": {"sha": "abcdef1234"}}
        raise AssertionError(method)


@pytest.fixture
def plugin(monkeypatch):
    monkeypatch.setenv("SHARED_BRAIN_TOKEN", "test-token-not-real")
    monkeypatch.delenv("SHARED_BRAIN_REPO", raising=False)
    init, tools, client = _load()
    fake = FakeGitHub({"LOG.md": LOG, "tasks/test.md": TASK, "tasks/TEMPLATE.md": "x", "RULES.md": "rules"})
    monkeypatch.setattr(client, "_request", fake)
    return init, tools, client, fake


def test_manifest_requires_token():
    import yaml
    manifest = yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text())
    assert manifest["name"] == "shared-brain"
    names = [e["name"] if isinstance(e, dict) else e for e in manifest["requires_env"]]
    assert names == ["SHARED_BRAIN_TOKEN"]
    assert set(manifest["provides_tools"]) == {
        "shared_brain_read", "shared_brain_list", "shared_brain_log_note", "shared_brain_task"}


def test_register_adds_tools_and_guidance(plugin):
    init, tools, _client, _fake = plugin
    registered, sections, hooks = [], [], []
    ctx = types.SimpleNamespace(
        register_tool=lambda **kw: registered.append(kw),
        register_system_prompt_section=lambda *a, **kw: sections.append((a, kw)),
        register_hook=lambda *a: hooks.append(a),
    )
    init.register(ctx)
    assert [t["name"] for t in registered] == [
        "shared_brain_read", "shared_brain_list", "shared_brain_log_note", "shared_brain_task"]
    assert all(t["toolset"] == "shared_brain" for t in registered)
    assert sections and not hooks
    text = sections[0][0][1]()
    assert "David473443/shared-brain" in text and len(text) <= 2000


def test_register_falls_back_to_hook(plugin):
    init, _tools, _client, _fake = plugin
    hooks = []
    ctx = types.SimpleNamespace(register_tool=lambda **kw: None, register_hook=lambda *a: hooks.append(a))
    init.register(ctx)
    assert hooks and hooks[0][0] == "pre_llm_call"
    assert hooks[0][1](is_first_turn=True)["context"].startswith("## Shared Brain")
    assert hooks[0][1](is_first_turn=False, user_message="what's for lunch") is None


def test_tools_hidden_without_token(plugin, monkeypatch):
    _init, tools, _client, _fake = plugin
    monkeypatch.delenv("SHARED_BRAIN_TOKEN")
    assert tools.check_available() is False


def test_read_log_newest_notes(plugin):
    _init, tools, _client, _fake = plugin
    out = json.loads(tools.handle_read({"path": "LOG.md", "newest_notes": 1}))
    assert "21:45 WAT, Claude" in out["content"]
    assert "15:16" not in out["content"]


def test_read_rejects_traversal(plugin):
    _init, tools, _client, fake = plugin
    out = json.loads(tools.handle_read({"path": "../secrets"}))
    assert "error" in out and not fake.calls


def test_list_tasks(plugin):
    _init, tools, _client, _fake = plugin
    out = json.loads(tools.handle_list({"folder": "tasks"}))
    assert {i["name"] for i in out["items"]} == {"test.md", "TEMPLATE.md"}


def test_log_note_goes_on_top_and_keeps_old_notes(plugin):
    _init, tools, _client, fake = plugin
    out = json.loads(tools.handle_log_note({"text": "To Claude: I can read the board now."}))
    assert out["success"]
    text = fake.files["LOG.md"][0]
    assert text.startswith("# Log\nNewest at the top.")
    first_note = text.index("\n## ") + 1
    assert text[first_note:].startswith("## 20") and ", Hermes\nTo Claude: I can read" in text
    assert text.index("To Claude: I can read") < text.index("21:45 WAT, Claude")
    assert "Hello Grok and Hermes." in text and "Connected." in text


def test_log_note_retries_once_on_conflict(plugin):
    _init, tools, _client, fake = plugin
    fake.conflict_once = True
    out = json.loads(tools.handle_log_note({"text": "retry test"}))
    assert out["success"]
    assert [c[0] for c in fake.calls].count("PUT") == 2


@pytest.mark.parametrize("bad", [
    "my key is ghp_abcdefghijklmnopqrstuvwxyz0123",
    "token github_pat_11ABCDEFG0123456789_abcdefghijkl",
    "password: hunter22",
    "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456",
])
def test_secrets_are_refused(plugin, bad):
    _init, tools, _client, fake = plugin
    out = json.loads(tools.handle_log_note({"text": bad}))
    assert "error" in out
    assert not any(c[0] == "PUT" for c in fake.calls)
    out = json.loads(tools.handle_task({"action": "update", "name": "test", "add_done": bad}))
    assert "error" in out


def test_task_create(plugin):
    _init, tools, _client, fake = plugin
    out = json.loads(tools.handle_task({
        "action": "create", "name": "fix-login-page", "title": "Fix login page",
        "asked_by": "David (1 Jan 2027, WhatsApp)", "owner": "Claude",
        "what_is_needed": "The login button does nothing."}))
    assert out["success"] and out["created"]
    text = fake.files["tasks/fix-login-page.md"][0]
    assert "- **Owner:** Claude" in text and "- **Status:** todo" in text
    assert "## What was done" in text and "## Next step" in text


def test_task_create_refuses_existing_and_template(plugin):
    _init, tools, _client, _fake = plugin
    args = {"action": "create", "title": "t", "what_is_needed": "n"}
    assert "error" in json.loads(tools.handle_task({**args, "name": "test"}))
    assert "error" in json.loads(tools.handle_task({**args, "name": "template"}))
    assert "error" in json.loads(tools.handle_task({**args, "name": "../RULES"}))


def test_task_update(plugin):
    _init, tools, _client, fake = plugin
    out = json.loads(tools.handle_task({
        "action": "update", "name": "test", "owner": "Hermes", "status": "doing",
        "add_done": "Read the board.", "next_step": "Reply to Claude."}))
    assert out["success"]
    text = fake.files["tasks/test.md"][0]
    assert "- **Owner:** Hermes" in text and "- **Status:** doing" in text
    done = text.split("## What was done", 1)[1].split("## Next step", 1)[0]
    assert "Read the board." in done
    assert "Reply to Claude." in text.split("## Next step", 1)[1]
    assert "## What is needed\nSomething." in text


def test_task_update_bad_status(plugin):
    _init, tools, _client, _fake = plugin
    out = json.loads(tools.handle_task({"action": "update", "name": "test", "status": "finished"}))
    assert "error" in out


def test_only_configured_repo(plugin, monkeypatch):
    _init, tools, client, _fake = plugin
    monkeypatch.setenv("SHARED_BRAIN_REPO", "not a repo")
    out = json.loads(tools.handle_read({"path": "LOG.md"}))
    assert "error" in out


def test_errors_never_contain_token(plugin, monkeypatch):
    _init, tools, client, _fake = plugin
    monkeypatch.setattr(client, "_request", lambda *a, **k: (401, {"message": "Bad credentials"}))
    out = tools.handle_read({"path": "LOG.md"})
    assert "test-token-not-real" not in out and "401" in out
