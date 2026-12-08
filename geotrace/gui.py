import logging
import sys
from pathlib import Path
from threading import Event
from time import monotonic

import numpy as np
from PySide6 import QtCore, QtGui
from PySide6 import QtWidgets as Q

from geotrace.analysis import analyze, prepare
from geotrace.charts import ANOMALY, CORRECTED, RAW, Charts
from geotrace.files import export_csv, export_gpx, flag_text, read_track
from geotrace.model import PROFILES, Cancelled, Profile, TrackError, time_iso
from geotrace.report import METRICS, export_report, metric

STYLE_PATH = Path(__file__).with_name("theme.qss")
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
EXPORT_FORMATS = (
    ("Corrected GPX", "*.gpx", export_gpx),
    ("Corrected CSV", "*.csv", export_csv),
    ("Printable analysis report", "*.html", export_report),
)
SETTINGS = (
    (
        "Position noise σ",
        "m",
        "measurement_sigma",
        0.1,
        1000.0,
        2,
        0.5,
        "Standard deviation of position measurements on each axis.",
    ),
    (
        "Acceleration noise",
        "m²/s³",
        "acceleration_density",
        0.0001,
        1000.0,
        4,
        0.05,
        "Continuous white acceleration spectral density.",
    ),
    (
        "Innovation gate",
        "%",
        "gate_probability",
        90.0,
        99.999,
        3,
        0.1,
        "Nominal chi-square acceptance probability for two position dimensions.",
    ),
    (
        "High-speed limit",
        "m/s",
        "speed_limit",
        0.1,
        150.0,
        2,
        0.5,
        "Raw interval speeds above this threshold are flagged.",
    ),
    (
        "Stationary speed",
        "m/s",
        "stationary_speed",
        0.01,
        20.0,
        2,
        0.05,
        "Intervals at or below this speed count toward stationary time.",
    ),
    (
        "Gap threshold",
        "s",
        "gap_seconds",
        0.1,
        3600.0,
        2,
        1.0,
        "A longer interval without a position breaks the trajectory.",
    ),
)


class Task(QtCore.QThread):
    progress = QtCore.Signal(int, str)
    succeeded = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    cancelled = QtCore.Signal()

    def __init__(self, work, parent):
        super().__init__(parent)
        self.work = work
        self.stop = Event()

    def run(self):
        try:
            self.succeeded.emit(self.work(self.stop.is_set, self.progress.emit))
        except Cancelled:
            self.cancelled.emit()
        except (TrackError, OSError) as error:
            self.failed.emit(str(error))
        except Exception:
            logging.exception("Unexpected GeoTrace task error")
            self.failed.emit(
                "The operation ended unexpectedly. Try opening or running the track again."
            )


class BrandMark(Q.QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(40, 40)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor("#193b43"))
        painter.drawRoundedRect(self.rect(), 10, 10)
        pen = QtGui.QPen(QtGui.QColor(CORRECTED), 2)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(
            QtGui.QPolygonF(
                [
                    QtCore.QPointF(9, 28),
                    QtCore.QPointF(17, 15),
                    QtCore.QPointF(24, 22),
                    QtCore.QPointF(31, 11),
                ]
            )
        )
        painter.setBrush(QtGui.QColor(CORRECTED))
        painter.drawEllipse(QtCore.QPointF(9, 28), 1.4, 1.4)
        painter.drawEllipse(QtCore.QPointF(31, 11), 1.4, 1.4)


class AnomalyTable(QtCore.QAbstractTableModel):
    HEADERS = ("Sample", "Timestamp (UTC)", "Detected issue", "Outcome")

    def __init__(self, parent):
        super().__init__(parent)
        self.result = None
        self.rows = []

    def update(self, result):
        self.beginResetModel()
        self.result = result
        self.rows = np.flatnonzero(result.flags) if result is not None else []
        self.endResetModel()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role):
        if (
            orientation == QtCore.Qt.Orientation.Horizontal
            and role == QtCore.Qt.ItemDataRole.DisplayRole
        ):
            return self.HEADERS[section]
        return None

    def data(self, index, role):
        if not index.isValid() or role not in (
            QtCore.Qt.ItemDataRole.DisplayRole,
            QtCore.Qt.ItemDataRole.ToolTipRole,
        ):
            return None
        row = self.rows[index.row()]
        result = self.result
        sample = result.track.samples[row]
        match index.column():
            case 0:
                return str(sample.source_row)
            case 1:
                return time_iso(sample.time)
            case 2:
                label = flag_text(result.flags[row])
                if row in result.gaps:
                    label += f" ({result.gaps[row][1]:g} s)"
                return label
            case 3:
                return result.status[row].title()
        return None


def label(text, style=""):
    widget = Q.QLabel(text)
    widget.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    if style:
        widget.setObjectName(style)
    return widget


def button(text, style="", checkable=False):
    widget = Q.QPushButton(text)
    widget.setCheckable(checkable)
    widget.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    if style:
        widget.setObjectName(style)
    return widget


def distance_metric(metres):
    return metric(metres / 1000, "km") if metres >= 1000 else metric(metres, "m")


def panel():
    widget = Q.QFrame()
    widget.setObjectName("panel")
    return widget


class Window(Q.QMainWindow):
    def __init__(self, filename=None, load_example=True):
        super().__init__()
        self.setWindowTitle("GeoTrace · GPS Track Correction")
        self.setAcceptDrops(True)
        self.resize(1320, 900)
        self.setMinimumSize(960, 700)
        self.data = self.result = self.task = self.source_path = None
        self.closing = False
        self.charts = Charts()
        self.charts.anomalies.sigClicked.connect(self.marker_clicked)
        self.charts.gaps.sigClicked.connect(self.marker_clicked)
        self.charts.gap_times.sigClicked.connect(self.marker_clicked)
        self.parameters = {}
        self.stat_cells = {}
        self.job_status = ""
        self.build()
        self.choose_preset("Walking")
        self.update_buttons()
        if filename is not None:
            QtCore.QTimer.singleShot(0, lambda: self.open_track(Path(filename)))
        elif load_example:
            QtCore.QTimer.singleShot(0, lambda: self.open_example(auto_correct=True))

    def build(self):
        surface = Q.QWidget()
        surface.setObjectName("surface")
        self.setCentralWidget(surface)
        outer = Q.QVBoxLayout(surface)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.header())

        content = Q.QHBoxLayout()
        content.setContentsMargins(20, 18, 20, 16)
        content.setSpacing(16)
        content.addWidget(self.sidebar())
        content.addWidget(self.workspace(), 1)
        outer.addLayout(content, 1)

        footer = Q.QFrame()
        footer.setObjectName("footer")
        footer_layout = Q.QHBoxLayout(footer)
        footer_layout.setContentsMargins(20, 7, 20, 7)
        self.status = label("Import a track to begin.", "secondary")
        self.status.setAccessibleName("Application status")
        footer_layout.addWidget(self.status, 1)
        footer_layout.addWidget(label("WGS84  •  Local metric coordinates", "muted"))
        outer.addWidget(footer)

    def header(self):
        widget = Q.QFrame()
        widget.setObjectName("header")
        layout = Q.QHBoxLayout(widget)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(12)
        layout.addWidget(BrandMark())
        names = Q.QVBoxLayout()
        names.setSpacing(1)
        names.addWidget(label("GeoTrace", "brand"))
        names.addWidget(label("GPS track correction", "secondary"))
        layout.addLayout(names)
        layout.addStretch()
        self.example_button = button("Open example")
        self.example_button.clicked.connect(lambda: self.open_example())
        layout.addWidget(self.example_button)
        self.import_button = button("Import track", "primary")
        self.import_button.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        self.import_button.clicked.connect(self.open_dialog)
        layout.addWidget(self.import_button)
        return widget

    def sidebar(self):
        column = Q.QWidget()
        column.setFixedWidth(290)
        layout = Q.QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        source = panel()
        source_layout = Q.QVBoxLayout(source)
        source_layout.setContentsMargins(14, 12, 14, 12)
        source_layout.setSpacing(6)
        source_layout.addWidget(label("SOURCE TRACK", "section"))
        self.filename = label("No track loaded", "filename")
        self.filename.setWordWrap(True)
        source_layout.addWidget(self.filename)
        self.file_details = label("GPX or CSV · regional 2D tracks", "secondary")
        self.file_details.setWordWrap(True)
        source_layout.addWidget(self.file_details)
        self.drop_button = button("Drop a GPX or CSV file here", "drop")
        self.drop_button.clicked.connect(self.open_dialog)
        source_layout.addWidget(self.drop_button)
        layout.addWidget(source)

        controls = panel()
        controls_layout = Q.QVBoxLayout(controls)
        controls_layout.setContentsMargins(14, 12, 14, 12)
        controls_layout.setSpacing(9)
        controls_layout.addWidget(label("CORRECTION SETTINGS", "section"))
        presets = Q.QHBoxLayout()
        presets.setSpacing(4)
        self.presets = Q.QButtonGroup(self)
        for name in PROFILES:
            preset = button(name, "preset", checkable=True)
            self.presets.addButton(preset)
            preset.clicked.connect(lambda checked=False, selected=name: self.choose_preset(selected))
            presets.addWidget(preset, 1)
        controls_layout.addLayout(presets)

        form = Q.QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(4)
        for row, (title, units, key, minimum, maximum, decimals, step, tooltip) in enumerate(SETTINGS):
            spin = Q.QDoubleSpinBox()
            spin.setRange(minimum, maximum)
            spin.setDecimals(decimals)
            spin.setSingleStep(step)
            spin.setSuffix(" " + units)
            spin.setGroupSeparatorShown(False)
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(title)
            spin.setToolTip(tooltip)
            spin.valueChanged.connect(self.settings_changed)
            self.parameters[key] = spin
            heading = label(title, "secondary")
            heading.setToolTip(tooltip)
            heading.setBuddy(spin)
            form.addWidget(heading, row, 0)
            form.addWidget(spin, row, 1)
        controls_layout.addLayout(form)

        self.smooth = Q.QCheckBox("RTS smoothing")
        self.smooth.setToolTip("Use later observations to refine earlier estimates within each block.")
        self.smooth.toggled.connect(self.settings_changed)
        controls_layout.addWidget(self.smooth)
        self.run_button = button("Run correction", "primary")
        self.run_button.clicked.connect(self.run_correction)
        controls_layout.addWidget(self.run_button)
        layout.addWidget(controls)

        comparison = panel()
        comparison_layout = Q.QGridLayout(comparison)
        comparison_layout.setContentsMargins(14, 12, 14, 12)
        comparison_layout.setHorizontalSpacing(4)
        comparison_layout.setVerticalSpacing(7)
        comparison_layout.addWidget(label("STATISTICS", "section"), 0, 0, 1, 3)
        for col, title in enumerate(("Metric", "Original", "Corrected")):
            item = label(title, "muted")
            if col:
                item.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
            comparison_layout.addWidget(item, 1, col)
        for row, (title, key, units) in enumerate(METRICS[:-1], 2):
            comparison_layout.addWidget(label(title, "secondary"), row, 0)
            values = []
            for col in (1, 2):
                stat = label("—", "estimate" if col == 2 else "stat")
                stat.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
                comparison_layout.addWidget(stat, row, col)
                values.append(stat)
            self.stat_cells[key] = (units, values)
        layout.addWidget(comparison)
        layout.addStretch()
        self.export_button = button("Export results")
        menu = Q.QMenu(self.export_button)
        for title, suffix, exporter in EXPORT_FORMATS:
            menu.addAction(title, lambda t=title, s=suffix, e=exporter: self.export_dialog(t, s, e))
        self.export_button.setMenu(menu)
        self.export_button.setFixedWidth(290)

        scroll = Q.QScrollArea()
        scroll.setObjectName("sidebarScroll")
        scroll.setWidget(column)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(305)
        scroll.setFrameShape(Q.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sidebar = Q.QWidget()
        sidebar_layout = Q.QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(8)
        sidebar_layout.addWidget(scroll, 1)
        sidebar_layout.addWidget(self.export_button, alignment=QtCore.Qt.AlignmentFlag.AlignLeft)
        return sidebar

    def workspace(self):
        area = Q.QWidget()
        layout = Q.QVBoxLayout(area)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        cards = Q.QHBoxLayout()
        cards.setSpacing(12)
        self.cards = {}
        for name in ("Original distance", "Corrected distance", "Rejected samples", "Recording gaps"):
            card = panel()
            card_layout = Q.QVBoxLayout(card)
            card_layout.setContentsMargins(14, 10, 14, 10)
            card_layout.setSpacing(4)
            card_layout.addWidget(label(name, "secondary"))
            value = label("—", "metric")
            value.setProperty("accent", name == "Corrected distance")
            card_layout.addWidget(value)
            self.cards[name] = value
            cards.addWidget(card, 1)
        layout.addLayout(cards)

        trajectory = panel()
        trajectory_layout = Q.QVBoxLayout(trajectory)
        trajectory_layout.setContentsMargins(14, 12, 14, 7)
        trajectory_layout.setSpacing(7)
        toolbar = Q.QHBoxLayout()
        toolbar.setSpacing(10)
        toolbar.addWidget(label("Trajectory", "title"))
        toolbar.addStretch()
        for key, title, color in (
            ("raw", "Original", RAW),
            ("corrected", "Corrected", CORRECTED),
            ("flags", "Anomalies / gaps", ANOMALY),
        ):
            toggle = Q.QCheckBox(title)
            toggle.setStyleSheet(f"QCheckBox {{ color: {color}; }}")
            toggle.setChecked(True)
            toggle.toggled.connect(lambda checked, layer=key: self.charts.set_layer(layer, checked))
            toolbar.addWidget(toggle)
        fit = button("Fit view", "small")
        fit.clicked.connect(self.charts.fit)
        toolbar.addWidget(fit)
        trajectory_layout.addLayout(toolbar)
        trajectory_layout.addWidget(self.charts.map, 1)
        self.map_context = label("Scroll to zoom · Drag to pan · Equal metric axes", "muted")
        trajectory_layout.addWidget(self.map_context)
        layout.addWidget(trajectory, 3)

        details = panel()
        details_layout = Q.QVBoxLayout(details)
        details_layout.setContentsMargins(14, 8, 14, 8)
        details_layout.setSpacing(6)
        tabs = Q.QHBoxLayout()
        group = Q.QButtonGroup(self)
        self.tab_buttons = []
        self.details = Q.QStackedWidget()
        for index, name in enumerate(("Speed over time", "Anomalies")):
            tab = button(name, "tab", checkable=True)
            tab.setChecked(index == 0)
            tab.clicked.connect(lambda checked, current=index: self.details.setCurrentIndex(current))
            group.addButton(tab)
            tabs.addWidget(tab)
            self.tab_buttons.append(tab)
        tabs.addStretch()
        self.progress = Q.QProgressBar()
        self.progress.setFixedWidth(105)
        self.progress.setRange(0, 100)
        self.progress.hide()
        tabs.addWidget(self.progress)
        self.cancel_button = button("Cancel", "small")
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel_task)
        tabs.addWidget(self.cancel_button)
        self.details.addWidget(self.charts.speed)
        self.anomalies = AnomalyTable(self)
        table = Q.QTableView()
        table.setModel(self.anomalies)
        table.setAccessibleName("Track anomalies")
        table.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(Q.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, Q.QHeaderView.ResizeMode.Stretch)
        table.selectionModel().currentRowChanged.connect(self.describe_anomaly)
        table.clicked.connect(self.describe_anomaly)
        self.details.addWidget(table)
        details_layout.addLayout(tabs)
        details_layout.addWidget(self.details, 1)
        layout.addWidget(details, 2)
        return area

    def profile(self):
        settings = {key: widget.value() for key, widget in self.parameters.items()}
        settings["gate_probability"] /= 100
        return Profile(**settings, smooth=self.smooth.isChecked())

    def choose_preset(self, name):
        profile = PROFILES[name]
        for key, widget in self.parameters.items():
            value = getattr(profile, key)
            with QtCore.QSignalBlocker(widget):
                widget.setValue(value * 100 if key == "gate_probability" else value)
        with QtCore.QSignalBlocker(self.smooth):
            self.smooth.setChecked(profile.smooth)
        for preset in self.presets.buttons():
            if preset.text() == name:
                preset.setChecked(True)
        self.settings_changed()

    def settings_changed(self):
        current = self.profile()
        matching = next((name for name, profile in PROFILES.items() if current == profile), None)
        self.presets.setExclusive(False)
        for preset in self.presets.buttons():
            preset.setChecked(preset.text() == matching)
        self.presets.setExclusive(True)
        if self.result is not None and not self.task:
            self.status.setText(
                "Settings changed. Run correction to apply them."
                if current != self.result.profile
                else self.job_status
            )

    def update_buttons(self):
        busy = self.task is not None
        for widget in (
            self.import_button,
            self.example_button,
            self.drop_button,
            self.smooth,
            *self.parameters.values(),
            *self.presets.buttons(),
        ):
            widget.setEnabled(not busy)
        self.run_button.setEnabled(not busy and self.data is not None)
        self.export_button.setEnabled(not busy and self.result is not None)
        self.cancel_button.setVisible(busy)
        self.progress.setVisible(busy)

    def start_task(self, work, deliver, message):
        if self.task:
            return
        self.status.setText(message)
        self.progress.setValue(0)
        self.cancel_button.setEnabled(True)
        self.task = Task(work, self)
        self.task.progress.connect(self.on_progress)
        self.task.succeeded.connect(deliver)
        self.task.failed.connect(self.show_error)
        self.task.cancelled.connect(self.on_cancelled)
        self.task.finished.connect(self.finish_task)
        self.update_buttons()
        self.task.start()

    @QtCore.Slot(int, str)
    def on_progress(self, percent, message):
        if self.task and not self.task.stop.is_set():
            self.progress.setValue(percent)
            self.status.setText(message)

    @QtCore.Slot()
    def finish_task(self):
        task, self.task = self.task, None
        task.deleteLater()
        self.update_buttons()
        if self.closing:
            self.close()

    def cancel_task(self):
        if self.task:
            self.task.stop.set()
            self.cancel_button.setEnabled(False)
            self.status.setText("Cancelling…")

    @QtCore.Slot()
    def on_cancelled(self):
        self.cancel_button.setEnabled(True)
        self.status.setText("Operation cancelled.")

    @QtCore.Slot(str)
    def show_error(self, message):
        self.status.setText(message)
        if not self.closing:
            Q.QMessageBox.warning(self, "GeoTrace", message)

    def closeEvent(self, event):
        if self.task:
            self.closing = True
            self.cancel_task()
            event.ignore()
        else:
            event.accept()

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.task and len(urls) == 1 and urls[0].isLocalFile():
            if Path(urls[0].toLocalFile()).suffix.lower() in (".gpx", ".csv"):
                event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if not self.task and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            self.open_track(Path(urls[0].toLocalFile()))

    def open_dialog(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Import a GPS track", "", "GPS tracks (*.gpx *.csv)"
        )
        if path:
            self.open_track(Path(path))

    def open_example(self, auto_correct=False):
        self.open_track(EXAMPLES / "harbor-loop.gpx", example=True, auto_correct=auto_correct)

    def open_track(self, path, example=False, auto_correct=False):
        profile = self.profile()

        def work(cancelled, progress):
            progress(2, "Validating the track")
            track = read_track(path, cancelled)
            progress(4, "Projecting WGS84 positions")
            data = prepare(track, cancelled)
            result = analyze(data, profile, cancelled, progress) if auto_correct else None
            return data, result, example, path

        self.start_task(work, self.track_loaded, f"Opening {path.name}…")

    @QtCore.Slot(object)
    def track_loaded(self, payload):
        if self.closing:
            return
        self.data, self.result, example, self.source_path = payload
        title = "Harbor loop (synthetic)" if example else self.data.track.name
        self.filename.setText(
            self.filename.fontMetrics().elidedText(title, QtCore.Qt.TextElideMode.ElideMiddle, 250)
        )
        self.filename.setToolTip(title)
        segments = len(np.unique(self.data.segments))
        self.file_details.setText(
            f"{len(self.data.times):,} samples  ·  {segments:,} source segment{'s' if segments != 1 else ''}"
        )
        self.display()
        if self.result is None:
            self.job_status = "Track loaded. Run correction to compare trajectories."
            self.status.setText(self.job_status)

    def run_correction(self):
        profile = self.profile()
        data = self.data
        self.start_task(
            lambda cancelled, progress: analyze(data, profile, cancelled, progress),
            self.analysis_completed,
            "Starting track correction…",
        )

    @QtCore.Slot(object)
    def analysis_completed(self, result):
        if not self.closing:
            self.result = result
            self.display()

    def display(self):
        result = self.result
        profile = result.profile if result is not None else self.profile()
        raw_stats, gap_count = self.charts.display(self.data, profile, result)
        self.anomalies.update(result)
        if result is None:
            self.job_status = "Track loaded."
            self.tab_buttons[1].setText("Anomalies")
        else:
            self.job_status = "Analysis complete. Corrected positions are model estimates."
            self.tab_buttons[1].setText(f"Anomalies ({len(self.anomalies.rows):,})")
        for key, value in (
            ("Original distance", distance_metric(raw_stats.distance_m)),
            (
                "Corrected distance",
                distance_metric(result.corrected_stats.distance_m) if result else "—",
            ),
            ("Rejected samples", f"{int((result.status == 'rejected').sum()):,}" if result else "—"),
            ("Recording gaps", f"{gap_count:,}"),
        ):
            self.cards[key].setText(value)
        for key, (units, widgets) in self.stat_cells.items():
            for i, widget in enumerate(widgets):
                source = raw_stats if i == 0 else (result.corrected_stats if result else None)
                widget.setText(metric(getattr(source, key), units) if source else "—")
        self.status.setText(self.job_status)

    def marker_clicked(self, item, points, event):
        if points:
            self.describe_sample(points[0].data())

    @QtCore.Slot(QtCore.QModelIndex)
    def describe_anomaly(self, index):
        if index.isValid():
            self.describe_sample(self.anomalies.rows[index.row()])

    def describe_sample(self, i):
        if self.result is not None:
            sample = self.result.track.samples[i]
            description = flag_text(self.result.flags[i]) or "Recording gap endpoint"
            if i in self.result.gaps:
                description += f" ({self.result.gaps[i][1]:g} s)"
            self.status.setText(f"Sample {sample.source_row} · {time_iso(sample.time)} · {description}")
        elif self.data is not None:
            sample = self.data.track.samples[i]
            self.status.setText(
                f"Sample {sample.source_row} · {time_iso(sample.time)} · Recording gap endpoint"
            )

    def export_dialog(self, title, pattern, exporter):
        extension = pattern[1:]
        proposed = Path(self.result.track.name).stem + "-geotrace" + extension
        dialog = Q.QFileDialog(self, title)
        dialog.setAcceptMode(Q.QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter(f"{title} ({pattern})")
        dialog.setDefaultSuffix(extension[1:])
        dialog.selectFile(proposed)
        if dialog.exec():
            self.save_export(Path(dialog.selectedFiles()[0]), exporter)

    def save_export(self, path, exporter):
        if self.source_path is not None and path.resolve() == self.source_path.resolve():
            self.show_error("Choose a different export path to preserve the original file.")
            return
        result = self.result

        def work(cancelled, progress):
            progress(30, "Writing export")
            exporter(path, result, cancelled)
            return path

        self.start_task(work, self.export_completed, "Preparing export…")

    @QtCore.Slot(object)
    def export_completed(self, path):
        self.status.setText(f"Saved {path.name}")


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    app = Q.QApplication([sys.argv[0]])
    app.setApplicationName("GeoTrace")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE_PATH.read_text(encoding="utf-8"))
    smoke = argv == ["--smoke-test"]
    window = Window(argv[0] if argv and not smoke else None)
    window.show()
    if smoke:
        deadline = monotonic() + 15
        timer = QtCore.QTimer(window)

        def check_startup():
            if window.result is not None and window.task is None:
                result = window.result
                ok = len(result.gaps) == 1 and np.count_nonzero(result.status == "rejected") >= 1
                app.exit(0 if ok else 1)
            elif monotonic() >= deadline:
                window.cancel_task()
                app.exit(1)

        timer.timeout.connect(check_startup)
        timer.start(50)
    return app.exec()
