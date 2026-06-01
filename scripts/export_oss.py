#!/usr/bin/env python3
"""导出开源版代码树，用于推送到公开 Git 仓库。"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "dist" / "opsplatform-oss"

# 不进入开源包的目录/文件
EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "commercial",
}

EXCLUDE_FILE_PATTERNS = [
    re.compile(r"^\.env$"),
    re.compile(r"^\.env\.(?!example|production\.example)"),
    re.compile(r"\.pyc$"),
    re.compile(r"\.log$"),
    re.compile(r"^\.DS_Store$"),
    re.compile(r"^generate_license(_keys)?\.py$"),
]

EXCLUDE_PATH_PREFIXES = [
    "backend/data/builds/",
    "backend/data/*.db",
    "backend/data/license.key",
    "scripts/generate_license",
]

# 额外排除的路径片段
EXCLUDE_PATH_CONTAINS = [
    "/node_modules/",
    "/__pycache__/",
    "/.git/",
    "/scripts/generate_license",
]


EXCLUDE_EXACT_PATHS = {
    "backend/data/license.key",
}


def _should_exclude(rel: str, name: str, is_dir: bool) -> bool:
    if is_dir and name in EXCLUDE_DIRS:
        return True
    norm = rel.replace("\\", "/")
    if norm in EXCLUDE_EXACT_PATHS:
        return True
    for pat in EXCLUDE_FILE_PATTERNS:
        if pat.search(name):
            return True
    for prefix in EXCLUDE_PATH_PREFIXES:
        if prefix.endswith("/") and norm.startswith(prefix):
            return True
        if "*" in prefix:
            base = prefix.split("*")[0]
            if norm.startswith(base) and norm.endswith(".db"):
                return True
    for frag in EXCLUDE_PATH_CONTAINS:
        if frag in f"/{norm}/":
            return True
    return False


def export_tree(out_dir: Path, clean: bool = True) -> None:
    if clean and out_dir.exists():
        git_dir = out_dir / ".git"
        git_backup: Path | None = None
        if git_dir.exists():
            git_backup = out_dir.parent / ".opsplatform-oss-git-backup"
            if git_backup.exists():
                shutil.rmtree(git_backup)
            shutil.move(str(git_dir), str(git_backup))
        shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        if git_backup and git_backup.exists():
            shutil.move(str(git_backup), str(git_dir))
    elif not out_dir.exists():
        out_dir.mkdir(parents=True, exist_ok=True)

    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = Path(dirpath).relative_to(ROOT).as_posix()
        if rel_dir == ".":
            rel_dir = ""

        dirnames[:] = [
            d
            for d in dirnames
            if not _should_exclude(f"{rel_dir}/{d}" if rel_dir else d, d, True)
        ]

        for filename in filenames:
            rel = f"{rel_dir}/{filename}" if rel_dir else filename
            if _should_exclude(rel, filename, False):
                continue
            src = Path(dirpath) / filename
            dst = out_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    # 开源版环境模板
    oss_env = out_dir / ".env.example"
    if oss_env.exists():
        text = oss_env.read_text(encoding="utf-8")
        if "APP_EDITION" not in text:
            text = "APP_EDITION=opensource\n\n" + text
        else:
            text = re.sub(r"^APP_EDITION=.*$", "APP_EDITION=opensource", text, flags=re.M)
        text = text.replace('APP_EDITION=commercial', "APP_EDITION=opensource")
        oss_env.write_text(text, encoding="utf-8")

    prod_example = out_dir / ".env.production.example"
    if prod_example.exists():
        text = prod_example.read_text(encoding="utf-8")
        if "APP_EDITION" not in text:
            text = "APP_EDITION=opensource\n\n" + text
        else:
            text = re.sub(r"^APP_EDITION=.*$", "APP_EDITION=opensource", text, flags=re.M)
        prod_example.write_text(text, encoding="utf-8")

    readme_oss = out_dir / "README.md"
    if (ROOT / "README.md").exists():
        shutil.copy2(ROOT / "README.md", readme_oss)

    print(f"已导出开源版到: {out_dir}")


def init_git(out_dir: Path, remote: str | None) -> None:
    if not (out_dir / ".git").exists():
        subprocess.run(["git", "init"], cwd=out_dir, check=True)
        subprocess.run(["git", "branch", "-M", "main"], cwd=out_dir, check=True)
    subprocess.run(["git", "add", "-A"], cwd=out_dir, check=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=out_dir, capture_output=True, text=True)
    if status.stdout.strip():
        subprocess.run(
            ["git", "commit", "-m", "chore: export OpsPlatform open source edition"],
            cwd=out_dir,
            check=True,
        )
    if remote:
        subprocess.run(["git", "remote", "remove", "origin"], cwd=out_dir, capture_output=True)
        subprocess.run(["git", "remote", "add", "origin", remote], cwd=out_dir, check=True)
        print(f"已设置 remote: {remote}")
        print("推送: cd dist/opsplatform-oss && git push -u origin main")


def main() -> None:
    parser = argparse.ArgumentParser(description="导出 OpsPlatform 开源版")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--no-clean", action="store_true")
    parser.add_argument("--git-init", action="store_true", help="初始化 git 并提交")
    parser.add_argument("--remote", type=str, default="", help="git remote origin URL")
    args = parser.parse_args()

    export_tree(args.output, clean=not args.no_clean)
    if args.git_init:
        try:
            init_git(args.output, args.remote or None)
        except FileNotFoundError:
            print("未找到 git 命令，请手动在导出目录执行 git init", file=sys.stderr)
            sys.exit(1)
        except subprocess.CalledProcessError as exc:
            print(f"git 操作失败: {exc}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
