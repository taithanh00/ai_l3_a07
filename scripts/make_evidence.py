"""Chạy thật cùng nhiệm vụ có log dài: có subagent và không có subagent.

Chạy: python scripts/make_evidence.py --provider claude      (hoặc gemini)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.make_repo import git, make_repo  # noqa: E402

EVIDENCE = ROOT / "evidence"
CASES = {"co-subagent": [], "khong-subagent": ["--no-subagent"]}


def run_case(name: str, provider: str, work: Path) -> str:
    repo = make_repo(work / name, "noisy-log")
    traces = work / f"{name}-runs"
    options = ["--mode", "execute", "--max-turns", "16", "--max-tokens", "150000", *CASES[name]]
    done = subprocess.run(
        [sys.executable, str(ROOT / "run.py"), "--repo", str(repo), "--provider", provider, "--trace-dir", str(traces), *options],
        capture_output=True, text=True, encoding="utf-8", env=os.environ | {"PYTHONIOENCODING": "utf-8"},
    )
    (EVIDENCE / f"{name}.log").write_text(
        f"$ python run.py --repo demo {' '.join(options)}\n{done.stdout}{done.stderr}exit code: {done.returncode}\n"
        f"\n===== git diff =====\n{git(repo, 'diff', 'HEAD')}\n", encoding="utf-8")
    trace = next(traces.glob("*.jsonl"))
    shutil.copy(trace, EVIDENCE / f"{name}.jsonl")
    if name == "co-subagent":
        shutil.copy(repo / ".agent" / "log-1.txt", EVIDENCE / "input-log-1.txt")
    events = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    end, replies = events[-1], [e for e in events if e["event"] == "model_reply"]
    return (f"| {name} | {end['stop_reason']} | {end['turns']} | {max(e['input_tokens'] for e in replies)} | "
            f"{end['input_tokens'] + end['output_tokens']} | {end['subagent_tokens']} | {end['total_tokens']} | {end['seconds']} |")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=["gemini", "claude"], default="gemini")
    provider = parser.parse_args().provider
    EVIDENCE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work, ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(lambda name: run_case(name, provider, Path(work)), CASES))
    text = "\n".join(["| Ca | stop_reason | Lượt | Input lớn nhất của agent chính | Token agent chính | Token subagent | Tổng | Giây |",
                      "|---|---|---|---|---|---|---|---|", *rows]) + "\n"
    (EVIDENCE / "compare.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
