"""CutLoop 표준 stdio MCP (Model Context Protocol) 서버.

외부 MCP SDK 없이 표준 라이브러리만으로 JSON-RPC 2.0 over stdio를 구현한다.
설정(enable_mcp) 또는 환경변수(CUTLOOP_DISABLE_MCP=1)로 언제든 비활성화할 수 있다.

실행:
    python -m media_studio.mcp_server
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Optional

from media_studio.automation import AutomationService, is_mcp_enabled

SERVER_INFO = {
    "name": "cutloop-mcp",
    "version": "1.0.0",
}
PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "inspect_media",
        "description": "로컬 미디어 파일 또는 YouTube/치지직 URL의 메타데이터(제목, 길이, 해상도, 화질 목록 등)를 조회합니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "로컬 파일 경로 또는 YouTube/치지직 URL"},
                "platform": {"type": "string", "enum": ["auto", "youtube", "chzzk"], "default": "auto"},
            },
            "required": ["target"],
        },
    },
    {
        "name": "download_media",
        "description": "YouTube 영상 또는 치지직(CHZZK) VOD/클립을 다운로드합니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "다운로드할 YouTube 또는 치지직 URL"},
                "platform": {"type": "string", "enum": ["auto", "youtube", "chzzk"], "default": "auto"},
                "output_dir": {"type": "string", "description": "저장 폴더 경로 (생략 시 설정 기본 폴더)"},
                "quality": {"type": "string", "default": "best", "description": "화질 (best, 1080p, 720p 등)"},
                "audio_only": {"type": "boolean", "default": False, "description": "True이면 오디오만 추출"},
                "audio_format": {"type": "string", "default": "mp3", "description": "오디오 포맷 (mp3, opus, flac, m4a, wav)"},
                "bitrate": {"type": "string", "default": "320"},
                "download_subtitles": {"type": "boolean", "default": False, "description": "True이면 YouTube 자막(.srt) 또는 치지직 채팅 로그(.chat.srt) 함께 저장"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "convert_video",
        "description": "동영상을 변환하거나 지정 구간(start_time~end_time)을 자릅니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "video_codec": {"type": "string", "default": "libx264"},
                "crf": {"type": "integer", "default": 23},
                "bitrate": {"type": "string"},
                "resolution": {"type": "string"},
                "include_audio": {"type": "boolean", "default": True},
                "start_time": {"type": "number"},
                "end_time": {"type": "number"},
                "stream_copy": {"type": "boolean", "default": False},
                "target_size_mb": {"type": "number", "description": "목표 용량 제한(MB, 예: 10이면 디스코드 10MB 이하 자동 맞춤)"},
                "aspect_ratio": {"type": "string", "enum": ["9:16", "1:1"], "description": "9:16 쇼츠/릴스 세로 크롭 또는 1:1 정사각형 크롭"},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "extract_audio",
        "description": "동영상 또는 오디오 파일에서 오디오를 추출·변환합니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "audio_format": {"type": "string", "default": "mp3"},
                "bitrate": {"type": "string", "default": "320k"},
                "sample_rate": {"type": "integer"},
                "channels": {"type": "integer"},
                "start_time": {"type": "number"},
                "end_time": {"type": "number"},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "create_gif",
        "description": "동영상의 전체 또는 지정 구간을 GIF 애니메이션으로 변환합니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "start_time": {"type": "number"},
                "end_time": {"type": "number"},
                "fps": {"type": "integer", "default": 15},
                "width": {"type": "integer", "default": 640},
                "height": {"type": "integer", "default": 360},
                "colors": {"type": "integer", "default": 256},
                "dither": {"type": "string", "default": "sierra2_4a"},
                "loop": {"type": "integer", "default": 0},
                "optimize": {"type": "string", "enum": ["balanced", "max", "none"], "default": "balanced"},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "capture_image",
        "description": "동영상의 특정 시점 또는 구간별 일정 간격 이미지를 캡처합니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "capture_mode": {"type": "string", "enum": ["current", "interval"], "default": "current"},
                "time_seconds": {"type": "number", "default": 0.0},
                "interval_seconds": {"type": "number", "default": 5.0},
                "start_time": {"type": "number"},
                "end_time": {"type": "number"},
                "image_format": {"type": "string", "default": "png"},
                "quality": {"type": "integer", "default": 95},
                "width": {"type": "integer"},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "list_history",
        "description": "CutLoop에서 완료된 최근 작업 기록을 조회합니다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
]


class CutLoopMcpServer:
    """JSON-RPC 2.0 기반 CutLoop MCP 서버."""

    def __init__(self, data_dir: Optional[str] = None) -> None:
        self.service = AutomationService(data_dir=data_dir)

    def _disabled_error(self, req_id: Any) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32001,
                "message": "MCP 서버 기능이 비활성화되어 있습니다. 설정 → 외부 도구에서 'MCP 서버 실행 허용'을 켜주세요.",
            },
        }

    def handle_request(self, request: dict[str, Any]) -> Optional[dict[str, Any]]:
        """단일 JSON-RPC 요청을 처리하고 응답 dict를 반환한다 (알림이면 None)."""
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}

        # 알림(id 없음)은 응답하지 않는다.
        if req_id is None and method.startswith("notifications/"):
            return None

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if not is_mcp_enabled(self.service.settings_manager):
            return self._disabled_error(req_id)

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": TOOLS},
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            arguments = params.get("arguments") or {}
            try:
                data = self._dispatch_tool(tool_name, arguments)
                is_error = isinstance(data, dict) and data.get("success") is False
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}
                        ],
                        "isError": is_error,
                    },
                }
            except Exception as e:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)}
                        ],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _dispatch_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "inspect_media":
            return self.service.inspect_media(**args)
        if tool_name == "download_media":
            return self.service.download_media(**args)
        if tool_name == "convert_video":
            return self.service.convert_video(**args)
        if tool_name == "extract_audio":
            return self.service.extract_audio(**args)
        if tool_name == "create_gif":
            return self.service.create_gif(**args)
        if tool_name == "capture_image":
            return self.service.capture_image(**args)
        if tool_name == "list_history":
            return self.service.list_history(**args)
        raise ValueError(f"알 수 없는 도구입니다: {tool_name}")

    def run_stdio(self) -> int:
        """표준 입출력(newline-delimited JSON-RPC) 루프를 실행한다."""
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError as e:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {e}"},
                }
                sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue

            response = self.handle_request(request)
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CutLoop MCP stdio 서버")
    parser.add_argument("--data-dir", default=None, help="설정/기록 저장 폴더 경로 (기본: ~/.cutloop)")
    args = parser.parse_args(argv)
    server = CutLoopMcpServer(data_dir=args.data_dir)
    return server.run_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
