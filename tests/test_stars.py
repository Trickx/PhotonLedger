"""Star measurement: the numbers on synthetic stars, WBPP subframe values, the indexer phase and the pages."""
import numpy as np
import pytest

from tests.test_app import app  # noqa: F401  (fixture: fake archive, indexed)
from webapp import db
from webapp.archive import stars, wbpp
from webapp.indexer import run_once
from webapp.models import FrameMetric, Issue, Session


def _field(n=250, sigma=2.0, ratio=1.0, angle=0.0, hot=0, seed=1, size=(600, 800)):
    rng = np.random.default_rng(seed)
    h, w = size
    img = rng.normal(1000, 10, size).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    ca, sa = np.cos(angle), np.sin(angle)
    for _ in range(n):
        y, x = rng.uniform(20, h - 20), rng.uniform(20, w - 20)
        sl = (slice(int(y) - 14, int(y) + 15), slice(int(x) - 14, int(x) + 15))
        u = (xx[sl] - x) * ca + (yy[sl] - y) * sa
        v = -(xx[sl] - x) * sa + (yy[sl] - y) * ca
        img[sl] += rng.uniform(400, 4000) * np.exp(-(u ** 2 / (2 * (sigma * ratio) ** 2) + v ** 2 / (2 * sigma ** 2)))
    for _ in range(hot):                                   # hot pixels: single bright pixels
        img[rng.integers(10, h - 10), rng.integers(10, w - 10)] += 5000
    return img


def test_round_stars():
    r = stars.measure_array(_field(hot=200))
    assert r["fwhm_px"] == pytest.approx(2.3548 * 2.0, rel=0.03)
    assert r["ecc"] < 0.3
    assert 220 <= r["stars"] <= 260                       # hot pixels are not stars
    assert r["background"] == pytest.approx(1000, abs=3) and r["noise"] == pytest.approx(10, rel=0.1)


def test_elongated_stars_any_direction():
    expect = (1 - 1 / 1.6 ** 2) ** 0.5                   # axes 3.2 and 2.0 px sigma
    for angle in (0.0, 0.7, 2.2):
        r = stars.measure_array(_field(ratio=1.6, angle=angle))
        assert r["ecc"] == pytest.approx(expect, abs=0.05)
        assert r["fwhm_px"] == pytest.approx(2.3548 * (2.0 * 3.2) ** 0.5, rel=0.05)


def test_bayer_frames_are_binned(tmp_path):
    from astropy.io import fits
    p = tmp_path / "osc.fits"
    hdr = fits.Header()
    hdr["BAYERPAT"] = "RGGB"
    fits.PrimaryHDU(_field(sigma=2.0).astype(np.uint16), hdr).writeto(p)
    r = stars.measure(p)
    assert r["binning"] == 2 and r["fwhm_px"] == pytest.approx(2.3548 * 2.0, rel=0.12)   # in sensor pixels


def test_wbpp_subframe_measurements():
    lines = [
        "[2026-10-20 06:42:00] Weighted Batch Preprocessing 3.1.2",
        "[2026-10-20 06:42:02] /Users/x/Processing/debayered/Light_IC 1805_300.0s_0036_c_d.xisf",
        "[2026-10-20 06:42:02] -------------------------------",
        "[2026-10-20 06:42:02] FWHM              :     2.182 [px]",
        "[2026-10-20 06:42:02] Eccentricity      :     0.661",
        "[2026-10-20 06:42:02] Number of stars   : 13678",
        "[2026-10-20 06:42:02] PSF Signal Weight :     0.183",
        "[2026-10-20 06:42:02] SNR               :     0.827",
        "[2026-10-20 06:42:02] -------------------------------",
        "[2026-10-20 06:42:02] ",
    ]
    f = wbpp.parse(lines)["frames"]["Light_IC 1805_300.0s_0036"]
    assert (f["fwhm_px"], f["ecc"], f["stars"], f["psfw"], f["snr"]) == (2.182, 0.661, 13678, 0.183, 0.827)


def test_indexer_measures_and_hints(app, tmp_path):  # noqa: F811
    """The indexer measures FITS lights once, flags a cloudy light and shows it on the pages."""
    from pathlib import Path

    from astropy.io import fits
    root = Path(app.config["ARCHIVE_PATH"]) / "M65, M66, NGC 3628 (Leo-Triplett)" / "2026-03-30"
    (root / "Lights").mkdir(parents=True)
    for i in range(6):
        hdr = fits.Header()
        for k, v in {"IMAGETYP": "Light", "EXPTIME": 120.0, "DATE-OBS": f"2026-03-30T21:{i:02d}:00",
                     "INSTRUME": "ZWO ASI2600MM Pro", "FOCALLEN": 750.0, "XPIXSZ": 3.76, "FILTER": "L",
                     "RA": 170.08, "DEC": 12.95}.items():
            hdr[k] = v
        img = _field(n=40 if i == 3 else 250, seed=i)           # light 3: few stars (clouds)
        fits.PrimaryHDU(img.astype(np.uint16), hdr).writeto(root / "Lights" / f"m{i}.fits")
    with app.app_context():
        run = run_once(app)
        assert run.phase == "done", run.message
        assert "6 Lights vermessen" in (run.message or "")
        ms = {m.frame.path.rsplit("/", 1)[-1]: m for m in db.session.query(FrameMetric) if m.error is None}
        assert set(ms) >= {f"m{i}.fits" for i in range(6)}
        m0 = ms["m0.fits"]
        assert m0.scale == pytest.approx(206.265 * 3.76 / 750, rel=1e-3)
        assert m0.fwhm_arcsec == pytest.approx(4.71 * m0.scale, rel=0.05)
        hint = db.session.query(Issue).filter_by(code="star_outliers").one()
        assert "1 von 6 Lights auffällig" in hint.message and "wenige Sterne" in hint.message and "m3.fits" in hint.hint
        sid = db.session.query(Session).filter(Session.root.endswith("2026-03-30")).one().id
        assert run_once(app).message is None or "vermessen" not in run_once(app).message   # measured once
    c = app.test_client()
    page = c.get(f"/session/{sid}").data.decode()
    assert 'id="stars"' in page and "Sternmessung" in page and "pl-q-table" in page and "m3.fits" in page
    row = page.split("m3.fits</td>")[0].rsplit("<tr", 1)[1]
    assert "wenige Sterne" in row and 'data-worst-session="reject"' in row      # 40 instead of 250 stars
    assert "#stars" in c.get("/sessions").data.decode()                    # FWHM column links to the card


def test_star_metrics_off(app):  # noqa: F811
    from webapp.archive import metrics
    app.config["STAR_METRICS"] = False
    with app.app_context():
        assert metrics.run(app.config) == 0


def test_altitude():
    from datetime import datetime

    from webapp.main.timeline_view import altitude
    # Polaris stands at the latitude of the site, at any time
    assert altitude(datetime(2026, 3, 22, 21), 37.95, 89.26, 52.37, 9.92) == pytest.approx(52.37, abs=0.8)
    # M 65 from Hannover, 22.03.2026 21:00 UTC: near the meridian, about 50 degrees high
    assert 45 < altitude(datetime(2026, 3, 22, 21), 170.08, 12.95, 52.37, 9.92) < 52


def test_night_timeline_and_course(app):  # noqa: F811
    """All sources of a night on one time axis; the course over all sessions."""
    import json
    with app.app_context():
        sid = db.session.query(Session).filter_by(root="M65, M66, NGC 3628 (Leo-Triplett)/2026-03-22").one().id
    c = app.test_client()
    r = c.get(f"/session/{sid}/nacht")                           # former page: now on the session page
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/session/{sid}?nacht=1#stars")
    page = c.get(f"/session/{sid}?nacht=1").data.decode()
    assert '<details id="stars" class="pl-phd" open>' in page and "Sternmessung und Nachtverlauf" in page
    data = json.loads(page.split('id="pl-tl-data">')[1].split("</script>")[0])
    keys = {ch["key"] for ch in data["charts"]}
    assert {"guide", "alt"} <= keys                              # PHD2 guide error, altitude from the site
    guide = next(ch for ch in data["charts"] if ch["key"] == "guide")
    assert guide["ylim"] >= 2 and any(p[1] < 0 for srs in guide["series"] for p in srs["points"])   # signed, ±axis
    assert data["log"]["lanes"] and data["log"]["alerts"]                # night log lanes (ASIAIR, guiding …)
    on = {x["key"] for x in data["sources"] if x["on"]}
    assert {"phd", "night", "site"} <= on and "wbpp" not in on
    assert all(srs["src"] for ch in data["charts"] for srs in ch["series"])   # every series can be switched off
    assert len(data["exposures"]) == 4 and any(e["kind"] in ("error", "warn") for e in data["events"])
    assert any(f["flag"] == "rejected" for f in data["frames"].values())
    assert c.get("/session/999999/nacht").status_code == 404
    assert '<details id="stars" class="pl-phd">' in c.get(f"/session/{sid}").data.decode()   # closed by default
    course = c.get("/statistics/verlauf").data.decode()
    assert "Verlauf über alle Sessions" in course and "pl-tl-data" in course
    assert c.get("/statistics/verlauf?rig=12345").status_code == 200   # unknown rig: empty, no error
    assert "/statistics/verlauf" in c.get("/statistics").data.decode()


def test_frame_guiding_and_score():
    from datetime import datetime, timedelta
    from types import SimpleNamespace as NS

    from webapp.archive import quality
    t0 = datetime(2026, 3, 22, 20, 0)
    sec = NS(start_utc=t0, series=[[i, 0.5 if i < 300 else 3.0, -0.5, 1 if i in (10, 11) else 0] for i in range(0, 600, 2)])
    lights = [NS(id=1, date_obs=t0 + timedelta(seconds=20), exptime=120), NS(id=2, date_obs=t0 + timedelta(seconds=400), exptime=120),
              NS(id=3, date_obs=t0 + timedelta(hours=2), exptime=120)]
    g = quality.frame_guiding(lights, [sec])
    assert g[1]["total"] == pytest.approx((0.5 ** 2 + 0.5 ** 2) ** 0.5, abs=1e-3)
    assert g[2]["ra"] == pytest.approx(3.0) and 3 not in g                     # no guiding at that time
    # score: one light with twice the FWHM of an even group is to be rejected, fewer stars count as worse
    items = [(("cam", 750, "L"), dict(fwhm_px=3.0 + i * 0.01, stars=1000 + i, ecc=0.5, guide=0.8)) for i in range(10)]
    base = quality.baselines(items)[("cam", 750, "L")]
    bad = quality.score(dict(fwhm_px=6.0, stars=1000, ecc=0.5, guide=0.8), base)
    assert bad["worst"] == "reject" and bad["band"]["fwhm_px"] == "reject" and bad["band"]["ecc"] == "good"
    assert quality.score(dict(fwhm_px=3.0, stars=300, ecc=0.5, guide=0.8), base)["band"]["stars"] == "reject"
    assert quality.score(dict(fwhm_px=3.0, stars=3000, ecc=0.5, guide=0.8), base)["band"]["stars"] == "good"   # more is fine


def test_astrobin_insights_analysis(app):  # noqa: F811
    from webapp.models import Target
    with app.app_context():
        s = db.session.query(Session).filter_by(root="M65, M66, NGC 3628 (Leo-Triplett)/2026-03-22").one()
        sid, tid = s.id, db.session.query(Target).filter_by(name="M 65").one().id
    c = app.test_client()
    csv = c.get(f"/session/{sid}/astrobin.csv")
    assert csv.mimetype == "text/csv" and "AstroBin" in csv.headers["Content-Disposition"]
    lines = csv.data.decode().splitlines()
    assert lines[0].startswith("date,filter,number,duration,iso,binning,gain") and lines[1].startswith("2026-03-22,")
    assert ",2," in lines[1] or ",3," in lines[1]                               # number of lights (rejected left out)
    assert c.get(f"/target/{tid}/astrobin.csv").data.decode().count("\n") >= 2
    page = c.get(f"/session/{sid}").data.decode()
    assert "pl-insights" in page and "Dauer" in page and "AstroBin-CSV" in page
    an = c.get("/statistics/analyse")
    assert an.status_code == 200 and "an-data" in an.data.decode()
    assert "/statistics/analyse" in c.get("/statistics").data.decode()
