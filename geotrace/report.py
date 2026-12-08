from collections import Counter
from html import escape

from geotrace.anomalies import FLAG_LABELS
from geotrace.files import atomic_file
from geotrace.model import check_cancel, time_iso

METRICS = (
    ("Distance", "distance_m", "m"),
    ("Usable duration", "duration_s", "s"),
    ("Average speed", "average_mps", "m/s"),
    ("Maximum speed", "maximum_mps", "m/s"),
    ("Stationary time", "stationary_s", "s"),
    ("Usable intervals", "interval_count", ""),
)


def metric(value, units):
    if value is None:
        return "—"
    digits = 2 if units else 0
    return f"{value:,.{digits}f} {units}".strip()


def export_report(path, result, cancelled=lambda: False):
    check_cancel(cancelled)
    title = escape(result.track.name)
    metrics = "".join(
        f"<tr><th scope='row'>{label}</th><td>{metric(getattr(result.raw_stats, key), units)}</td>"
        f"<td>{metric(getattr(result.corrected_stats, key), units)}</td></tr>"
        for label, key, units in METRICS
    )
    counts = Counter(result.status)
    statuses = "".join(
        f"<tr><th scope='row'>{status.title()}</th><td>{counts[status]:,}</td></tr>"
        for status in ("unchanged", "corrected", "rejected", "estimated", "missing")
    )
    flags = "".join(
        f"<tr><th scope='row'>{name}</th><td>{int(((result.flags & flag) != 0).sum()):,}</td></tr>"
        for flag, name in FLAG_LABELS.items()
    )
    profile = result.profile
    entries = [
        ("Position noise σ", f"{profile.measurement_sigma:g} m"),
        ("Acceleration noise density", f"{profile.acceleration_density:g} m²/s³"),
        ("Innovation gate probability", f"{profile.gate_probability:.3%}"),
        ("High-speed threshold", f"{profile.speed_limit:g} m/s"),
        ("Stationary threshold", f"{profile.stationary_speed:g} m/s"),
        ("Gap threshold", f"{profile.gap_seconds:g} s"),
        ("RTS smoothing", "Enabled" if profile.smooth else "Disabled"),
        (
            "Projection",
            f"WGS84 azimuthal equidistant · {result.projection.latitude:.6f}°, "
            f"{result.projection.longitude:.6f}°",
        ),
    ]
    settings = "".join(
        f"<tr><th scope='row'>{name}</th><td>{value}</td></tr>" for name, value in entries
    )
    ordered_gaps = sorted(result.gaps.items())
    gap_rows = "".join(
        f"<tr><td>{time_iso(result.times[left])}</td><td>{time_iso(result.times[right])}</td>"
        f"<td>{elapsed:,.2f} s</td></tr>"
        for right, (left, elapsed) in ordered_gaps[:500]
    )
    gap_table = (
        "<table><thead><tr><th>From (UTC)</th><th>To (UTC)</th><th>Elapsed</th></tr></thead>"
        f"<tbody>{gap_rows}</tbody></table><p>Showing {min(len(ordered_gaps), 500):,} "
        f"of {len(ordered_gaps):,} recording gaps.</p>"
        if ordered_gaps
        else "<p>No intervals exceeded the configured gap threshold within source segments.</p>"
    )
    html = f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>GeoTrace analysis · {title}</title>
<style>
* {{ box-sizing: border-box; }} body {{ max-width: 860px; margin: 0 auto; padding: 40px 24px;
font: 15px/1.5 system-ui, sans-serif; color: #172539; }} h1 {{ font-size: 32px; margin: 0; }}
h2 {{ margin: 24px 0 8px; font-size: 19px; }} p {{ margin: 8px 0 12px; }}
header {{ border-top: 5px solid #177b72; padding-top: 14px; }} .note {{ color: #41566c; }}
table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
td, th {{ padding: 6px 10px; text-align: left; border-bottom: 1px solid #d5e0e8; }}
thead {{ background: #e7f2f1; }} tbody th {{ font-weight: 500; }}
.columns {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }}
@media (max-width: 600px) {{ .columns {{ grid-template-columns: 1fr; gap: 0; }} }}
@media print {{ body {{ padding: 0; }} tr {{ break-inside: avoid; }} h2 {{ break-after: avoid; }} }}
</style>
<body><header><h1>GeoTrace analysis</h1><p>{title} · {len(result.times):,} timestamped samples</p></header>
<h2>Trajectory comparison</h2>
<table><thead><tr><th>Metric</th><th>Original</th><th>Corrected</th></tr></thead><tbody>{metrics}</tbody></table>
<p class="note">Statistics use adjacent positions in the same continuous block. Duration sums usable
intervals. Average speed is distance divided by usable duration. Stationary time sums intervals at or
below the stationary speed threshold. The two versions can have different interval coverage.</p>
<div class="columns"><section><h2>Sample outcomes</h2><table><tbody>{statuses}</tbody></table></section>
<section><h2>Detected anomalies</h2><table><tbody>{flags}</tbody></table></section></div>
<h2>Recording gaps</h2>{gap_table}
<h2>Analysis settings</h2><table><tbody>{settings}</tbody></table>
<p class="note">Corrected positions are estimates from the supplied observations and motion model.
An independent reference is needed to assess accuracy on this track.</p></body></html>"""
    with atomic_file(path, "w") as stream:
        check_cancel(cancelled)
        stream.write(html)
        check_cancel(cancelled)
