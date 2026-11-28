"""Downloads: single result files, the finals of a target and whole sessions as ZIP.

The ZIP is written while it is sent (no temporary file on the NAS), without compression: FITS and RAW
hardly shrink and compressing would only load the NAS CPU. Files keep their archive path inside the ZIP.
"""
from __future__ import annotations

import io
import zipfile
from collections import defaultdict
from urllib.parse import quote

from flask import Response, abort, current_app, request, send_file
from sqlalchemy import select

from webapp import db
from webapp.archive import archives
from webapp.models import Frame, Intermediate, NightLog, PhdLog, SadSeries, Session, Target, Version, WbppRun

from .routes import main

CHUNK = 1024 * 1024
CATEGORIES = {
    "lights": "Lights",
    "calibration": "Flats, Darks, Bias",
    "logs": "Logs (ASIAIR, PHD2, WBPP)",
    "processing": "Processing und Finals",
    "sad": "StarAberrationDiagnostics (Karten, CSV)",
    "rejected": "Aussortierte Lights (REJECTED)",
}
DEFAULT = ("lights", "calibration", "logs", "processing")


class _Sink(io.RawIOBase):
    """Write end of the ZIP: collects the bytes until the generator hands them out."""

    def __init__(self):
        self.parts: list[bytes] = []
        self.pos = 0

    def writable(self):
        return True

    def write(self, b):
        self.parts.append(bytes(b))
        self.pos += len(b)
        return len(b)

    def tell(self):
        return self.pos

    def drain(self):
        out, self.parts = self.parts, []
        return out


def _zip_stream(files: list[tuple[str, str]]):
    """files: (absolute path, name in the ZIP). Unreadable files are skipped (listed in a note)."""
    sink = _Sink()
    missing = []
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        for full, arc in files:
            try:
                info = zipfile.ZipInfo.from_file(full, arc)
                info.compress_type = zipfile.ZIP_STORED
                with open(full, "rb") as src, z.open(info, "w", force_zip64=True) as dst:
                    while chunk := src.read(CHUNK):
                        dst.write(chunk)
                        yield from sink.drain()
            except OSError:
                missing.append(arc)
            yield from sink.drain()
        if missing:
            z.writestr("FEHLENDE_DATEIEN.txt", "Nicht lesbar beim Herunterladen:\n" + "\n".join(missing))
    yield from sink.drain()


def _zip_response(files: list[tuple[str, str]], name: str) -> Response:
    if not files:
        abort(404, "Keine Dateien")
    disp = f"attachment; filename=\"{name.encode('ascii', 'replace').decode().replace('?', '_')}\"; " \
           f"filename*=UTF-8''{quote(name)}"
    return Response(_zip_stream(files), mimetype="application/zip",
                    headers={"Content-Disposition": disp, "X-Accel-Buffering": "no"})


def _under(path: str, root: str) -> bool:
    return path.startswith(root + "/")


def session_files(s: Session) -> dict[str, list[tuple[str, int]]]:
    """Files of a session per category: [(stored path, size)]. Files of other sessions below the same
    folder (session root = target folder) are left out."""
    cfg = current_app.config
    others = [r for r in db.session.scalars(select(Session.root)) if r != s.root and _under(r, s.root)]

    def mine(p: str) -> bool:
        return _under(p, s.root) and not any(_under(p, o) for o in others)

    out: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for f in db.session.scalars(select(Frame).where(Frame.session_root == s.root)):
        if f.frame_type == "light":
            out["rejected" if f.rejected else "lights"].append((f.path, f.size))
        elif f.frame_type in ("flat", "dark", "bias", "darkflat"):
            out["rejected" if f.rejected else "calibration"].append((f.path, f.size))
        else:
            out["processing"].append((f.path, f.size))          # stacks next to the raw data
    for model in (Intermediate, Version):
        for p, size in db.session.execute(select(model.path, model.size).where(model.path.startswith(s.root + "/"))):
            if mine(p):
                out["processing"].append((p, size))
    for model in (PhdLog, NightLog, WbppRun):
        for p, size in db.session.execute(select(model.path, model.size).where(model.path.startswith(s.root + "/"))):
            if mine(p):
                out["logs"].append((p, size))
    for (folder,) in db.session.execute(select(SadSeries.folder).where(SadSeries.session_root == s.root)):
        out["sad"] += _sad_files(cfg, folder)
    return {k: sorted(set(v)) for k, v in out.items()}


def _sad_files(cfg, folder: str) -> list[tuple[str, int]]:
    from webapp.archive.sad import folder_files
    return folder_files(cfg, folder)


def session_summary(s: Session) -> list[dict]:
    files = session_files(s)
    return [dict(key=k, label=lbl, n=len(files.get(k, [])), size=sum(sz for _, sz in files.get(k, [])),
                 default=k in DEFAULT) for k, lbl in CATEGORIES.items() if files.get(k)]


def _entries(paths) -> list[tuple[str, str]]:
    cfg = current_app.config
    out = []
    for p in paths:
        full = archives.resolve(cfg, p)
        if full is not None:
            out.append((str(full), p))
    return out


@main.route("/session/<int:sid>/download.zip")
def download_session(sid: int):
    s = db.session.get(Session, sid) or abort(404)
    want = [k for k in request.args.getlist("k") if k in CATEGORIES] or list(DEFAULT)
    files = session_files(s)
    paths = sorted({p for k in want for p, _ in files.get(k, [])})
    t = s.target
    name = f"{t.name if t else 'Session'} {s.date.isoformat() if s.date else s.label or 'Session'}.zip"
    return _zip_response(_entries(paths), name)


def target_finals(t: Target) -> list[tuple[str, int]]:
    """Results of a target: its versions (JPG/PNG/TIFF) and every file in a Finals folder (any format)."""
    folders = t.folders or []
    out = {(v.path, v.size) for v in t.versions}
    for p, size in db.session.execute(select(Intermediate.path, Intermediate.size)
                                      .where(Intermediate.target_folder.in_(folders))):
        if "/Finals/" in f"/{p}":
            out.add((p, size))
    return sorted(out)


@main.route("/target/<int:tid>/finals.zip")
def download_finals(tid: int):
    t = db.session.get(Target, tid) or abort(404)
    return _zip_response(_entries(p for p, _ in target_finals(t)), f"{t.name} Finals.zip")


@main.route("/version/<int:vid>/file")
def download_version(vid: int):
    v = db.session.get(Version, vid) or abort(404)
    full = archives.resolve(current_app.config, v.path)
    if full is None or not full.is_file():
        abort(404)
    return send_file(full, as_attachment=True, download_name=v.path.rsplit("/", 1)[-1])


@main.route("/version/<int:vid>/overlay.svg")
def version_overlay(vid: int):
    """The annotation overlay of a version. Shown through <img> (no scripts run there); the headers also keep
    a directly opened SVG from running anything."""
    from webapp.archive.overlays import target_overlays
    v = db.session.get(Version, vid) or abort(404)
    if v.target is None:
        abort(404)
    path = target_overlays(current_app.config, v.target)[0].get(v.id)
    full = archives.resolve(current_app.config, path) if path else None
    if full is None or not full.is_file():
        abort(404)
    r = send_file(full, mimetype="image/svg+xml", conditional=True, max_age=3600)
    r.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
    r.headers["X-Content-Type-Options"] = "nosniff"
    return r


VIDEO_TYPES = {"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime", "webm": "video/webm"}


@main.route("/version/<int:vid>/video")
def stream_video(vid: int):
    """A video version for the player (range requests, so it can be skipped through without loading all)."""
    v = db.session.get(Version, vid) or abort(404)
    full = archives.resolve(current_app.config, v.path)
    if not v.is_video or full is None or not full.is_file():
        abort(404)
    return send_file(full, mimetype=VIDEO_TYPES.get(v.path.rsplit(".", 1)[-1].lower(), "video/mp4"),
                     conditional=True, max_age=3600)



# --------------------------------------------------------------------------- AstroBin acquisition CSV
ASTROBIN_COLUMNS = ["date", "filter", "number", "duration", "iso", "binning", "gain", "sensorCooling", "fNumber",
                    "darks", "flats", "flatDarks", "bias", "bortle", "meanSqm", "meanFwhm", "temperature"]


def astrobin_rows(sessions) -> list[dict]:
    """Acquisition lines in the format of AstroBin's CSV import: one per night, filter, exposure, gain/ISO,
    binning and sensor temperature. Rejected and duplicate lights are left out. AstroBin wants its own
    filter id in "filter" - the filter name stands there and is replaced on upload."""
    from webapp.archive import metrics
    from webapp.main.rigs import Resolver
    res = Resolver(current_app.config["FOCAL_TOLERANCE"])
    fwhm = {}
    for root, rr in metrics.session_rows([s.root for s in sessions]).items():
        for f, m in rr:
            if m.fwhm_arcsec:
                fwhm[f.id] = m.fwhm_arcsec
    out = []
    for s in sessions:
        lights = db.session.scalars(select(Frame).where(Frame.session_root == s.root, Frame.frame_type == "light",
                                                        Frame.rejected.is_(False), Frame.duplicate.is_(False))).all()
        cal = defaultdict(int)
        flats_by_filter = defaultdict(int)
        for f in db.session.scalars(select(Frame).where(Frame.session_root == s.root, Frame.rejected.is_(False),
                                                        Frame.frame_type.in_(("dark", "flat", "bias", "darkflat")))):
            cal[f.frame_type] += 1
            if f.frame_type == "flat":
                flats_by_filter[f.filter] += 1
        groups: dict[tuple, list] = defaultdict(list)
        for f in lights:
            night = f.night or (f.date_obs.date() if f.date_obs else s.date)
            iso = f.iso or _iso_from_name(f.path)
            # a cooled sensor holds its set point: separate lines per set point; uncooled (DSLR) ones are not split
            temps = round(f.temp) if f.temp is not None and f.temp <= 0 else None
            rig, _ = res.resolve(s.root, f.camera, round(f.focal) if f.focal else None)
            groups[(night, f.filter, f.exptime, f.gain, iso, f.binning or 1, temps,
                    rig.id if rig else (f.camera, f.focal_group or round(f.focal or 0)))].append(f)
        for (night, filt, exp, gain, iso, binning, temp, _rig), fs in sorted(
                groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]), kv[0][2] or 0)):
            rig, _ = res.resolve(s.root, fs[0].camera, round(fs[0].focal) if fs[0].focal else None)
            focal = fs[0].focal
            fr = None
            if rig:
                rng = rig.f_ratio_range_for(rig.factor_for(focal) or 1.0)
                fr = round(rng[0], 1) if rng else None
            fw = [fwhm[f.id] for f in fs if f.id in fwhm]
            out.append(dict(date=night.isoformat() if night else "", filter=filt or "", number=len(fs),
                            duration=f"{exp:g}" if exp else "", iso=f"{iso:g}" if iso else "", binning=binning,
                            gain=f"{gain:g}" if gain is not None and not iso else "",
                            sensorCooling=temp if temp is not None else "", fNumber=fr or "",
                            darks=cal["dark"] or "", flats=flats_by_filter.get(filt) or cal["flat"] or "",
                            flatDarks=cal["darkflat"] or "", bias=cal["bias"] or "", bortle="", meanSqm="",
                            meanFwhm=round(sorted(fw)[len(fw) // 2], 2) if fw else "", temperature=""))
    return out


def _iso_from_name(path: str):
    """ISO of a DSLR light from its ASIAIR file name (…_ISO800_…) - the FITS header has none."""
    import re
    m = re.search(r"_ISO(\d{2,6})_", path)
    return float(m.group(1)) if m else None


def _csv_response(rows, name):
    import csv
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ASTROBIN_COLUMNS)
    w.writeheader()
    w.writerows(rows)
    disp = f"attachment; filename=\"{name.encode('ascii', 'replace').decode().replace('?', '_')}\"; " \
           f"filename*=UTF-8''{quote(name)}"
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": disp})


@main.route("/session/<int:sid>/astrobin.csv")
def astrobin_session(sid: int):
    s = db.session.get(Session, sid) or abort(404)
    t = s.target
    return _csv_response(astrobin_rows([s]), f"{t.name if t else 'Session'} {s.date or ''} AstroBin.csv")


@main.route("/target/<int:tid>/astrobin.csv")
def astrobin_target(tid: int):
    t = db.session.get(Target, tid) or abort(404)
    sessions = sorted([s for s in t.sessions if s.lights], key=lambda s: (s.date is None, s.date))
    return _csv_response(astrobin_rows(sessions), f"{t.name} AstroBin.csv")
