"""AI writing help: off by default, no tools for command line models, nothing saved on its own."""

from fastapi.testclient import TestClient

from yascareer import ai
from yascareer.app import create_app


def test_command_line_tools_run_with_their_tools_switched_off():
    claude, _, _ = ai.build_command("claude", "", "claude", "out")
    codex, _, _ = ai.build_command("codex", "", "codex", "out")
    _, env, _ = ai.build_command("opencode", "", "opencode", "out")
    agy, _, stdin = ai.build_command("antigravity", "", "agy", "out")
    assert claude[claude.index("--tools") + 1] == ""
    assert "read-only" in codex and "shell_tool" in codex
    assert '"*": "deny"' in env["OPENCODE_CONFIG_CONTENT"]
    assert "--dangerously-skip-permissions" not in agy and not stdin


def test_off_by_default_and_bad_choices_are_refused(tmp_path):
    with TestClient(create_app(tmp_path / "t.db"), base_url="http://127.0.0.1") as client:
        assert client.get("/api/ai").json()["provider"] == "none"
        assert client.put("/api/settings", json={"ai_provider": "shell"}).status_code == 400
        assert client.put("/api/settings", json={"ai_model": "--evil"}).status_code == 400
        assert client.post("/api/ai/pull", json={"model": "; rm"}).status_code == 400
        assert client.post("/api/applications/999/ai-draft", json={"kind": "cv"}).status_code == 404
