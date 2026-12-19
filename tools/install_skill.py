"""Install the repository's skill without copying caches or generated outputs."""

import argparse
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path,
                        default=Path.home() / ".codex/skills/docs-to-offline")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "skills/docs-to-offline"
    destination = args.destination.expanduser().resolve()
    if destination.exists() and not args.update:
        parser.error("Destination exists; use --update to replace this skill's managed files")
    if destination == source.resolve() or destination.is_relative_to(source.resolve()):
        parser.error("Installation destination must be outside the source skill")
    shutil.copytree(source, destination, dirs_exist_ok=args.update,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    print(f"Installed skill: {destination}")


if __name__ == "__main__":
    main()
