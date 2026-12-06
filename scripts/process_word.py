#!/usr/bin/env python3
"""Convert temp_word/*.docx transcript tables into synchronized JSON files."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any


DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
EMPTY_PARENS = re.compile(r"\(\s*\)")
TIMESTAMP = re.compile(r"(\d{1,2}):([0-5]\d)")
INFO_ID = re.compile(r"(?m)^آیدی\s*[:：]?\s*(\d+)\b")
INFO_SPEAKER = re.compile(r"(?m)^🎙\s*ارائه‌دهنده:\s*(.+?)\s*$")
DREAM_TITLE = re.compile(
    r"^گواهی(?=$|[\s\u200c،؛:!?().,\[\]{}\-–—»\"'”’])"
)
INFO_DREAM_TOPIC = re.compile(r"رویای\s*صادقه|رؤیای\s*صادقه")
VIDEO_FILES = ("data.json", "khotbeh.json", "roya.json")


def parse_timestamp(value: str, file_name: str, row_number: int) -> str:
    value = value.translate(DIGIT_TRANSLATION)
    value = re.sub(r"[\u200e\u200f\u202a-\u202e]", "", value).strip()
    match = TIMESTAMP.fullmatch(value)
    if not match:
        raise ValueError(
            f"{file_name}: invalid timestamp in data row {row_number}: {value!r}"
        )
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def has_transcript_table(path: Path) -> bool:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "python-docx is required; install it with: python -m pip install python-docx"
        ) from exc

    return bool(Document(path).tables)


def extract_plain_text(path: Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "python-docx is required; install it with: python -m pip install python-docx"
        ) from exc

    document = Document(path)
    return "\n\n".join(
        paragraph.text.rstrip()
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    )


def video_id_from_source_link(
    text: str, items_by_id: dict[str, dict[str, Any]], file_name: str
) -> str | None:
    matches = {
        item_id
        for item_id, item in items_by_id.items()
        if item.get("youtube_link") and item["youtube_link"] in text
    }
    if len(matches) > 1:
        raise ValueError(
            f"{file_name}: source link matches multiple video records: "
            f"{', '.join(sorted(matches))}"
        )
    return next(iter(matches), None)


def find_transcript_table(
    document: Any, file_name: str
) -> tuple[Any, tuple[int, int, int]]:
    candidates = []
    for table in document.tables:
        if len(table.columns) != 3 or not table.rows:
            continue
        headers = [cell.text.strip().casefold() for cell in table.rows[0].cells]
        time_columns = [
            index
            for index, header in enumerate(headers)
            if "زمان" in header or "time" in header
        ]
        arabic_columns = [
            index
            for index, header in enumerate(headers)
            if any(token in header for token in ("عربی", "عربي", "arabic"))
        ]
        persian_columns = [
            index
            for index, header in enumerate(headers)
            if any(token in header for token in ("ترجمه", "فارسی", "persian"))
        ]
        if (
            len(time_columns) == len(arabic_columns) == len(persian_columns) == 1
            and len({time_columns[0], arabic_columns[0], persian_columns[0]}) == 3
        ):
            candidates.append(
                (
                    table,
                    (time_columns[0], arabic_columns[0], persian_columns[0]),
                )
            )

    if len(candidates) != 1:
        raise ValueError(
            f"{file_name}: expected exactly one 3-column transcript table, "
            f"found {len(candidates)}"
        )
    return candidates[0]


def read_transcript(path: Path, file_id: str) -> tuple[str, list[dict[str, str]]]:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "python-docx is required; install it with: python -m pip install python-docx"
        ) from exc

    document = Document(path)
    table, (time_column, arabic_column, persian_column) = find_transcript_table(
        document, path.name
    )
    source_rows = [
        row.cells
        for row in table.rows[1:]
        if any(cell.text.strip() for cell in row.cells)
    ]
    if not source_rows:
        raise ValueError(f"{path.name}: transcript table has no data rows")

    records = []
    previous_time = "00:00"
    for row_number, cells in enumerate(source_rows, start=1):
        if len(cells) != 3:
            raise ValueError(
                f"{path.name}: data row {row_number} does not contain 3 cells"
            )
        recorded_time = cells[time_column].text.strip()
        arabic = cells[arabic_column].text.strip()
        persian = cells[persian_column].text.strip()
        records.append({"time": previous_time, "ar": arabic, "fa": persian})
        if not recorded_time and row_number == len(source_rows):
            continue
        previous_time = parse_timestamp(recorded_time, path.name, row_number)
    return file_id, records


def insert_metadata(
    item: dict[str, Any], key: str, value: str, after_key: str
) -> None:
    if key in item:
        item[key] = value
        return
    ordered_item = {}
    inserted = False
    for existing_key, existing_value in item.items():
        ordered_item[existing_key] = existing_value
        if existing_key == after_key:
            ordered_item[key] = value
            inserted = True
    if not inserted:
        ordered_item[key] = value
    item.clear()
    item.update(ordered_item)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as temporary:
        temporary.write(content)
        temporary_path = Path(temporary.name)
    try:
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def is_friday_sermon_item(item: dict[str, Any]) -> bool:
    if item.get("teacher_id") == "friday_sermons":
        return True
    tags = item.get("tags")
    if isinstance(tags, list) and any(
        normalize_text(str(tag).replace("_", " ")) == "خطبه جمعه"
        for tag in tags
    ):
        return True
    title = normalize_text(str(item.get("title") or ""))
    if "خطبه" in title and "جمعه" in title:
        return True
    macro_topic = normalize_text(str(item.get("macro_topic") or ""))
    return "خطبه" in macro_topic and "جمعه" in macro_topic


def normalize_text(value: str) -> str:
    value = (
        value.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("ة", "ه")
        .replace("ۀ", "ه")
        .replace("\u200c", " ")
        .lower()
    )
    return re.sub(r"\s+", " ", value).strip()


def is_dream_video(item: dict[str, Any]) -> bool:
    title = unicodedata.normalize("NFD", str(item.get("title") or ""))
    title = re.sub(r"[\u064b-\u065f\u0670\u06d6-\u06ed]", "", title)
    title = re.sub(r"^[\s«»\"'“”‘’‹›「」『』]+", "", title).strip()
    return DREAM_TITLE.match(title) is not None


def read_info_entries(root: Path) -> dict[str, dict[str, str]]:
    info_path = root / "temp_word" / "info.txt"
    if not info_path.is_file():
        return {}
    content = info_path.read_text(encoding="utf-8")
    matches = list(INFO_ID.finditer(content))
    entries = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
        block = content[match.end():end]
        item_id = match.group(1)
        if item_id in entries:
            raise ValueError(f"info.txt contains duplicate id {item_id}")
        file_match = re.search(r"فایل\s*[:：]\s*([^\s|]+)", block)
        topic_match = re.search(r"موضوع\s*[:：]\s*([^|\r\n]+)", block)
        speaker_match = INFO_SPEAKER.search(block)
        entry = {}
        if file_match:
            file_name = file_match.group(1).strip()
            if file_name not in VIDEO_FILES:
                raise ValueError(
                    f"info.txt id {item_id} names unsupported video file {file_name!r}"
                )
            entry["file"] = file_name
        if topic_match:
            entry["topic"] = topic_match.group(1).strip()
        if speaker_match:
            entry["speaker"] = speaker_match.group(1).strip()
        entries[item_id] = entry
    return entries


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFD", value)
    value = re.sub(r"[\u064b-\u065f\u0670\u06d6-\u06ed]", "", value)
    value = value.translate(
        str.maketrans(
            {
                "ي": "ی",
                "ك": "ک",
                "أ": "ا",
                "إ": "ا",
                "آ": "ا",
                "ٱ": "ا",
                "ة": "ه",
                "ـ": "",
            }
        )
    )
    return "".join(character for character in value.casefold() if character.isalnum())


def transcript_id_for(path: Path, entries: dict[str, dict[str, str]]) -> str:
    if path.stem.isdigit():
        return path.stem
    file_name = normalize_name(path.stem)
    matches = []
    for item_id, entry in entries.items():
        speaker = entry.get("speaker", "")
        speaker_names = [speaker]
        for prefix in ("استاد", "سید", "شیخ", "دکتر"):
            normalized = normalize_name(speaker)
            normalized_prefix = normalize_name(prefix)
            if normalized.startswith(normalized_prefix):
                speaker_names.append(speaker[len(prefix):].strip())
        if any(
            (normalized := normalize_name(name))
            and (normalized in file_name or file_name in normalized)
            for name in speaker_names
        ):
            matches.append(item_id)
    if len(matches) != 1:
        raise ValueError(
            f"{path.name}: could not uniquely match DOCX filename to a speaker in info.txt"
        )
    return matches[0]


def video_file_for(item: dict[str, Any]) -> str:
    if is_friday_sermon_item(item):
        return "khotbeh.json"
    if is_dream_video(item):
        return "roya.json"
    return "data.json"


def read_video_files(root: Path) -> dict[str, dict[str, Any]]:
    items_by_id = {}
    for file_name in VIDEO_FILES:
        path = root / file_name
        videos = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(videos, list):
            raise ValueError(f"{file_name} must contain a JSON array")
        for item in videos:
            if not isinstance(item, dict) or "id" not in item:
                raise ValueError(f"{file_name} contains a video without an id")
            item_id = str(item["id"])
            if item_id in items_by_id:
                raise ValueError(
                    f"duplicate video id {item_id} across {', '.join(VIDEO_FILES)}"
                )
            items_by_id[item_id] = item
    return items_by_id


def validate_outputs(
    root: Path, transcripts: list[tuple[str, list[dict[str, str]]]]
) -> bool:
    items_by_id = read_video_files(root)
    for file_id, records in transcripts:
        item = items_by_id.get(file_id)
        if item is None:
            raise ValueError(f"no video record found for generated transcript {file_id}")
        if item.get("sync_file") != f"texts/{file_id}_sync.json":
            raise ValueError(f"video {file_id} has an unexpected sync_file")
        if item.get("pdf_url") != f"pdfs/{file_id}.pdf":
            raise ValueError(f"video {file_id} has an unexpected pdf_url")

        sync_path = root / "texts" / f"{file_id}_sync.json"
        generated_records = json.loads(sync_path.read_text(encoding="utf-8"))
        if generated_records != records:
            raise ValueError(f"generated transcript {file_id} does not match its output")
        for row_number, record in enumerate(generated_records, start=1):
            if (
                not isinstance(record, dict)
                or not {"time", "ar", "fa"} <= record.keys()
                or not all(isinstance(record[key], str) for key in ("time", "ar", "fa"))
            ):
                raise ValueError(
                    f"{sync_path.name}: invalid transcript record in row {row_number}"
                )
            if not re.fullmatch(r"\d{2}:[0-5]\d", record["time"]):
                raise ValueError(
                    f"{sync_path.name}: invalid timestamp in row {row_number}"
                )

    return not any(
        EMPTY_PARENS.search(record["fa"])
        for _, records in transcripts
        for record in records
    )


def process_all(root: Path) -> list[tuple[str, list[dict[str, str]]]]:
    temp_dir = root / "temp_word"
    if not temp_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {temp_dir}")
    items_by_id = read_video_files(root)
    source_files_by_id = {}
    for file_name in VIDEO_FILES:
        videos = json.loads((root / file_name).read_text(encoding="utf-8"))
        for item in videos:
            source_files_by_id[str(item["id"])] = file_name
    paths = sorted(temp_dir.glob("*.docx"), key=lambda path: path.name)
    if not paths:
        print("No .docx files found in temp_word/.")
        return []

    info_entries = read_info_entries(root)
    transcripts = []
    plain_texts = []
    processed_paths = []
    changed_files = set()
    for path in paths:
        if not has_transcript_table(path):
            text = extract_plain_text(path)
            file_id = video_id_from_source_link(text, items_by_id, path.name)
            if file_id is None:
                print(
                    f"Skipping {path.name}: no transcript table or matching video "
                    "source link; no output generated."
                )
                continue
            plain_texts.append((file_id, text, path.name))
            processed_paths.append(path)
            continue
        file_id = transcript_id_for(path, info_entries)
        transcripts.append(read_transcript(path, file_id))
        processed_paths.append(path)

    for file_id, _ in transcripts:
        if file_id not in items_by_id:
            raise ValueError(
                f"no video record found across {', '.join(VIDEO_FILES)} "
                f"for id {file_id}"
            )

    for file_id, text, file_name in plain_texts:
        output_path = root / "texts" / f"{file_id}.txt"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text + "\n", encoding="utf-8")
        item = items_by_id[file_id]
        item["has_text"] = True
        insert_metadata(item, "text_file", f"texts/{file_id}.txt", "pdf_url")
        changed_files.add(source_files_by_id[file_id])
        print(
            f"Extracted {file_name} to {output_path.relative_to(root)} "
            "without changing paragraph text."
        )

    routed_videos = {file_name: [] for file_name in VIDEO_FILES}
    for item in sorted(items_by_id.values(), key=lambda video: int(video["id"])):
        item_id = str(item["id"])
        info_entry = info_entries.get(item_id, {})
        info_file = info_entry.get("file")
        info_topic = info_entry.get("topic", "")
        if info_file:
            destination = info_file
        elif item_id in info_entries:
            destination = (
                "roya.json"
                if INFO_DREAM_TOPIC.search(info_topic)
                else video_file_for(item)
            )
        else:
            destination = source_files_by_id[item_id]
        routed_videos[destination].append(item)
        source_file = source_files_by_id[str(item["id"])]
        if source_file != destination:
            changed_files.update((source_file, destination))
    for file_id, records in transcripts:
        write_json(root / "texts" / f"{file_id}_sync.json", records)
        item = items_by_id[file_id]
        insert_metadata(item, "pdf_url", f"pdfs/{file_id}.pdf", "telegram_link")
        insert_metadata(item, "sync_file", f"texts/{file_id}_sync.json", "youtube_link")
        changed_files.add(source_files_by_id[file_id])
    for file_name, videos in routed_videos.items():
        if file_name in changed_files:
            write_json(root / file_name, videos)

    can_clean = validate_outputs(root, transcripts)
    if can_clean:
        for path in processed_paths:
            path.unlink()
        if len(processed_paths) == len(paths):
            info_path = temp_dir / "info.txt"
            info_path.unlink(missing_ok=True)
    elif transcripts:
        print(
            "Keeping temp_word inputs until reported empty parentheses are resolved."
        )
    return transcripts


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    try:
        transcripts = process_all(root)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if transcripts:
        print("Rows below are 1-based transcript data rows (excluding the header):")
        found_empty_parentheses = False
        for file_id, records in transcripts:
            rows = [
                str(row_number)
                for row_number, record in enumerate(records, start=1)
                if EMPTY_PARENS.search(record["fa"])
            ]
            if rows:
                found_empty_parentheses = True
                print(f"{file_id}: {', '.join(rows)}")
        if not found_empty_parentheses:
            print("No empty parentheses found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
