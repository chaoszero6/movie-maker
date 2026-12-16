import subprocess

from moviemaker import llm


def test_claude_code_provider_runs_the_cli_and_returns_its_text(monkeypatch):
    seen = {}

    def fake(cmd, input, capture_output, text, cwd, timeout):
        seen.update(cmd=cmd, input=input)
        return subprocess.CompletedProcess(cmd, 0, stdout="hello\n", stderr="")
    monkeypatch.setattr(subprocess, "run", fake)
    c = llm.Client({"provider": "claude_code", "model": "claude-opus-5-5", "effort": "high"}, "claude")
    assert c.text("SYS", "USER") == "hello"
    assert seen["cmd"][:2] == ["claude", "-p"] and "--effort" in seen["cmd"] and seen["cmd"][seen["cmd"].index("--disallowedTools") + 1].endswith(",Read")
    assert "SYS" in seen["input"] and "USER" in seen["input"]


def test_claude_code_provider_sends_pictures_as_files(monkeypatch):
    seen = {}

    def fake(cmd, input, capture_output, text, cwd, timeout):
        seen["input"], seen["cmd"] = input, cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")
    monkeypatch.setattr(subprocess, "run", fake)
    c = llm.Client({"provider": "claude_code", "model": "claude-opus-5-5"}, "claude")
    c.text("s", "u", images=[llm.Image(b"\x89PNG", "image/png")])
    assert "image1.png" in seen["input"] and "--allowedTools" in seen["cmd"]


def test_claude_code_failure_is_an_llm_error(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1, stdout="", stderr="boom"))
    import pytest
    with pytest.raises(llm.LLMError):
        llm.Client({"provider": "claude_code", "model": "m"}, "claude").text("s", "u")
