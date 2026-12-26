import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw, ImageFont

from app.services.ocr.engine import (Word, Line, OCRError, TesseractEngine, parse_tsv,
                                     group_lines, background_candidate, regions_from_lines)
from app.services.ocr.pipeline import run_ocr, select_pages

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def row(text="HELLO", x=10, y=10, w=30, h=10, conf=95, line=1, block=1):
    return f"5\t1\t{block}\t1\t{line}\t1\t{x}\t{y}\t{w}\t{h}\t{conf}\t{text}\n"


def line(text, x,y,X,Y, conf=90):
    return Line((Word(text,(x,y,X,Y),conf),))


class FakeEngine:
    name = "synthetic"
    def recognize(self,image):
        return [line("HELLO",30,30,90,45),line("WORLD",33,47,87,62,35)]


class OCRTests(unittest.TestCase):
    def test_parse_tsv(self):
        lines = parse_tsv(HEADER+row("HELLO")+row("WORLD",x=45,conf=67), (100,100))
        self.assertEqual(lines[0].text,"HELLO WORLD")
        self.assertEqual(lines[0].box,(10,10,75,20))
        self.assertEqual(lines[0].words[1].confidence,67)

    def test_split_wide_horizontal_gap(self):
        lines = parse_tsv(HEADER+row("ONE",x=10)+row("TWO",x=95), (150,100))
        self.assertEqual([l.text for l in lines],["ONE","TWO"])

    def test_tsv_empty(self):
        self.assertEqual(parse_tsv(HEADER,(100,100)),[])

    def test_tsv_bad_header(self):
        with self.assertRaises(OCRError): parse_tsv("oops",(100,100))

    def test_tsv_bad_geometry(self):
        with self.assertRaises(OCRError): parse_tsv(HEADER+row(x=90),(100,100))

    def test_tsv_bad_confidence(self):
        with self.assertRaises(OCRError): parse_tsv(HEADER+row(conf="nan"),(100,100))

    def test_merge_lines(self):
        self.assertEqual(len(group_lines([line("ONE", 10,10,90,20),line("TWO",15,23,85,33)])),1)

    def test_separate_columns(self):
        self.assertEqual(len(group_lines([line("ONE",10,10,50,20),line("TWO",65,23,95,33)])),2)

    def test_separate_vertical_gap(self):
        self.assertEqual(len(group_lines([line("ONE",10,10,50,20),line("TWO",10,55,50,65)])),2)

    def test_low_confidence_retained(self):
        im=Image.new("RGB",(150,100),"white")
        regions=regions_from_lines(im,FakeEngine().recognize(im),60)
        self.assertEqual(regions[0]["text"],"HELLO\nWORLD")
        self.assertTrue(regions[0]["low_confidence"])
        self.assertTrue(regions[0]["review_required"])

    def test_bounded_background(self):
        im=Image.new("RGB",(200,200),"navy")
        d=ImageDraw.Draw(im)
        d.rectangle((60,70,140,130),fill="yellow")
        d.rectangle((80,95,120,103),fill="black")
        candidate=background_candidate(im,(80,95,121,104))
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["kind"],"caption_candidate")
        self.assertTrue(candidate["review_required"])

    def test_unbounded_background(self):
        im=Image.new("RGB",(180,120),"white")
        self.assertIsNone(background_candidate(im,(40,30,100,50)))

    def test_select(self):
        self.assertEqual(select_pages("3,1-2,2",4),[1,2,3])
        self.assertEqual(select_pages("all",2),[1,2])

    def test_invalid_selection(self):
        for spec in ["0","3-1","x","1,","5","1-10000000",""]:
            with self.subTest(spec=spec),self.assertRaises(OCRError): select_pages(spec,4)

    def test_missing_tesseract(self):
        with patch("app.services.ocr.engine.shutil.which",return_value=None), self.assertRaises(OCRError):
            TesseractEngine().recognize(Image.new("RGB",(100,100)))

    def test_tesseract_process_error(self):
        with patch("app.services.ocr.engine.shutil.which",return_value="/dummy"),patch("app.services.ocr.engine.subprocess.run") as p:
            p.return_value.returncode=1;p.return_value.stderr=b"no language"
            with self.assertRaises(OCRError): TesseractEngine().recognize(Image.new("RGB",(100,100)))

    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); src=base/"test.cbz"; out=base/"ocr"
            buf=io.BytesIO();Image.new("RGB",(160,120),"white").save(buf,"PNG")
            with zipfile.ZipFile(src,"w") as z:
                z.writestr("2.png",buf.getvalue());z.writestr("1.png",buf.getvalue())
            digest=src.read_bytes()
            report=run_ocr(src,out,"2",FakeEngine())
            self.assertEqual(report["selected_pages"],[2])
            self.assertEqual(report["pages"][0]["region_count"],1)
            self.assertEqual(report["pages"][0]["word_count"],2)
            self.assertEqual(report["pages"][0]["low_confidence_count"],1)
            doc=json.loads((out/"0002_ocr.json").read_text(encoding="utf8"))
            self.assertEqual(doc["original_path"],"2.png")
            with Image.open(out/"0002_diagnostic.png") as im: self.assertEqual(im.size,(160,120))
            self.assertEqual(src.read_bytes(),digest)
            self.assertFalse((out/"0001_ocr.json").exists())
            with self.assertRaises(OCRError): run_ocr(src,out,"2",FakeEngine())

    def test_pipeline_invalid_selection_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);src=base/"test.cbz";out=base/"ocr"
            buf=io.BytesIO();Image.new("RGB",(160,120),"white").save(buf,"PNG")
            with zipfile.ZipFile(src,"w") as z: z.writestr("1.png",buf.getvalue())
            with self.assertRaises(OCRError): run_ocr(src,out,"2",FakeEngine())
            self.assertFalse(out.exists())
            self.assertFalse(list(base.glob(".comictranslate-ocr-*")))

    def test_pipeline_engine_error_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);src=base/"test.cbz";out=base/"ocr"
            buf=io.BytesIO();Image.new("RGB",(160,120),"white").save(buf,"PNG")
            with zipfile.ZipFile(src,"w") as z: z.writestr("1.png",buf.getvalue())
            with patch.object(FakeEngine,"recognize",side_effect=OCRError("mock")),self.assertRaises(OCRError):
                run_ocr(src,out,"1",FakeEngine())
            self.assertFalse(out.exists())
            self.assertFalse(list(base.glob(".comictranslate-ocr-*")))

    @unittest.skipUnless(shutil.which("tesseract"),"Tesseract não instalado")
    def test_real_tesseract_synthetic(self):
        im=Image.new("RGB",(700,200),"white")
        d=ImageDraw.Draw(im)
        d.text((30,50),"HELLO WORLD",font=ImageFont.load_default(size=60),fill="black")
        lines=TesseractEngine(psm=6).recognize(im)
        self.assertIn("HELLO WORLD"," ".join(l.text.upper() for l in lines))

if __name__=="__main__":
    unittest.main()
