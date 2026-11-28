"""All metrics of a night on one time axis (/session/<id>/nacht) and the course over all sessions
(/statistics/verlauf). The pages get JSON; static/timeline.js draws the charts with a shared crosshair.

Sources: own star measurement, WBPP subframe measurement, StarAberrationDiagnostics, PHD2 guiding,
ASIAIR/NINA night log (Airgus), FITS headers (sensor temperature, focuser position) and the altitude of
the target, computed from RA/Dec, site and time.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta

from flask import abort, current_app, redirect, render_template, request, url_for
from sqlalchemy import select

from webapp import db
from webapp.archive import metrics
from webapp.archive.phd2 import sections_for
from webapp.archive.wbpp import stem_of
from webapp.models import Frame, NightAnalysis, SadSeries, Session

from .routes import main

OWN, WBPP, SAD, SAD2, RA, DEC, TOT, GREY = "#e0a43a", "#5aa9ff", "#b07cff", "#e07cd0", "#5aa9ff", "#ff7a7a", "#3fb68b", "#9aa4b2"
EPOCH = datetime(1970, 1, 1)


def _ms(t: datetime | None) -> int | None:
    return int((t - EPOCH).total_seconds() * 1000) if t else None


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def altitude(t: datetime, ra_deg: float, dec_deg: float, lat: float, lon: float) -> float:
    """Altitude (degrees) of RA/Dec (J2000, precession ignored) at UTC time t for a site (east longitude +)."""
    jd = (t - datetime(2000, 1, 1, 12)).total_seconds() / 86400.0
    gmst = (280.46061837 + 360.98564736629 * jd) % 360.0
    ha = math.radians((gmst + lon - ra_deg) % 360.0)
    la, de = math.radians(lat), math.radians(dec_deg)
    return math.degrees(math.asin(math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(ha)))


def _site(lights) -> tuple[float, float] | None:
    for f in lights:
        h = f.header or {}
        lat, lon = _num(h.get("SITELAT")), _num(h.get("SITELONG"))
        if lat is not None and lon is not None:
            return lat, lon
    # no site in this session: the most frequent one of the archive (same garden, other camera)
    rows = db.session.execute(select(Frame.header).where(Frame.frame_type == "light").limit(2000)).scalars()
    counts: dict[tuple, int] = defaultdict(int)
    for h in rows:
        lat, lon = _num((h or {}).get("SITELAT")), _num((h or {}).get("SITELONG"))
        if lat is not None and lon is not None:
            counts[(round(lat, 2), round(lon, 2))] += 1
    return max(counts, key=counts.get) if counts else None


def _chart(key, label, unit, dec, series, min_points=2, ylim=None):
    """ylim: fixed symmetric axis ±ylim (values beyond are drawn at the edge), else from the data."""
    series = [s for s in series if len([p for p in s["points"] if p[1] is not None]) >= min_points]
    if sum(len(s["points"]) for s in series) < 2:
        return None
    return dict(key=key, label=label, unit=unit, dec=dec, series=series, ylim=ylim) if series else None


def _guide_error(secs, t_lo, t_hi, columns=1000):
    """RA/Dec guide error of PHD2 (arcsec, signed) as in the guiding card: min and max per column of the chart
    (so peaks stay visible without sending every sample), axis ±(3.5 x median RMS, at least 2″)."""
    import statistics

    from webapp.main.phd_view import MIN_FRAMES
    good = [x for x in secs if x.frames >= MIN_FRAMES and x.rms_total]
    lim = math.ceil(max(2.0, 3.5 * statistics.median([x.rms_total for x in good] or [1.0])))
    span = (t_hi - t_lo).total_seconds() or 1
    ra, dec = [], []
    for sec in secs:
        off = (sec.start_utc - t_lo).total_seconds()
        cols: dict[int, list] = {}
        for row in sec.series or []:
            t, r, d = row[0], row[1], row[2]
            if r is None or d is None:
                continue
            c = int((off + t) / span * columns)
            v = cols.setdefault(c, [t, r, r, d, d])
            v[1], v[2], v[3], v[4] = min(v[1], r), max(v[2], r), min(v[3], d), max(v[4], d)
        for c in sorted(cols):
            t, rmin, rmax, dmin, dmax = cols[c]
            ms = _ms(sec.start_utc + timedelta(seconds=t))
            ra += [[ms, rmin, None, ""], [ms, rmax, None, ""]]
            dec += [[ms, dmin, None, ""], [ms, dmax, None, ""]]
    return ra, dec, lim


def _series(name, color, points, kind="dots", src=None):
    """src: the source it comes from (own, wbpp, sad, phd, night, site, header) - can be switched off on the page."""
    return dict(name=name, color=color, kind=kind, src=src,
                points=[p for p in points if p[0] is not None and p[1] is not None])


def session_timeline(s: Session) -> dict:
    lights = db.session.scalars(select(Frame).where(Frame.session_root == s.root, Frame.frame_type == "light",
                                                    Frame.duplicate.is_(False), Frame.date_obs.is_not(None))
                                .order_by(Frame.date_obs)).all()
    if not lights:
        return None
    rows = metrics.session_rows([s.root]).get(s.root, [])
    from webapp.archive.quality import session_guiding
    guide = session_guiding(lights)
    sm = metrics.analyse(rows, current_app.config.get("STAR_FWHM_FACTOR", metrics.FWHM_FACTOR), guide) if rows else None
    own = {f.id: m for f, m in rows}
    wb = metrics.wbpp_measures(s.target.folders if s.target else [])
    sad_series = db.session.scalars(select(SadSeries).where(SadSeries.session_root == s.root)).all()
    sad = {}
    for sr in sad_series:
        for sf in sr.frames:
            if sf.frame_id and not sf.error:
                sad[sf.frame_id] = (sf, sr.arcsec_per_px)
    site = _site(lights)
    t_lo = min(f.date_obs for f in lights)
    t_hi = max(f.date_obs + timedelta(seconds=f.exptime or 0) for f in lights)

    frames, exposures = {}, []
    fwhm_own, fwhm_wb, fwhm_sad_c, fwhm_sad_e = [], [], [], []
    ecc_own, ecc_wb, ell_sad, stars, psfw, bg, alt, temp, focus = [], [], [], [], [], [], [], [], []
    for f in lights:
        t = _ms(f.date_obs + timedelta(seconds=(f.exptime or 0) / 2))
        m = own.get(f.id)
        w = wb.get(stem_of(f.path), {})
        sd = sad.get(f.id)
        h = f.header or {}
        flag = "rejected" if f.rejected else ("outlier" if sm and f.id in sm["outliers"] else "")
        scale = m.scale if m and m.scale else None
        a = altitude(f.date_obs + timedelta(seconds=(f.exptime or 0) / 2), f.ra, f.dec, *site) \
            if site and f.ra is not None and f.dec is not None else None
        fp = _num(h.get("FOCUSPOS") if h.get("FOCUSPOS") is not None else h.get("FOCPOS"))
        k = scale or 1.0
        rec = dict(name=f.path.rsplit("/", 1)[-1], t=t, exp=f.exptime, flag=flag, filter=f.filter,
                   why=[metrics_reason(r) for r in (sm["outliers"].get(f.id, []) if sm else [])],
                   own=dict(fwhm=m.fwhm_px * k if m and m.fwhm_px else None, hfr=m.hfr_px * k if m and m.hfr_px else None,
                            ecc=m.ecc if m else None, stars=m.stars if m else None,
                            background=m.background if m else None) if m else None,
                   wbpp=dict(fwhm=w["fwhm_px"] * k if w.get("fwhm_px") else None, ecc=w.get("ecc"),
                             stars=w.get("stars"), psfw=w.get("psfw"), snr=w.get("snr")) if w else None,
                   sad=dict(fwhm_center=sd[0].fwhm_center * (sd[1] or 1) if sd[0].fwhm_center else None,
                            fwhm_edge=sd[0].fwhm_edge * (sd[1] or 1) if sd[0].fwhm_edge else None,
                            ellipticity=sd[0].ellipticity, tilt=sd[0].tilt_rel) if sd else None,
                   guide=guide.get(f.id), alt=a, temp=f.temp, focus=fp, unit="″" if scale else " px")
        frames[f.id] = rec
        exposures.append([_ms(f.date_obs), _ms(f.date_obs + timedelta(seconds=f.exptime or 0)), f.id, flag])
        if m:
            fwhm_own.append([t, rec["own"]["fwhm"], f.id, flag])
            ecc_own.append([t, m.ecc, f.id, flag])
            stars.append([t, m.stars, f.id, flag])
            bg.append([t, m.background, f.id, flag])
        if w:
            fwhm_wb.append([t, rec["wbpp"]["fwhm"], f.id, flag])
            ecc_wb.append([t, w.get("ecc"), f.id, flag])
            psfw.append([t, w.get("psfw"), f.id, flag])
        if sd:
            fwhm_sad_c.append([t, rec["sad"]["fwhm_center"], f.id, flag])
            fwhm_sad_e.append([t, rec["sad"]["fwhm_edge"], f.id, flag])
            ell_sad.append([t, sd[0].ellipticity, f.id, flag])
        temp.append([t, f.temp, f.id, flag])
        focus.append([t, fp, f.id, flag])

    # altitude as a continuous curve over the whole session (every 5 minutes, also across pauses)
    pos = [(f.ra, f.dec) for f in lights if f.ra is not None and f.dec is not None]
    if site and pos:
        ra = sorted(p[0] for p in pos)[len(pos) // 2]
        de = sorted(p[1] for p in pos)[len(pos) // 2]
        t = t_lo
        while t <= t_hi + timedelta(minutes=5):
            alt.append([_ms(t), altitude(t, ra, de, *site), None, ""])
            t += timedelta(minutes=5)

    # PHD2 guiding: RMS per minute, dithers and failed settling as events
    events = []
    secs = sections_for(t_lo, t_hi)
    err_ra, err_dec, guide_lim = _guide_error(secs, t_lo, t_hi)
    sides = []
    for sec in secs:
        for ev in sec.events or []:
            if len(ev) >= 2 and ev[1] == "settle_fail":
                events.append(dict(t=_ms(sec.start_utc + timedelta(seconds=ev[0])), kind="warn", label="Settling fehlgeschlagen",
                                   src="phd"))
        if sec.pier_side:
            sides.append((sec.start_utc, sec.pier_side))
    for (_, a), (t2, b) in zip(sides, sides[1:]):
        if a != b:
            events.append(dict(t=_ms(t2), kind="flip", label=f"Meridian-Flip (Pier {'Ost' if b == 'East' else 'West' if b == 'West' else b})",
                               src="phd"))
    gaps = []
    for a, b in zip(secs, secs[1:]):
        if a.end_utc and b.start_utc - a.end_utc > timedelta(minutes=2):
            gaps.append([_ms(a.end_utc), _ms(b.start_utc), "kein Guiding", "phd"])

    # ASIAIR / NINA night log (Airgus): its lanes (log, guiding, tracking), alerts and tracking off
    na = db.session.scalar(select(NightAnalysis).where(NightAnalysis.session_root == s.root))
    lanes, alerts = [], []
    if na:
        from webapp.main.night_view import LANE_DE
        for lane in (na.timeline or {}).get("lanes", []):
            segs = []
            for seg in lane.get("segments", []):
                try:
                    segs.append([_ms(datetime.fromisoformat(seg[0])), _ms(datetime.fromisoformat(seg[1])),
                                 seg[2] if len(seg) > 2 else "on"])
                except (TypeError, ValueError):
                    continue
            lanes.append(dict(name=LANE_DE.get(lane.get("name"), lane.get("name")), segments=segs))
        for al in na.alerts or []:
            try:
                alerts.append(dict(t=_ms(datetime.fromisoformat(al["time"])), level=al.get("level", 1),
                                   title=al.get("title") or al.get("rule"), detail=al.get("message")))
            except (KeyError, ValueError):
                continue
        for al in na.alerts or []:
            try:
                tt = datetime.fromisoformat(al["time"])
            except (KeyError, ValueError):
                continue
            events.append(dict(t=_ms(tt), kind="error" if al.get("level", 0) >= 2 else "warn",
                               label=al.get("title") or al.get("rule"), detail=al.get("message"), src="night"))
        for lane in (na.timeline or {}).get("lanes", []):
            for seg in lane.get("segments", []):
                if len(seg) > 2 and seg[2] == "off":
                    gaps.append([_ms(datetime.fromisoformat(seg[0])), _ms(datetime.fromisoformat(seg[1])),
                                 f"{lane.get('name')}: aus", "night"])

    u = "″" if sm and sm["scale"] else " px"
    charts = [c for c in (
        _chart("fwhm", "FWHM", u, 2, [_series("PhotonLedger", OWN, fwhm_own, src="own"), _series("WBPP", WBPP, fwhm_wb, src="wbpp"),
                                     _series("SAD Mitte", SAD, fwhm_sad_c, src="sad"), _series("SAD Rand", SAD2, fwhm_sad_e, src="sad")]),
        _chart("ecc", "Exzentrizität", "", 2, [_series("PhotonLedger", OWN, ecc_own, src="own"), _series("WBPP", WBPP, ecc_wb, src="wbpp")]),
        _chart("ell", "Elliptizität (SAD)", "", 2, [_series("SAD", SAD, ell_sad, src="sad")]),
        _chart("stars", "Sterne", "", 0, [_series("PhotonLedger", OWN, stars, src="own")]),
        _chart("psfw", "PSF Signal Weight (WBPP)", "", 3, [_series("WBPP", WBPP, psfw, src="wbpp")]),
        _chart("bg", "Hintergrund", " ADU", 0, [_series("PhotonLedger", OWN, bg, src="own")]),
        _chart("guide", "Guiding-Fehler (PHD2)", "″", 1, [_series("RA", RA, err_ra, "line", "phd"),
                                                         _series("Dec", DEC, err_dec, "line", "phd")], ylim=guide_lim),
        _chart("guide_light", "Guiding pro Light (PHD2, RMS während der Belichtung)", "″", 2,
               [_series("gesamt", TOT, [[frames[i]["t"], g["total"], i, frames[i]["flag"]] for i, g in guide.items()
                                        if i in frames], src="phd")]),
        _chart("alt", "Höhe", "°", 0, [_series("Ziel", GREY, alt, "line", "site")]),
        _chart("temp", "Sensortemperatur", " °C", 1, [_series("Sensor", GREY, temp, src="header")]),
        _chart("focus", "Fokusposition", "", 0, [_series("Fokussierer", GREY, focus, "steps", "header")]),
    ) if c]
    return dict(kind="night", t0=_ms(t_lo), t1=_ms(t_hi), charts=charts, exposures=exposures,
                log=dict(lanes=lanes, alerts=alerts) if lanes or alerts else None,
                events=sorted(events, key=lambda e: e["t"]), gaps=gaps, frames=frames,
                sources=[dict(key=k, label=lbl, on=bool(on)) for k, lbl, on in (
                    ("own", "Sternmessung", rows), ("wbpp", "WBPP", fwhm_wb), ("sad", "StarAberrationDiagnostics", sad),
                    ("phd", "PHD2", secs), ("night", "ASIAIR/NINA-Log", na), ("site", "Höhe aus Standort", site),
                    ("header", "Temperatur/Fokus (Header)", any(p[1] is not None for p in temp + focus)))])


def metrics_reason(r: str) -> str:
    from webapp.main.metrics_view import REASONS
    return REASONS.get(r, r)


@main.route("/session/<int:sid>/nacht")
def session_night_timeline(sid: int):
    """Former page of its own: the night course is now part of the session page."""
    db.session.get(Session, sid) or abort(404)
    return redirect(url_for("main.session_page", sid=sid, nacht=1) + "#stars")


# --------------------------------------------------------------------------- course over all sessions
RIG_COLORS = ["#e0a43a", "#5aa9ff", "#7cd992", "#ff7a7a", "#b07cff", "#4fd1c5", "#f5d76e", "#e07cd0", "#9aa4b2"]


def course(args) -> dict:
    from webapp.main.phd_view import guiding_summary
    from webapp.main.rigs import Resolver
    from webapp.main.routes import session_rigs
    sessions = db.session.scalars(select(Session).where(Session.lights > 0)).all()
    res = Resolver(current_app.config["FOCAL_TOLERANCE"])
    rigs = session_rigs(sessions, res)
    rows = metrics.session_rows([s.root for s in sessions])
    want_rig, want_filter, want_target = args.get("rig", ""), args.get("filter", ""), args.get("target", "")
    rig_names, filters, targets = {}, set(), {}
    items = []
    for s in sessions:
        rs = [x["rig"] for x in rigs.get(s.id, []) if x["rig"]]
        for r in rs:
            rig_names[r.id] = r.name
        filters.update((s.filters or {}).keys())
        if s.target:
            targets[s.target.id] = s.target.name
        if want_rig and not any(str(r.id) == want_rig for r in rs):
            continue
        if want_filter and want_filter not in (s.filters or {}):
            continue
        if want_target and not (s.target and str(s.target.id) == want_target):
            continue
        rr = rows.get(s.root, [])
        if want_filter:
            rr = [(f, m) for f, m in rr if f.filter == want_filter]
        sm = metrics.analyse(rr) if rr else None
        g = guiding_summary(s)
        if not (sm and sm["fwhm_px"]) and not (g and g.get("rms_total")):
            continue
        night = s.date or (min(f.date_obs for f, _ in rr).date() if rr else None)
        if night is None:
            continue
        items.append(dict(s=s, night=night, rig=rs[0] if rs else None, sm=sm, g=g,
                          t=_ms(datetime(night.year, night.month, night.day, 22))))
    items.sort(key=lambda i: i["night"])
    color = {rid: RIG_COLORS[i % len(RIG_COLORS)] for i, rid in enumerate(sorted(rig_names, key=lambda k: rig_names[k].lower()))}

    def series(key, getter):
        by_rig: dict = defaultdict(list)
        for it in items:
            v = getter(it)
            if v is not None:
                by_rig[it["rig"].id if it["rig"] else None].append([it["t"], v, it["s"].id, ""])
        return [_series(rig_names.get(rid, "kein Rig"), color.get(rid, GREY), pts) for rid, pts in by_rig.items()]
    sm_ = lambda it, k: it["sm"][k] if it["sm"] else None   # noqa: E731
    charts = [c for c in (
        _chart("fwhm", "FWHM (Median der Session)", "″", 2, series("fwhm", lambda it: sm_(it, "fwhm_arcsec")), 1),
        _chart("hfr", "HFR (Median)", "″", 2, series("hfr", lambda it: sm_(it, "hfr_arcsec")), 1),
        _chart("ecc", "Exzentrizität (Median)", "", 2, series("ecc", lambda it: sm_(it, "ecc")), 1),
        _chart("stars", "Sterne (Median)", "", 0, series("stars", lambda it: sm_(it, "stars")), 1),
        _chart("rms", "Guiding-RMS (PHD2)", "″", 2, series("rms", lambda it: (it["g"] or {}).get("rms_total")), 1),
    ) if c]
    frames = {it["s"].id: dict(name=f"{it['s'].target.name if it['s'].target else ''} · {it['night']:%d.%m.%Y}",
                               t=it["t"], link=f"/session/{it['s'].id}?nacht=1#stars", rig=it["rig"].name if it["rig"] else None,
                               fwhm=sm_(it, "fwhm_arcsec"), ecc=sm_(it, "ecc"), stars=sm_(it, "stars"),
                               rms=(it["g"] or {}).get("rms_total"), outliers=len(it["sm"]["outliers"]) if it["sm"] else 0,
                               lights=it["sm"]["used"] if it["sm"] else None) for it in items}
    span = (items[-1]["t"] - items[0]["t"]) if len(items) > 1 else 86400000
    pad = max(span * 0.03, 86400000)
    return dict(data=dict(kind="course", t0=(items[0]["t"] - pad) if items else 0, t1=(items[-1]["t"] + pad) if items else 1,
                          charts=charts, exposures=[], events=[], gaps=[], frames=frames),
                items=items, rig_names=sorted(rig_names.items(), key=lambda kv: kv[1].lower()),
                filters=sorted(filters, key=str.lower), targets=sorted(targets.items(), key=lambda kv: kv[1].lower()),
                args=dict(rig=want_rig, filter=want_filter, target=want_target))


@main.route("/statistics/verlauf")
def statistics_course():
    return render_template("course.html", **course(request.args))


# --------------------------------------------------------------------------- analysis (scatter / comparison)
_ANALYSIS: dict = {}


def analysis_rows() -> list[dict]:
    """One row per measured light of the archive with every value the analysis can put on an axis.
    Cached per finished index run."""
    from sqlalchemy import func

    from webapp.archive.quality import session_guiding
    from webapp.main.rigs import Resolver
    from webapp.models import FrameMetric, IndexRun
    key = (db.session.scalar(select(func.max(IndexRun.id))), db.session.scalar(select(func.count(FrameMetric.frame_id))))
    if _ANALYSIS.get("key") == key:
        return _ANALYSIS["rows"]
    res = Resolver(current_app.config["FOCAL_TOLERANCE"])
    sessions = {s.root: s for s in db.session.scalars(select(Session))}
    rows = []
    for root, rr in metrics.session_rows(list(sessions)).items():
        s = sessions.get(root)
        lights = [f for f, _ in rr]
        guide = session_guiding(lights)
        site = _site(lights)
        for f, m in rr:
            if f.rejected or not m.stars:
                continue
            rig, _ = res.resolve(root, f.camera, round(f.focal) if f.focal else None)
            mid = f.date_obs + timedelta(seconds=(f.exptime or 0) / 2) if f.date_obs else None
            h = f.header or {}
            g = guide.get(f.id)
            hour = ((mid.hour + mid.minute / 60 - 12) % 24) if mid else None     # hours since 12:00 UTC
            rows.append(dict(
                id=f.id, sid=s.id if s else None, t=_ms(mid), rig=rig.name if rig else (f.camera or "?"),
                filter=f.filter or "ohne", target=s.target.name if s and s.target else "?",
                year=str(mid.year) if mid else "?",
                session=f"{s.date.strftime('%d.%m.%Y') if s and s.date else ''} · {s.target.name if s and s.target else ''}",
                fwhm=m.fwhm_arcsec, hfr=m.hfr_arcsec, ecc=m.ecc, stars=m.stars, background=m.background,
                guide=g["total"] if g else None, guide_ra=g["ra"] if g else None, guide_dec=g["dec"] if g else None,
                alt=altitude(mid, f.ra, f.dec, *site) if site and mid and f.ra is not None and f.dec is not None else None,
                temp=f.temp, focus=_num(h.get("FOCUSPOS") if h.get("FOCUSPOS") is not None else h.get("FOCPOS")),
                exposure=f.exptime, hour=round(hour, 2) if hour is not None else None))
    _ANALYSIS.clear()
    _ANALYSIS.update(key=key, rows=rows)
    return rows


ANALYSIS_FIELDS = [
    ("fwhm", "FWHM", "″", 2), ("hfr", "HFR", "″", 2), ("ecc", "Exzentrizität", "", 2), ("stars", "Sterne", "", 0),
    ("background", "Hintergrund", " ADU", 0), ("guide", "Guiding-RMS", "″", 2), ("guide_ra", "Guiding RA", "″", 2),
    ("guide_dec", "Guiding Dec", "″", 2), ("alt", "Höhe", "°", 0), ("temp", "Sensortemperatur", " °C", 1),
    ("focus", "Fokusposition", "", 0), ("hour", "Stunden nach 12 Uhr UTC", " h", 1), ("exposure", "Belichtung", " s", 0),
]
ANALYSIS_PRESETS = [
    ("alt", "fwhm", "FWHM gegen Höhe"), ("guide", "fwhm", "FWHM gegen Guiding"), ("guide", "ecc", "Exzentrizität gegen Guiding"),
    ("temp", "focus", "Fokus gegen Temperatur"), ("temp", "fwhm", "FWHM gegen Temperatur"), ("hour", "fwhm", "FWHM im Lauf der Nacht"),
    ("alt", "background", "Hintergrund gegen Höhe"), ("alt", "guide", "Guiding gegen Höhe"),
]


@main.route("/statistics/analyse")
def statistics_analysis():
    return render_template("analysis.html", data=dict(rows=analysis_rows(), fields=ANALYSIS_FIELDS, presets=ANALYSIS_PRESETS))
