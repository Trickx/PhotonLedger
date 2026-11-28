"""Star measurement of a light (numpy only): number of stars, HFR, FWHM, eccentricity, background.

  1. Colour (Bayer) frames are binned 2x2 - removes the colour pattern; values are given in sensor pixels
     (the widening by the 2x2 box is taken off the star width again).
  2. Background: median per 64x64 tile, noise from the MAD of the rest.
  3. Stars: local maxima 5 sigma above the background whose profile is star-like (not a hot pixel).
  4. Shape: the logarithm of a Gaussian is a parabola - its curvature along x, y and both diagonals
     (second differences around the peak) gives the inverse covariance of the star, independent of where
     the centre lies within the pixel. From it: FWHM (geometric mean of both axes) and eccentricity.
     HFR as N.I.N.A. defines it: flux-weighted mean distance from the centroid.
  5. Medians over the bright, unsaturated stars.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

VERSION = 3
TILE = 64
DETECT_SIGMA = 5.0
MEASURE_SIGMA = 15.0                # peak above background (in noise sigma) for shape measurements
MAX_MEASURED = 3000
BOX = 6                             # half size of the cutout for HFR (pixels after binning)
FWHM_PER_SIGMA = 2.0 * math.sqrt(2.0 * math.log(2.0))


def load(path: Path) -> tuple[np.ndarray, int]:
    """Pixel data of a FITS light as float32 (2-D) and the binning applied."""
    import warnings

    from astropy.io import fits
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")                 # truncated files: an error below, no warning noise
        with fits.open(path, memmap=False) as hd:
            hdu = next((h for h in hd if getattr(h, "data", None) is not None and h.data.ndim >= 2), None)
            if hdu is None:
                raise ValueError("keine Bilddaten")
            data = np.asarray(hdu.data, dtype=np.float32)
            bayer = any(k in hdu.header for k in ("BAYERPAT", "COLORTYP")) and \
                str(hdu.header.get("COLORTYP", "x")).upper() != "MONO"
    if data.ndim == 3:                                  # RGB cube: luminance, no binning needed
        data = data[:3].mean(axis=0) if data.shape[0] in (3, 4) else data[0]
        bayer = False
    if bayer:
        h, w = data.shape[0] // 2 * 2, data.shape[1] // 2 * 2
        data = (data[0:h:2, 0:w:2] + data[1:h:2, 0:w:2] + data[0:h:2, 1:w:2] + data[1:h:2, 1:w:2]) * 0.25
        return data, 2
    return data, 1


def _background(d: np.ndarray) -> tuple[np.ndarray, float]:
    h, w = d.shape
    th, tw = max(1, h // TILE), max(1, w // TILE)
    core = d[:th * TILE, :tw * TILE] if h >= TILE and w >= TILE else d
    if h >= TILE and w >= TILE:
        tiles = core.reshape(th, TILE, tw, TILE).transpose(0, 2, 1, 3).reshape(th, tw, -1)
        grid = np.median(tiles, axis=2)
        bg = np.repeat(np.repeat(grid, TILE, axis=0), TILE, axis=1)
        bg = np.pad(bg, ((0, h - bg.shape[0]), (0, w - bg.shape[1])), mode="edge")
    else:
        bg = np.full_like(d, np.median(d))
    sample = (d - bg)[::3, ::3]
    mad = float(np.median(np.abs(sample - np.median(sample))))
    return bg, max(mad * 1.4826, 1e-6)


def _second_diff(r: np.ndarray, ys, xs, dy: int, dx: int) -> np.ndarray:
    """Curvature of ln(I) along (dy, dx) through the peaks (NaN where a neighbour is not above 0)."""
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.log(r[ys, xs])
        a = np.log(r[ys - dy, xs - dx])
        b = np.log(r[ys + dy, xs + dx])
        return -(a - 2 * c + b) / float(dy * dy + dx * dx)


def measure_array(d: np.ndarray, binning: int = 1) -> dict:
    bg, sigma = _background(d)
    r = d - bg
    h, w = r.shape
    m = BOX + 1
    core = r[m:h - m, m:w - m]
    peak = core > DETECT_SIGMA * sigma
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                peak &= core >= r[m + dy:h - m + dy, m + dx:w - m + dx]
    ys, xs = np.nonzero(peak)
    ys, xs = ys + m, xs + m
    out = dict(stars=0, hfr_px=None, fwhm_px=None, ecc=None,
               background=round(float(np.median(bg)), 2), noise=round(float(sigma), 3))
    if not len(ys):
        return out
    # star-like: positive neighbours, curvature of a star (hot pixels and cosmics are much sharper)
    qx = _second_diff(r, ys, xs, 0, 1)
    qy = _second_diff(r, ys, xs, 1, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        sx2, sy2 = 1.0 / qx, 1.0 / qy
    lo = 0.36 if binning == 1 else 0.12            # binned: sharp stars get narrow, hot pixels are diluted anyway
    ok = np.isfinite(sx2) & np.isfinite(sy2) & (sx2 > lo) & (sy2 > lo) & (sx2 < 225) & (sy2 < 225)
    ys, xs, qx, qy = ys[ok], xs[ok], qx[ok], qy[ok]
    out["stars"] = int(len(ys))
    if not len(ys):
        return out
    # shape from bright, unsaturated stars
    peaks = r[ys, xs]
    # saturated (clipped) stars have a flat top - their curvature says nothing about the width: a neighbour
    # within 5 % of the peak value marks them (a resolved star drops clearly to its neighbours)
    nb = np.max(np.stack([r[ys + dy, xs + dx] for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0))]), axis=0)
    flat = nb > 0.95 * peaks
    sat = 0.9 * (float(np.max(d)) - float(np.median(bg)))
    good = (peaks > MEASURE_SIGMA * sigma) & (peaks < sat) & ~flat
    if good.sum() < 5:
        return out
    order = np.argsort(-peaks[good])[:MAX_MEASURED]
    ys, xs, qx, qy = ys[good][order], xs[good][order], qx[good][order], qy[good][order]
    # again with a step of about one sigma: neighbours clearly below the peak, much less noise
    step = np.clip(np.rint(np.sqrt(2.0 / (qx + qy))), 1, BOX // 2).astype(int)
    q45 = np.empty(len(ys))
    q135 = np.empty(len(ys))
    for k in np.unique(step):
        i = step == k
        qx[i] = _second_diff(r, ys[i], xs[i], 0, k)
        qy[i] = _second_diff(r, ys[i], xs[i], k, 0)
        q45[i] = _second_diff(r, ys[i], xs[i], k, k)
        q135[i] = _second_diff(r, ys[i], xs[i], k, -k)
    p12 = (q45 - q135) / 2.0                     # inverse covariance P = [[qx, p12], [p12, qy]]
    det = qx * qy - p12 * p12
    with np.errstate(invalid="ignore", divide="ignore"):
        tr = qx + qy
        disc = np.sqrt(np.maximum(tr * tr / 4 - det, 0))
        l1, l2 = tr / 2 + disc, tr / 2 - disc     # eigenvalues of P (1/variance along the axes)
        # binning integrates over a box b pixels wide: that adds (b² - 1) / 12 sensor px² (in binned px:
        # divided by b²) to the variance compared with the unbinned frame - taken off again
        box = (binning * binning - 1) / (12.0 * binning * binning)
        var_minor, var_major = 1.0 / l1 - box, 1.0 / l2 - box
        fwhm = FWHM_PER_SIGMA * np.sqrt(np.sqrt(var_minor * var_major))
        ecc = np.sqrt(1.0 - var_minor / var_major)
    fine = np.isfinite(fwhm) & np.isfinite(ecc) & (det > 0) & (l2 > 0) & (var_minor > 0)
    if fine.sum() < 5:
        return out
    # HFR: flux-weighted mean distance from the centroid within the box
    oy, ox = np.mgrid[-BOX:BOX + 1, -BOX:BOX + 1]
    ys_f, xs_f = ys[fine], xs[fine]
    cut = r[ys_f[:, None, None] + oy[None], xs_f[:, None, None] + ox[None]]
    wgt = np.where(cut > 2 * sigma, cut, 0.0)
    flux = wgt.sum(axis=(1, 2))
    cy = (wgt * oy).sum(axis=(1, 2)) / flux
    cx = (wgt * ox).sum(axis=(1, 2)) / flux
    dist = np.sqrt((oy[None] - cy[:, None, None]) ** 2 + (ox[None] - cx[:, None, None]) ** 2)
    hfr = (wgt * dist).sum(axis=(1, 2)) / flux
    out.update(hfr_px=round(float(np.median(hfr)) * binning, 3),
               fwhm_px=round(float(np.median(fwhm[fine])) * binning, 3),
               ecc=round(float(np.median(ecc[fine])), 3), measured=int(fine.sum()))
    return out


def measure(path: Path) -> dict:
    d, binning = load(path)
    res = measure_array(d, binning)
    res["binning"] = binning
    return res
