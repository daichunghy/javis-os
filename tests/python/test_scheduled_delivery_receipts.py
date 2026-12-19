"""Run the production reporting functions with fake channels, no app start or network."""
import ast
import asyncio
import json
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_800_000_000


@lru_cache(maxsize=8)
def function_code(path, names, classname):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    body = next(node.body for node in tree.body if isinstance(node, ast.ClassDef)
                and node.name == classname) if classname else tree.body
    selected = [node for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name in names]
    return compile(ast.Module(body=selected, type_ignores=[]), str(path), "exec")


def load_functions(path, names, env, *, classname=None):
    exec(function_code(path, frozenset(names), classname), env)


class ReportDeliveryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.calls = []
        self.external_result = (False, "fixture transport error")
        self.line = "Synthetic report result"
        self.mail = {"id": "mail-fixture"}
        self.route = {"brain": "test", "chat": "report-chat", "external": "fixture-target"}

        async def mailbox(*_args, **_kwargs):
            return self.mail

        async def send(channel, *_args, **_kwargs):
            self.calls.append(channel)
            if channel == "web:report-chat":
                return True, ""
            self.assertEqual(channel, "fixture-target")
            if isinstance(self.external_result, Exception):
                raise self.external_result
            return self.external_result

        trace = SimpleNamespace(split_block=lambda text: (text, {}), short_name=lambda text: text,
                                clean_line=lambda text: text, TITLE_MAX=100)
        self.env = {
            "notice_text": trace, "_act_level": lambda *args, **kw: "", "_notify_decide": lambda *args, **kw: {"verdict": "loud"},
            "_OWNER_SCHEDULED": {"reminder"}, "_notice_recipient": lambda *args: "owner",
            "identity": SimpleNamespace(OWNER_ID="owner"), "agent_notices": SimpleNamespace(PREFIX="agent-dm:"),
            "WEB_CHAT_PREFIX": "web:", "_report_route": lambda *args, **kwargs: self.route,
            "_bo_vao_hom_thu": mailbox, "_gui_qua_kenh": send, "sys": sys,
            "javis_core": SimpleNamespace(is_core_channel=lambda *_: False),
            "get_store": lambda: SimpleNamespace(get_session=lambda sid: {"channel": "web"}),
            "localefmt": SimpleNamespace(chu=lambda vi, en: en),
            "Path": Path, "json": json, "_now": lambda: NOW,
            "_bell_notice": lambda *_args, **_kwargs: {"group": "job"},
            "SCRIPT_OUT_CAP": 1000, "RESULT_KEEP": 1000,
            "channel_context": SimpleNamespace(reply_buttons=lambda *_: None, strip_control_blocks=lambda x: x),
            "work_log": SimpleNamespace(append=lambda *_args, **_kwargs: None),
            "missed_slots": lambda *_: 0, "VN_TZ": lambda: None, "_fmt_vn": lambda *_: "",
            "muc_quyen_cua": lambda *_: "suggest", "next_runs": lambda *_args, **_kwargs: [],
            "cron_util": SimpleNamespace(describe_cron=lambda cron: cron, cron_next=lambda *_: NOW + 3600),
            "RETRY_DELAYS_S": (), "asyncio": asyncio,
        }
        main = ROOT / "server/main.py"
        rem = ROOT / "server/reminders.py"
        load_functions(main, {"_notify_owner", "_bao_nhac_hen"}, self.env)
        load_functions(rem, {"_nhan_kw", "_report_delivery_warning"}, self.env)
        load_functions(rem, {"_path", "_load", "_save", "_view", "_fire"}, self.env, classname="RemindersFeature")
        cls = type("FixtureReminders", (), {n: self.env[n] for n in ("_path", "_load", "_save", "_view", "_fire")})
        self.feature = cls()
        self.feature._io = asyncio.Lock()
        self.feature.script_lock = asyncio.Lock()
        self.feature._dang_chay = set()
        self.feature.deps = SimpleNamespace(
            brain_root=lambda _brain: str(self.root),
            atomic_write_text=self.write_fixture,
            send_telegram=self.env["_bao_nhac_hen"],
            make_voice=None,
            send_file=None,
        )
        self.feature._run_script = self.run_script

    def write_fixture(self, path, content):
        self.assertTrue(path.is_relative_to(self.root))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    async def run_script(self, _brain, _script):
        return self.line, "", 0

    async def fire(self, **fields):
        record = dict(id="fixture-reminder", mode="script", status="pending",
                      text="Synthetic scheduled report", script="mock", due_at=NOW - 10, chat_id="fixture-target")
        record.update(fields)
        self.feature._save("test", {"reminders": [record]})
        await self.feature._fire("test", dict(record))
        saved = self.feature._load("test")["reminders"][0]
        return saved, self.feature._view(saved)

    async def test_external_failure_does_not_become_a_success_from_inbox_or_web(self):
        saved, view = await self.fire()
        self.assertEqual(self.calls, ["web:report-chat", "fixture-target"])
        self.assertEqual(saved["status"], "done")
        self.assertEqual(saved["result"], self.line)
        self.assertEqual(saved.get("delivery", {}), {"inbox": "saved", "web": "acknowledged", "external": "failed"})
        self.assertIn("delivery error", view.get("delivery_warning", ""))
        self.assertNotIn("fixture transport error", json.dumps(saved.get("delivery", {})))

    async def test_external_acknowledgement_has_no_warning(self):
        self.external_result = (True, "")
        saved, view = await self.fire()
        self.assertEqual(saved.get("delivery", {}).get("external"), "acknowledged")
        self.assertEqual(view.get("delivery_warning", ""), "")

    async def test_web_only_receipt_does_not_invent_external_delivery(self):
        self.route["external"] = ""
        saved, view = await self.fire()
        self.assertEqual(self.calls, ["web:report-chat"])
        self.assertEqual(saved.get("delivery", {}).get("external"), "not_requested")
        self.assertEqual(view.get("delivery_warning", ""), "")

    async def test_duplicate_can_neither_prove_delivery_nor_launch_another_send(self):
        self.mail = {"id": "mail-fixture", "duplicate": True}
        saved, view = await self.fire()
        self.assertEqual(self.calls, [])
        self.assertEqual(saved.get("delivery", {}), {"inbox": "previously_saved", "web": "unconfirmed", "external": "unconfirmed"})
        self.assertIn("could not be confirmed", view.get("delivery_warning", ""))

    async def test_transport_exception_cannot_claim_an_acknowledgement(self):
        self.external_result = TimeoutError("fixture timeout")
        saved, view = await self.fire()
        self.assertEqual(saved.get("delivery", {}).get("external"), "unconfirmed")
        self.assertIn("could not be confirmed", view.get("delivery_warning", ""))

    async def test_repeating_slot_can_continue_independently_of_delivery_warning(self):
        saved, view = await self.fire(cron="0 * * * *")
        self.assertEqual(saved["status"], "pending")
        self.assertEqual(saved["due_at"], NOW + 3600)
        self.assertIn("delivery error", view.get("delivery_warning", ""))
        self.assertEqual(self.calls, ["web:report-chat", "fixture-target"])

    async def test_silent_firing_does_not_reuse_older_delivery_failure(self):
        self.line = "[SILENT]"
        saved, view = await self.fire(delivery={"external": "failed"})
        self.assertEqual(self.calls, [])
        self.assertNotIn("delivery", saved)
        self.assertEqual(view.get("delivery_warning", ""), "")

    async def test_legacy_sender_signature_still_completes_a_firing(self):
        async def legacy_send(chat, text):
            self.assertEqual(chat, "fixture-target")
            self.assertEqual(text, self.line)
            return True, ""

        self.feature.deps.send_telegram = legacy_send
        saved, view = await self.fire()
        self.assertEqual(saved["status"], "done")
        self.assertNotIn("delivery", saved)
        self.assertEqual(view.get("delivery_warning", ""), "")

    async def test_existing_notification_contract_does_not_change(self):
        result = await self.env["_notify_owner"]("fixture-target", self.line, source="reminder")
        self.assertEqual(result, (True, ""))

    async def test_notify_without_chat_copy_reports_external_failure(self):
        saved, view = await self.fire(mode="notify")
        self.assertEqual(self.calls, ["fixture-target"])
        self.assertEqual(saved.get("delivery", {}).get("web"), "not_requested")
        self.assertIn("delivery error", view.get("delivery_warning", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
