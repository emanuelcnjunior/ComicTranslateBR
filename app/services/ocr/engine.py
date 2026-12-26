"""Local OCR adapter and geometry-based candidate grouping."""
from __future__ import annotations

import csv
import io
import math
import shutil
import subprocess
from dataclasses import dataclass
from typing import Protocol
from statistics import median

from PIL import Image, ImageDraw, ImageChops

Box = tuple[int, int, int, int]


class OCRError(ValueError):
    """An OCR operation failed or returned invalid data."""


@dataclass(frozen=True)
class Word:
    text: str
    box: Box
    confidence: float
    source: str = "tesseract"
    granularity: str = "word"
    polygon: tuple[tuple[int,int], ...] | None = None


@dataclass(frozen=True)
class Line:
    words: tuple[Word, ...]

    @property
    def box(self):
        return union([w.box for w in self.words])

    @property
    def text(self):
        return " ".join(w.text for w in self.words)


def union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def parse_tsv(raw: str, size: tuple[int, int]) -> list[Line]:
    """TSV word boxes use source pixel coordinates, x2/y2 exclusive."""
    groups = {}
    reader = csv.DictReader(io.StringIO(raw), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {"level", "page_num", "block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text"}
    if not required.issubset(reader.fieldnames or ()):
        raise OCRError("TSV do Tesseract inválido.")
    for row in reader:
        if row.get("level") != "5":
            continue
        try:
            text = (row["text"] or "").strip()
            if not text:
                continue
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            conf = float(row["conf"])
            if not math.isfinite(conf) or not 0 <= conf <= 100:
                raise ValueError("confiança")
            if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > size[0] or y + h > size[1]:
                raise ValueError("coordenadas")
            key = tuple(int(row[k]) for k in ("page_num", "block_num", "par_num", "line_num"))
        except (ValueError, KeyError, TypeError) as exc:
            raise OCRError(f"Palavra TSV inválida: {exc}") from exc
        groups.setdefault(key, []).append(Word(text, (x, y, x + w, y + h), conf))
    # Some page-layout modes place words from different comic panels on a single line.
    # Break exceptionally wide horizontal gaps before vertical grouping.
    lines = []
    for words in groups.values():
        words = sorted(words,key=lambda w:w.box[0])
        typical_height = median(w.box[3]-w.box[1] for w in words)
        segment = []
        for word in words:
            if segment and word.box[0] - segment[-1].box[2] > 2.5*typical_height:
                lines.append(Line(tuple(segment)))
                segment = []
            segment.append(word)
        if segment:
            lines.append(Line(tuple(segment)))
    return lines


class OCREngine(Protocol):
    name: str
    def recognize(self, image: Image.Image) -> list[Line]: ...


@dataclass
class TesseractEngine:
    executable: str = "tesseract"
    language: str = "eng"
    psm: int = 3
    timeout: int = 120
    name: str = "tesseract"

    def recognize(self, image: Image.Image) -> list[Line]:
        exe = shutil.which(self.executable)
        if not exe:
            raise OCRError("Tesseract não encontrado. Instale tesseract-ocr e tesseract-ocr-eng.")
        buf = io.BytesIO()
        image.convert("RGB").save(buf, "PNG")
        try:
            p = subprocess.run([exe, "stdin", "stdout", "-l", self.language,
                                "--psm", str(self.psm), "tsv"], input=buf.getvalue(),
                               capture_output=True, timeout=self.timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OCRError(f"Falha ao executar Tesseract: {exc}") from exc
        if p.returncode:
            raise OCRError("Tesseract falhou: " + p.stderr.decode("utf8", errors="replace")[-1500:])
        try:
            return parse_tsv(p.stdout.decode("utf8"), image.size)
        except UnicodeError as exc:
            raise OCRError("Saída do Tesseract inválida.") from exc


def group_lines(lines: list[Line]) -> list[list[Line]]:
    """Merge nearby vertically aligned lines; heuristic, not reading-order inference."""
    groups = []
    for line in sorted(lines, key=lambda l: (l.box[1], l.box[0])):
        x, y, X, Y = line.box
        h = Y - y
        candidates = []
        for i, group in enumerate(groups):
            prev = group[-1].box
            a, b, A, B = prev
            ph = B - b
            overlap = max(0, min(X, A) - max(x, a))
            gap = y - B
            if (-0.20 * min(h, ph) <= gap <= 0.9 * max(h, ph)
                    and 0.45 <= h / ph <= 2.2
                    and overlap >= 0.50 * min(X - x, A - a)):
                candidates.append((abs(gap) + abs((x + X) - (a + A)) * .15, i))
        if candidates:
            groups[min(candidates)[1]].append(line)
        else:
            groups.append([line])
    return groups


def background_candidate(image: Image.Image, box: Box):
    """Seek a bounded, near-uniform bright connected background around a text group.

    Returns a heuristic candidate, not a segmentation mask or trusted balloon outline.
    No changes are made to source pixels.
    """
    x, y, X, Y = box
    w, h = X - x, Y - y
    pad = max(20, int(max(w, h) * 0.9))
    left, top, right, bottom = max(0, x-pad), max(0, y-pad), min(image.width, X+pad), min(image.height, Y+pad)
    crop = image.crop((left, top, right, bottom)).convert("RGB")
    scale = min(1.0, 320 / max(crop.size))
    crop = crop.resize((max(1, round(crop.width*scale)), max(1, round(crop.height*scale))), Image.Resampling.BILINEAR)
    ax, ay, bx, by = [round(v*scale) for v in (x-left, y-top, X-left, Y-top)]
    bx, by = min(bx, crop.width-1), min(by, crop.height-1)
    mx, my = (ax+bx)//2, (ay+by)//2
    offset = max(2, round(4*scale))
    seeds = [(mx, ay-offset), (mx, by+offset), (ax-offset, my), (bx+offset, my), (mx,my)]
    best = None
    for sx, sy in seeds:
        if not (0 <= sx < crop.width and 0 <= sy < crop.height):
            continue
        sample = crop.getpixel((sx,sy))
        if max(sample) < 150 or sum(sample) < 300:
            continue
        # Work on a color-distance binary mask, so marker color cannot collide with artwork.
        dr,dg,db = ImageChops.difference(crop, Image.new("RGB", crop.size, sample)).split()
        distance = ImageChops.add(ImageChops.add(dr,dg),db)
        binary = distance.point([255 if i <= 95 else 0 for i in range(256)])
        if binary.getpixel((sx,sy)) != 255:
            continue
        ImageDraw.floodfill(binary, (sx,sy), 128, thresh=0)
        component = binary.point([255 if i == 128 else 0 for i in range(256)])
        bounds = component.getbbox()
        if not bounds:
            continue
        l,t,r,b = bounds
        if l == 0 or t == 0 or r == crop.width or b == crop.height:
            continue  # unbounded or clipped: don't claim a balloon
        if not (l <= ax+2 and t <= ay+2 and r >= bx-2 and b >= by-2):
            continue
        area = component.histogram()[255]
        occupancy = area / ((r-l)*(b-t))
        ratio = ((r-l)*(b-t)) / max(1, (bx-ax)*(by-ay))
        if not (0.35 <= occupancy <= 1 and 1.03 <= ratio <= 16):
            continue
        # Corner support distinguishes rectangular narration candidates from rounded shapes.
        cx, cy = max(1, (r-l)//8), max(1, (b-t)//8)
        corners = [(l+cx,t+cy), (r-1-cx,t+cy), (l+cx,b-1-cy), (r-1-cx,b-1-cy)]
        hits = sum(component.getpixel(p) == 255 for p in corners)
        kind = "caption_candidate" if hits >= 3 else "balloon_candidate"
        candidate = {"kind": kind, "box": [max(0,left+math.floor(l/scale)), max(0,top+math.floor(t/scale)),
            min(image.width,left+math.ceil(r/scale)), min(image.height,top+math.ceil(b/scale))],
            "method": "uniform_background_heuristic", "review_required": True}
        score = occupancy - abs(ratio-2)*0.06
        if best is None or score > best[0]:
            best = (score, candidate)
    return best[1] if best else None


def regions_from_lines(image: Image.Image, lines: list[Line], low_confidence: float) -> list[dict]:
    result = []
    for idx, group in enumerate(group_lines(lines), 1):
        words = [w for line in group for w in line.words]
        confidence = sum(w.confidence for w in words) / len(words)
        box = union([w.box for w in words])
        candidate = background_candidate(image, box)
        result.append({
            "id": idx, "text": "\n".join(line.text for line in group), "box": list(box),
            "confidence": round(confidence, 2), "low_confidence": any(w.confidence < low_confidence for w in words),
            "review_required": True, "background_candidate": candidate,
            "lines": [{"text": l.text, "box": list(l.box), "words": [
                {"text": w.text, "box": list(w.box), "confidence": round(w.confidence,2), "source": w.source, "granularity": w.granularity, "polygon": w.polygon} for w in l.words]} for l in group],
        })
    return result
