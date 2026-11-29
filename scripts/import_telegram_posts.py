#!/usr/bin/env python3
"""Import Telegram-export messages authored by existing teachers into posts.json."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


POST_FIELDS = (
    "id",
    "teacher_id",
    "speaker",
    "date",
    "macro_topic",
    "content",
    "text_file",
    "source_x",
    "source_facebook",
    "youtube_link",
    "tags",
)
ATTRIBUTION_WORDS = (
    "پاسخ",
    "نوشت",
    "فرمود",
    "میفرمای",
    "به قلم",
    "کامنت جدید",
    "از طرف",
    "نویسنده",
    "سخنرانی",
    "پیام",
)
PERSON_TITLES = (
    "دکتر",
    "دکتور",
    "شیخ",
    "سید",
    "السید",
    "استاد",
    "پروفسور",
    "خانم",
    "حاج",
)
TRAILING_HASHTAG_PUNCTUATION = ".,،؛:!?؟)]}»»"
SOCIAL_URL = re.compile(
    r"(?i)(?:https?://)?(?:www\.)?"
    r"(?:x\.com|twitter\.com|facebook\.com|fb\.com|fb\.watch)"
    r"(?:/[^\s<>()]*)?"
)
TELEGRAM_URL = re.compile(
    r"(?i)(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/[^\s<>()]+"
)
TELEGRAM_HANDLE = re.compile(r"(?<![\w])@[A-Za-z0-9_]{2,}")
CHANNEL_NAME = re.compile(r"(?i)#?وارثین[\s_\u200c]+ملکوت")
SOURCE_LABEL = re.compile(
    r"(?i)لینک[\s\u200c]*(?:پیام[\s\u200c]*)?(?:در[\s\u200c]*)?"
    r"(?:صفحه[\s\u200c]*)?(?:فیسبوک|فیس[\s\u200c]*بوک|facebook|ایکس|twitter|x)"
)


def flatten_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            part
            if isinstance(part, str)
            else part.get("text", "")
            if isinstance(part, dict) and isinstance(part.get("text"), str)
            else ""
            for part in value
        )
    return ""


def social_platform(url: str, label: str = "") -> str | None:
    host = urlsplit(url if "://" in url else f"https://{url}").hostname or ""
    host = host.casefold().removeprefix("www.")
    if host in {"x.com", "twitter.com", "t.co"} or host.endswith(
        (".x.com", ".twitter.com")
    ):
        return "source_x"
    if host in {"facebook.com", "fb.com", "fb.watch", "m.facebook.com"} or host.endswith(
        (".facebook.com", ".fb.com")
    ):
        return "source_facebook"

    normalized_label = normalize(label)
    if any(token in normalized_label for token in ("فیسبوک", "فیس بوک", "facebook")):
        return "source_facebook"
    if "ایکس" in normalized_label or "twitter" in normalized_label:
        return "source_x"
    return None


def extract_source_links(value: Any, content: str) -> dict[str, str]:
    sources: dict[str, str] = {}
    if isinstance(value, list):
        for part in value:
            if not isinstance(part, dict):
                continue
            href = part.get("href")
            label = part.get("text", "")
            if isinstance(href, str) and href.strip():
                field = social_platform(href, label if isinstance(label, str) else "")
                if field and field not in sources:
                    sources[field] = href.strip()

    for match in SOCIAL_URL.finditer(content):
        url = match.group(0).rstrip(".,،؛:!?؟)]}")
        field = social_platform(url)
        if field and field not in sources:
            sources[field] = url
    return sources


def clean_content(content: str) -> str:
    cleaned_lines = []
    for line in content.splitlines():
        if SOURCE_LABEL.search(line):
            continue
        removed_channel_text = False

        def remove_channel_text(pattern: re.Pattern[str], text: str) -> str:
            nonlocal removed_channel_text
            text, count = pattern.subn("", text)
            removed_channel_text = removed_channel_text or count > 0
            return text

        line = remove_channel_text(SOCIAL_URL, line)
        line = remove_channel_text(TELEGRAM_URL, line)
        line = remove_channel_text(TELEGRAM_HANDLE, line)
        line = remove_channel_text(CHANNEL_NAME, line)
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            continue
        if removed_channel_text and not any(character.isalnum() for character in line):
            continue
        cleaned_lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned_lines)).strip()


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = value.replace("دکتور", "دکتر").replace("دكتور", "دکتر")
    value = value.translate(
        str.maketrans(
            {
                "ي": "ی",
                "ى": "ی",
                "ك": "ک",
                "أ": "ا",
                "إ": "ا",
                "آ": "ا",
                "ٱ": "ا",
                "ة": "ه",
                "ؤ": "و",
                "ئ": "ی",
                "ء": "",
                "ـ": "",
            }
        )
    )
    normalized_words = []
    for word in re.split(r"[\W_]+", value, flags=re.UNICODE):
        normalized_word = "".join(
            character
            for character in word
            if character != "\u200c"
            and unicodedata.category(character) not in {"Mn", "Cf"}
            and character.isalnum()
        )
        if normalized_word.startswith("ال") and len(normalized_word) > 2:
            normalized_word = normalized_word[2:]
        if normalized_word:
            normalized_words.append(normalized_word)
    return "".join(normalized_words)


def hashtags(content: str) -> list[str]:
    result = []
    for raw in re.findall(r"#([^\s#]+)", content):
        tag = raw.rstrip(TRAILING_HASHTAG_PUNCTUATION)
        while tag and not (
            tag[-1].isalnum()
            or tag[-1] == "_"
            or unicodedata.category(tag[-1]) == "Mn"
        ):
            tag = tag[:-1]
        if tag:
            result.append(tag)
    return result


def alias_index(teachers: list[dict[str, Any]]) -> dict[str, list[tuple[str, str]]]:
    index: dict[str, list[tuple[str, str]]] = {}
    for teacher in teachers:
        teacher_id = teacher.get("id")
        if not isinstance(teacher_id, str) or not teacher_id:
            continue
        names = [teacher.get("name", ""), *teacher.get("aliases", [])]
        for name in names:
            normalized = normalize(name) if isinstance(name, str) else ""
            if len(normalized) >= 5:
                index.setdefault(normalized, []).append((teacher_id, name))
    return index


def match_tag(tag: str, index: dict[str, list[tuple[str, str]]]) -> set[str]:
    def normalized_words(value: str) -> set[str]:
        return {
            normalize(word)
            for word in re.split(r"[_\s]+", value)
            if len(normalize(word)) > 1
        }

    tag_words = normalized_words(tag)
    normalized_tag = normalize(tag.replace("_", " "))
    matches = set()
    for alias, entries in index.items():
        if len(normalized_tag) < max(5, int(len(alias) * 0.65)):
            continue
        alias_words = {
            normalized_word
            for _, original_alias in entries
            for normalized_word in normalized_words(original_alias)
        }
        shared_words = len(tag_words & alias_words)
        shares_name_tokens = (
            shared_words >= 3
            and shared_words / max(len(tag_words), len(alias_words)) >= 0.6
        )
        close_spelling = (
            len(normalized_tag) >= 10
            and SequenceMatcher(None, alias, normalized_tag).ratio() >= 0.9
        )
        if (
            alias in normalized_tag
            or normalized_tag in alias
            or shares_name_tokens
            or close_spelling
        ):
            matches.update(teacher_id for teacher_id, _ in entries)
    return matches


def attributed_matches(
    content: str, index: dict[str, list[tuple[str, str]]]
) -> set[str]:
    matches = set()
    lines = [line.strip() for line in content.splitlines() if line.strip()][:20]
    for line in lines:
        normalized_line = normalize(line)
        for alias, entries in index.items():
            if alias not in normalized_line:
                continue
            has_attribution = any(
                normalize(word) in normalized_line for word in ATTRIBUTION_WORDS
            )
            starts_with_name = normalized_line.startswith(alias)
            short_name_line = len(normalized_line) <= len(alias) + 18
            if has_attribution or (starts_with_name and short_name_line):
                matches.update(teacher_id for teacher_id, _ in entries)
    return matches


def looks_like_person_tag(tag: str) -> bool:
    normalized_tag = normalize(tag.replace("_", " "))
    return any(normalized_tag.startswith(normalize(title)) for title in PERSON_TITLES)


def topic_map(posts: list[dict[str, Any]]) -> dict[str, str]:
    topics = {}
    for post in posts:
        topic = post.get("macro_topic")
        if isinstance(topic, str) and topic.strip():
            topics[normalize(topic)] = topic
    return topics


def resolve_author(
    content: str,
    tag_list: list[str],
    index: dict[str, list[tuple[str, str]]],
) -> tuple[str | None, str | None]:
    if tag_list and looks_like_person_tag(tag_list[0]):
        first_matches = match_tag(tag_list[0], index)
        if not first_matches:
            return None, tag_list[0].replace("_", " ")
        if len(first_matches) == 1:
            return next(iter(first_matches)), None
        return None, None

    for tag in tag_list[:8]:
        matches = match_tag(tag, index)
        if len(matches) == 1:
            return next(iter(matches)), None
        if len(matches) > 1:
            return None, None

    matches = attributed_matches(content, index)
    if len(matches) == 1:
        return next(iter(matches)), None
    return None, None


def build_post(
    message: dict[str, Any],
    content: str,
    source_links: dict[str, str],
    teacher: dict[str, Any],
    tag_list: list[str],
    topics: dict[str, str],
    teacher_index: dict[str, list[tuple[str, str]]],
) -> dict[str, Any]:
    try:
        posted_at = datetime.fromisoformat(message["date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"message {message.get('id')}: invalid date") from exc

    macro_topic = ""
    for tag in tag_list:
        macro_topic = topics.get(normalize(tag.replace("_", " ")), "")
        if macro_topic:
            break

    author_tags = {
        tag
        for tag in tag_list
        if match_tag(tag, teacher_index) == {teacher["id"]}
    }
    clean_tags = []
    seen_tags = set()
    for tag in tag_list:
        label = tag.replace("_", " ").strip()
        if tag in author_tags or normalize(label) == normalize(macro_topic):
            continue
        normalized_label = normalize(label)
        if normalized_label and normalized_label not in seen_tags:
            clean_tags.append(label)
            seen_tags.add(normalized_label)

    post = {
        "id": message["id"],
        "teacher_id": teacher["id"],
        "speaker": teacher["name"],
        "date": posted_at.strftime("%Y/%m/%d"),
        "macro_topic": macro_topic,
        "content": content,
        "text_file": "",
        "source_x": source_links.get("source_x", ""),
        "source_facebook": source_links.get("source_facebook", ""),
        "youtube_link": "",
        "tags": clean_tags,
    }
    if tuple(post) != POST_FIELDS:
        raise ValueError(f"message {message.get('id')}: generated post schema mismatch")
    return post


def write_json(path: Path, value: Any) -> None:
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


def import_posts(root: Path, export_path: Path, dry_run: bool) -> int:
    messages = json.loads(export_path.read_text(encoding="utf-8"))["messages"]
    posts_path = root / "posts.json"
    teachers_path = root / "teachers.json"
    posts = json.loads(posts_path.read_text(encoding="utf-8"))
    teachers = json.loads(teachers_path.read_text(encoding="utf-8"))
    if not isinstance(messages, list) or not isinstance(posts, list) or not isinstance(teachers, list):
        raise ValueError("messages, posts.json, and teachers.json must be JSON arrays")

    posts_by_id: dict[str, dict[str, Any]] = {}
    for post in posts:
        if not isinstance(post, dict) or "id" not in post:
            raise ValueError("posts.json contains a record without an id")
        post_id = str(post["id"])
        if post_id in posts_by_id:
            raise ValueError(f"posts.json contains duplicate id {post_id}")
        posts_by_id[post_id] = post

    teachers_by_id = {}
    for teacher in teachers:
        if not isinstance(teacher, dict) or not isinstance(teacher.get("id"), str):
            raise ValueError("teachers.json contains a profile without a string id")
        if teacher["id"] in teachers_by_id:
            raise ValueError(f"teachers.json contains duplicate id {teacher['id']}")
        teachers_by_id[teacher["id"]] = teacher

    index = alias_index(teachers)
    topics = topic_map(posts)
    added: list[dict[str, Any]] = []
    unknown_people: dict[str, Counter[str]] = defaultdict(Counter)
    skipped_existing = skipped_empty = skipped_other = skipped_ambiguous = 0
    refreshed_existing = 0

    messages_by_id = {
        str(message["id"]): message
        for message in messages
        if isinstance(message, dict)
        and message.get("type") == "message"
        and "id" in message
    }

    cleaned_existing = 0
    for post in posts:
        original_content = post.get("content", "")
        if not isinstance(original_content, str):
            continue
        cleaned_content = clean_content(original_content)
        if cleaned_content != original_content:
            cleaned_existing += 1
        post["content"] = cleaned_content

        message = messages_by_id.get(str(post["id"]))
        if message is None or not isinstance(message.get("date"), str):
            continue
        try:
            message_date = datetime.fromisoformat(message["date"]).strftime("%Y/%m/%d")
        except ValueError:
            continue
        if post.get("date") != message_date:
            continue

        raw_text = message.get("text")
        source_text = flatten_text(raw_text)
        if not source_text.strip():
            continue
        source_links = extract_source_links(raw_text, source_text)
        post["content"] = clean_content(source_text)
        refreshed_existing += 1
        if source_links:
            for field, url in source_links.items():
                post[field] = url

    for message in messages:
        if not isinstance(message, dict) or message.get("type") != "message":
            continue
        content = flatten_text(message.get("text")).strip()
        if not content:
            skipped_empty += 1
            continue
        if "id" not in message:
            raise ValueError("text message in Telegram export has no id")
        message_id = str(message["id"])
        if message_id in posts_by_id:
            skipped_existing += 1
            continue

        source_links = extract_source_links(message.get("text"), content)
        tag_list = hashtags(content)
        teacher_id, unknown_person = resolve_author(content, tag_list, index)
        if unknown_person:
            unknown_people[normalize(unknown_person)][unknown_person] += 1
            continue
        if not teacher_id:
            if attributed_matches(content, index):
                skipped_ambiguous += 1
            else:
                skipped_other += 1
            continue

        teacher = teachers_by_id[teacher_id]
        added.append(
            build_post(
                message,
                clean_content(content),
                source_links,
                teacher,
                tag_list,
                topics,
                index,
            )
        )

    combined = posts + added
    combined.sort(key=lambda post: int(post["id"]))
    combined_ids = [str(post["id"]) for post in combined]
    if len(combined_ids) != len(set(combined_ids)):
        raise ValueError("duplicate post ids found after import")
    for post in combined:
        if not isinstance(post.get("content"), str):
            raise ValueError(f"post {post['id']}: content must be a string")
        if clean_content(post["content"]) != post["content"]:
            raise ValueError(f"post {post['id']}: channel cleanup validation failed")
        if any(
            not isinstance(post.get(field, ""), str)
            for field in ("source_x", "source_facebook")
        ):
            raise ValueError(f"post {post['id']}: source links must be strings")
    for post in added:
        if set(post) != set(POST_FIELDS):
            raise ValueError(f"post {post['id']}: output fields do not match schema")
        if post["teacher_id"] not in teachers_by_id:
            raise ValueError(f"post {post['id']}: teacher profile is missing")
        if not post["content"].strip():
            raise ValueError(f"post {post['id']}: content is empty")

    if not dry_run:
        write_json(posts_path, combined)
        saved = json.loads(posts_path.read_text(encoding="utf-8"))
        if len(saved) != len(combined):
            raise ValueError("posts.json validation failed after writing")
        if len({str(post["id"]) for post in saved}) != len(saved):
            raise ValueError("posts.json contains duplicate ids after writing")
        for post in saved:
            if not isinstance(post.get("content"), str) or clean_content(
                post["content"]
            ) != post["content"]:
                raise ValueError(f"posts.json contains unclean content in post {post['id']}")

    print(f"{'Would import' if dry_run else 'Imported'} {len(added)} posts.")
    print(
        "Skipped: "
        f"{skipped_existing} existing IDs, {skipped_empty} empty-text messages, "
        f"{skipped_ambiguous} ambiguous author matches, {skipped_other} additional "
        "unclassified messages without a teacher match."
    )
    print(
        f"Cleaned content in {cleaned_existing} existing posts; "
        f"refreshed source links/content in {refreshed_existing} matching imported posts."
    )
    print("People without a teacher profile (identified by their leading name hashtag):")
    if unknown_people:
        people = sorted(
            unknown_people.values(),
            key=lambda variants: (-sum(variants.values()), variants.most_common(1)[0][0]),
        )
        for variants in people:
            name, _ = variants.most_common(1)[0]
            print(f"- {name}: {sum(variants.values())} posts")
    else:
        print("- None")
    return len(added)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("temp_word/result.json"),
        help="Telegram JSON export (default: temp_word/result.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and report without modifying posts.json",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    export_path = args.input if args.input.is_absolute() else root / args.input
    try:
        import_posts(root, export_path, args.dry_run)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
