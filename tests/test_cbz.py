import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image
from app.services.extraction.cbz import ArchiveError, Limits, process


def png(color="white"):
    out = io.BytesIO()
    Image.new("RGB", (16, 12), color).save(out, "PNG")
    return out.getvalue()


class CBZTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "test.cbz"
        self.output = self.root / "output"

    def tearDown(self):
        self.temp.cleanup()

    def archive(self, entries, compression=zipfile.ZIP_DEFLATED):
        with zipfile.ZipFile(self.source, "w", compression=compression) as z:
            for name, data in entries:
                z.writestr(name, data)

    def rejected(self, entries=None, limits=Limits()):
        if entries is not None:
            self.archive(entries)
        with self.assertRaises(ArchiveError):
            process(self.source, self.output, limits)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".comictranslate-*")))

    def test_natural_sort_and_duplicates(self):
        a, b = png(), png("black")
        self.archive([("book/10.png", a), ("book/2.png", b), ("book/1.png", a)])
        m = process(self.source, self.output)
        self.assertEqual([p["original_path"] for p in m["pages"]], ["book/1.png", "book/2.png", "book/10.png"])
        self.assertEqual(m["duplicate_count"], 1)
        self.assertEqual(m["pages"][2]["duplicate_of"], 1)
        self.assertEqual((self.output / "pages/0003.png").read_bytes(), a)
        self.assertEqual(m["pages"][0]["sha256"], hashlib.sha256(a).hexdigest())
        self.assertEqual(m["pages"][0]["width"], 16)
        self.assertEqual(m["pages"][0]["height"], 12)
        self.assertEqual(json.loads((self.output / "manifest.json").read_text(encoding="utf8")), m)

    def test_metadata_bytes_preserved(self):
        xml = b'<ComicInfo><Title>Demo</Title></ComicInfo>'
        self.archive([("nested/ComicInfo.xml", xml), ("nested/01.png", png()), ("readme.txt", b"ignored")])
        m = process(self.source, self.output)
        self.assertEqual((self.output / "ComicInfo.xml").read_bytes(), xml)
        self.assertEqual(m["ignored"][0]["original_path"], "readme.txt")
        self.assertFalse((self.output / "readme.txt").exists())

    def test_inspect_no_output(self):
        self.archive([("1.png", png())])
        self.assertEqual(process(self.source)["page_count"], 1)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_source_unmodified(self):
        self.archive([("1.png", png())])
        before = self.source.read_bytes()
        process(self.source, self.output)
        self.assertEqual(self.source.read_bytes(), before)

    def test_corrupt_zip(self):
        self.source.write_bytes(b"not zip")
        self.rejected()

    def test_corrupt_image(self):
        self.rejected([("1.png", png()), ("2.png", b"not png")])

    def test_wrong_format(self):
        self.rejected([("1.jpg", png())])

    def test_traversal(self):
        self.rejected([("../evil.png", png())])

    def test_absolute(self):
        self.rejected([("/evil.png", png())])

    def test_windows_traversal(self):
        self.rejected([("dir\\..\\evil.png", png())])

    def test_windows_drive(self):
        self.rejected([("C:/evil.png", png())])

    def test_windows_device(self):
        self.rejected([("CON.png", png())])

    def test_case_collision(self):
        self.rejected([("A.png", png()), ("a.png", png())])

    def test_unicode_collision(self):
        self.rejected([("é.png", png()), ("e\u0301.png", png())])

    def test_implicit_dir_case_collision(self):
        self.rejected([("Book/1.png", png()), ("book/2.png", png())])

    def test_file_dir_collision(self):
        self.rejected([("dir", b"x"), ("dir/1.png", png())])

    def test_symlink(self):
        info = zipfile.ZipInfo("link.png")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.rejected([(info, b"/etc/passwd"), ("1.png", png())])

    def test_member_limit(self):
        self.rejected([("1.png", png()), ("extra", b"x"*500)], Limits(max_member_bytes=200))

    def test_total_limit(self):
        data = png()
        self.rejected([("1.png", data), ("2.png", data)], Limits(max_total_bytes=len(data)+1))

    def test_member_count(self):
        self.rejected([("1.png", png()), ("2.png", png())], Limits(max_members=1))

    def test_compression_ratio(self):
        self.rejected([("1.png", png()), ("bomb.txt", b"x"*10000)], Limits(max_ratio=20))

    def test_pixel_limit(self):
        self.rejected([("1.png", png())], Limits(max_pixels=100))

    def test_archive_limit(self):
        self.rejected([("1.png", png())], Limits(max_archive_bytes=10))

    def test_central_directory_limit(self):
        self.rejected([("1.png", png())], Limits(max_directory_bytes=10))

    def test_invalid_limit(self):
        with self.assertRaises(ArchiveError):
            Limits(max_pixels=0)

    def test_multiple_metadata(self):
        self.rejected([("1.png", png()), ("a/ComicInfo.xml", b"a"), ("b/ComicInfo.xml", b"b")])

    def test_no_images(self):
        self.rejected([("readme.txt", b"nothing")])

    def test_destination_exists(self):
        self.archive([("1.png", png())])
        self.output.mkdir()
        sentinel = self.output / "sentinel"
        sentinel.write_bytes(b"keep")
        with self.assertRaises(ArchiveError):
            process(self.source, self.output)
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_crc_failure_ignored(self):
        self.archive([("1.png", png()), ("evil.txt", b"unique-sentinel-data")], zipfile.ZIP_STORED)
        self.source.write_bytes(self.source.read_bytes().replace(b"unique-sentinel-data", b"unique-sentinel-datX"))
        self.rejected()

    def test_cli_valid(self):
        self.archive([("1.png", png())])
        p = subprocess.run([sys.executable, "-m", "app", "extract", str(self.source), "--output", str(self.output)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["page_count"], 1)

    def test_cli_invalid(self):
        self.source.write_bytes(b"not zip")
        p = subprocess.run([sys.executable, "-m", "app", "inspect", str(self.source)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("Erro:", p.stderr)


if __name__ == "__main__":
    unittest.main()
