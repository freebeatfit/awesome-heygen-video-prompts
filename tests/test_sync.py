import contextlib
import io
import json
import re
import unittest
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts import build_readme, sync

PROMPT = (
    "A 5-second macro shot of a glass perfume bottle dropping into clear water on a warm coral backdrop, "
    "creating a crisp crown of droplets in slow motion. Quiet natural splash sound, no music."
)
PREVIEW_URL = "https://dynamic.heygen.ai/www/ai-video-prompts/perfume-splash.webp"

SAMPLE_HEYGEN_HTML = f"""
<article class="card" id="perfume-splash" data-card="true" data-style="product" data-use="product">
  <div class="thumb"><img src="/_next/image?url=https%3A%2F%2Fdynamic.heygen.ai%2Fwww%2Fai-video-prompts%2Fperfume-splash.webp&amp;w=640&amp;q=75" /></div>
  <h3 title="Perfume splash">Perfume splash</h3>
  <pre data-prompt="perfume-splash">{PROMPT}</pre>
</article>
"""

SAMPLE_MASONRY_HTML = """
<script>self.__next_f.push([1,"{\\"suggestions\\":[{\\"title\\":\\"Product into a new scene\\",\\"prompt\\":\\"The insulated water bottle from the reference sits on a granite ledge above a misty forest valley at sunrise. Slow push-in as light warms the steel finish.\\"}],\\"feed\\":[{\\"id\\":\\"33c49aee-f83e-4bb7-9285-5cfdda148c59\\",\\"model_id\\":\\"heygen-video\\",\\"title\\":\\"$undefined\\",\\"prompt\\":\\"A friendly product designer sits in a bright studio and speaks warmly to camera in English: Today I will show you how we build clean packaging.\\"}]}"])</script>
"""


def candidate(
    entry_id="heygen-showcase-perfume-splash",
    title="Perfume splash",
    raw_category="product / product",
    prompt=PROMPT,
    mode="text",
    aspect_ratio="16:9",
    duration="5s",
    preview_url=PREVIEW_URL,
):
    return sync.Candidate(
        id=entry_id,
        title=title,
        creator="HeyGen Official",
        source_url="https://www.heygen.com/ai-video-prompts#perfume-splash",
        raw_category=raw_category,
        prompt=prompt,
        mode=mode,
        aspect_ratio=aspect_ratio,
        duration=duration,
        preview_url=preview_url,
        source_name="heygen-showcase",
    )


def passthrough_parser(items):
    return items


class SyncTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))

    def run_sync(self, *sources):
        return sync.sync(self.root, [(url, passthrough_parser) for url in sources])

    def entries(self):
        return json.loads((self.root / "data/prompts.json").read_bytes())

    def test_parsers_extract_heygen_and_masonry_candidates(self):
        heygen_items = list(sync.parse_heygen_showcase(SAMPLE_HEYGEN_HTML))
        self.assertEqual(len(heygen_items), 1)
        self.assertEqual(heygen_items[0].id, "heygen-showcase-perfume-splash")
        self.assertEqual(heygen_items[0].title, "Perfume splash")
        self.assertEqual(heygen_items[0].raw_category, "product / product")
        self.assertEqual(heygen_items[0].preview_url, PREVIEW_URL)
        self.assertEqual(heygen_items[0].duration, "5s")

        masonry_items = list(sync.parse_masonry_heygen(SAMPLE_MASONRY_HTML))
        self.assertEqual(len(masonry_items), 2)
        self.assertEqual(masonry_items[0].id, "masonry-suggestion-product-into-a-new-scene")
        self.assertEqual(masonry_items[0].mode, "reference")
        self.assertTrue(masonry_items[1].id.startswith("masonry-community-"))

    @patch.object(sync, "download_preview", return_value=b"\xff\xd8preview\xff\xd9")
    @patch.object(sync, "request_text")
    def test_dedupes_ids_and_prompts_and_skips_failed_source(self, fetch, download):
        fetch.side_effect = [
            OSError("unavailable"),
            [candidate(), candidate(title="Alternate title"), candidate(entry_id="heygen-showcase-duplicate-prompt")],
        ]
        self.assertEqual(self.run_sync("unavailable-url", "working-url"), 0)
        download.assert_called_once_with(PREVIEW_URL)
        self.assertEqual([entry["id"] for entry in self.entries()], ["heygen-showcase-perfume-splash"])
        self.assertEqual((self.root / "data/prompts/heygen-showcase-perfume-splash.txt").read_text(), PROMPT)
        self.assertIn("Source skipped unavailable-url", self.output.getvalue())

    @patch.object(sync, "download_preview", return_value=b"\xff\xd8preview\xff\xd9")
    @patch.object(sync, "request_text")
    def test_published_entries_survive_refresh_untouched(self, fetch, download):
        fetch.return_value = [candidate()]
        self.assertEqual(self.run_sync("working-url"), 0)
        path = self.root / "data/prompts.json"
        original = path.read_bytes(), path.stat().st_mtime_ns
        fetch.return_value = [candidate(title="Renamed upstream")]
        self.assertEqual(self.run_sync("working-url"), 0)
        fetch.return_value = []
        self.assertEqual(self.run_sync("working-url"), 0)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), original)
        download.assert_called_once_with(PREVIEW_URL)

    @patch.object(sync, "request_text", side_effect=OSError("unavailable"))
    def test_all_sources_failing_keeps_files_untouched(self, fetch):
        path = self.root / "data/prompts.json"
        path.parent.mkdir()
        path.write_text("[]\n")
        original = path.read_bytes(), path.stat().st_mtime_ns
        self.assertEqual(self.run_sync("unavailable-url"), 1)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), original)
        self.assertFalse((path.parent / "verification.json").exists())

    @patch.object(sync, "download_preview")
    @patch.object(sync, "request_text")
    def test_prompt_with_web_link_is_not_added(self, fetch, download):
        ad_candidate = candidate(
            entry_id="ad-prompt-1",
            prompt=PROMPT + "\n\nTry it here: https://platform.example.ai/r/abc123",
        )
        fetch.return_value = [ad_candidate]
        self.assertEqual(self.run_sync("working-url"), 0)
        self.assertEqual(self.entries(), [])
        self.assertFalse((self.root / "data/prompts/ad-prompt-1.txt").exists())
        download.assert_not_called()
        self.assertIn("prompt contains web link: 1", self.output.getvalue())

        www_candidate = candidate(
            entry_id="ad-prompt-2",
            prompt=PROMPT + " Visit www.example.com for more.",
        )
        self.assertEqual(
            sync.evaluate_candidate(www_candidate, set(), set(), {}, "2026-12-08"),
            ("prompt contains web link", None),
        )

        bare_domain = candidate(
            entry_id="ad-prompt-3",
            prompt=PROMPT + " Built with rivalvideo.ai templates.",
        )
        self.assertEqual(
            sync.evaluate_candidate(bare_domain, set(), set(), {}, "2026-12-08"),
            ("prompt contains web link", None),
        )

        clean_candidate = candidate(
            entry_id="clean-prompt-4",
            prompt=PROMPT + " Rendered in Three.js using reference_frame.png.",
        )
        status, entry = sync.evaluate_candidate(clean_candidate, set(), set(), {}, "2026-12-08")
        self.assertEqual(status, "ready")
        self.assertEqual(entry["id"], "clean-prompt-4")

    def test_every_readme_links_each_entry_with_prompt_id_and_metadata(self):
        _, entry = sync.evaluate_candidate(candidate(), set(), set(), {}, "2026-12-08")
        entry["preview"] = True
        for path, readme in build_readme.render_all([entry]).items():
            with self.subTest(path=path):
                urls = re.findall(r"https://freebeat\.ai/[^\s\"\)]+", readme)
                queries = [parse_qs(urlsplit(unescape(url)).query) for url in urls]
                self.assertEqual(sum(q.get("prompt_id") == ["heygen-showcase-perfume-splash"] for q in queries), 3)
                self.assertTrue(all(q.get("utm_campaign") == ["heygen-video"] for q in queries))
                self.assertIn("`16:9`", readme)
                self.assertIn("`5s`", readme)

    def test_long_readmes_link_to_full_prompt(self):
        _, entry = sync.evaluate_candidate(candidate(), set(), set(), {}, "2026-12-08")
        entry["preview"] = True
        entry["prompt"] = PROMPT * 7000
        pages = build_readme.render_all([entry])
        self.assertIn("(prompts/product-ads.md#heygen-showcase-perfume-splash)", pages[Path("README.md")])
        self.assertIn(entry["prompt"], pages[Path("prompts/product-ads.md")])
        for path, readme in pages.items():
            if path.name.startswith("README"):
                self.assertLess(len(readme.encode()), build_readme.README_LIMIT)

    def test_categories_come_only_from_source_mapping_or_more(self):
        unmapped = candidate(
            entry_id="unmapped-cat",
            title="Unmapped Sample",
            raw_category="brand-new-source-cat",
            prompt="Create a music video dance performance with comedy dialogue and action chase scenes across a neon street.",
        )
        self.assertEqual(sync.map_category(unmapped.raw_category), "more")
        self.assertEqual(sync.map_category("selfie / social music"), "music-dance")
        self.assertEqual(sync.map_category("product / commercial"), "product-ads")
        _, entry = sync.evaluate_candidate(unmapped, set(), set(), {}, "2026-12-08")
        self.assertEqual(entry["category"], "more")
        pages = build_readme.render_all([entry])
        self.assertIn("- [More](#more) (1)", pages[Path("README.md")])
        self.assertIn("## More\n", pages[Path("README.md")])
        self.assertIn("- [更多](#more) (1)", pages[Path("README.zh-CN.md")])

    def test_chinese_language_normalizes_to_zh_cn(self):
        zh_prompt = "制作一支5秒电影质感短片，镜头缓慢推进，雨夜霓虹反射在积水路面上，人物回眸微笑，自然环境音。"
        self.assertEqual(sync.prompt_language(zh_prompt), "zh-CN")
        self.assertEqual(sync.prompt_language(PROMPT, "zh"), "zh-CN")
        self.assertEqual(sync.prompt_language(PROMPT, "zh-CN"), "zh-CN")
        self.assertEqual(sync.prompt_language(PROMPT), "en")

    def test_comparison_table_renders_five_rows_in_all_languages(self):
        _, entry = sync.evaluate_candidate(candidate(), set(), set(), {}, "2026-12-08")
        entry["preview"] = True
        pages = build_readme.render_all([entry])
        self.assertEqual(set(build_readme.LABELS), {"en", "zh-CN", "ja", "ko", "es", "pt", "fr", "de"})
        for lang, labels in build_readme.LABELS.items():
            page = pages[build_readme.readme_path(lang)]
            self.assertEqual(len(labels.rows), 5)
            for aspect, copy, click in labels.rows:
                self.assertIn(f"| **{aspect}** | {copy} | {click} |", page)

    def test_repo_data_layout_and_ids_are_valid(self):
        entries = sync.read_local(sync.ROOT / "data/prompts.json", [])
        verification = sync.read_local(sync.ROOT / "data/verification.json", {})
        self.assertGreaterEqual(len(entries), 100)
        for entry in entries:
            entry_id = entry["id"]
            self.assertRegex(entry_id, r"^[a-z0-9-]{1,64}$")
            txt = sync.ROOT / "data/prompts" / f"{entry_id}.txt"
            self.assertTrue(txt.exists(), f"Missing {txt}")
            self.assertEqual(txt.read_text(encoding="utf-8"), entry["prompt"])
            self.assertIn(entry_id, verification)
            if entry.get("preview"):
                jpg = sync.ROOT / "previews" / f"{entry_id}.jpg"
                self.assertTrue(jpg.exists() and jpg.stat().st_size > 0, f"Missing preview {jpg}")


if __name__ == "__main__":
    unittest.main()
