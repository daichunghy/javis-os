"""Dashboard title and settings contract with a disposable configuration and no app startup."""
import ast
import asyncio
import html as html_mod
import json
import re
import tempfile
import time
import unittest
from copy import deepcopy
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


class TitleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.reading = False
        self.value = ""
        self.title_count = 0

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.title_count += 1
            self.reading = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.reading = False

    def handle_data(self, data):
        if self.reading:
            self.value += data


class FakeConfig:
    def __init__(self, path):
        self.path = path

    def read_settings(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def update_settings(self, patch):
        current = self.read_settings()
        current.setdefault("branding", {}).update(patch["branding"])
        self.path.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")


def make_functions(source, config):
    def response(html, headers):
        return SimpleNamespace(body=html, headers=headers)

    env = {
        "cfgmod": config, "re": re, "html_mod": html_mod, "json": json, "time": time, "asyncio": asyncio,
        "owner_channels": SimpleNamespace(get=lambda *_: None),
        "DASHBOARD_PATH": source / "dashboard", "_app_version": lambda: "fixture",
        "_asset_fps": lambda _: {}, "_stamp_asset_keys": lambda text, *_: text,
        "static_bundle": SimpleNamespace(apply=lambda text, *_: (text, {})), "_pet_icon_file": lambda: None,
        "_inject_brand_theme": lambda text: text, "_page_member": lambda request: bool(request),
        "_PROCESS_STARTED": 0, "Request": object, "Form": lambda *_: None,
        "HTMLResponse": response, "JSONResponse": lambda body, status_code=200: SimpleNamespace(body=body, status_code=status_code),
        "localefmt": SimpleNamespace(chu=lambda vi, en: en),
    }
    exec(function_code(source), env)
    return env


@lru_cache(maxsize=4)
def function_code(source):
    path = source / "server/main.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = {"settings_set", "root", "_inject_brand_tab_title", "_normalize_brand_tab_title"}
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
    for node in nodes:
        node.decorator_list = []
    return compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec")


class BrandTitleTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = FakeConfig(Path(folder.name) / "settings.json")
        self.initial = {"workspace_name": "private-label-fixture", "branding": {"logo_ext": ".gif", "logo_v": 4}}
        self.config.path.write_text(json.dumps(self.initial), encoding="utf-8")
        self.env = make_functions(ROOT, self.config)

    async def save(self, value):
        return await self.env["settings_set"](section="branding", data=json.dumps({"tab_title": value}))

    async def title(self, request=None):
        page = await self.env["root"](request)
        parser = TitleParser()
        parser.feed(page.body)
        return parser, page

    async def test_legacy_settings_and_private_workspace_name_keep_default(self):
        title, page = await self.title()
        self.assertEqual(title.value, "Javis OS")
        self.assertNotIn("private-label-fixture", page.body)

    async def test_opt_in_title_is_in_first_html_and_escapes_text(self):
        value = "Nhóm thử <Chi nhánh> & Trực"
        self.assertEqual(await self.save(value), {"ok": True, "tab_title": value})
        title, page = await self.title()
        self.assertEqual(title.value, value)
        self.assertEqual(title.title_count, 1)
        self.assertIn("&lt;Chi nhánh&gt; &amp;", page.body)
        self.assertIn("no-store", page.headers["Cache-Control"])

    async def test_explicit_title_persists_and_other_brand_settings_are_untouched(self):
        await self.save("Public fixture")
        another = FakeConfig(self.config.path)
        persisted = another.read_settings()
        self.assertEqual(persisted["branding"], {**self.initial["branding"], "tab_title": "Public fixture"})
        self.assertEqual(persisted["workspace_name"], self.initial["workspace_name"])

    async def test_empty_value_returns_to_default(self):
        await self.save("Public fixture")
        self.assertEqual(await self.save("   \t \n "), {"ok": True, "tab_title": ""})
        title, _ = await self.title()
        self.assertEqual(title.value, "Javis OS")

    async def test_whitespace_controls_and_overlong_titles_are_normalized(self):
        value = "  Cửa\x00hàng \t\n  " + "à" * 125
        result = await self.save(value)
        self.assertIsInstance(result, dict)
        self.assertEqual(result["tab_title"], ("Cửa hàng " + "à" * 125)[:80])
        title, _ = await self.title()
        self.assertEqual(title.value, result["tab_title"])

    async def test_invalid_type_does_not_change_branding(self):
        result = await self.save(["invalid"])
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.config.read_settings(), self.initial)

    async def test_member_offline_cache_header_is_unchanged(self):
        await self.save("Public fixture")
        title, page = await self.title(request=True)
        self.assertEqual(title.value, "Public fixture")
        self.assertEqual(page.headers["X-Javis-Member"], "1")

    async def test_unknown_branding_fields_cannot_change_logo_or_workspace(self):
        patch = {"tab_title": "Only this one", "workspace_name": "ignored", "logo_v": 999}
        result = await self.env["settings_set"](section="branding", data=json.dumps(deepcopy(patch)))
        self.assertEqual(result, {"ok": True, "tab_title": "Only this one"})
        self.assertEqual(self.config.read_settings()["branding"]["logo_v"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
