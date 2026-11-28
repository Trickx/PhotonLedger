"""Star measurement on the session page (medians, conspicuous lights) and in the session list; the course
over the night comes from timeline_view."""
from __future__ import annotations

from flask import current_app

from webapp.archive import metrics

REASONS = {"clouds": "wenige Sterne (Wolken, Dunst, Tau?)", "fwhm": "FWHM erhöht (Seeing, Fokus?)",
           "ecc": "Sterne länglich (Nachführung, Wind?)"}


def session_stars(s) -> dict | None:
    rows = metrics.session_rows([s.root]).get(s.root, [])
    if not rows:
        return None
    sm = metrics.analyse(rows, current_app.config.get("STAR_FWHM_FACTOR", metrics.FWHM_FACTOR))
    by_id = {f.id: (f, m) for f, m in rows}
    outliers = [dict(f=by_id[i][0], m=by_id[i][1], why=[REASONS[r] for r in why]) for i, why in sm["outliers"].items()]
    outliers.sort(key=lambda o: o["f"].date_obs or o["f"].path)
    return dict(summary=sm, outliers=outliers)


def session_fwhm(sessions) -> dict[str, dict]:
    """session root -> {fwhm (arcsec or px), unit, stars, outliers} for the session list."""
    out = {}
    for root, rows in metrics.session_rows([s.root for s in sessions]).items():
        sm = metrics.analyse(rows)
        if sm["fwhm_px"]:
            out[root] = dict(fwhm=sm["fwhm_arcsec"] or sm["fwhm_px"], unit="″" if sm["fwhm_arcsec"] else " px",
                             ecc=sm["ecc"], stars=sm["stars"], outliers=len(sm["outliers"]), frames=sm["frames"])
    return out
