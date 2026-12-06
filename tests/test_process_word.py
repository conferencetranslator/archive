import json
import tempfile
import unittest
from pathlib import Path

from docx import Document

from scripts.process_word import (
    extract_plain_text,
    process_all,
    video_id_from_source_link,
)


class ExtractPlainTextTests(unittest.TestCase):
    def test_preserves_joiners_diacritics_and_punctuation(self):
        expected = "به\u200cمحض، آل\u200cمحمد؛ مُؤْمِنٌ!"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sermon.docx"
            document = Document()
            paragraph = document.add_paragraph()
            paragraph.add_run("به\u200cمحض، آل")
            paragraph.add_run("\u200cمحمد؛ مُؤْمِنٌ!")
            document.save(path)

            self.assertEqual(extract_plain_text(path), expected)

    def test_matches_untimed_docx_to_its_unique_source_link(self):
        items = {
            "104": {"youtube_link": "https://fb.watch/example/"},
            "105": {"youtube_link": "https://www.facebook.com/example/"},
        }

        self.assertEqual(
            video_id_from_source_link(
                "خطبه\nhttps://fb.watch/example/", items, "sermon.docx"
            ),
            "104",
        )
        self.assertIsNone(video_id_from_source_link("no link", items, "sermon.docx"))

    def test_rejects_ambiguous_source_links(self):
        items = {
            "104": {"youtube_link": "https://fb.watch/example/"},
            "105": {"youtube_link": "https://fb.watch/example/"},
        }

        with self.assertRaisesRegex(ValueError, "multiple video records"):
            video_id_from_source_link(
                "https://fb.watch/example/", items, "sermon.docx"
            )

    def test_process_all_extracts_untimed_docx_without_sync_json(self):
        source_text = "به\u200cمحضِ دیدار، آل\u200cمحمد (عليهم السلام)."
        source_link = "https://fb.watch/untimed-sermon/"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            temp_word = root / "temp_word"
            temp_word.mkdir()
            (root / "data.json").write_text(
                json.dumps(
                    [
                        {
                            "id": 104,
                            "youtube_link": source_link,
                            "telegram_link": "",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (root / "khotbeh.json").write_text("[]", encoding="utf-8")
            (root / "roya.json").write_text("[]", encoding="utf-8")

            document = Document()
            document.add_paragraph(source_text)
            document.add_paragraph(source_link)
            document.save(temp_word / "sermon.docx")

            self.assertEqual(process_all(root), [])

            output = (root / "texts" / "104.txt").read_text(encoding="utf-8")
            self.assertIn(source_text, output)
            self.assertFalse((root / "texts" / "104_sync.json").exists())
            self.assertFalse((temp_word / "sermon.docx").exists())
            item = json.loads((root / "data.json").read_text(encoding="utf-8"))[0]
            self.assertEqual(item["text_file"], "texts/104.txt")
            self.assertTrue(item["has_text"])

    def test_process_all_removes_inputs_after_validated_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            temp_word = root / "temp_word"
            temp_word.mkdir()
            (root / "data.json").write_text(
                json.dumps([{"id": 104, "youtube_link": "", "telegram_link": ""}]),
                encoding="utf-8",
            )
            (root / "khotbeh.json").write_text("[]", encoding="utf-8")
            (root / "roya.json").write_text("[]", encoding="utf-8")
            (temp_word / "info.txt").write_text("آیدی: 104\n", encoding="utf-8")

            document = Document()
            table = document.add_table(rows=2, cols=3)
            for cell, value in zip(table.rows[0].cells, ("Time", "Arabic", "Persian")):
                cell.text = value
            for cell, value in zip(
                table.rows[1].cells, ("00:00", "متن عربی", "متن فارسی")
            ):
                cell.text = value
            document.save(temp_word / "104.docx")

            self.assertEqual(len(process_all(root)), 1)

            self.assertEqual(list(temp_word.iterdir()), [])
            sync_records = json.loads(
                (root / "texts" / "104_sync.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                sync_records[0],
                {"time": "00:00", "ar": "متن عربی", "fa": "متن فارسی"},
            )

    def test_process_all_retains_inputs_when_honorific_review_is_needed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            temp_word = root / "temp_word"
            temp_word.mkdir()
            (root / "data.json").write_text(
                json.dumps([{"id": 104, "youtube_link": "", "telegram_link": ""}]),
                encoding="utf-8",
            )
            (root / "khotbeh.json").write_text("[]", encoding="utf-8")
            (root / "roya.json").write_text("[]", encoding="utf-8")
            (temp_word / "info.txt").write_text("آیدی: 104\n", encoding="utf-8")

            document = Document()
            table = document.add_table(rows=2, cols=3)
            for cell, value in zip(table.rows[0].cells, ("Time", "Arabic", "Persian")):
                cell.text = value
            for cell, value in zip(
                table.rows[1].cells, ("00:00", "متن عربی", "متن فارسی ()")
            ):
                cell.text = value
            document.save(temp_word / "104.docx")

            self.assertEqual(len(process_all(root)), 1)

            self.assertTrue((temp_word / "104.docx").exists())
            self.assertTrue((temp_word / "info.txt").exists())


if __name__ == "__main__":
    unittest.main()
