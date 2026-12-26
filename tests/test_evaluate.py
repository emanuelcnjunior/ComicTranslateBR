import json
import tempfile
import unittest
from pathlib import Path
from app.services.ocr.evaluate import normalize,edit_distance,evaluate
from app.services.ocr.engine import OCRError

class EvaluateTests(unittest.TestCase):
    def test_distance(self):
        self.assertEqual(edit_distance("kitten","sitting"),3)
        self.assertEqual(edit_distance("","abc"),3)
        self.assertEqual(normalize("HELLO, world!"),"hello world")

    def test_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"report.json").write_text(json.dumps({"engine":"fake","selected_pages":[1],"source":{"sha256":"abc"}}))
            (root/"0001_ocr.json").write_text(json.dumps({"index":1,"width":100,"height":100,"regions":[{"lines":[{"box":[1,1,50,20],"words":[{"text":"HELLO","box":[1,1,35,20],"confidence":95},{"text":"noise","box":[75,75,95,90],"confidence":95}]}]}]}))
            ref=root/"ref.json"
            ref.write_text(json.dumps({"source_sha256":"abc","pages":[{"index":1,"regions":[{"box":[0,0,50,30],"text":"HELLO!"},{"box":[50,0,100,30],"text":"WORLD"}]}]}))
            m=evaluate(root,ref)
            self.assertEqual(m["covered_regions"],1)
            self.assertEqual(m["coverage"],.5)
            self.assertEqual(m["cer"],.5)
            self.assertEqual(m["unassigned_tokens"],1)
            with self.assertRaises(OCRError): evaluate(root,ref,101)

    def test_mismatched_source(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"report.json").write_text(json.dumps({"source":{"sha256":"abc"}}))
            ref=root/"ref.json";ref.write_text(json.dumps({"source_sha256":"wrong","pages":[]}))
            with self.assertRaises(OCRError): evaluate(root,ref)

if __name__=="__main__":
    unittest.main()
