import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from geotrace.files import export_csv, export_gpx, read_track
from geotrace.gui import EXAMPLES, STYLE_PATH, Window
from geotrace.model import check_cancel
from geotrace.report import export_report


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE_PATH.read_text(encoding="utf-8"))

    def setUp(self):
        self.window = Window(load_example=False)
        self.window.show()
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window.close()
        self.wait_for(lambda: self.window.task is None)
        self.window.deleteLater()
        self.app.processEvents()

    def wait_for(self, condition):
        deadline = monotonic() + 10
        while not condition() and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        self.assertTrue(condition(), self.window.status.text())

    def open_example(self):
        self.window.open_example()
        self.wait_for(lambda: self.window.task is None)

    def test_drag_drop_correct_compare_and_export(self):
        path = EXAMPLES / "harbor-loop.gpx"
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(str(path))])
        event = QtGui.QDropEvent(
            QtCore.QPointF(30, 30),
            QtCore.Qt.DropAction.CopyAction,
            mime,
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        self.window.dropEvent(event)
        self.wait_for(lambda: self.window.task is None)
        self.assertIsNone(self.window.result)
        self.assertNotEqual(self.window.cards["Original distance"].text(), "—")
        self.assertFalse(self.window.export_button.isEnabled())
        self.window.run_button.click()
        self.wait_for(lambda: self.window.task is None)
        self.assertGreater(self.window.anomalies.rowCount(), 0)
        self.assertEqual(self.window.cards["Recording gaps"].text(), "1")
        self.assertTrue(self.window.export_button.isEnabled())

        self.window.tab_buttons[1].click()
        self.assertEqual(self.window.details.currentIndex(), 1)
        table = self.window.details.currentWidget()
        self.assertEqual(table.accessibleName(), "Track anomalies")
        table.setCurrentIndex(self.window.anomalies.index(0, 0))
        QtTest.QTest.keyClick(table, QtCore.Qt.Key.Key_Down)
        index = table.currentIndex()
        self.assertEqual(index.row(), 1)
        sample = self.window.result.track.samples[self.window.anomalies.rows[index.row()]]
        self.assertIn(f"Sample {sample.source_row} ·", self.window.status.text())
        self.window.charts.set_layer("raw", False)
        self.assertFalse(self.window.charts.raw_route.isVisible())
        self.window.charts.fit()
        self.assertEqual(self.window.charts.map.getViewBox().state["aspectLocked"], 1)

        with tempfile.TemporaryDirectory() as folder:
            for suffix, exporter in (
                (".gpx", export_gpx),
                (".csv", export_csv),
                (".html", export_report),
            ):
                with self.subTest(suffix=suffix):
                    exported = Path(folder) / ("result" + suffix)
                    self.window.save_export(exported, exporter)
                    self.wait_for(lambda: self.window.task is None)
                    self.assertTrue(exported.is_file())
                    if suffix in (".gpx", ".csv"):
                        self.assertEqual(len(read_track(exported).samples), len(self.window.data.times))
                    else:
                        self.assertIn("GeoTrace analysis", exported.read_text(encoding="utf-8"))

    def test_parameter_change_error_and_cancel(self):
        self.open_example()
        self.window.run_button.click()
        self.wait_for(lambda: self.window.task is None)
        previous = self.window.result
        self.window.choose_preset("Vehicle")
        self.assertIn("Settings changed", self.window.status.text())
        self.assertNotEqual(previous.profile, self.window.profile())

        with patch.object(QtWidgets.QMessageBox, "warning") as warn:
            self.window.open_track(Path("unavailable.gpx"))
            self.wait_for(lambda: self.window.task is None)
            warn.assert_called_once()
            self.assertIs(self.window.result, previous)
        with patch.object(QtWidgets.QMessageBox, "warning") as warn:
            self.window.save_export(self.window.source_path, export_gpx)
            warn.assert_called_once()
            self.assertIn("preserve the original file", self.window.status.text())

        started = Event()
        wait = Event()

        def wait_until_cancelled(cancelled, progress):
            started.set()
            while not cancelled():
                wait.wait(0.01)
            check_cancel(cancelled)

        self.window.start_task(wait_until_cancelled, self.fail, "Testing cancellation")
        self.wait_for(started.is_set)
        self.assertFalse(self.window.run_button.isEnabled())
        self.window.cancel_button.click()
        self.wait_for(lambda: self.window.task is None)
        self.assertEqual(self.window.status.text(), "Operation cancelled.")
        self.assertIs(self.window.result, previous)
