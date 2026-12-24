"""Tests for fileanalyze.py, agent.read_file on archives/docs/db/binary, and workspace.ws_file_analyze."""
import base64
import io
import os
import sqlite3
import sys
import tarfile
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import fileanalyze
import workspace


def _zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


class FileAnalyzeTests(unittest.TestCase):
    def test_zip_archive(self):
        raw = _zip_bytes({"hello.txt": "world\n", "sub/data.json": '{"a": 1}'})
        text, kind = fileanalyze.analyze_bytes(raw, "bundle.zip")
        self.assertEqual(kind, "zip")
        self.assertIn("hello.txt", text)
        self.assertIn("world", text)

    def test_tar_gz_archive(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            payload = b"readme content"
            info = tarfile.TarInfo("README.md")
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
        text, kind = fileanalyze.analyze_bytes(buf.getvalue(), "archive.tar.gz")
        self.assertEqual(kind, "tar")
        self.assertIn("README.md", text)
        self.assertIn("readme content", text)

    def test_docx_xlsx_pptx(self):
        docx = _zip_bytes({
            "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello Docx</w:t></w:r></w:p></w:body></w:document>',
        })
        t, k = fileanalyze.analyze_bytes(docx, "report.docx")
        self.assertEqual(k, "docx")
        self.assertIn("Hello Docx", t)

        xlsx = _zip_bytes({
            "xl/sharedStrings.xml": '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>Name</t></si><si><t>Score</t></si></sst>',
            "xl/worksheets/sheet1.xml": '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row><row><c t="inlineStr"><is><t>Alice</t></is></c><c><v>99</v></c></row></sheetData></worksheet>',
        })
        t, k = fileanalyze.analyze_bytes(xlsx, "grades.xlsx")
        self.assertEqual(k, "xlsx")
        self.assertIn("Name | Score", t)
        self.assertIn("Alice | 99", t)

        pptx = _zip_bytes({
            "ppt/slides/slide1.xml": '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Slide One Title</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>',
        })
        t, k = fileanalyze.analyze_bytes(pptx, "deck.pptx")
        self.assertEqual(k, "pptx")
        self.assertIn("Slide One Title", t)

    def test_sqlite_and_binary_and_agent_read(self):
        with tempfile.TemporaryDirectory() as d:
            dbp = os.path.join(d, "test.db")
            conn = sqlite3.connect(dbp)
            conn.execute("CREATE TABLE users (id INT, name TEXT)")
            conn.execute("INSERT INTO users VALUES (1, 'nithin')")
            conn.commit()
            conn.close()

            res = agent.read_file("test.db", root=d)
            self.assertEqual(res["kind"], "sqlite")
            self.assertIn("users (1 rows)", res["text"])
            self.assertIn("nithin", res["text"])

            binp = os.path.join(d, "blob.bin")
            with open(binp, "wb") as f:
                f.write(b"\x7fELF\x00\x01\x02\x03secret_string_here\x00")
            res2 = agent.read_file("blob.bin", root=d)
            self.assertEqual(res2["kind"], "binary")
            self.assertIn("secret_string_here", res2["text"])

            ws_res = workspace.file_analyze({
                "name": "bundle.zip",
                "data": base64.b64encode(_zip_bytes({"a.txt": "inside zip"})).decode(),
            })
            self.assertTrue(ws_res["ok"])
            self.assertEqual(ws_res["kind"], "zip")
            self.assertIn("inside zip", ws_res["text"])

    def test_classify_question(self):
        self.assertEqual(agent.classify_question([{"role": "user", "content": "hi"}]), "quick")
        self.assertEqual(agent.classify_question([{"role": "user", "content": "what is my battery?"}]), "quick")
        self.assertEqual(agent.classify_question([{"role": "user", "content": "explain how TLS handshakes work"}]), "big")
        self.assertEqual(agent.classify_question([{"role": "user", "content": "analyze this zip and debug the error"}]), "big")
        self.assertEqual(agent.classify_question([{"role": "user", "content": "short"}], mode="plan"), "big")


if __name__ == "__main__":
    unittest.main()
