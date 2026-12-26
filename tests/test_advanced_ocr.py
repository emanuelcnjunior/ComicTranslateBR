import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw
from app.services.ocr.engine import Line,Word,OCRError
from app.services.ocr.advanced import (area, intersection, overlap, translate_line, add_missing, tiles,
    HybridTesseractEngine, decode_detections, RTDETRDetector, paddle_lines, PaddleEngine, Detection, GuidedEngine)


def line(text,box,confidence=90):
    return Line((Word(text,box,confidence),))


class AdvancedOCRTests(unittest.TestCase):
    def test_geometry(self):
        self.assertEqual(area((0,0,10,10)),100)
        self.assertEqual(intersection((0,0,10,10),(5,5,15,15)),25)
        self.assertEqual(overlap((0,0,10,10),(5,5,15,15)),.25)
        self.assertEqual(overlap((0,0,10,10),(20,20,30,30)),0)

    def test_shift(self):
        l=Line((Word("X",(1,2,5,6),70,polygon=((1,2),(5,2),(5,6),(1,6))),))
        shifted=translate_line(l,10,20,"crop")
        self.assertEqual(shifted.box,(11,22,15,26))
        self.assertEqual(shifted.words[0].polygon[0],(11,22))
        self.assertEqual(shifted.words[0].source,"crop")

    def test_no_duplicate_line(self):
        im=Image.new("RGB",(200,200),"white")
        prim=[line("HELLO",(10,10,60,20))]
        sec=[line("HELLO",(11,10,59,21))]
        self.assertEqual(add_missing(prim,sec,im,"second",False),prim)

    def test_recover_distinct_text(self):
        im=Image.new("RGB",(200,200),"white")
        prim=[line("HELLO",(10,10,60,20))]
        sec=[line("WORLD",(120,100,170,110))]
        res=add_missing(prim,sec,im,"second",False)
        self.assertEqual(len(res),2)
        self.assertEqual(res[-1].words[0].source,"second")

    def test_reject_low_confidence(self):
        im=Image.new("RGB",(200,200),"white")
        self.assertEqual(add_missing([], [line("WORLD",(10,10,60,20),40)],im,"second",False),[])

    def test_reject_short_artifact(self):
        im=Image.new("RGB",(200,200),"white")
        self.assertEqual(add_missing([], [line("X",(10,10,20,20))],im,"second",False),[])

    def test_no_background_weak_rejected(self):
        im=Image.new("RGB",(200,200),"white")
        self.assertEqual(add_missing([], [line("WORLD",(10,10,60,20))],im,"second"),[])

    def test_strong_multiline_accepted(self):
        im=Image.new("RGB",(200,200),"white")
        l1=Line((Word("HELLO",(10,10,45,20),95),Word("WORLD",(50,10,90,20),95)))
        l2=Line((Word("AGAIN",(10,23,50,33),95),Word("TODAY",(55,23,90,33),95)))
        res=add_missing([], [l1,l2],im,"second")
        self.assertEqual(len(res),2)

    def test_tiles(self):
        boxes=list(tiles((1907,2932)))
        self.assertEqual(len(boxes),6)
        self.assertEqual(boxes[0][:2],(0,0))
        self.assertEqual(boxes[-1][2:],(1907,2932))
        self.assertGreater(boxes[0][2],boxes[1][0])

    def test_hybrid_pass_provenance(self):
        image=Image.new("RGB",(200,200),"white")
        baseline=[line("HELLO",(10,10,60,20))]
        with patch("app.services.ocr.advanced.TesseractEngine.recognize",side_effect=[baseline,baseline]):
            engine=HybridTesseractEngine(tiled=False)
            out=engine.recognize(image)
        self.assertEqual(len(out),1)
        self.assertEqual(out[0].words[0].source,"psm3")
        self.assertEqual(engine.last_passes["psm11_added"],0)

    def test_decode_detections(self):
        det=decode_detections([0,1,1,2],[[-5,4,90,95],[10,10,50,60],[11,11,51,61],[0,0,10,10]],[.9,.85,.83,.1],(100,100))
        self.assertEqual(len(det),2)
        self.assertEqual(det[0].box,(0,4,90,95))
        self.assertEqual(det[1].kind,"text_bubble")
        self.assertEqual(det[1].as_dict()["confidence"],85)

    def test_detector_invalid(self):
        with self.assertRaises(OCRError): decode_detections([99],[[1,2,3,4]],[.9],(100,100))
        with self.assertRaises(OCRError): decode_detections([0],[],[.9],(100,100))
        with self.assertRaises(OCRError): decode_detections([0],[[1,2,3,4]],[float("nan")],(100,100))

    def test_detector_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(OCRError): RTDETRDetector(Path(tmp)/"missing.onnx")

    def test_paddle_result(self):
        result={"rec_texts":["HELLO WORLD"],"rec_scores":[.92],"rec_polys":[[[-1,2],[90,2],[90,20],[-1,20]]]}
        lines=paddle_lines(result,(100,100))
        self.assertEqual(lines[0].box,(0,2,90,20))
        self.assertEqual(lines[0].text,"HELLO WORLD")
        self.assertEqual(lines[0].words[0].granularity,"line")
        self.assertEqual(lines[0].words[0].confidence,92)

    def test_paddle_invalid(self):
        with self.assertRaises(OCRError): paddle_lines({"rec_texts":["A"],"rec_scores":[],"rec_polys":[]},(100,100))
        with self.assertRaises(OCRError): paddle_lines({"rec_texts":["A"],"rec_scores":[2],"rec_polys":[[(0,0)]*4]},(100,100))

    def test_paddle_missing_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(OCRError): PaddleEngine(Path(tmp)/"det",Path(tmp)/"rec")

    def test_guided_engine(self):
        im=Image.new("RGB",(200,200),"white")
        class Base:
            name="fake"
            def recognize(self,image): return [line("OLD",(10,10,30,20))]
        class Crop:
            name="fake-crop"
            def recognize(self,image): return [line("NEW TEXT",(5,5,50,15))]
        class Det:
            def detect(self,image): return [Detection("text_bubble",(80,80,150,120),.9)]
        engine=GuidedEngine(Base(),Det(),Crop())
        out=engine.recognize(im)
        self.assertEqual(len(out),2)
        self.assertEqual(out[-1].words[0].source,"detector-crop")
        self.assertEqual(engine.last_passes["crop_added"],1)
        self.assertEqual(engine.last_detections[0]["kind"],"text_bubble")


if __name__=="__main__":
    unittest.main()
