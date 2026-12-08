#!/usr/bin/env python3
import csv
import html as html_lib
import json
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
HEYGEN_SHOWCASE_URL = "https://www.heygen.com/ai-video-prompts"
MASONRY_MODEL_URL = "https://masonry.so/models/heygen-video"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

ID_PATTERN = re.compile(r"^[a-z0-9-]{1,64}$")
EAST_ASIAN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
WEB_LINK = re.compile(
    r"(?i)(?:https?://\S+|(?<![A-Za-z0-9_])www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
    r"|(?<![A-Za-z0-9_@])[A-Za-z0-9-]+\.(?:com|ai|io|so|org|net|co|app|dev|xyz|tv)(?:/\S*)?\b)"
)
REF_HINT = re.compile(
    r"(?i)\b(?:reference image|from the reference|shown in the reference|reference-to-video)\b"
)
I2V_HINT = re.compile(r"(?i)\b(?:first[- ]frame|starting frame|opening frame|image-to-video)\b")
RATIO_PATTERN = re.compile(r"\b(21:9|16:9|4:3|1:1|3:4|9:16)\b")
DURATION_PATTERN = re.compile(r"\b(\d{1,2})\s*(?:-\s*second|seconds|sec|s)\b", re.I)

CATEGORIES = {
    "music-dance": ("music", "music-video", "dance"),
    "product-ads": ("product", "commercial", "advertising", "ads"),
    "dialogue-creator": ("dialogue", "community showcase", "selfie", "social"),
    "characters-stories": ("story", "narrative", "short-film", "animation"),
    "sports-action": ("sports", "action"),
    "animals-creatures": ("animals", "animal"),
    "places-scenes": ("places", "b-roll"),
    "more": (),
}
CATEGORY_BY_TOKEN = {
    token: category for category, tokens in CATEGORIES.items() for token in tokens
}

MODES = {
    "text": "t2v",
    "t2v": "t2v",
    "text-to-video": "t2v",
    "image": "i2v",
    "i2v": "i2v",
    "image-to-video": "i2v",
    "reference": "reference",
    "ref": "reference",
    "reference-to-video": "reference",
}
LANGUAGES = {"zh": "zh-CN", "zh-cn": "zh-CN"}
PREVIEW_WIDTH = 640
PREVIEW_QUALITY = 75


@dataclass(frozen=True)
class Candidate:
    id: str
    title: str
    creator: str
    source_url: str
    raw_category: str
    prompt: str
    mode: str = ""
    aspect_ratio: str = ""
    duration: str = ""
    preview_url: str = ""
    source_name: str = ""
    language: str = ""


def request_bytes(url, limit=10_000_000):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urlopen(request, timeout=25) as response:
        return response.read(limit)


def request_text(url):
    return request_bytes(url).decode("utf-8", errors="replace")


def slugify(text, max_len=44):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].strip("-")


def normalize_id(raw_id):
    return raw_id.strip().lower() if isinstance(raw_id, str) else ""


def full_prompt(text):
    cleaned = text.strip() if isinstance(text, str) else ""
    return cleaned if len(cleaned) >= 80 else ""


def normalize_prompt_key(text):
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def prompt_has_web_link(text):
    return bool(isinstance(text, str) and WEB_LINK.search(text))


def map_category(raw_category):
    raw = (raw_category or "").strip().lower()
    if not raw:
        return "more"
    parts = [part.strip() for part in raw.split("/") if part.strip()]
    ordered_tokens = []
    if len(parts) == 2:
        ordered_tokens.extend(parts[1].split())
        ordered_tokens.append(parts[1])
        ordered_tokens.extend(parts[0].split())
        ordered_tokens.append(parts[0])
    else:
        ordered_tokens.append(raw)
        ordered_tokens.extend(raw.split())
    mapped = [CATEGORY_BY_TOKEN[tok] for tok in ordered_tokens if tok in CATEGORY_BY_TOKEN]
    if "music-dance" in mapped:
        return "music-dance"
    return mapped[0] if mapped else "more"


def normalize_mode(declared, prompt):
    key = (declared or "").strip().lower()
    if key in MODES:
        return MODES[key]
    if REF_HINT.search(prompt):
        return "reference"
    if I2V_HINT.search(prompt):
        return "i2v"
    return "t2v"


def normalize_aspect_ratio(declared, prompt="", infer=False):
    value = (declared or "").strip()
    if value:
        return value
    if infer:
        match = RATIO_PATTERN.search(prompt)
        if match:
            return match.group(1)
    return ""


def normalize_duration(declared, prompt="", infer=False):
    value = (declared or "").strip()
    if value:
        if value.isdigit():
            return f"{value}s"
        return value
    if infer:
        match = DURATION_PATTERN.search(prompt)
        if match:
            return f"{match.group(1)}s"
    return ""


def prompt_language(prompt, declared=""):
    if declared:
        return LANGUAGES.get(declared.lower(), declared)
    east_asian = EAST_ASIAN.findall(prompt)
    if east_asian and len(east_asian) >= sum(c.isascii() and c.isalpha() for c in prompt) / 3:
        return "ja" if re.search(r"[\u3040-\u30ff]", prompt) else "zh-CN"
    return "en"


def extract_next_f_payload(page_html):
    chunks = []
    for match in re.finditer(r'self\.__next_f\.push\(\[1,(".*?")\]\)', page_html, re.S):
        try:
            chunks.append(json.loads(match.group(1)))
        except ValueError:
            continue
    return "".join(chunks)


def parse_heygen_showcase(page_html):
    article_re = re.compile(
        r'<article\b([^>]*\bdata-card\b[^>]*)>(.*?)</article>',
        re.S,
    )
    for attrs, body in article_re.findall(page_html):
        slug_match = re.search(r'\bid="([^"]+)"', attrs)
        if not slug_match:
            continue
        slug = slug_match.group(1).strip().lower()
        style_match = re.search(r'\bdata-style="([^"]*)"', attrs)
        use_match = re.search(r'\bdata-use="([^"]*)"', attrs)
        title_match = re.search(r"<h3\b[^>]*>(.*?)</h3>", body, re.S)
        prompt_match = re.search(r"<pre\b[^>]*\bdata-prompt=[^>]*>(.*?)</pre>", body, re.S)
        if not prompt_match:
            continue
        title = html_lib.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip() if title_match else slug.replace("-", " ").capitalize()
        prompt = html_lib.unescape(prompt_match.group(1)).strip()
        style = html_lib.unescape(style_match.group(1)).strip() if style_match else ""
        use = html_lib.unescape(use_match.group(1)).strip() if use_match else ""
        raw_category = f"{style} / {use}" if style and use else (use or style)
        preview_url = ""
        img_match = re.search(r'/_next/image\?url=([^&"\s]+)', body)
        if img_match:
            preview_url = unquote(html_lib.unescape(img_match.group(1)))
        else:
            direct_img = re.search(r'https://dynamic\.heygen\.ai/[^"\'\s<>]+\.(?:webp|jpg|jpeg|png)', body)
            if direct_img:
                preview_url = direct_img.group(0)
        yield Candidate(
            id=f"heygen-showcase-{slug}",
            title=title,
            creator="HeyGen Official",
            source_url=f"{HEYGEN_SHOWCASE_URL}#{slug}",
            raw_category=raw_category,
            prompt=prompt,
            mode="text",
            aspect_ratio=normalize_aspect_ratio("", prompt, infer=True),
            duration=normalize_duration("", prompt, infer=True),
            preview_url=preview_url,
            source_name="heygen-showcase",
        )


def _extract_json_array(text, key):
    marker = f'"{key}":['
    start = text.find(marker)
    if start == -1:
        return []
    pos = start + len(marker) - 1
    depth = 0
    in_str = False
    escaped = False
    for idx in range(pos, len(text)):
        ch = text[idx]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[pos : idx + 1])
                except ValueError:
                    return []
    return []


def _extract_masonry_title(prompt):
    first = re.split(r'[.!?:"\n]', prompt.strip(), maxsplit=1)[0].strip()
    words = first.split()
    title = " ".join(words[:7]).rstrip(",;:-")
    return title if len(title) >= 12 else ""


def parse_masonry_heygen(page_html):
    payload = extract_next_f_payload(page_html)
    if not payload:
        return
    for item in _extract_json_array(payload, "suggestions"):
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        prompt = (item.get("prompt") or "").strip()
        slug = slugify(title)
        if not slug or not prompt:
            continue
        yield Candidate(
            id=f"masonry-suggestion-{slug}",
            title=title,
            creator="Masonry",
            source_url=MASONRY_MODEL_URL,
            raw_category="commercial / creative",
            prompt=prompt,
            mode=normalize_mode("", prompt),
            aspect_ratio=normalize_aspect_ratio("", prompt, infer=True),
            duration="",
            preview_url="",
            source_name="masonry",
        )
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\{"id":"([a-zA-Z0-9-]+)","model_id":"heygen-video"', payload):
        try:
            obj, _ = decoder.raw_decode(payload, match.start())
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        prompt = (obj.get("prompt") or "").strip()
        if not prompt:
            continue
        raw_title = obj.get("title")
        if not isinstance(raw_title, str) or raw_title == "$undefined" or not raw_title.strip():
            title = _extract_masonry_title(prompt)
        else:
            title = raw_title.strip()
        short_id = slugify(str(obj.get("id", ""))[:12])
        if not short_id:
            continue
        yield Candidate(
            id=f"masonry-community-{short_id}",
            title=title,
            creator="Masonry Community",
            source_url=MASONRY_MODEL_URL,
            raw_category="community showcase",
            prompt=prompt,
            mode=normalize_mode("", prompt),
            aspect_ratio=normalize_aspect_ratio("", prompt, infer=True),
            duration="",
            preview_url="",
            source_name="masonry",
        )


SOURCES = (
    (HEYGEN_SHOWCASE_URL, parse_heygen_showcase),
    (MASONRY_MODEL_URL, parse_masonry_heygen),
)


def discover(sources):
    candidates = []
    loaded = 0
    for url, parse in sources:
        try:
            page = request_text(url)
            found = list(parse(page))
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Source skipped {url}: {error}", flush=True)
            continue
        loaded += 1
        candidates.extend(found)
        print(f"Source loaded {url}: {len(found)} candidates", flush=True)
    return loaded, candidates


def evaluate_candidate(candidate, existing_ids, existing_prompts, titles, added):
    entry_id = normalize_id(candidate.id)
    if not ID_PATTERN.fullmatch(entry_id):
        return "invalid id", None
    if entry_id in existing_ids:
        return "already published", None
    prompt = full_prompt(candidate.prompt)
    if not prompt:
        return "no full prompt", None
    if normalize_prompt_key(prompt) in existing_prompts:
        return "already published", None
    if prompt_has_web_link(prompt):
        return "prompt contains web link", None
    title = (titles.get(entry_id) or candidate.title or "").strip()
    if not title or EAST_ASIAN.search(title):
        return "no English title", None
    if not candidate.source_url.strip() or not candidate.creator.strip():
        return "missing source credit", None
    return "ready", {
        "id": entry_id,
        "title": title,
        "category": map_category(candidate.raw_category),
        "mode": normalize_mode(candidate.mode, prompt),
        "aspect_ratio": normalize_aspect_ratio(candidate.aspect_ratio),
        "duration": normalize_duration(candidate.duration),
        "language": prompt_language(prompt, candidate.language),
        "prompt": prompt,
        "creator": candidate.creator.strip(),
        "source_url": candidate.source_url.strip(),
        "source": candidate.source_name or infer_source_name(candidate.source_url),
        "preview_url": candidate.preview_url.strip(),
        "preview": False,
        "date_added": added,
    }


def infer_source_name(source_url):
    host = (urlsplit(source_url).hostname or "").lower()
    if "heygen.com" in host:
        return "heygen-blog" if "/blog/" in source_url else "heygen-showcase"
    if "fal.ai" in host:
        return "fal"
    if "masonry.so" in host:
        return "masonry"
    if "wavespeed.ai" in host:
        return "wavespeed"
    return host or "community"


def convert_image_to_jpg(raw_bytes):
    ffmpeg = shutil.which("ffmpeg")
    sips = shutil.which("sips")
    with tempfile.TemporaryDirectory() as tmp:
        raw_path = Path(tmp) / "raw"
        raw_path.write_bytes(raw_bytes)
        out_path = Path(tmp) / "out.jpg"
        if ffmpeg and sips:
            mid_path = Path(tmp) / "mid.png"
            r1 = subprocess.run(
                [ffmpeg, "-loglevel", "error", "-y", "-i", str(raw_path), "-vf", f"scale={PREVIEW_WIDTH}:-2", "-frames:v", "1", str(mid_path)],
                capture_output=True,
            )
            if r1.returncode == 0 and mid_path.exists():
                r2 = subprocess.run(
                    [sips, "-s", "format", "jpeg", "-s", "formatOptions", str(PREVIEW_QUALITY), str(mid_path), "--out", str(out_path)],
                    capture_output=True,
                )
                if r2.returncode == 0 and out_path.exists():
                    return out_path.read_bytes()
        if ffmpeg:
            r = subprocess.run(
                [ffmpeg, "-loglevel", "error", "-y", "-i", str(raw_path), "-vf", f"scale={PREVIEW_WIDTH}:-2", "-q:v", "5", "-frames:v", "1", str(out_path)],
                capture_output=True,
            )
            if r.returncode == 0 and out_path.exists():
                return out_path.read_bytes()
        if sips:
            r = subprocess.run(
                [sips, "-s", "format", "jpeg", "-s", "formatOptions", str(PREVIEW_QUALITY), "--resampleWidth", str(PREVIEW_WIDTH), str(raw_path), "--out", str(out_path)],
                capture_output=True,
            )
            if r.returncode == 0 and out_path.exists():
                return out_path.read_bytes()
    if raw_bytes.startswith(b"\xff\xd8") and raw_bytes.endswith(b"\xff\xd9"):
        return raw_bytes
    return None


def download_preview(preview_url):
    if not preview_url:
        return None
    try:
        raw = request_bytes(preview_url, limit=15_000_000)
    except OSError:
        return None
    if not raw:
        return None
    return convert_image_to_jpg(raw)


def read_local(path, empty):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def write_if_changed(path, content):
    if path.exists() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temp = Path(staged.name)
        try:
            staged.write(content)
            staged.close()
            temp.chmod(0o644)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sync(root=ROOT, sources=None):
    loaded, candidates = discover(SOURCES if sources is None else sources)
    if not loaded:
        print("No source loaded. No files changed.")
        return 1

    data = root / "data"
    existing = read_local(data / "prompts.json", [])
    verification = read_local(data / "verification.json", {})
    titles = read_local(data / "english-titles.json", {})
    existing_ids = {entry["id"] for entry in existing}
    existing_prompts = {normalize_prompt_key(entry["prompt"]) for entry in existing}
    added = datetime.now(timezone.utc).date().isoformat()

    results = Counter()
    pending = []
    seen_ids = set(existing_ids)
    seen_prompts = set(existing_prompts)
    for candidate in candidates:
        status, entry = evaluate_candidate(candidate, seen_ids, seen_prompts, titles, added)
        if entry is None:
            results[status] += 1
            continue
        seen_ids.add(entry["id"])
        seen_prompts.add(normalize_prompt_key(entry["prompt"]))
        pending.append(entry)

    new_entries = []
    new_previews = {}
    if pending:
        with ThreadPoolExecutor(max_workers=8) as pool:
            urls = [entry["preview_url"] for entry in pending]
            for entry, preview in zip(pending, pool.map(download_preview, urls)):
                has_preview = bool(preview)
                if has_preview:
                    new_previews[entry["id"]] = preview
                entry["preview"] = has_preview
                new_entries.append(entry)
                verification[entry["id"]] = {
                    "status": "verified",
                    "source": entry["source"],
                    "source_url": entry["source_url"],
                    "creator": entry["creator"],
                    "preview_ok": has_preview,
                    "checked_at": added,
                }

    entries = existing + new_entries
    for entry in entries:
        write_if_changed(data / "prompts" / f"{entry['id']}.txt", entry["prompt"].encode("utf-8"))
    for entry_id, preview in new_previews.items():
        write_if_changed(root / "previews" / f"{entry_id}.jpg", preview)
    write_if_changed(data / "verification.json", json_bytes(verification))
    write_if_changed(data / "prompts.json", json_bytes(entries))

    print(f"{len(candidates)} candidates scanned")
    print(f"Published: {len(new_entries)} new, {len(entries)} total, "
          f"{len({entry['creator'].lower() for entry in entries})} creators")
    for reason, count in sorted(results.items()):
        print(f"{reason}: {count}")
    return 0


def import_csv(csv_path, root=ROOT, added=None):
    data = root / "data"
    existing = read_local(data / "prompts.json", [])
    verification = read_local(data / "verification.json", {})
    titles = read_local(data / "english-titles.json", {})
    existing_ids = {entry["id"] for entry in existing}
    existing_prompts = {normalize_prompt_key(entry["prompt"]) for entry in existing}
    stamp = added or datetime.now(timezone.utc).date().isoformat()

    results = Counter()
    new_entries = []
    with Path(csv_path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            candidate = Candidate(
                id=row["id"],
                title=row["title"],
                creator=row["creator"],
                source_url=row["source_url"],
                raw_category=row["category"],
                prompt=row["full_prompt_text"],
                mode=row.get("mode", ""),
                aspect_ratio=row.get("aspect_ratio", ""),
                duration=row.get("duration", ""),
                preview_url=row.get("preview_image_url", ""),
                source_name=infer_source_name(row["source_url"]),
            )
            status, entry = evaluate_candidate(candidate, existing_ids, existing_prompts, titles, stamp)
            if entry is None:
                results[status] += 1
                continue
            existing_ids.add(entry["id"])
            existing_prompts.add(normalize_prompt_key(entry["prompt"]))
            preview_file = root / "previews" / f"{entry['id']}.jpg"
            entry["preview"] = preview_file.exists() and preview_file.stat().st_size > 0
            new_entries.append(entry)
            verification[entry["id"]] = {
                "status": "verified",
                "source": entry["source"],
                "source_url": entry["source_url"],
                "creator": entry["creator"],
                "preview_ok": entry["preview"],
                "checked_at": stamp,
            }

    entries = existing + new_entries
    for entry in entries:
        write_if_changed(data / "prompts" / f"{entry['id']}.txt", entry["prompt"].encode("utf-8"))
    write_if_changed(data / "verification.json", json_bytes(verification))
    write_if_changed(data / "prompts.json", json_bytes(entries))
    return len(new_entries), results


if __name__ == "__main__":
    raise SystemExit(sync())
