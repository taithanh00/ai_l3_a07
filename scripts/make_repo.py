"""Tạo Git repo demo cho một nhiệm vụ: commit 1 chạy đúng, commit 2 là thay đổi gây lỗi.

Tác giả và thời gian commit cố định nên cùng một nhiệm vụ luôn ra cùng mã commit.
Chạy: python scripts/make_repo.py workspace/demo --task three-files
"""
import argparse
import os
import shutil
import subprocess
from pathlib import Path

DEMO = Path(__file__).resolve().parent.parent / "demo"
IDENTITY = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "demo"), ("EMAIL", "demo@example.com"), ("DATE", "2026-12-31T00:00:00+0000"))}


def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args]
    done = subprocess.run(cmd, cwd=repo, env=os.environ | IDENTITY, check=True, capture_output=True,
                          text=True, encoding="utf-8")
    return done.stdout.strip()


def make_repo(target: Path, task: str = "two-bugs") -> Path:
    if target.exists():
        raise FileExistsError(f"{target} đã tồn tại, hãy chọn tên khác hoặc tự xóa")
    ignore = shutil.ignore_patterns("__pycache__", ".pytest_cache")
    shutil.copytree(DEMO / "base", target, ignore=ignore)
    git(target, "init", "-q", "-b", "main")
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", "Shop: phân trang, tính giá, tồn kho")
    shutil.copytree(DEMO / "tasks" / task, target, dirs_exist_ok=True, ignore=ignore)
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", "Rút gọn công thức")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument("--task", default="two-bugs", choices=sorted(p.name for p in (DEMO / "tasks").iterdir()))
    args = parser.parse_args()
    print(make_repo(args.target, args.task))
