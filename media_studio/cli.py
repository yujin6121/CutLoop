"""CutLoop 명령줄 인터페이스 (CLI).

사용 예:
    python -m media_studio.cli status --json
    python -m media_studio.cli inspect <파일 또는 URL> --json
    python -m media_studio.cli download <YouTube/치지직 URL> --platform auto --json
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Optional

from media_studio.automation import AutomationService, is_cli_enabled


def _print_result(data: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    for key, val in data.items():
        print(f"{key}: {val}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m media_studio.cli",
        description="CutLoop 헤드리스 CLI (YouTube·치지직 다운로드 및 미디어 변환)",
    )
    parser.add_argument("--data-dir", default=None, help="설정/기록 저장 폴더 경로 (기본: ~/.cutloop)")
    parser.add_argument("--json", dest="as_json", action="store_true", help="결과를 JSON 형식으로 출력")

    sub = parser.add_subparsers(dest="command", required=True)

    # status (비활성화 상태에서도 확인 가능)
    sub.add_parser("status", help="CLI/MCP 활성화 여부 및 FFmpeg 상태 확인")

    # inspect
    p_inspect = sub.add_parser("inspect", help="로컬 파일 또는 온라인 URL 정보 조회")
    p_inspect.add_argument("target", help="로컬 파일 경로 또는 YouTube/치지직 URL")
    p_inspect.add_argument("--platform", choices=["auto", "youtube", "chzzk"], default="auto")

    # download
    p_dl = sub.add_parser("download", help="YouTube 또는 치지직 VOD/클립 다운로드")
    p_dl.add_argument("url", help="다운로드할 URL")
    p_dl.add_argument("--platform", choices=["auto", "youtube", "chzzk"], default="auto")
    p_dl.add_argument("-o", "--output-dir", default=None, help="저장 폴더 경로")
    p_dl.add_argument("--quality", default="best", help="화질 (예: best, 1080p, 720p)")
    p_dl.add_argument("--audio-only", action="store_true", help="오디오만 추출")
    p_dl.add_argument("--audio-format", default="mp3", help="오디오 포맷 (mp3, opus, flac, m4a, wav)")
    p_dl.add_argument("--bitrate", default="320", help="오디오 비트레이트 (예: 320)")
    p_dl.add_argument("--subtitles", action="store_true", help="자막(YouTube .srt) 또는 채팅 로그(치지직 .chat.srt) 함께 저장")

    # convert-video
    p_vid = sub.add_parser("convert-video", help="동영상 변환 및 구간 자르기")
    p_vid.add_argument("input_path", help="입력 영상 파일 경로")
    p_vid.add_argument("-o", "--output", default=None, help="출력 파일 경로")
    p_vid.add_argument("--codec", default="libx264", help="비디오 코덱 (libx264, libx265, libvpx-vp9)")
    p_vid.add_argument("--crf", type=int, default=23, help="품질 CRF (낮을수록 고화질, 기본 23)")
    p_vid.add_argument("--bitrate", default=None, help="사용자 비트레이트 (예: 4000k)")
    p_vid.add_argument("--resolution", default=None, help="출력 해상도 (예: 1920x1080)")
    p_vid.add_argument("--no-audio", action="store_true", help="오디오 제거(음소거)")
    p_vid.add_argument("--start", type=float, default=None, help="시작 시간(초)")
    p_vid.add_argument("--end", type=float, default=None, help="종료 시간(초)")
    p_vid.add_argument("--stream-copy", action="store_true", help="재인코딩 없이 빠르게 자르기 (-c copy)")
    p_vid.add_argument("--target-size-mb", type=float, default=None, help="목표 파일 용량 제한(MB, 예: 10)")
    p_vid.add_argument("--aspect-ratio", choices=["9:16", "1:1"], default=None, help="화면 비율 중앙 크롭 (9:16 쇼츠/릴스, 1:1 정사각형)")

    # extract-audio
    p_aud = sub.add_parser("extract-audio", help="오디오 추출 및 변환")
    p_aud.add_argument("input_path", help="입력 미디어 파일 경로")
    p_aud.add_argument("-o", "--output", default=None, help="출력 파일 경로")
    p_aud.add_argument("--format", default="mp3", help="오디오 형식 (mp3, opus, flac, copy)")
    p_aud.add_argument("--bitrate", default="320k", help="비트레이트 (예: 320k, 192k)")
    p_aud.add_argument("--sample-rate", type=int, default=None, help="샘플레이트 (예: 48000)")
    p_aud.add_argument("--channels", type=int, default=None, help="채널 수 (1 또는 2)")
    p_aud.add_argument("--start", type=float, default=None, help="시작 시간(초)")
    p_aud.add_argument("--end", type=float, default=None, help="종료 시간(초)")

    # create-gif
    p_gif = sub.add_parser("create-gif", help="GIF 제작")
    p_gif.add_argument("input_path", help="입력 영상 파일 경로")
    p_gif.add_argument("-o", "--output", default=None, help="출력 GIF 경로")
    p_gif.add_argument("--start", type=float, default=None, help="시작 시간(초)")
    p_gif.add_argument("--end", type=float, default=None, help="종료 시간(초)")
    p_gif.add_argument("--fps", type=int, default=15)
    p_gif.add_argument("--width", type=int, default=640)
    p_gif.add_argument("--height", type=int, default=360)
    p_gif.add_argument("--colors", type=int, default=256)
    p_gif.add_argument("--dither", default="sierra2_4a")
    p_gif.add_argument("--loop", type=int, default=0)
    p_gif.add_argument("--optimize", choices=["balanced", "max", "none"], default="balanced")

    # capture-image
    p_img = sub.add_parser("capture-image", help="이미지 캡처 (단일 또는 구간 간격)")
    p_img.add_argument("input_path", help="입력 영상 파일 경로")
    p_img.add_argument("-o", "--output", default=None, help="출력 파일 또는 폴더 경로")
    p_img.add_argument("--mode", choices=["current", "interval"], default="current")
    p_img.add_argument("--time", type=float, default=0.0, help="단일 캡처 시점(초)")
    p_img.add_argument("--interval", type=float, default=5.0, help="구간 캡처 간격(초)")
    p_img.add_argument("--start", type=float, default=None, help="구간 시작(초)")
    p_img.add_argument("--end", type=float, default=None, help="구간 종료(초)")
    p_img.add_argument("--format", default="png", help="이미지 형식 (png, jpg, webp)")
    p_img.add_argument("--quality", type=int, default=95)
    p_img.add_argument("--width", type=int, default=None)

    # history
    p_hist = sub.add_parser("history", help="최근 작업 기록 조회")
    p_hist.add_argument("--limit", type=int, default=20)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    service = AutomationService(data_dir=args.data_dir)

    if args.command == "status":
        _print_result(service.get_status(), args.as_json)
        return 0

    if not is_cli_enabled(service.settings_manager):
        err = {
            "success": False,
            "error": "CLI 기능이 비활성화되어 있습니다. 설정 → 외부 도구에서 'CLI 실행 허용'을 켜주세요.",
        }
        _print_result(err, args.as_json)
        return 2

    try:
        if args.command == "inspect":
            result = service.inspect_media(args.target, platform=args.platform)
        elif args.command == "download":
            result = service.download_media(
                url=args.url,
                platform=args.platform,
                output_dir=args.output_dir,
                quality=args.quality,
                audio_only=args.audio_only,
                audio_format=args.audio_format,
                bitrate=args.bitrate,
                download_subtitles=args.subtitles,
            )
        elif args.command == "convert-video":
            result = service.convert_video(
                input_path=args.input_path,
                output_path=args.output,
                video_codec=args.codec,
                crf=args.crf,
                bitrate=args.bitrate,
                resolution=args.resolution,
                include_audio=not args.no_audio,
                start_time=args.start,
                end_time=args.end,
                stream_copy=args.stream_copy,
                target_size_mb=args.target_size_mb,
                aspect_ratio=args.aspect_ratio,
            )
        elif args.command == "extract-audio":
            result = service.extract_audio(
                input_path=args.input_path,
                output_path=args.output,
                audio_format=args.format,
                bitrate=args.bitrate,
                sample_rate=args.sample_rate,
                channels=args.channels,
                start_time=args.start,
                end_time=args.end,
            )
        elif args.command == "create-gif":
            result = service.create_gif(
                input_path=args.input_path,
                output_path=args.output,
                start_time=args.start,
                end_time=args.end,
                fps=args.fps,
                width=args.width,
                height=args.height,
                colors=args.colors,
                dither=args.dither,
                loop=args.loop,
                optimize=args.optimize,
            )
        elif args.command == "capture-image":
            result = service.capture_image(
                input_path=args.input_path,
                output_path=args.output,
                capture_mode=args.mode,
                time_seconds=args.time,
                interval_seconds=args.interval,
                start_time=args.start,
                end_time=args.end,
                image_format=args.format,
                quality=args.quality,
                width=args.width,
            )
        elif args.command == "history":
            result = service.list_history(limit=args.limit)
        else:
            parser.error(f"알 수 없는 명령입니다: {args.command}")
            return 2

        _print_result(result, args.as_json)
        return 0 if result.get("success", True) else 1
    except Exception as e:
        _print_result({"success": False, "error": str(e)}, args.as_json)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
