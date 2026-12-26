"""Reference-based OCR QA; counts are diagnostic, not unqualified accuracy."""
from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path

from app.services.ocr.engine import OCRError


def normalize(text):
    return " ".join(re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFKC",text).casefold(), flags=re.UNICODE).split())


def edit_distance(a,b):
    if len(a)>len(b):
        a,b=b,a
    row=list(range(len(a)+1))
    for i,c in enumerate(b,1):
        new=[i]
        for j,d in enumerate(a,1):
            new.append(min(row[j]+1,new[-1]+1,row[j-1]+(c!=d)))
        row=new
    return row[-1]


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError,ValueError) as exc:
        raise OCRError(f"Não foi possível ler JSON: {path}: {exc}") from exc


def evaluate(report_dir: Path,reference_path: Path,threshold=60):
    if not math.isfinite(threshold) or not 0<=threshold<=100:
        raise OCRError("Limiar inválido.")
    refs=load_json(reference_path)
    report=load_json(report_dir/"report.json")
    try:
        if refs.get("source_sha256") and refs["source_sha256"]!=report["source"]["sha256"]:
            raise ValueError("Hash do quadrinho não corresponde à referência.")
        total=covered=char_count=errors=outside=0
        results=[]
        seen=set()
        for page_ref in refs["pages"]:
            idx=page_ref["index"]
            if type(idx) is not int or idx<1 or idx in seen or idx not in report["selected_pages"]:
                raise ValueError("Índice de página inválido ou ausente.")
            seen.add(idx)
            doc=load_json(report_dir/f"{idx:04d}_ocr.json")
            if doc["index"]!=idx: raise ValueError("Índice do diagnóstico inconsistente.")
            regions=page_ref["regions"]
            boxes=[]
            for ref in regions:
                a,b,A,B=ref["box"]
                if not 0<=a<A<=doc["width"] or not 0<=b<B<=doc["height"]:
                    raise ValueError("Caixa de referência inválida.")
                boxes.append((a,b,A,B))
            assigned=[[] for _ in boxes]
            page_outside=0
            for region in doc["regions"]:
                for line in region["lines"]:
                    for token in line["words"]:
                        x,y,X,Y=token["box"];cx=(x+X)/2;cy=(y+Y)/2
                        eligible=[i for i,(a,b,A,B) in enumerate(boxes) if a<=cx<A and b<=cy<B]
                        if not eligible:
                            page_outside+=1
                            continue
                        pick=min(eligible,key=lambda i:(boxes[i][2]-boxes[i][0])*(boxes[i][3]-boxes[i][1]))
                        assigned[pick].append((line["box"][1],x,token))
            page_covered=page_chars=page_err=0
            for ref,tokens in zip(regions,assigned):
                if any(t["confidence"]>=threshold for _,_,t in tokens): page_covered+=1
                if "text" in ref:
                    want=normalize(ref["text"])
                    got=normalize(" ".join(t["text"] for _,_,t in sorted(tokens,key=lambda q:(q[0],q[1]))))
                    page_chars+=len(want)
                    page_err+=edit_distance(want,got)
            total+=len(boxes);covered+=page_covered;char_count+=page_chars;errors+=page_err;outside+=page_outside
            results.append({"index":idx,"reference_regions":len(boxes),"covered_regions":page_covered,
                            "unassigned_tokens":page_outside,"reference_chars":page_chars,"character_edits":page_err,
                            "cer":page_err/page_chars if page_chars else None})
        return {"engine":report["engine"],"threshold":threshold,"reference_regions":total,"covered_regions":covered,
                "coverage":covered/total if total else None,"unassigned_tokens":outside,"reference_chars":char_count,
                "character_edits":errors,"cer":errors/char_count if char_count else None,"pages":results,
                "coverage_definition":">=1 OCR token center in manual box at confidence threshold; not full recognition or balloon recall",
                "cer_definition":"casefold, punctuation normalized to spaces, all assigned tokens; approximate reading order",
                "unassigned_definition":"tokens outside annotation; may include valid titles/credits"}
    except (KeyError,TypeError,ValueError,IndexError) as exc:
        raise OCRError(f"Referência ou diagnóstico inválido: {exc}") from exc
