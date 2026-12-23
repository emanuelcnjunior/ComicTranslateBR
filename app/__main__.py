"""CLI entry point."""
import argparse
import json
import sys
from pathlib import Path
from app import __version__
from app.services.extraction.cbz import ArchiveError, Limits, process


def main(argv=None):
    parser = argparse.ArgumentParser(prog="comictranslate", description="Inspeção e extração segura de CBZ")
    parser.add_argument("--version", action="version", version=__version__)
    subs = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "extract"):
        sub = subs.add_parser(command)
        sub.add_argument("source", type=Path)
        if command == "extract":
            sub.add_argument("--output", required=True, type=Path)
        for field, default in vars(Limits()).items():
            sub.add_argument("--" + field.replace("_", "-"), type=int, default=default)
    args = parser.parse_args(argv)
    try:
        limits = Limits(**{key: getattr(args, key) for key in vars(Limits())})
        result = process(args.source, getattr(args, "output", None), limits)
    except (ArchiveError, OSError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
