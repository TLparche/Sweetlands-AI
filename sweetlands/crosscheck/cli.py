import argparse
import asyncio
import json
import sys
from pathlib import Path

from sweetlands.paths import PrivateDataMissing, private_dir
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.stage import StaleStage, effective_dir
from sweetlands.tts.bridge import Bridge, BridgeError
from sweetlands.tts.state_schema import StateDump

from .compare import compare
from .restore import from_tts_dump


async def live_dump(viewer):
    async with Bridge() as bridge:
        return await bridge.dump(viewer)


def report_path(path):
    resolved = path.resolve()
    if any((parent / ".git").exists() for parent in resolved.parents):
        raise ValueError("JSON 출력은 저장소 밖의 경로를 지정하세요")
    return resolved


def print_table(report):
    print(
        f"{report['color']}  라운드 {report['round']}  단계 {report['phase'] or '미확인'}"
    )
    print("구분\t항목\tTTS\t엔진\t결과\t추정 원인")
    board_matches = 0
    for row in report["checks"]:
        if row["group"] == "배치" and row["status"] == "일치":
            board_matches += 1
        else:
            print(
                "\t".join(
                    str(row[k])
                    for k in ("group", "item", "tts", "engine", "status", "cause")
                )
            )
    print(f"배치 일치 {board_matches}건 · 전체 불일치 {len(report['mismatches'])}건")
    print(
        "엔진 종료 점수",
        report["total"],
        json.dumps(report["score_breakdown"], ensure_ascii=False),
    )
    for row in report["ledger"]:
        print("원장", row.get("seq", ""), row["status"], row.get("reason", ""))
    for label, key in (
        ("추정", "assumptions"),
        ("미검증", "unavailable"),
        ("판독 경고", "warnings"),
    ):
        for message in report[key]:
            print(label, message)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-crosscheck")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dump", type=Path)
    source.add_argument("--live", action="store_true")
    parser.add_argument("--viewer", help="착석 색과 해당 손패 가시성")
    parser.add_argument("--output", type=Path, help="저장소 밖 JSON 파일")
    parser.add_argument("--ruleset", type=Path)
    parser.add_argument("--geometry", type=Path)
    args = parser.parse_args(argv)
    try:
        output = report_path(args.output) if args.output else None
        if output and args.dump and output == args.dump.resolve():
            raise ValueError("덤프 입력과 결과 경로가 같습니다")
        dump = (
            asyncio.run(live_dump(args.viewer))
            if args.live
            else StateDump.model_validate_json(args.dump.read_bytes())
        )
        rules = load_ruleset(args.ruleset or effective_dir(private_dir()))
        geometry = json.loads(args.geometry.read_bytes()) if args.geometry else None
        game = from_tts_dump(dump, rules, geometry, color=args.viewer)
        report = compare(dump, game)
        if output:
            with output.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
        print_table(report)
        return int(bool(report["mismatches"]))
    except (
        OSError,
        ValueError,
        KeyError,
        PrivateDataMissing,
        BridgeError,
        StaleStage,
        NotImplementedError,
    ) as exc:
        print(f"교차검증 오류 · {exc}", file=sys.stderr)
        return 2
