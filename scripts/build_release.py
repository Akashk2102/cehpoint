"""Build the release zip from the last commit.

Usage: python -m scripts.build_release

Only committed files can get in. .gitattributes lists the few that are left out.
"""

import subprocess
import sys
import zipfile

from app.main import VERSION
from scripts.temporary_database import ROOT

NAME = f"agent-memory-service-v{VERSION}"
NEVER = {
    ".git", ".env", ".venv", ".localdb", ".cache", ".pytest_cache", ".ruff_cache", "__pycache__",
    "dist", "CLAUDE.md",
}  # fmt: skip


def git(*arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def main() -> None:
    if git("status", "--porcelain"):
        sys.exit("There are uncommitted changes. Commit them first, or they would be missing.")
    target = ROOT / "dist" / f"{NAME}.zip"
    target.parent.mkdir(exist_ok=True)
    git("archive", "--format=zip", f"--prefix={NAME}/", f"--output={target}", "HEAD")
    with zipfile.ZipFile(target) as archive:
        files = [item for item in archive.infolist() if not item.is_dir()]
    wrong = [item.filename for item in files if NEVER & set(item.filename.split("/"))]
    if wrong:
        target.unlink()
        sys.exit(f"These files must not be released: {', '.join(wrong)}")
    for item in files:
        print(f"{item.file_size:>9,}  {item.filename}")
    print(f"\n{target}\n{len(files)} files, {target.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
