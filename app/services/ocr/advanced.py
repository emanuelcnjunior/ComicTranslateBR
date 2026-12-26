"""CPU-only ensemble, optional detector-guided OCR and optional PaddleOCR adapter."""
from __future__ import annotations

import math
import hashlib
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageOps

from app.services.ocr.engine import (Box, Line, Word, OCREngine, OCRError,
                                     TesseractEngine, background_candidate, group_lines, union)


def area(box):
    return max(0, box[2]-box[0])*max(0,box[3]-box[1])


def intersection(a,b):
    return area((max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])))


def overlap(a,b):
    return intersection(a,b)/max(1,min(area(a),area(b)))


def confidence(line):
    return sum(w.confidence for w in line.words)/len(line.words)


def translate_line(line, dx, dy, pass_name):
    return Line(tuple(replace(w,box=(w.box[0]+dx,w.box[1]+dy,w.box[2]+dx,w.box[3]+dy),
                              source=pass_name,
                              polygon=tuple((x+dx,y+dy) for x,y in w.polygon) if w.polygon else None)
                      for w in line.words))


def add_missing(primary, secondary, image, pass_name, require_background=True):
    """Keep primary observations; supplement only clearly distinct, plausible text."""
    accepted=list(primary)
    for group in group_lines(secondary):
        novel=[line for line in group if not any(overlap(line.box,p.box)>=.45 for p in accepted)]
        if not novel:
            continue
        words=[w for line in novel for w in line.words]
        meaningful=[w for w in words if w.confidence>=60 and len(re.sub(r"[^A-Za-z0-9]", "", w.text))>=2]
        if not meaningful or sum(w.confidence for w in words)/len(words)<65:
            continue
        bounds=union([l.box for l in novel])
        bg=background_candidate(image,bounds) if require_background else True
        strong_multiline=len(novel)>=2 and len(meaningful)>=3 and sum(w.confidence for w in words)/len(words)>=75
        strong_single=len(novel)==1 and len(meaningful)>=3 and sum(w.confidence for w in words)/len(words)>=85
        if not bg and not (strong_multiline or strong_single):
            continue
        if len(meaningful)<2 and max(len(w.text) for w in meaningful)<4:
            continue
        for line in novel:
            if not any(overlap(line.box,p.box)>=.45 for p in accepted):
                accepted.append(translate_line(line,0,0,pass_name))
    return accepted


def tiles(size):
    """Six overlapping tiles; coordinates in original source pixels."""
    w,h=size
    for row in range(3):
        for col in range(2):
            l=max(0, round((col-.10)*w/2)); r=min(w,round((col+1.10)*w/2))
            t=max(0,round((row-.10)*h/3)); b=min(h,round((row+1.10)*h/3))
            if r>l and b>t:
                yield (l,t,r,b)


@dataclass
class HybridTesseractEngine:
    language: str="eng"
    timeout: int=120
    tiled: bool=True
    name: str="tesseract-hybrid"
    last_passes: dict=field(default_factory=dict,init=False)

    def recognize(self,image):
        main=TesseractEngine(language=self.language,psm=3,timeout=self.timeout)
        sparse=TesseractEngine(language=self.language,psm=11,timeout=self.timeout)
        baseline=[translate_line(l,0,0,"psm3") for l in main.recognize(image)]
        second=sparse.recognize(image)
        result=add_missing(baseline,second,image,"psm11")
        self.last_passes={"psm3_lines":len(baseline),"psm11_lines":len(second),
                          "psm11_added":len(result)-len(baseline),"tile_added":0}
        if self.tiled:
            for bounds in tiles(image.size):
                l,t,r,b=bounds
                crop=ImageOps.autocontrast(image.crop(bounds).convert("L")).convert("RGB")
                local=main.recognize(crop)
                # Reject partial lines at interior tile edges.
                complete=[line for line in local if not (
                    (l>0 and line.box[0]<5) or (t>0 and line.box[1]<5) or
                    (r<image.width and line.box[2]>crop.width-5) or
                    (b<image.height and line.box[3]>crop.height-5))]
                shifted=[translate_line(line,l,t,"tile-psm3") for line in complete]
                before=len(result)
                result=add_missing(result,shifted,image,"tile-psm3")
                self.last_passes["tile_added"]+=len(result)-before
        return result


@dataclass(frozen=True)
class Detection:
    kind: str
    box: Box
    score: float

    def as_dict(self):
        return {"kind":self.kind,"box":list(self.box),"confidence":round(self.score*100,2),
                "method":"rtdetr_onnx","review_required":True}


class Detector(Protocol):
    def detect(self,image: Image.Image) -> list[Detection]: ...


def decode_detections(labels,boxes,scores,size,threshold=.45):
    """Postprocessed absolute xyxy output, in source pixels; no x/y re-scaling."""
    w,h=size
    kinds={0:"bubble",1:"text_bubble",2:"text_free"}
    if not (len(labels)==len(boxes)==len(scores)):
        raise OCRError("Saída do detector inconsistente.")
    if not 0<=threshold<=1 or len(labels)>1000:
        raise OCRError("Limiar ou quantidade de detecções inválidos.")
    candidates=[]
    for label,raw,score in zip(labels,boxes,scores):
        try:
            label=int(label); score=float(score); values=[float(x) for x in raw]
            if len(values)!=4 or not all(math.isfinite(v) for v in values) or not math.isfinite(score) or not 0<=score<=1 or label not in kinds:
                raise ValueError()
            if score<threshold:
                continue
            box=(max(0,min(w,math.floor(values[0]))),max(0,min(h,math.floor(values[1]))),
                 max(0,min(w,math.ceil(values[2]))),max(0,min(h,math.ceil(values[3]))))
            if area(box)==0:
                continue
        except (TypeError,ValueError,OverflowError) as exc:
            raise OCRError("Detecção RT-DETR inválida.") from exc
        candidates.append(Detection(kinds[label],box,score))
    result=[]
    for d in sorted(candidates,key=lambda x:-x.score):
        # Suppress near-identical detections of same class; nested bubble/text are intentionally distinct.
        if not any(d.kind==p.kind and intersection(d.box,p.box)/max(1,area(d.box)+area(p.box)-intersection(d.box,p.box))>.70 for p in result):
            result.append(d)
    return result


class RTDETRDetector:
    """Adapter for the postprocessed ONNX export (images + orig_target_sizes).
    Requires a local model file; never downloads automatically.
    """
    def __init__(self,model: Path,threshold=.45):
        self.model=Path(model)
        self.threshold=threshold
        if not 0<=threshold<=1:
            raise OCRError("Limiar do detector inválido.")
        if not self.model.is_file():
            raise OCRError("Arquivo ONNX local não encontrado.")
        try:
            import numpy as np
            import onnxruntime as ort
        except ImportError as exc:
            raise OCRError('Instale o extra "[detector]" para usar RT-DETR.') from exc
        self.np=np
        with self.model.open("rb") as f:
            self.model_sha256=hashlib.file_digest(f,"sha256").hexdigest()
        try:
            self.session=ort.InferenceSession(str(self.model),providers=["CPUExecutionProvider"])
            inputs={i.name:i for i in self.session.get_inputs()}
            outputs={o.name for o in self.session.get_outputs()}
            if set(inputs)!={"images","orig_target_sizes"} or not {"labels","boxes","scores"}<=outputs:
                raise OCRError("Exportação ONNX incompatível: esperado images/orig_target_sizes e labels/boxes/scores.")
            self.shape=inputs["images"].shape
            if len(self.shape)!=4 or self.shape[1]!=3 or self.shape[-2:]!=[640,640]:
                raise OCRError("Modelo ONNX deve aceitar RGB 640x640.")
        except OCRError:
            raise
        except Exception as exc:
            raise OCRError(f"Falha ao carregar ONNX: {exc}") from exc

    def detect(self,image):
        np=self.np
        inp=np.asarray(image.convert("RGB").resize((640,640),Image.Resampling.BILINEAR),dtype=np.float32)/255.0
        try:
            labels,boxes,scores=self.session.run(["labels","boxes","scores"],{
                "images":np.ascontiguousarray(inp.transpose(2,0,1)[None]),
                "orig_target_sizes":np.array([[image.width,image.height]],dtype=np.int64)})
            return decode_detections(labels[0],boxes[0],scores[0],image.size,self.threshold)
        except OCRError:
            raise
        except Exception as exc:
            raise OCRError(f"Falha de inferência ONNX: {exc}") from exc


def paddle_lines(result,size):
    """Paddle results are line-level, not fabricated word boxes."""
    if not isinstance(result,dict) and not hasattr(result,"keys"):
        raise OCRError("Resultado PaddleOCR inválido.")
    try:
        texts=result["rec_texts"]; scores=result["rec_scores"]; polygons=result["rec_polys"]
        if not len(texts)==len(scores)==len(polygons):
            raise ValueError("quantidades incompatíveis")
        lines=[]
        for text,score,poly in zip(texts,scores,polygons):
            text=str(text).strip()
            score=float(score)
            points=tuple((float(p[0]),float(p[1])) for p in poly)
            if len(points)!=4 or not math.isfinite(score) or not 0<=score<=1 or not all(math.isfinite(v) for p in points for v in p):
                raise ValueError("geometria/confiança")
            if not text:
                continue
            points=tuple((max(0,min(size[0],round(x))),max(0,min(size[1],round(y)))) for x,y in points)
            box=(min(p[0] for p in points), min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points))
            if area(box)==0:
                continue
            lines.append(Line((Word(text,box,score*100,source="paddleocr",granularity="line",polygon=points),)))
        return lines
    except (TypeError,KeyError,ValueError,IndexError,OverflowError) as exc:
        raise OCRError(f"Resultado PaddleOCR inválido: {exc}") from exc


class PaddleEngine:
    name="paddleocr"
    language="en"
    def __init__(self,det_model: Path,rec_model: Path):
        for directory in (Path(det_model),Path(rec_model)):
            if not directory.is_dir() or not all((directory/name).is_file() for name in ("inference.json","inference.pdiparams","inference.yml")):
                raise OCRError("Modelos Paddle locais incompletos: esperado inference.json, inference.pdiparams e inference.yml.")
        # Disable optional source connectivity probes for explicitly local models.
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK","True")
        try:
            from paddleocr import PaddleOCR
            import numpy as np
        except ImportError as exc:
            raise OCRError('Instale o extra "[paddle]" para usar PaddleOCR.') from exc
        self.np=np
        self.model_info={"detector":str(Path(det_model).name),"recognizer":str(Path(rec_model).name)}
        try:
            self.pipeline=PaddleOCR(device="cpu",text_detection_model_name="PP-OCRv5_mobile_det",
                text_recognition_model_name="en_PP-OCRv5_mobile_rec",
                text_detection_model_dir=str(det_model),text_recognition_model_dir=str(rec_model),
                use_doc_orientation_classify=False,use_doc_unwarping=False,use_textline_orientation=False,
                text_rec_score_thresh=0.0)
        except Exception as exc:
            raise OCRError(f"Falha ao inicializar PaddleOCR local: {exc}") from exc

    def recognize(self,image):
        try:
            pixels=self.np.asarray(image.convert("RGB"))[:,:,::-1].copy() # BGR array accepted by Paddle
            result=list(self.pipeline.predict(pixels))
            if len(result)!=1:
                raise OCRError("Esperado resultado de uma imagem PaddleOCR.")
            return paddle_lines(result[0],image.size)
        except OCRError:
            raise
        except Exception as exc:
            raise OCRError(f"Falha PaddleOCR: {exc}") from exc


@dataclass
class GuidedEngine:
    """Optional detector crops supplement the full-page baseline using local OCR."""
    base: OCREngine
    detector: Detector
    crop_engine: OCREngine
    name: str="detector-guided"
    max_crops: int=60
    last_detections: list=field(default_factory=list,init=False)
    last_passes: dict=field(default_factory=dict,init=False)

    def recognize(self,image):
        detections=self.detector.detect(image)
        result=self.base.recognize(image)
        self.last_detections=[d.as_dict() for d in detections]
        if not 1<=self.max_crops<=300: raise OCRError("Limite de recortes inválido.")
        count=0
        eligible=sorted((d for d in detections if d.kind in {"text_bubble","text_free"} and area(d.box)>=100),key=lambda d:-d.score)
        for d in eligible[:self.max_crops]:
            x,y,X,Y=d.box
            if area(d.box)<100: continue
            # Add small margin; keep source coordinates.
            pad=max(4,round(min(X-x,Y-y)*.08))
            l,t,r,b=max(0,x-pad),max(0,y-pad),min(image.width,X+pad),min(image.height,Y+pad)
            lines=[translate_line(line,l,t,"detector-crop") for line in self.crop_engine.recognize(image.crop((l,t,r,b)))]
            # Restrict to detection center and allow uniform-background-independent supplementation.
            lines=[line for line in lines if x<=(line.box[0]+line.box[2])/2<=X and y<=(line.box[1]+line.box[3])/2<=Y]
            before=len(result)
            result=add_missing(result,lines,image,"detector-crop",require_background=False)
            count+=len(result)-before
        self.last_passes={"crop_added":count,"detection_count":len(detections),"crop_attempted":min(len(eligible),self.max_crops),"crop_skipped_limit":max(0,len(eligible)-self.max_crops),**getattr(self.base,"last_passes",{})}
        return result
