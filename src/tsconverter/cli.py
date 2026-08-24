"""命令列介面。

GUI 之外的第二個入口。存在的理由有兩個：讓自動化測試不必開視窗，以及讓
進階使用者能把轉檔接進自己的腳本。兩者共用同一套引擎，所以 CLI 能重現的
問題，GUI 上也一定重現得出來。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import default_workers
from .convert import default_output_dir, find_ts_files
from .ffmpeg import FFmpegUnavailableError, ensure_toolchain
from .jobs import BatchRunner, TaskState, build_tasks, summarize
from .probe import probe
from .strategy import plan_tiers


def _log(message: str) -> None:
    print(message, flush=True)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tsconverter",
        description="把行車紀錄器的 MPEG-TS 錄影批次轉成 MP4。",
    )
    parser.add_argument("paths", nargs="+", type=Path, help="TS 檔案或包含 TS 的資料夾")
    parser.add_argument("-o", "--output", type=Path, help="輸出資料夾（預設放在來源旁邊）")
    parser.add_argument(
        "-j", "--workers", type=int, default=default_workers(), help="同時轉幾個檔案"
    )
    parser.add_argument("-r", "--recursive", action="store_true", help="含子資料夾")
    parser.add_argument("--merge", action="store_true", help="合併時間連續的片段")
    parser.add_argument(
        "--lossless-only",
        action="store_true",
        help="只用無損方式，不做完整重新編碼",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只探測並印出每個檔案會用什麼策略，不實際轉檔",
    )
    return parser


def _collect(paths: list[Path], recursive: bool) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if not path.exists():
            print(f"略過不存在的路徑：{path}", file=sys.stderr)
            continue
        found.extend(find_ts_files(path, recursive=recursive))
    # 同一個檔案可能經由多個路徑被收進來，去重但保持順序。
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in found:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(path)
    return unique


def _dry_run(toolchain, sources: list[Path]) -> int:
    """只印出每個檔案的探測結果與預計策略。"""
    if not toolchain.can_probe:
        print("找不到 ffprobe，無法事先探測；實際轉檔時會依序嘗試三種方式。")

    for path in sources:
        info = probe(toolchain.ffprobe, path)
        plan = plan_tiers(info)
        codecs = (
            f"{info.video_codec or '無視訊'} / {info.audio_codec or '無音訊'}"
            if info
            else "探測失敗"
        )
        tiers = " → ".join(tier.label for tier in plan.tiers) or "（無）"
        print(f"\n{path.name}")
        print(f"  編碼：{codecs}")
        print(f"  判斷：{plan.reason}")
        if plan.is_blocked:
            print(f"  結果：無法轉檔 — {plan.blocked}")
        else:
            print(f"  策略：{tiers}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    sources = _collect(args.paths, args.recursive)
    if not sources:
        print("找不到任何 .ts 檔案。", file=sys.stderr)
        return 1

    print(f"找到 {len(sources)} 個 TS 檔案。")

    try:
        toolchain = ensure_toolchain(_log)
    except FFmpegUnavailableError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        return _dry_run(toolchain, sources)

    output_dir = args.output or default_output_dir(sources)
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"輸出到：{output_dir}")

    tasks = build_tasks(
        toolchain,
        sources,
        output_dir,
        merge_segments=args.merge,
        on_log=_log,
    )

    runner = BatchRunner(
        toolchain,
        tasks,
        workers=args.workers,
        lossless_only=args.lossless_only,
        on_log=_log,
    )

    try:
        summary = runner.run()
    except KeyboardInterrupt:
        runner.cancel()
        print("\n已取消。", file=sys.stderr)
        return 130

    print("\n" + summarize(summary))

    failures = [t for t in tasks if t.state is TaskState.FAILED]
    if failures:
        print("\n失敗的項目：", file=sys.stderr)
        for task in failures:
            reason = task.result.error if task.result else "未知原因"
            print(f"  {task.title}：{reason}", file=sys.stderr)

    return 0 if not failures else 3


if __name__ == "__main__":
    raise SystemExit(main())
