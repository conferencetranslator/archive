# Teacher and author name matching

When matching teacher or author names in `data.json`, `khotbeh.json`,
`roya.json`, `posts.json`,
`teachers.json`, or Telegram exports, compare normalized forms while preserving
the original display spelling in stored records:

- Ignore the Arabic definite article `ال` at the beginning of each word, so
  forms such as `المنصوری` / `منصوری`, `الجبر` / `جبر`, and `السرای` / `سرای`
  identify the same person.
- Normalize Arabic and Persian letter variants: `ي` / `ی`, `ك` / `ک`, and
  `أ` / `إ` / `آ` / `ا` should compare equally.
- Remove Arabic diacritics (harakat) before comparison.

# Importing and cleaning Telegram posts

When importing messages from `temp_word/result.json` into `posts.json`:

- Extract Facebook and X source URLs from Telegram `text_link` entities and
  direct `x.com`, `twitter.com`, `facebook.com`, and `fb.com` links. Store them
  in the existing `source_x` and `source_facebook` fields. A shortened link
  uses its link label (for example, «لینک پیام در فیسبوک» or «لینک پیام در ایکس»)
  to determine the source field.
- Remove source-label-only lines and extracted social URLs from the post body.
- Remove Telegram `@` handles, Telegram channel/post URLs, and the channel name
  «وارثین ملکوت» (including hashtag/underscore spellings) from post bodies.
  Trim trailing and repeated blank lines. Apply this cleanup both to newly
  imported messages and to existing `posts.json` bodies.
- Update matching imported posts by ID rather than creating duplicate records.

# Processing new video transcripts

When processing new videos from `temp_word/`, follow these steps in order. Preserve existing user changes and do not remove inputs until every validation succeeds.

## 1. Read `temp_word/info.txt` and add video records

If `temp_word/info.txt` exists, use it as the source for each video's numeric ID, category, Telegram caption, and any supplied metadata. Extract the title, speaker/teacher, topic or description, video URL, and hashtags from the caption and related text. Do not invent missing facts; ask the user when required information cannot be determined.

Add each video to the correct JSON file using the existing video-record structure and ordering, following item `id: 79` for ordinary video fields such as `file_name`, `title`, `speaker`, `macro_topic`, `session_topic`, links, and `tags`. Preserve any additional fields required by the closest matching existing record type. Use the supplied ID and caption data; do not create duplicate IDs. Keep `macro_topic` as the display/category text, not as a substitute for a teacher-group relationship.

Route video records as follows:

- Videos in the **خطبه‌ها** category go in `khotbeh.json`.
- Videos whose title starts with «گواهی» after applying the existing `isDreamRelatedVideo` title normalization in `index.html` go in `roya.json`.
- For an ID in `info.txt`, an explicit `فایل: roya.json` or `موضوع: رویای صادقه` / `موضوع: رؤیای صادقه` routes the video to `roya.json` even if its title does not start with «گواهی».
- All other videos (including پژوهش اساتید, الدعوة المهدویة, and سید احمدالحسن) go in `data.json`.
- When no explicit `info.txt` destination/topic is supplied, a video matching both the خطبه‌ها and title-based dream rules is routed to `khotbeh.json`.
- Before adding or processing records, check ID uniqueness across all three files (`data.json`, `khotbeh.json`, and `roya.json`); do not duplicate IDs between them.

## 2. Apply the existing category and teacher relationships

Use only these existing categories and structures:

- **خطبه‌ها:** Follow the exact structure and metadata of the closest existing Friday-sermon records in `khotbeh.json` (including fields such as `date` and `has_text` when present). Preserve their existing speaker, tag, and link conventions. Check the `friday_sermons` handling in `index.html`; do not invent a new category or relationship.
- **پژوهش اساتید:** Ensure the video's `speaker` matches the selected teacher's `name` or one of their `aliases` in `teachers.json`. Follow that teacher's existing profile and placement in the teachers section. For a new teacher, use the existing teacher-profile structure and `"group": "teachers"`; only assign a parent group if the user selected an existing subgroup.
- **الدعوة المهدویة** (including «پژوهش اساتید > الدعوة المهدویة»): When that category is explicitly selected, the speaker's profile in `teachers.json` must have `"parent_id": "dawa_mahdawia"`. A standalone «رویای صادقه» label or «الدعوة المهدویة > رویای صادقه» identifies the dream-video collection, not a teacher subgroup; preserve the speaker's existing placement and do not assign `"parent_id": "roya_sadegha"`.
- **رویای صادقه video collection:** The «رویای صادقه» card inside the `dawa_mahdawia` group opens videos directly, regardless of speaker. Identify videos through the existing dream/vision macro-topic, explicit tags (for example `رویای_صادقه`, `رؤیای_صادقه`, or `حجیت_رویا`), or explicit references in the title or session description. Do not move or duplicate teacher profiles; each matching video remains in its speaker's profile and is additionally shown in this collection.
- The dedicated «رویای صادقه» section lists every record in `roya.json`, including records whose titles do not start with «گواهی».

For each video's `macro_topic` (موضوع دسته‌بندی‌شده), if `info.txt` includes a `موضوع: ...` field, use that topic and match its spelling exactly to an existing `macro_topic` value in `data.json`, `khotbeh.json`, `roya.json`, or `config.json`. If no topic is provided, choose the most suitable value only from the existing `macro_topic` values in those files, based on the title, description, and caption hashtags. Never create a new topic without the user's permission.

If `info.txt` omits a category or names a category that is not already supported, ask the user to choose from the existing categories above (or offer those choices). Do not create a category, subgroup, or teacher relationship without the user's direction.

## 3. Generate synchronized transcript JSON

After adding all records so every DOCX ID exists in one of `data.json`,
`khotbeh.json`, or `roya.json`, run:

```sh
python scripts/process_word.py
```

The script matches each DOCX in `temp_word/` to its numeric ID (from a numeric filename or the speaker in `info.txt`), converts it into `texts/{id}_sync.json`, and adds `sync_file` and `pdf_url` to the matching record. Transcript timestamps must be valid English-digit `MM:SS` values. Each generated record starts at `00:00` and subsequent `time` values follow the preceding row's timestamp. A blank timestamp is allowed only on the final non-empty source row, whose generated `time` still uses the preceding row's timestamp. If processing fails on an unambiguous zero-time placeholder such as `00`, normalize it to `00:00` in the source DOCX and rerun the script; do not bypass timestamp validation or guess other times.

The script reports only Persian (`fa`) transcript rows containing empty `()`. For those reported 1-based data rows (excluding the table header), use the Arabic (`ar`) text from the same row to replace each empty pair in the generated sync JSON with the appropriate honorific: `(علیه‌السلام)`, `(علیهم‌السلام)`, `(صلی‌الله‌علیه‌وآله)`, or `(رحمه‌الله)`. Do not review or change honorifics in unreported rows.

## 4. Validate and clean up

Before removing inputs:

1. Parse `data.json`, `khotbeh.json`, `roya.json`, `teachers.json`, and every generated sync JSON file as JSON. Verify every generated transcript record has `time`, `ar`, and `fa`.
2. Verify each new video has a unique ID, the expected `sync_file` and `pdf_url`, and a speaker that matches a teacher name or alias. For videos assigned to «الدعوة المهدویة», verify the speaker's profile has `"parent_id": "dawa_mahdawia"` and that it appears in the speaker's assets. Dream/vision videos may also appear in the «رویای صادقه» collection by matching their metadata; this must not alter teacher placement.
3. Confirm the script completed successfully and that all reported empty parentheses were resolved.

Only after all processing and validation succeed, remove the processed temporary `.docx` files and `temp_word/info.txt`. If any step fails or validation does not pass, retain the inputs and report the problem.
