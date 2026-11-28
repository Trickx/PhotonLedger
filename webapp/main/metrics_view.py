"""Star measurement on the session page (medians, conspicuous lights) and in the session list; the course
over the night comes from timeline_view."""
from __future__ import annotations

from flask import current_app

from webapp.archive import metrics

REASONS = {"clouds": "wenige Sterne (Wolken, Dunst, Tau?)", "fwhm": "FWHM erhöht (Seeing, Fokus?)",
           "ecc": "Sterne länglich (Nachführung, Wind?)", "guide": "Guiding schlecht (PHD2)"}


_ARCHIVE_BASE: dict = {}


def archive_baselines() -> dict:
    """Baselines over the whole archive per camera + focal length + filter (the "rig overall" comparison).
    Computed once per finished index run (guiding per light needs every PHD2 section)."""
    from sqlalchemy import func, select

    from webapp import db
    from webapp.archive import quality
    from webapp.models import FrameMetric, IndexRun
    key = (db.session.scalar(select(func.max(IndexRun.id))), db.session.scalar(select(func.count(FrameMetric.frame_id))))
    if _ARCHIVE_BASE.get("key") != key:
        rows = metrics.session_rows(db.session.scalars(select(metrics.Frame.session_root).distinct()).all())
        items = []
        for _root, rr in rows.items():
            guide = quality.session_guiding([f for f, _ in rr])
            items += [(quality.group_key(f), quality.values(m, guide.get(f.id))) for f, m in rr if not f.rejected]
        _ARCHIVE_BASE.clear()
        _ARCHIVE_BASE.update(key=key, base=quality.baselines(items))
    return _ARCHIVE_BASE["base"]


def session_stars(s) -> dict | None:
    from webapp.archive import quality
    rows = metrics.session_rows([s.root]).get(s.root, [])
    if not rows:
        return None
    guide = quality.session_guiding([f for f, _ in rows])
    sm = metrics.analyse(rows, current_app.config.get("STAR_FWHM_FACTOR", metrics.FWHM_FACTOR), guide)
    by_id = {f.id: (f, m) for f, m in rows}
    outliers = [dict(f=by_id[i][0], m=by_id[i][1], why=[REASONS[r] for r in why]) for i, why in sm["outliers"].items()]
    outliers.sort(key=lambda o: o["f"].date_obs or o["f"].path)
    # score of every light: against its session and against all lights of the same rig + filter
    session_base = quality.baselines([(quality.group_key(f), quality.values(m, guide.get(f.id)))
                                      for f, m in rows if not f.rejected])
    rig_base = archive_baselines()
    lights = []
    for f, m in rows:
        vals = quality.values(m, guide.get(f.id))
        k = quality.group_key(f)
        lights.append(dict(f=f, m=m, g=guide.get(f.id), vals=vals,
                           session=quality.score(vals, session_base.get(k, {})),
                           rig=quality.score(vals, rig_base.get(k, {})),
                           why=[REASONS[r].split(" (")[0] for r in sm["outliers"].get(f.id, [])]))
    counts = {mode: {b: sum(1 for x in lights if x[mode]["worst"] == b and not x["f"].rejected)
                     for b in ("good", "ok", "watch", "reject")} for mode in ("session", "rig")}
    means = {mode: round(sum(x[mode]["score"] for x in lights if x[mode]["score"] is not None) /
                         max(1, sum(1 for x in lights if x[mode]["score"] is not None))) for mode in ("session", "rig")}
    return dict(summary=sm, outliers=outliers, lights=lights, counts=counts, means=means, guide=guide)


def session_fwhm(sessions) -> dict[str, dict]:
    """session root -> {fwhm (arcsec or px), unit, stars, outliers} for the session list."""
    out = {}
    for root, rows in metrics.session_rows([s.root for s in sessions]).items():
        sm = metrics.analyse(rows)
        if sm["fwhm_px"]:
            out[root] = dict(fwhm=sm["fwhm_arcsec"] or sm["fwhm_px"], unit="″" if sm["fwhm_arcsec"] else " px",
                             ecc=sm["ecc"], stars=sm["stars"], outliers=len(sm["outliers"]), frames=sm["frames"])
    return out


def _pearson(xs, ys):
    n = len(xs)
    if n < 8:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy) if sx and sy else None


def _de(v, d=1):
    return f"{v:.{d}f}".replace(".", ",")


def session_insights(s, stars, timeline) -> list[tuple[str, str]]:
    """Short findings for the top of the card: [(kind ok | warn | info, text)]."""
    from datetime import datetime, timedelta, timezone

    from webapp.archive import metrics as m_
    out: list[tuple[str, str]] = []
    if not timeline:
        return out
    frames = timeline["frames"]
    hm = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%H:%M")   # noqa: E731
    t0, t1 = timeline["t0"], timeline["t1"]
    hours = (t1 - t0) / 3600000
    out.append(("info", f"Dauer {_de(hours)} h ({hm(t0)}–{hm(t1)} UTC), {len(frames)} Lights"))
    sm = stars["summary"] if stars else None
    # FWHM compared with the other sessions of the target (same camera)
    if sm and sm["fwhm_px"] and s.target:
        others = [o for o in s.target.sessions if o.root != s.root and o.lights]
        rows = m_.session_rows([o.root for o in others])
        cam = next(iter(stars["lights"]), {}).get("f").camera if stars["lights"] else None
        vals = []
        for root, rr in rows.items():
            rr = [(f, m) for f, m in rr if f.camera == cam]
            if rr:
                a = m_.analyse(rr)
                if a["fwhm_px"]:
                    vals.append(a["fwhm_arcsec"] or a["fwhm_px"])
        mine = sm["fwhm_arcsec"] or sm["fwhm_px"]
        u = "″" if sm["fwhm_arcsec"] else " px"
        if vals:
            avg = sum(vals) / len(vals)
            if mine <= min(vals):
                out.append(("ok", f"Schärfste Session dieses Ziels: FWHM {_de(mine, 2)}{u} (andere im Mittel {_de(avg, 2)}{u})"))
            elif mine >= max(vals):
                out.append(("warn", f"Unschärfste Session dieses Ziels: FWHM {_de(mine, 2)}{u} (andere im Mittel {_de(avg, 2)}{u})"))
            else:
                out.append(("info", f"FWHM {_de(mine, 2)}{u} – Mittel der {len(vals)} anderen Session(s): {_de(avg, 2)}{u}"))
    # sensor temperature
    temps = [f["temp"] for f in frames.values() if f.get("temp") is not None]
    if temps:
        lo, hi = min(temps), max(temps)
        if hi <= 0 and hi - lo <= 1:
            out.append(("ok", f"Sensortemperatur stabil ({_de(lo, 0)} °C)"))
        elif hi - lo > 1:
            out.append(("info" if hi > 0 else "warn", f"Sensortemperatur {_de(lo, 0)} bis {_de(hi, 0)} °C"
                        + (" (ungekühlt)" if hi > 0 else " – Kühlung nicht stabil")))
    # altitude and its influence on the FWHM
    alts = [f["alt"] for f in frames.values() if f.get("alt") is not None]
    if alts:
        out.append(("info", f"Höhe des Ziels {_de(min(alts), 0)}–{_de(max(alts), 0)}°"))
        pairs = [(f["alt"], f["own"]["fwhm"]) for f in frames.values()
                 if f.get("alt") is not None and f.get("own") and f["own"].get("fwhm") and f["flag"] != "rejected"]
        r = _pearson([a for a, _ in pairs], [w for _, w in pairs]) if pairs else None
        if r is not None and r < -0.5:
            out.append(("warn", f"FWHM steigt deutlich, je tiefer das Ziel steht (r = {_de(r, 2)})"))
    # guiding
    if stars and stars.get("guide"):
        g = sorted(x["total"] for x in stars["guide"].values())
        med = g[len(g) // 2]
        bad = sum(1 for x in stars["lights"] if not x["f"].rejected and
                  ("Guiding schlecht" in x["why"] or x["session"]["band"].get("guide") == "reject"))
        out.append(("warn" if bad else "ok", f"Guiding im Median {_de(med, 2)}″ RMS je Light"
                    + (f", {bad} Light(s) mit schlechtem Guiding" if bad else "")))
    # meridian flip and night log alerts
    flips = [e for e in timeline["events"] if e["kind"] == "flip"]
    for e in flips:
        out.append(("info", f"Meridian-Flip um {hm(e['t'])} UTC"))
    log = timeline.get("log") or {}
    titles = {}
    for al in log.get("alerts", []):
        titles[al["title"]] = titles.get(al["title"], 0) + 1
    if "Kein Meridian-Flip" in titles or any("Auto-Center" in t for t in titles):
        out.append(("warn", "Meridian-Flip zunächst gescheitert (Nachtprotokoll)"))
    lost = titles.get("Leitstern verloren", 0)
    if lost:
        out.append(("warn", f"Leitstern {lost}× verloren"))
    # score
    if stars:
        c = stars["counts"]["session"]
        if c["reject"] or c["watch"]:
            out.append(("warn", f"Bewertung: {c['reject']} Light(s) zum Verwerfen, {c['watch']} zum Beobachten"))
        else:
            out.append(("ok", "Alle Lights gleichmäßig – keine zum Verwerfen"))
    return out
