"""CBZ -> local OCR -> reviewable JSON and diagnostic overlays."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from app.services.extraction.cbz import ArchiveError, process, publish_no_replace
from app.services.ocr.engine import OCREngine, OCRError, regions_from_lines


def select_pages(spec: str, count: int) -> list[int]:
    if spec == "all":
        return list(range(1, count + 1))
    pages = set()
    for token in spec.split(","):
        try:
            parts = token.strip().split("-")
            if len(parts) == 1:
                start = end = int(parts[0])
            elif len(parts) == 2:
                start, end = map(int, parts)
            else:
                raise ValueError()
            if not 1 <= start <= end <= count:
                raise ValueError()
            pages.update(range(start, end + 1))
        except ValueError as exc:
            raise OCRError(f"Seleção inválida: {token!r}; páginas disponíveis 1–{count}.") from exc
    return sorted(pages)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def diagnostic(image, regions, path, detections=()):
    canvas = image.convert("RGB").copy()
    d = ImageDraw.Draw(canvas)
    width = max(2, round(image.width / 550))
    font = ImageFont.load_default(size=max(13, round(image.width/85)))
    for detection in detections:
        x,y,X,Y=detection["box"]
        d.rectangle((x,y,X-1,Y-1),outline="#12d5d5" if detection["kind"]=="bubble" else "#f8ec40",width=width)
    for region in regions:
        x,y,X,Y = region["box"]
        bg = region["background_candidate"]
        if bg:
            a,b,A,B = bg["box"]
            d.rectangle((a,b,A-1,B-1), outline="#00a8ff" if bg["kind"] == "balloon_candidate" else "#bb49ff", width=width)
        color = "#ff9800" if region["low_confidence"] else "#00d060"
        d.rectangle((x,y,X-1,Y-1), outline=color, width=width)
        label = str(region["id"])
        _,_,tw,th = d.textbbox((0,0),label,font=font)
        lx = min(x,max(0,image.width-tw-6))
        ly = max(0,y-th-9)
        d.rectangle((lx,ly,lx+tw+5,ly+th+7), fill="#151515")
        d.text((lx+2,ly),label,font=font,fill=color)
    canvas.save(path,"PNG")


def run_ocr(source: Path, output: Path, page_spec: str, engine: OCREngine,
            low_confidence: float = 60.0):
    output = Path(output).absolute()
    if not 0 <= low_confidence <= 100:
        raise OCRError("Limiar de confiança deve estar entre 0 e 100.")
    if os.path.lexists(output):
        raise OCRError("Destino já existe; nada foi sobrescrito.")
    if not output.parent.is_dir():
        raise OCRError("Diretório pai do destino não existe.")
    stage = Path(tempfile.mkdtemp(prefix=".comictranslate-ocr-", dir=output.parent))
    try:
        with tempfile.TemporaryDirectory(prefix="comictranslate-source-") as tmp:
            extracted = Path(tmp) / "source"
            manifest = process(source, extracted)
            selected = select_pages(page_spec, manifest["page_count"])
            report = {"schema_version": 1, "engine": engine.name,
                      "settings": {"language": getattr(engine,"language",None), "psm": getattr(engine,"psm",None),
                                   "low_confidence_threshold": low_confidence, "tiled": getattr(engine,"tiled",None)},
                      "source": manifest["source"], "source_page_count": manifest["page_count"],
                      "selected_pages": selected, "pages": [],
                      "coordinate_system": "source pixels; [x1,y1,x2,y2], right/bottom exclusive",
                      "reading_order": "approximate top-to-bottom; manual review required",
                      "candidate_type": "heuristic; not verified segmentation"}
            if hasattr(engine,"model_info"):
                report["settings"]["models"]=engine.model_info
            if hasattr(engine,"detector"):
                report["settings"]["base_engine"]=engine.base.name
                report["settings"]["detector_model_sha256"]=getattr(engine.detector,"model_sha256",None)
                report["settings"]["detector_threshold"]=getattr(engine.detector,"threshold",None)
                report["settings"]["max_detector_crops"]=engine.max_crops
                if hasattr(engine.base,"model_info"):
                    report["settings"]["models"]=engine.base.model_info
            for idx in selected:
                page = manifest["pages"][idx-1]
                start = time.monotonic()
                with Image.open(extracted / page["path"]) as im:
                    image = im.convert("RGB")
                lines = engine.recognize(image)
                regions = regions_from_lines(image, lines, low_confidence)
                overlay = f"{idx:04d}_diagnostic.png"
                filename = f"{idx:04d}_ocr.json"
                detections=getattr(engine,"last_detections",[])
                passes=getattr(engine,"last_passes",{})
                diagnostic(image, regions, stage / overlay,detections)
                doc = {"index": idx, "original_path": page["original_path"], "source_sha256": page["sha256"],
                       "width": image.width, "height": image.height, "regions": regions,
                       "diagnostic": overlay, "review_required": True, "detections": detections, "passes": passes}
                write_json(stage / filename, doc)
                report["pages"].append({"index":idx, "json":filename, "diagnostic":overlay,
                    "region_count":len(regions), "word_count":sum(w.granularity=="word" for l in lines for w in l.words),
                    "line_segment_count":sum(w.granularity=="line" for l in lines for w in l.words),
                    "pass_counts":passes, "detector_count":len(detections),
                    "low_confidence_count":sum(r["low_confidence"] for r in regions),
                    "balloon_candidates":sum(r["background_candidate"] is not None and r["background_candidate"]["kind"]=="balloon_candidate" for r in regions),
                    "caption_candidates":sum(r["background_candidate"] is not None and r["background_candidate"]["kind"]=="caption_candidate" for r in regions),
                    "seconds":round(time.monotonic()-start,3)})
            write_json(stage / "report.json", report)
        publish_no_replace(stage, output)
        return report
    finally:
        if stage.exists():
            shutil.rmtree(stage)
