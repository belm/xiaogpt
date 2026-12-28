"""Only portable settings get round-tripped. No production files are used."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from xiaogpt.admin.backup import export_settings, preview, restore
from xiaogpt.admin.settings import Invalid, Settings


class SettingsBackupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "settings.yaml"
        self.path.write_text(
            yaml.safe_dump(
                {
                    "keyword": ["小弟", "帮帮我"],
                    "assistant_name": "小弟",
                    "api_base": "https://main.example/v1",
                    "model": "openai:first",
                    "hardware": "TEST",
                    "mi_did": "123456",
                    "history_days": 90,
                    "account": "person",
                    "password": "private login",
                    "cookie": "private session",
                    "api_key": "private legacy",
                    "prompt": "private prompt",
                    "keyword_models": {
                        "小欧": {
                            "assistant_name": "小欧",
                            "api_base": "https://other.example/v1",
                            "model": "openai:second",
                            "api_key_env": "PRIVATE_ENV",
                            "prompt": "second private prompt",
                        },
                    },
                    "memory_model": {
                        "api_base": "https://main.example/v1",
                        "model": "openai:analysis",
                        "api_format": "chat",
                        "separate_key": True,
                    },
                },
                allow_unicode=True,
            )
        )
        self.ring = Mock()
        self.ring.get_password.return_value = "private key"
        self.settings = Settings(self.path, self.ring)
        self.file = json.loads(json.dumps(export_settings(self.settings)))
        self.before = self.path.read_bytes()

    def plan(self):
        return {"backup": self.file, **preview(self.settings, self.file)}

    def test_export_omits_local_secrets_and_file_access(self):
        data = json.dumps(self.file).lower()
        for hidden in (
            "private",
            "person",
            "password",
            "session",
            "cookie",
            "api_base",
            "example",
            "123456",
            "hardware",
            "prompt",
            "history_days",
        ):
            self.assertNotIn(hidden, data)
        self.assertFalse(self.plan()["changes"])
        self.assertFalse(self.plan()["skipped"])
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_legacy_backup_preserves_new_switches(self):
        for name in ("brief_voice", "health_notifications"):
            self.file["speaker"].pop(name)
            self.settings.raw[name] = False
        self.assertFalse(self.plan()["changes"])

    def test_preview_and_restore_keep_local_approvals_and_private_identity(self):
        self.file["speaker"].update(
            stream=True,
            ai_volume=42,
            quiet_hours={"start": "22:00", "end": "07:00", "volume": 10},
        )
        self.file["assistants"][1].update(
            keyword="小鸥",
            keyword_aliases=["小奥"],
            keyword_match="pinyin",
            model="third",
        )
        self.file["analyzer"].update(model="fourth")
        data = self.plan()
        self.assertTrue(data["changes"])
        self.assertFalse(data["skipped"])
        self.assertEqual(self.path.read_bytes(), self.before)
        raw = restore(self.settings, data)
        self.assertEqual(raw["ai_volume"], 42)
        self.assertEqual(raw["quiet_hours"]["volume"], 10)
        self.assertTrue(raw["stream"])
        other = raw["keyword_models"]["小鸥"]
        self.assertEqual(other["model"], "openai:third")
        self.assertEqual(other["api_key_env"], "PRIVATE_ENV")
        self.assertEqual(other["prompt"], "second private prompt")
        self.assertEqual(other["keyword_aliases"], ["小奥"])
        self.assertEqual(raw["keyword"], ["小弟", "帮帮我"])
        self.assertEqual(raw["memory_model"]["model"], "openai:fourth")
        self.assertTrue(raw["memory_model"]["separate_key"])
        for field in (
            "hardware",
            "mi_did",
            "history_days",
            "password",
            "cookie",
            "prompt",
        ):
            self.assertEqual(raw[field], self.settings.raw[field])
        self.ring.set_password.assert_not_called()
        with self.assertRaises(Invalid):
            restore(self.settings, data)

    def test_skip_unknown_destinations_and_missing_keys_even_after_migration(self):
        self.file["speaker"]["ai_volume"] = 5
        self.file["assistants"][0].update(endpoint="0" * 64, name="不应改变")
        self.file["assistants"][1].update(slot="b" * 64, keyword="小喔")
        self.file["analyzer"].update(endpoint="c" * 64, model="elsewhere")
        raw = restore(self.settings, self.plan())
        self.assertIn("小喔", raw["keyword_models"])
        self.assertEqual(raw["assistant_name"], "小弟")
        self.assertEqual(raw["memory_model"], self.settings.memory_model)
        self.settings.keys.clear()
        data = self.plan()
        self.assertEqual(len(data["skipped"]), 3)
        self.assertEqual(
            restore(self.settings, data)["keyword_models"],
            self.settings.raw["keyword_models"],
        )

    def test_save_reopens_and_clears_consent_only_for_changed_models(self):
        self.settings.save(
            {
                "action": "fallback",
                "revision": self.settings.revision,
                "id": "main",
                "target": "PRIVATE_ENV",
            }
        )
        self.assertEqual(export_settings(self.settings), self.file)
        self.file["assistants"][1].update(model="updated", format="responses")
        self.file["speaker"].update(
            quiet_hours={"start": "21:00", "end": "07:00", "volume": 0}
        )
        data = self.plan()
        self.assertIn("备用助手", str(data["changes"]))
        self.assertTrue(self.settings.save({**data, "action": "restore"}))
        restored = Settings(self.path, self.ring)
        self.assertNotIn("failovers", restored.raw)
        self.assertEqual(export_settings(restored), self.file)
        self.assertEqual(restored.raw["prompt"], "private prompt")
        self.assertEqual(
            restored.raw["keyword_models"]["小欧"]["api_base"],
            "https://other.example/v1",
        )
        self.ring.set_password.assert_not_called()
        self.ring.delete_password.assert_not_called()
        with self.assertRaises(Invalid):
            restored.save({**data, "action": "restore"})

    def test_failed_file_replacement_keeps_current_settings(self):
        self.file["speaker"]["ai_volume"] = 30
        data = {"action": "restore", **self.plan()}
        with (
            patch("xiaogpt.admin.settings.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.settings.save(data)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertNotIn("ai_volume", self.settings.raw)
        self.ring.set_password.assert_not_called()
        with self.assertRaises(Invalid):
            self.settings.save(data)

    def test_reject_changed_payload_revision_or_polluted_file(self):
        self.file["speaker"]["ai_volume"] = 22
        plan = self.plan()
        with self.assertRaises(Invalid):
            restore(self.settings, {**plan, "token": "wrong"})
        edited = deepcopy(plan)
        edited["backup"]["speaker"]["ai_volume"] = 95
        with self.assertRaises(Invalid):
            restore(self.settings, edited)
        with patch("xiaogpt.admin.backup.time.monotonic", return_value=float("inf")):
            with self.assertRaises(Invalid):
                restore(self.settings, plan)
        self.settings.revision = "changed"
        with self.assertRaises(Invalid):
            restore(self.settings, plan)
        for fields in (
            {"keyword": "小弟"},
            {"keyword_aliases": ["小弟"]},
            {"base": "https://different.example"},
            {"prompt": "new text"},
            {"api_key": "unexpected"},
            {"model": "https://different.example"},
        ):
            payload = deepcopy(self.file)
            payload["assistants"][1].update(fields)
            with self.subTest(fields=fields), self.assertRaises(Invalid):
                preview(self.settings, payload)
        for fields in (
            {"stream": 1},
            {"ai_volume": True},
            {"followup_seconds": -5},
            {"account": "unexpected"},
            {"quiet_hours": {"password": "unexpected"}},
        ):
            payload = deepcopy(self.file)
            payload["speaker"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(Invalid):
                preview(self.settings, payload)
        self.assertEqual(self.path.read_bytes(), self.before)
