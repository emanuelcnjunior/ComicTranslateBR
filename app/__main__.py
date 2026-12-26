"""CLI entry point."""
import argparse
import json
import sys
from pathlib import Path
from app import __version__
from app.services.extraction.cbz import ArchiveError, Limits, process
from app.services.ocr.engine import OCRError, TesseractEngine
from app.services.ocr.pipeline import run_ocr


def main(argv=None):
    parser = argparse.ArgumentParser(prog="comictranslate", description="Extração segura e OCR local de CBZ")
    parser.add_argument("--version", action="version", version=__version__)
    subs = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "extract"):
        sub = subs.add_parser(command)
        sub.add_argument("source", type=Path)
        if command == "extract":
            sub.add_argument("--output", required=True, type=Path)
        for field, default in vars(Limits()).items():
            sub.add_argument("--" + field.replace("_", "-"), type=int, default=default)
    ocr = subs.add_parser("ocr", help="Detectar regiões de texto e gerar diagnóstico local")
    ocr.add_argument("source", type=Path)
    ocr.add_argument("--output", required=True, type=Path)
    ocr.add_argument("--pages", required=True, help="Índices 1-based, ex.: 2,3 ou 2-4 ou all")
    ocr.add_argument("--language", default="eng")
    ocr.add_argument("--psm", type=int, choices=[3,6,11,12], default=3)
    ocr.add_argument("--timeout", type=int, default=120)
    ocr.add_argument("--low-confidence", type=float, default=60)
    args = parser.parse_args(argv)
    try:
        if args.command == "ocr":
            if not 1 <= args.timeout <= 3600:
                raise OCRError("Timeout deve estar entre 1 e 3600 segundos.")
            result = run_ocr(args.source, args.output, args.pages,
                             TesseractEngine(language=args.language, psm=args.psm, timeout=args.timeout),
                             args.low_confidence)
        else:
            limits = Limits(**{key: getattr(args, key) for key in vars(Limits())})
            result = process(args.source, getattr(args, "output", None), limits)
    except (ArchiveError, OCRError, OSError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
