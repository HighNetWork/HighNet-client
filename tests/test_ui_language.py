import json
import os
import tempfile
import unittest
from unittest import mock

import start_vm


class UiLanguageTests(unittest.TestCase):
    def test_saved_language_has_priority(self):
        self.assertEqual(start_vm._resolve_ui_language("de", ["en-US"]), "de")

    def test_region_variants_are_normalized(self):
        self.assertEqual(start_vm._resolve_ui_language(None, ["pt-BR", "es-419"]), "es")

    def test_auto_uses_system_languages(self):
        self.assertEqual(start_vm._resolve_ui_language("auto", ["zh-Hans"]), "zh")

    def test_unknown_saved_language_uses_system(self):
        self.assertEqual(start_vm._resolve_ui_language("uk", ["fr-FR"]), "fr")

    def test_no_choice_and_no_system_match_defaults_to_english(self):
        self.assertEqual(start_vm._resolve_ui_language(None, ["uk-UA"]), "en")
        self.assertEqual(start_vm._resolve_ui_language(None, []), "en")

    def test_saved_language_is_read_from_preferences_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".highnet_ui_preferences.json")
            with open(path, "w", encoding="utf-8") as preferences:
                json.dump({"language": "es"}, preferences)
            with mock.patch.object(start_vm, "_ui_preferences_path", return_value=path):
                self.assertEqual(start_vm._saved_ui_language(), "es")

    def test_missing_or_broken_preferences_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".highnet_ui_preferences.json")
            with mock.patch.object(start_vm, "_ui_preferences_path", return_value=path):
                self.assertIsNone(start_vm._saved_ui_language())
            with open(path, "w", encoding="utf-8") as preferences:
                preferences.write("{not json")
            with mock.patch.object(start_vm, "_ui_preferences_path", return_value=path):
                self.assertIsNone(start_vm._saved_ui_language())


if __name__ == "__main__":
    unittest.main()
