"""No service calls and no real account settings are used in these tests."""
import json
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from folio.assistant.model_settings import (
    ModelDialog, ModelPicker, parse_catalog, valid_effort, valid_model,
)


def catalog():
    def entry(model, levels, visibility="list"):
        return dict(slug=model, display_name=model.title(), visibility=visibility,
                    supported_reasoning_levels=[{"effort": level} for level in levels],
                    default_reasoning_level=levels[0])
    return parse_catalog(json.dumps({"models": [
        entry("study-a", ["low","high","ultra"]),
        entry("study-b", ["medium","high"]),
        entry("hidden", ["low"],"hide"),
        entry("--invalid", ["low"]),
    ]}))


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def picker(self,settings=None):
        picker=ModelPicker(settings,lambda: None)
        picker.catalog=catalog()
        self.addCleanup(picker.close)
        return picker

    def test_validation_and_catalog(self):
        self.assertEqual(list(catalog()),["study-a","study-b"])
        for name in ("--help","a/b","a\nb","a; b",'"unsafe"',None):
            self.assertFalse(valid_model(name))
        self.assertTrue(valid_model("custom-2.0"))
        self.assertFalse(valid_effort('high"'))
        with self.assertRaises(ValueError):
            parse_catalog('{"models":[]}')

    def test_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            def settings():
                return QSettings(str(Path(tmp)/"local.ini"), QSettings.IniFormat)
            p=self.picker(settings())
            self.assertEqual(p.values(),("","low"))
            with self.assertRaises(ValueError):
                p.set_values("study-b","ultra")
            p.set_values("study-a","ultra")
            self.assertEqual(self.picker(settings()).values(),("study-a","ultra"))
            p.set_values("","")
            self.assertEqual(self.picker(settings()).values(),("",""))

    def test_filter_effort_and_cancel(self):
        p=self.picker()
        dialog=ModelDialog(p)
        self.addCleanup(dialog.close)
        dialog.search.setText("study-a")
        self.assertEqual(dialog.model,"study-a")
        self.assertFalse(dialog.levels["ultra"].isHidden())
        dialog.levels["ultra"].click()
        self.assertEqual(dialog.effort,"ultra")
        dialog.search.setText("study-b")
        self.assertEqual(dialog.effort,"")
        self.assertTrue(dialog.levels["ultra"].isHidden())
        dialog.search.setText("--unsafe")
        self.assertFalse(dialog.save.isEnabled())
        dialog.search.setText("unlisted-id")
        self.assertEqual(dialog.model,"unlisted-id")
        dialog.search.clear()
        QTest.keyClick(dialog.search,Qt.Key_Down)
        self.assertEqual(dialog.model,"study-a")
        dialog.reject()
        self.assertEqual(p.values(),("","low"))

    def test_offline_manual_choice(self):
        def unavailable():
            raise ValueError("not installed")
        p=ModelPicker(None,unavailable)
        self.addCleanup(p.close)
        dialog=ModelDialog(p)
        self.addCleanup(dialog.close)
        self.assertIn("CLI",dialog.status.text())
        dialog.search.setText("study-custom")
        self.assertEqual(dialog.model,"study-custom")
        self.assertTrue(dialog.save.isEnabled())
