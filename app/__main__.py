"""CLI entry point."""
import argparse
import json
import sys
from pathlib import Path
from app import __version__
from app.services.extraction.cbz import ArchiveError, Limits, process
from app.services.ocr.engine import OCRError, TesseractEngine
from app.services.ocr.pipeline import run_ocr
from app.services.ocr.evaluate import evaluate
from app.services.ocr.advanced import HybridTesseractEngine, PaddleEngine, RTDETRDetector, GuidedEngine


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
    ocr.add_argument("--engine", choices=["tesseract","hybrid","paddle"], default="tesseract")
    ocr.add_argument("--no-tiles", action="store_true", help="Híbrido sem busca em blocos")
    ocr.add_argument("--detector-model", type=Path, help="ONNX local postprocessed do RT-DETR")
    ocr.add_argument("--detector-threshold", type=float, default=.45)
    ocr.add_argument("--max-detector-crops",type=int,default=60)
    ocr.add_argument("--paddle-det-model",type=Path)
    ocr.add_argument("--paddle-rec-model",type=Path)
    ocr.add_argument("--language", default="eng")
    ocr.add_argument("--psm", type=int, choices=[3,6,11,12], default=3)
    ocr.add_argument("--timeout", type=int, default=120)
    ocr.add_argument("--low-confidence", type=float, default=60)
    qa=subs.add_parser("evaluate",help="Comparar OCR com caixas e textos anotados")
    qa.add_argument("report_dir",type=Path)
    qa.add_argument("reference",type=Path)
    qa.add_argument("--threshold",type=float,default=60)
    args = parser.parse_args(argv)
    try:
        if args.command == "evaluate":
            result=evaluate(args.report_dir,args.reference,args.threshold)
        elif args.command == "ocr":
            if not 1 <= args.timeout <= 3600:
                raise OCRError("Timeout deve estar entre 1 e 3600 segundos.")
            if args.engine=="paddle":
                if not args.paddle_det_model or not args.paddle_rec_model:
                    raise OCRError("PaddleOCR requer --paddle-det-model e --paddle-rec-model locais.")
                engine=PaddleEngine(args.paddle_det_model,args.paddle_rec_model)
            elif args.engine=="hybrid":
                engine=HybridTesseractEngine(language=args.language,timeout=args.timeout,tiled=not args.no_tiles)
            else:
                engine=TesseractEngine(language=args.language,psm=args.psm,timeout=args.timeout)
            if args.detector_model:
                if not 0<=args.detector_threshold<=1:
                    raise OCRError("Limiar do detector deve estar entre 0 e 1.")
                detector=RTDETRDetector(args.detector_model,args.detector_threshold)
                crop_engine=engine if args.engine=="paddle" else TesseractEngine(language=args.language,psm=6,timeout=args.timeout)
                engine=GuidedEngine(engine,detector,crop_engine,max_crops=args.max_detector_crops)
            result=run_ocr(args.source,args.output,args.pages,engine,args.low_confidence)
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
