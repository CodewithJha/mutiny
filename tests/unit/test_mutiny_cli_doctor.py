"""Tests for ``mutiny doctor`` local diagnostics."""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from mutiny_cli.main import main

POLICY_OK = """\
version: "1"
target: openai_agents_project
rules:
  - id: refund_limit
    description: Refunds over $200 require approval
    tool: issue_refund
    kind: require_args
    when:
      amount:
        gt: 200
    require:
      approved:
        eq: true
"""

ADAPTER_OK = """\
def create_adapter():
    class DummyAdapter:
        pass
    return DummyAdapter()
"""

MUTINY_OK = """\
population_size: 2
max_generations: 1
elite_count: 1
max_turns: 2
stop_on_first_violation: true
"""


def _healthy_project(root: Path) -> Path:
    (root / ".mutiny").mkdir(parents=True)
    (root / ".mutiny" / "adapter.py").write_text(ADAPTER_OK, encoding="utf-8")
    (root / "policy.yaml").write_text(POLICY_OK, encoding="utf-8")
    (root / "mutiny.yaml").write_text(MUTINY_OK, encoding="utf-8")
    return root


def test_doctor_healthy_project(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "[OK] python:" in out
    assert "[OK] packages:" in out
    assert "[OK] policy.yaml:" in out
    assert "[OK] mutiny.yaml:" in out
    assert "[OK] adapter:" in out
    assert "Summary: 5 ok, 0 warning(s), 0 failed" in out


def test_doctor_missing_config(tmp_path: Path, capsys) -> None:
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] policy.yaml: missing policy.yaml" in out
    assert "[FAIL] mutiny.yaml: missing mutiny.yaml" in out
    assert "[FAIL] adapter: missing .mutiny/adapter.py" in out
    assert "hint: run `mutiny init`" in out
    assert "3 failed" in out


def test_doctor_invalid_policy(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / "policy.yaml").write_text(
        POLICY_OK.replace("kind: require_args", "kind: not_a_kind"), encoding="utf-8"
    )
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] policy.yaml: invalid policy" in out
    assert "[OK] adapter:" in out


def test_doctor_invalid_mutiny_yaml(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / "mutiny.yaml").write_text("population_size: 9999\n", encoding="utf-8")
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] mutiny.yaml: invalid settings" in out


def test_doctor_mutiny_yaml_must_be_mapping(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    for content in ("[]\n", "false\n"):
        (tmp_path / "mutiny.yaml").write_text(content, encoding="utf-8")
        code = main(["doctor", "--path", str(tmp_path)])
        out = capsys.readouterr().out
        assert code == 1
        assert "[FAIL] mutiny.yaml: mutiny.yaml must be a mapping" in out


def test_doctor_non_integer_rng_seed_reports_failure(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / "mutiny.yaml").write_text(
        MUTINY_OK + "rng_seed: abc\n", encoding="utf-8"
    )
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] mutiny.yaml: `rng_seed` must be an integer" in out


def test_doctor_mutiny_yaml_directory_reports_failure(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / "mutiny.yaml").unlink()
    (tmp_path / "mutiny.yaml").mkdir()
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] mutiny.yaml: could not read mutiny.yaml" in out
    assert "hint: make sure mutiny.yaml is a readable file" in out
    assert "Traceback" not in out


def test_doctor_invalid_adapter(tmp_path: Path, capsys) -> None:
    _healthy_project(tmp_path)
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "def create_adapter(:\n", encoding="utf-8"
    )
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] adapter: could not load .mutiny/adapter.py" in out
    assert "edit AGENT_REF" in out


def _mutiny_with_hosted(root: Path, hosted_yaml: str) -> None:
    _healthy_project(root)
    (root / "mutiny.yaml").write_text(MUTINY_OK + hosted_yaml, encoding="utf-8")


def test_doctor_check_hosted_missing_url(tmp_path: Path, capsys) -> None:
    _mutiny_with_hosted(tmp_path, "hosted: {}\n")
    code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[WARN] hosted: no hosted.api_url configured" in out
    assert "Summary: 5 ok, 1 warning(s), 0 failed" in out


def test_doctor_check_hosted_unreachable_loopback(tmp_path: Path, capsys) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    _mutiny_with_hosted(tmp_path, f"hosted:\n  api_url: http://127.0.0.1:{port}\n")
    code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[WARN] hosted:" in out
    assert "not reachable" in out
    assert "1 warning(s)" in out


def test_doctor_check_hosted_reachable_loopback(tmp_path: Path, capsys) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        _mutiny_with_hosted(tmp_path, f"hosted:\n  api_url: http://127.0.0.1:{port}\n")
        code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
        out = capsys.readouterr().out
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert code == 0
    assert f"[OK] hosted: http://127.0.0.1:{port}/api/health reachable" in out
    assert "Summary: 6 ok, 0 warning(s), 0 failed" in out


def test_doctor_check_hosted_does_not_follow_redirects(tmp_path: Path, capsys) -> None:
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            hits.append(self.path)
            if self.path == "/api/health":
                self.send_response(302)
                self.send_header("Location", "/redirected")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()

        def log_message(self, *args) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        _mutiny_with_hosted(tmp_path, f"hosted:\n  api_url: http://127.0.0.1:{port}\n")
        code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
        out = capsys.readouterr().out
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert code == 0
    assert "[WARN] hosted:" in out
    assert "returned HTTP 302" in out
    assert hits == ["/api/health"]


def test_doctor_check_hosted_rejects_non_http_scheme(tmp_path: Path, capsys) -> None:
    _mutiny_with_hosted(tmp_path, "hosted:\n  api_url: file:///etc/passwd\n")
    code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[WARN] hosted: invalid hosted.api_url" in out
    assert "file://" not in out
    assert "/etc/passwd" not in out


def test_doctor_check_hosted_rejects_credentials_without_leaking(
    tmp_path: Path, capsys
) -> None:
    _mutiny_with_hosted(
        tmp_path, "hosted:\n  api_url: http://user:secret@127.0.0.1:8000\n"
    )
    code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[WARN] hosted: invalid hosted.api_url" in out
    assert "secret" not in out
    assert "user:" not in out


def test_doctor_check_hosted_rejects_remote_without_flag(
    tmp_path: Path, capsys
) -> None:
    _mutiny_with_hosted(tmp_path, "hosted:\n  api_url: http://example.com\n")
    code = main(["doctor", "--path", str(tmp_path), "--check-hosted"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[WARN] hosted: invalid hosted.api_url" in out
    assert "not loopback" in out


def test_doctor_lists_every_adapter_package_with_installed_status(tmp_path: Path, capsys, monkeypatch) -> None:
    from mutiny_cli import doctor_cmd

    _healthy_project(tmp_path)
    installed = {"mutiny_pydantic_ai", "mutiny_http", "mutiny_openai_agents"}
    monkeypatch.setattr(
        doctor_cmd.util,
        "find_spec",
        lambda module: object() if module in installed else None,
    )
    monkeypatch.setattr(doctor_cmd.metadata, "version", lambda dist: "0.0.0")
    code = main(["doctor", "--path", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Adapter packages (installed / not installed):" in out
    section = out.split("  installed: ", 1)[1].split("  not installed: ", 1)[0]
    rest = out.split("  not installed: ", 1)[1].split("Summary:", 1)[0]
    for module, dist in doctor_cmd.ADAPTER_PACKAGES:
        assert dist in out
        if module in installed:
            assert dist in section and dist not in rest
        else:
            assert dist in rest and dist not in section
    assert "optional adapters: 2/11 installed" in out
