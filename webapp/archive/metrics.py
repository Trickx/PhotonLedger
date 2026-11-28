"""Indexer phase "metrics": star measurement (stars.py) of every FITS light, newest nights first.

Measured once per file (again only when the file or stars.VERSION changes). Can be switched off
(STAR_METRICS=false) and limited per run (STAR_METRICS_MINUTES); the rest follows in the next run.
"""
from __future__ import annotations

import logging
import time

from sqlalchemy import select

from webapp import db
from webapp.models import Frame, FrameMetric, IndexRun

from . import archives, stars
from .derive import _known_pixel_sizes, _norm, _num

log = logging.getLogger("photonledger.metrics")
MEASURED_EXT = (".fit", ".fits", ".fts")


def scale_of(f: Frame, known: dict[str, float]) -> float | None:
    """arcsec per image pixel: camera pixel size (rig data first, else header) x binning / focal length."""
    h = f.header or {}
    pix = known.get(_norm(f.camera)) or _num(h.get("XPIXSZ"), None)
    if pix and known.get(_norm(f.camera)) and h.get("XBINNING"):
        pix *= _num(h.get("XBINNING"), 1)            # XPIXSZ is already binned, the rig's value is not
    return round(206.265 * pix / f.focal, 4) if pix and f.focal else None


def pending(cfg) -> list[Frame]:
    done = {fid: (v, m) for fid, v, m in db.session.execute(
        select(FrameMetric.frame_id, FrameMetric.version, FrameMetric.mtime))}
    q = (select(Frame).where(Frame.frame_type == "light", Frame.duplicate.is_(False))
         .order_by(Frame.night.desc().nulls_last(), Frame.date_obs))
    return [f for f in db.session.scalars(q)
            if f.path.lower().endswith(MEASURED_EXT) and done.get(f.id) != (stars.VERSION, f.mtime)]


def run(cfg, index_run: IndexRun | None = None) -> int:
    if not cfg.get("STAR_METRICS", True):
        return 0
    todo = pending(cfg)
    if not todo:
        return 0
    known = _known_pixel_sizes()
    budget = float(cfg.get("STAR_METRICS_MINUTES") or 0) * 60
    t_end = time.monotonic() + budget if budget else None
    log.info("Sternmessung: %d Lights", len(todo))
    n = 0
    for f in todo:
        if t_end and time.monotonic() > t_end:
            log.info("Sternmessung: Zeitbudget erreicht, %d Lights folgen im nächsten Lauf", len(todo) - n)
            break
        full = archives.resolve(cfg, f.path)
        m = db.session.get(FrameMetric, f.id) or FrameMetric(frame_id=f.id)
        m.version, m.mtime, m.error = stars.VERSION, f.mtime, None
        t0 = time.monotonic()
        try:
            if full is None:
                raise FileNotFoundError(f.path)
            r = stars.measure(full)
            m.stars, m.hfr_px, m.fwhm_px, m.ecc = r["stars"], r["hfr_px"], r["fwhm_px"], r["ecc"]
            m.background, m.noise = r["background"], r["noise"]
        except Exception as e:  # noqa: BLE001 - one unreadable file must not stop the phase
            m.stars = m.hfr_px = m.fwhm_px = m.ecc = m.background = m.noise = None
            m.error = f"{type(e).__name__}: {e}"[:500]
        m.scale = scale_of(f, known)
        m.seconds = round(time.monotonic() - t0, 2)
        db.session.add(m)
        n += 1
        if n % 20 == 0:
            if index_run is not None:
                index_run.message = f"Sternmessung {n} von {len(todo)}"
            db.session.commit()
    db.session.commit()
    return n


def rescale(cfg) -> None:
    """Image scale again (after rig/camera data changed) - cheap, no file is read."""
    known = _known_pixel_sizes()
    for m in db.session.scalars(select(FrameMetric)):
        m.scale = scale_of(m.frame, known)
    db.session.commit()


# --------------------------------------------------------------------------- evaluation
FWHM_FACTOR = 1.3          # light FWHM above 1.3 x median of its filter: seeing / focus
STARS_FACTOR = 0.5         # fewer than half the median stars: clouds, haze, dew
ECC_LIMIT = 0.6            # eccentricity above max(0.6, median + 0.15): tracking, wind


def _median(vals):
    v = sorted(x for x in vals if x is not None)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def session_rows(roots) -> dict[str, list[tuple[Frame, FrameMetric]]]:
    """session root -> [(light, its measurement)] in time order (measured lights only)."""
    q = (select(Frame, FrameMetric).join(FrameMetric, FrameMetric.frame_id == Frame.id)
         .where(Frame.session_root.in_(list(roots)), Frame.frame_type == "light", Frame.duplicate.is_(False),
                FrameMetric.error.is_(None))
         .order_by(Frame.date_obs))
    out: dict[str, list] = {}
    for f, m in db.session.execute(q):
        out.setdefault(f.session_root, []).append((f, m))
    return out


GUIDE_FACTOR = 2.0         # guiding RMS during the light above 2 x median (and at least +1″): guiding trouble


def analyse(rows, fwhm_factor: float = FWHM_FACTOR, guide: dict | None = None) -> dict:
    """Medians of a session and the conspicuous lights (compared within the same filter, rejected left out).
    guide: light id -> guiding during the exposure (quality.frame_guiding), optional."""
    guide = guide or {}
    used = [(f, m) for f, m in rows if not f.rejected and m.stars]
    by_filter: dict[str | None, list] = {}
    for f, m in used:
        by_filter.setdefault(f.filter, []).append((f, m))
    outliers: dict[int, list[str]] = {}
    for group in by_filter.values():
        if len(group) < 5:
            continue
        stars = _median(m.stars for _, m in group)
        fwhm = _median(m.fwhm_px for _, m in group)
        ecc = _median(m.ecc for _, m in group)
        gmed = _median(guide[f.id]["total"] for f, _ in group if f.id in guide)
        for f, m in group:
            why = []
            g = guide.get(f.id)
            if gmed and g and g["total"] > max(GUIDE_FACTOR * gmed, gmed + 1.0):
                why.append("guide")
            if stars and m.stars < STARS_FACTOR * stars:
                why.append("clouds")
            if fwhm and m.fwhm_px and m.fwhm_px > fwhm_factor * fwhm:
                why.append("fwhm")
            if ecc is not None and m.ecc is not None and m.ecc > max(ECC_LIMIT, ecc + 0.15):
                why.append("ecc")
            if why:
                outliers[f.id] = why
    ms = [m for _, m in used]
    scale = _median(m.scale for m in ms)
    fwhm_px = _median(m.fwhm_px for m in ms)
    hfr_px = _median(m.hfr_px for m in ms)
    return dict(frames=len(rows), used=len(used), scale=scale,
                fwhm_px=fwhm_px, fwhm_arcsec=fwhm_px * scale if fwhm_px and scale else None,
                hfr_px=hfr_px, hfr_arcsec=hfr_px * scale if hfr_px and scale else None,
                ecc=_median(m.ecc for m in ms), stars=_median(m.stars for m in ms),
                background=_median(m.background for m in ms), outliers=outliers,
                guide=_median(guide[f.id]["total"] for f, _ in used if f.id in guide),
                filters=len(by_filter))


def wbpp_measures(target_folders) -> dict[str, dict]:
    """light stem -> subframe measurement of WBPP (newest run that measured it)."""
    from .wbpp import runs_by_target
    out: dict[str, dict] = {}
    for w in runs_by_target(list(target_folders)):
        for stem, v in (w.frames or {}).items():
            if "fwhm_px" in v and stem not in out:
                out[stem] = v
    return out
