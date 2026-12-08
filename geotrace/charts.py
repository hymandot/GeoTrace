import numpy as np
import pyqtgraph as pg

from geotrace.anomalies import Flag, recording_blocks
from geotrace.statistics import statistics

RAW = "#87a2bf"
CORRECTED = "#49e6c6"
ANOMALY = "#ffb46f"
PANEL = "#101b2c"


def plot_widget(x_label, y_label, equal=False):
    plot = pg.PlotWidget(background=PANEL)
    plot.setLabel("bottom", x_label, color="#a7b9ce")
    plot.setLabel("left", y_label, color="#a7b9ce")
    plot.showGrid(x=True, y=True, alpha=0.2)
    plot.setMenuEnabled(False)
    plot.hideButtons()
    plot.getViewBox().setAspectLocked(equal)
    plot.getViewBox().setLimits(minXRange=0.05, minYRange=0.05)
    for position in ("left", "bottom"):
        axis = plot.getAxis(position)
        axis.setPen("#52647a")
        axis.setTextPen("#a7b9ce")
        axis.enableAutoSIPrefix(False)
    return plot


def disconnected(x, y, starts):
    indexes = np.arange(len(x)) + starts.cumsum() - int(starts[0])
    expanded_x = np.full(indexes[-1] + 1, np.nan)
    expanded_y = expanded_x.copy()
    expanded_x[indexes] = x
    expanded_y[indexes] = y
    return expanded_x, expanded_y


def route_curve(plot, color, width):
    return plot.plot(pen=pg.mkPen(color, width=width), connect="finite")


def draw_series(curve, x, y, starts):
    expanded_x, expanded_y = disconnected(x, y, starts)
    curve.setData(expanded_x, expanded_y)


def draw_singletons(markers, x, y, starts):
    available = np.isfinite(y)
    connected = available[1:] & available[:-1] & ~starts[1:]
    isolated = available & ~np.r_[False, connected] & ~np.r_[connected, False]
    markers.setData(x[isolated], y[isolated])


class Charts:
    def __init__(self):
        self.map = plot_widget("Easting (m)", "Northing (m)", equal=True)
        self.speed = plot_widget("Elapsed time (s)", "Speed (m/s)")
        self.map.setMinimumHeight(240)
        self.speed.setMinimumHeight(125)
        self.raw_route = route_curve(self.map, RAW, 1.4)
        self.corrected_route = route_curve(self.map, CORRECTED, 2.8)
        self.raw_speed = route_curve(self.speed, RAW, 1.4)
        self.corrected_speed = route_curve(self.speed, CORRECTED, 2)
        self.singletons = {}
        for name, plot, color in (
            ("raw_route", self.map, RAW),
            ("corrected_route", self.map, CORRECTED),
            ("raw_speed", self.speed, RAW),
            ("corrected_speed", self.speed, CORRECTED),
        ):
            marker = pg.ScatterPlotItem(size=5, brush=pg.mkBrush(color), pen=None)
            self.singletons[name] = marker
            plot.addItem(marker)
        self.anomalies = pg.ScatterPlotItem(
            size=7, pen=pg.mkPen(ANOMALY, width=1), brush=pg.mkBrush("#312735")
        )
        self.gaps = pg.ScatterPlotItem(
            symbol="d", size=13, pen=pg.mkPen(ANOMALY, width=1.5), brush=pg.mkBrush("#4e3633")
        )
        self.gap_times = pg.ScatterPlotItem(
            symbol="d", size=9, pen=pg.mkPen(ANOMALY), brush=pg.mkBrush("#4e3633")
        )
        self.map.addItem(self.anomalies)
        self.map.addItem(self.gaps)
        self.speed.addItem(self.gap_times)

    def draw(self, name, x, y, starts):
        draw_series(getattr(self, name), x, y, starts)
        draw_singletons(self.singletons[name], x, y, starts)

    def set_layer(self, name, visible):
        layers = {
            "raw": (
                self.raw_route,
                self.raw_speed,
                self.singletons["raw_route"],
                self.singletons["raw_speed"],
            ),
            "corrected": (
                self.corrected_route,
                self.corrected_speed,
                self.singletons["corrected_route"],
                self.singletons["corrected_speed"],
            ),
            "flags": (self.anomalies, self.gaps, self.gap_times),
        }
        for item in layers[name]:
            item.setVisible(visible)

    def fit(self):
        for plot in (self.map, self.speed):
            plot.getViewBox().autoRange(padding=0.07)

    def display(self, prepared, profile, result=None, fit=True):
        if result is None:
            starts, gaps = recording_blocks(
                prepared.times, prepared.segments, prepared.observed, profile.gap_seconds
            )
            raw_stats, raw_speed = statistics(
                prepared.times, prepared.lon_lat, starts, profile.stationary_speed
            )
        else:
            starts, gaps, raw_speed = result.raw_starts, result.gaps, result.raw_speed
            raw_stats = result.raw_stats

        elapsed = prepared.times - prepared.times.min()
        self.draw("raw_speed", elapsed, raw_speed, starts)
        self.draw("raw_route", *prepared.raw_xy.T, starts)
        if result is None:
            for name in ("corrected_route", "corrected_speed"):
                getattr(self, name).setData([], [])
                self.singletons[name].setData([], [])
            self.anomalies.setData([], [])
        else:
            self.draw("corrected_route", *result.corrected_xy.T, result.corrected_starts)
            self.draw("corrected_speed", elapsed, result.corrected_speed, result.corrected_starts)
            flag_mask = int(Flag.HIGH_SPEED | Flag.JUMP | Flag.STATIONARY_JITTER | Flag.INNOVATION)
            indexes = np.flatnonzero(((result.flags & flag_mask) != 0) & prepared.observed)
            self.anomalies.setData(*prepared.raw_xy[indexes].T, data=indexes.tolist())
        ends = np.array(list(gaps), dtype=int)
        endpoints = np.array(
            list(dict.fromkeys(i for right, (left, _) in gaps.items() for i in (left, right))),
            dtype=int,
        )
        endpoints = endpoints[prepared.observed[endpoints]]
        self.gaps.setData(*prepared.raw_xy[endpoints].T, data=endpoints.tolist())
        self.gap_times.setData(elapsed[ends], np.zeros(len(ends)), data=ends.tolist())
        if fit:
            self.fit()
        return raw_stats, len(gaps)
