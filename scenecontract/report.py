"""A single page report that a client or reviewer can open without any tools."""
from html import escape

STYLE = """
body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;
color:#1d2326;background:#fff}h1{font-size:1.5rem}h2{font-size:1.15rem;margin-top:2rem}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:.35rem .6rem;border-bottom:1px solid #d5dadd;text-align:right}
th:first-child,td:first-child{text-align:left}.wrap{overflow-x:auto}
.v{font-weight:600;padding:.1rem .5rem;border-radius:.3rem;font-size:.85em}
.PASS{background:#d9f0e1;color:#0c5229}.FAIL{background:#fbdcd8;color:#8a1a0d}
.INCONCLUSIVE{background:#fcebc5;color:#6b4700}td.FAIL,td.INCONCLUSIVE{font-weight:600}
small{color:#55616a}
"""


def badge(verdict):
    return f'<span class="v {verdict}">{verdict}</span>'


def write_html(report, path):
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport "
           f"content='width=device-width'><title>SceneContract: {escape(report['scene'])}</title>"
           f"<style>{STYLE}</style><h1>{escape(report['scene'])} {badge(report['verdict'])}</h1>"]
    out += [f"<p><strong>Note.</strong> {escape(w)}</p>" for w in report["warnings"]]
    broken = [f"{r['name']}: {f}" for r in report["behaviours"] for f in r["findings"]]
    broken += [f"{name} is not where the approved revision had it"
               for name, c in (report["changed_since_baseline"] or {}).items()
               if c["verdict"] == "FAIL"]
    if broken:
        out.append("<h2>What broke</h2><ul>" + "".join(f"<li>{escape(f)}" for f in broken)
                   + "</ul>")
    for b, r in zip(report["contract"]["behaviours"], report["behaviours"], strict=True):
        unit, factor = ("mm", 1000) if b["edit"] == "translate" else ("°", 1)
        verb = "Move" if b["edit"] == "translate" else "Turn"
        out.append(f"<h2>{escape(b['name'])} {badge(r['verdict'])}</h2><p>{verb} "
                   f"<strong>{escape(b['control'])}</strong> on world {escape(str(b['axis']))}"
                   + (f", clip {escape(str(b['clip']))}" if report["blender"] is None else "") +
                   f". Allowed error "
                   f"{b['tolerance_m'] * 1000:g} mm.</p>")
        heads = [(b["control"], "control")] + [(n, "follows") for n in b["follow"]] + \
                [(n, "stays") for n in b["fixed"]]
        out.append("<div class=wrap><table><tr><th>Edit" + "".join(
            f"<th>{escape(n)}<br><small>{role}, error mm</small>" for n, role in heads))
        for s in r["samples"]:
            label = "Back to start" if s["return_to_start"] else f"{s['value'] * factor:.4g} {unit}"
            out.append(f"<tr><td>{label}" + "".join(
                f"<td class={s['objects'][n]['verdict']}>{s['objects'][n]['error_m'] * 1000:.3f}"
                for n, _ in heads))
        out.append(f"</table></div><p><small>Only these positions were tested. The largest "
                   f"untested gap is {r['largest_untested_gap'] * factor:g} {unit}.</small></p>")
    if report["changed_since_baseline"] is not None:
        out.append("<h2>Starting pose against the approved revision</h2><div class=wrap><table>"
                   "<tr><th>Object<th>Difference mm<th>Result")
        for name, c in report["changed_since_baseline"].items():
            size = "missing" if c["error_m"] is None else f"{c['error_m'] * 1000:.3f}"
            out.append(f"<tr><td>{escape(name)}<td>{size}<td>{badge(c['verdict'])}")
        out.append("</table></div>")
    out.append(f"<p><small>{escape(report['tool'])}, "
               + (f"Blender {escape(report['blender'])}" if report["blender"] else "read without Blender") +
               f". Scene "
               f"SHA-256 {report['scene_sha256']}. A pass covers the listed parts and positions "
               f"only.</small></p></html>")
    with open(path, "x", encoding="utf8") as file:
        file.write("\n".join(out))


def write_comparison(report, path):
    """The page for an export compared with its scene."""
    rows, title = report["parts"], f"{report['export']} against {report['scene']}"
    passed = sum(r["verdict"] == "PASS" for r in rows.values())
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport "
           f"content='width=device-width'><title>SceneContract: {escape(title)}</title>"
           f"<style>{STYLE}</style><h1>{escape(title)} {badge(report['verdict'])}</h1>"
           f"<p>{passed} of {len(rows)} parts match the scene within {report['tolerance_m'] * 1000:g} mm.</p>"]
    out += [f"<p><strong>Note.</strong> {escape(w)}</p>" for w in report["warnings"]]
    if report["findings"]:
        out.append("<h2>What was found</h2><ul>" + "".join(
            f"<li>{escape(f)}" for f in report["findings"]) + "</ul>")
    bad = sorted((n for n in rows if rows[n]["verdict"] != "PASS"),
                 key=lambda n: -(rows[n]["place_error_m"] or 0))
    if bad:
        def mm(value):
            return "" if value is None else f"{value * 1000:.3f}"
        out.append("<div class=wrap><table><tr><th>Part<th>Problem<th>Out of place mm<th>Worst frame"
                   "<th>Shape difference mm")
        out += [f"<tr><td>{escape(n)}<td>{escape(rows[n]['problem'] or 'too close to call')}<td>"
                f"{mm(rows[n]['place_error_m'])}<td>{rows[n]['frame'] or ''}"
                f"<td>{mm(rows[n]['shape_error_m'])}" for n in bad[:200]]
        out.append("</table></div>")
        if len(bad) > 200:
            out.append(f"<p>{len(bad) - 200} more are in report.json.</p>")
    out.append(f"<p><small>{escape(report['tool'])}, Blender {escape(report['blender'])}. "
               f"{len(report['frames'])} frames from {report['frames'][0]} to {report['frames'][-1]}. "
               f"Scene SHA-256 {report['scene_sha256']}. Export SHA-256 {report['export_sha256']}. "
               f"Materials and appearance were not checked.</small></p></html>")
    with open(path, "x", encoding="utf8") as file:
        file.write("\n".join(out))
