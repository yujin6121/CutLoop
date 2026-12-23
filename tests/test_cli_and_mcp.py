"""CutLoop CLI 및 MCP 서버(활성화/비활성화 포함) 단위 테스트."""

import json
from pathlib import Path

from media_studio.cli import main as cli_main
from media_studio.config.settings_manager import SettingsManager
from media_studio.mcp_server import CutLoopMcpServer


def test_cli_status_and_disable_toggle(tmp_path, capsys):
    data_dir = str(tmp_path / "cfg")
    mgr = SettingsManager(data_dir=data_dir)
    mgr.update({"enable_cli": False, "enable_mcp": False})

    # status 명령은 비활성화 상태에서도 동작한다.
    rc = cli_main(["--data-dir", data_dir, "--json", "status"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["enable_cli"] is False
    assert out["enable_mcp"] is False

    # CLI가 비활성화되면 일반 명령은 종료 코드 2로 차단된다.
    rc_blocked = cli_main(["--data-dir", data_dir, "--json", "history"])
    assert rc_blocked == 2
    err = json.loads(capsys.readouterr().out)
    assert err["success"] is False
    assert "비활성화" in err["error"]

    # 다시 활성화하면 정상 실행된다.
    mgr.update({"enable_cli": True})
    rc_ok = cli_main(["--data-dir", data_dir, "--json", "history", "--limit", "5"])
    assert rc_ok == 0
    hist = json.loads(capsys.readouterr().out)
    assert hist["count"] == 0


def test_cli_env_disable_override(tmp_path, monkeypatch, capsys):
    data_dir = str(tmp_path / "cfg")
    SettingsManager(data_dir=data_dir).update({"enable_cli": True})
    monkeypatch.setenv("CUTLOOP_DISABLE_CLI", "1")

    rc = cli_main(["--data-dir", data_dir, "--json", "history"])
    assert rc == 2
    err = json.loads(capsys.readouterr().out)
    assert err["success"] is False


def test_cli_inspect_local_video(tmp_path, capsys):
    test_video = Path("_test_video.mp4")
    if not test_video.exists():
        return
    data_dir = str(tmp_path / "cfg")
    rc = cli_main(["--data-dir", data_dir, "--json", "inspect", str(test_video)])
    assert rc == 0
    info = json.loads(capsys.readouterr().out)
    assert info["source_type"] == "file"
    assert info["duration"] > 0


def test_mcp_server_initialize_tools_and_disable(tmp_path):
    data_dir = str(tmp_path / "cfg")
    mgr = SettingsManager(data_dir=data_dir)
    mgr.update({"enable_mcp": True})
    server = CutLoopMcpServer(data_dir=data_dir)

    init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "cutloop-mcp"

    list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"inspect_media", "download_media", "convert_video", "extract_audio", "create_gif", "capture_image", "list_history"} <= tool_names

    call_resp = server.handle_request({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "list_history", "arguments": {"limit": 5}},
    })
    assert call_resp["result"]["isError"] is False
    payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert payload["count"] == 0

    # 설정에서 MCP를 비활성화하면 즉시 차단된다.
    mgr.update({"enable_mcp": False})
    blocked = server.handle_request({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {"name": "list_history", "arguments": {}},
    })
    assert "error" in blocked
    assert blocked["error"]["code"] == -32001
    assert "비활성화" in blocked["error"]["message"]
