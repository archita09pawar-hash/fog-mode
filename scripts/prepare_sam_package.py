"""Prepare the source directory referenced by the AWS SAM template."""

from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "backend"
REQUIREMENTS = ROOT / "requirements.txt"
DESTINATION = ROOT / ".aws-sam" / "fog-mode-package"

if not SOURCE.is_dir():
    sys.exit(f"Backend source directory not found: {SOURCE}")

if not REQUIREMENTS.is_file():
    sys.exit(f"Dependency manifest not found: {REQUIREMENTS}")

DESTINATION.parent.mkdir(parents=True, exist_ok=True)

if DESTINATION.exists():
    shutil.rmtree(DESTINATION)

shutil.copytree(
    SOURCE,
    DESTINATION / "backend",
    ignore=shutil.ignore_patterns(
        "__pycache__",
        ".pytest_cache",
        "tests",
    ),
)

shutil.copy2(REQUIREMENTS, DESTINATION / "requirements.txt")

print(f"SAM source package prepared: {DESTINATION}")
print("Included: backend application source and requirements.txt")
