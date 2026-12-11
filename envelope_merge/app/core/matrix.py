"""The Data Matrix on a La Poste stamp. The PDF carries it as a tiny bitmap (2 px per module), so printing that bitmap
(or a re-sampled crop of it) loses crispness. Here the symbol is read once, its payload kept (for checking a printed
envelope later) and the exact same symbol regenerated as vector squares at render time. Everything is checked against
the original: if a regenerated symbol differs by a single module, the stamp keeps its raster matrix."""
import io
import math
from functools import lru_cache

import numpy as np
import zxingcpp
from PIL import Image, ImageDraw

DM = zxingcpp.BarcodeFormat.DataMatrix


class MatrixError(ValueError):
    pass


# -- helpers --------------------------------------------------------------------------------
def _crop_dark(dark):
    ys, xs = np.where(dark)
    if not len(ys):
        raise MatrixError("empty image")
    return dark[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _runs(line):
    out, n = [], 1
    for i in range(1, len(line)):
        if line[i] == line[i - 1]:
            n += 1
        else:
            out.append(n); n = 1
    return out + [n]


def bitmap_grid(dark):
    """Module grid (True = dark) of a clean bitmap symbol: whole pixels per module, nothing else in the picture."""
    dark = _crop_dark(dark)
    runs = [r for line in (dark[0], dark[-1], dark[:, 0], dark[:, -1]) for r in _runs(line)]
    pitch = math.gcd(*runs) if len(runs) > 1 else runs[0]
    if pitch < 1 or dark.shape[0] % pitch or dark.shape[1] % pitch:
        raise MatrixError("not a regular module grid")
    grid = dark[pitch // 2::pitch, pitch // 2::pitch]
    if not np.array_equal(np.kron(grid, np.ones((pitch, pitch), bool)), dark):
        raise MatrixError("bitmap is not a clean module grid")
    return grid


@lru_cache(maxsize=1)
def versions():
    """{(rows, cols): version} as zxing-cpp numbers Data Matrix sizes (rows <= cols; squares and rectangles)."""
    out = {}
    for v in range(1, 49):
        try:
            img = np.array(zxingcpp.create_barcode("1", DM, version=v).to_image())
            out[_crop_dark(img < 128).shape] = v
        except Exception:                                    # noqa: BLE001
            continue
    return out


@lru_cache(maxsize=64)
def _generate(payload, version):
    """Grid of the symbol zxing-cpp builds for this payload (str for text, bytes for binary) at a fixed size."""
    size = {v: sz for sz, v in versions().items()}.get(version)
    if size is None:
        raise MatrixError(f"unknown Data Matrix version {version}")
    try:
        img = np.array(zxingcpp.create_barcode(payload, DM, version=version).to_image())
    except Exception as e:                                   # noqa: BLE001
        raise MatrixError(f"cannot encode at version {version}: {e}")
    grid = _crop_dark(img < 128)
    if grid.shape != size:                                   # the library quietly picked another size
        raise MatrixError(f"version {version} came out {grid.shape}, expected {size}")
    return grid


def orient(grid, k, flip):
    """The generated (landscape) grid as it sits on the page: optional mirror, then k quarter turns."""
    return np.rot90(np.fliplr(grid) if flip else grid, k)


def _payload(dm):
    return dm["text"] if dm.get("text") is not None else bytes(dm["bytes"])


def page_grid(dm):
    """The regenerated symbol in page orientation, for a stamp's stored matrix record."""
    grid = orient(_generate(_payload(dm), dm["version"]), dm["k"], dm["flip"])
    x0, y0, x1, y1 = dm["rect"]
    want = (x1 - x0) / (y1 - y0)
    if abs(grid.shape[1] / grid.shape[0] - want) > 0.08 * want:
        raise MatrixError("regenerated symbol does not fit where the matrix sits")
    return grid


def fit(payload, native):
    """Find the version and orientation that reproduce the native grid exactly. -> (version, k, flip) or None."""
    ver = versions().get(tuple(sorted(native.shape)))
    if ver is None:
        return None
    try:
        gen = _generate(payload, ver)
    except MatrixError:
        return None
    for k in range(4):
        for flip in (False, True):
            g = orient(gen, k, flip)
            if g.shape == native.shape and np.array_equal(g, native):
                return ver, k, flip
    return None


def _decode(gray):
    res = zxingcpp.read_barcodes(gray, formats=DM)
    return res[0] if res else None


def _record(r):
    return {"bytes": bytes(r.bytes), "text": r.text if str(r.content_type).endswith("Text") else None}


# -- intake: from the stamp's own PDF -----------------------------------------------------------
def from_page(page, stamp_rect, pix, dpi, border):
    """Find the Data Matrix bitmap inside the stamp on a PDF page. pix is the (not yet bordered) crop that was rendered
    for the stamp, border the number of pixels per ring added around it afterwards.
    -> {bytes, text, version, k, flip, rect} (rect: where it sits in the stored PNG), or just {bytes, text} when the symbol
    was read but cannot be redrawn exactly, or None when no matrix is found."""
    import fitz
    scale = dpi / 72
    for im in page.get_image_info(xrefs=True):
        bb = fitz.Rect(im["bbox"])
        if not im.get("xref") or not stamp_rect.contains(bb):
            continue
        try:
            native = np.array(Image.open(io.BytesIO(page.parent.extract_image(im["xref"])["image"])).convert("L"))
        except Exception:                                    # noqa: BLE001
            continue
        r = _decode(np.pad(native, 8, constant_values=255))
        if r is None:
            continue
        rec = _record(r)
        try:
            grid = bitmap_grid(native < 128)
            found = fit(_payload(rec), grid)
        except MatrixError:
            found = None
        if found:
            off = 2 * border
            rec.update(version=found[0], k=found[1], flip=found[2],
                       rect=[bb.x0 * scale - pix.x + off, bb.y0 * scale - pix.y + off,
                             bb.x1 * scale - pix.x + off, bb.y1 * scale - pix.y + off])
        return rec
    return None


# -- backfill: from a stored PNG crop --------------------------------------------------------------
def from_png(png):
    """Same record from a stored stamp crop (no original PDF): the payload from decoding, the symbol's position from its
    dark pixels, the size and orientation from the one regenerated symbol that matches every module."""
    gray = np.array(Image.open(io.BytesIO(png)).convert("L"))
    r = _decode(gray)
    if r is None:
        return None
    rec = _record(r)
    p = r.position
    xs = [p.top_left.x, p.top_right.x, p.bottom_left.x, p.bottom_right.x]
    ys = [p.top_left.y, p.top_right.y, p.bottom_left.y, p.bottom_right.y]
    if max(xs) - min(xs) < 4 or max(ys) - min(ys) < 4:
        return rec
    # an axis-aligned symbol has two corners sharing each x and each y; otherwise leave the raster alone
    if not (abs(p.top_left.x - p.bottom_left.x) < 2 and abs(p.top_right.x - p.bottom_right.x) < 2
            and abs(p.top_left.y - p.top_right.y) < 2 and abs(p.bottom_left.y - p.bottom_right.y) < 2) and \
       not (abs(p.top_left.y - p.bottom_left.y) < 2 and abs(p.top_right.y - p.bottom_right.y) < 2
            and abs(p.top_left.x - p.top_right.x) < 2 and abs(p.bottom_left.x - p.bottom_right.x) < 2):
        return rec
    m = 3
    x0, x1 = max(int(min(xs)) - m, 0), min(int(max(xs)) + m + 1, gray.shape[1])
    y0, y1 = max(int(min(ys)) - m, 0), min(int(max(ys)) + m + 1, gray.shape[0])
    dark = gray[y0:y1, x0:x1] < 128
    try:
        box = _crop_dark(dark)
    except MatrixError:
        return rec
    h, w = box.shape
    ys_, xs_ = np.where(dark)
    bx0, by0 = x0 + xs_.min(), y0 + ys_.min()
    best = None
    for (rows, cols), ver in versions().items():
        try:
            gen = _generate(_payload(rec), ver)
        except MatrixError:
            continue
        for k in range(4):
            for flip in (False, True):
                g = orient(gen, k, flip)
                if abs(g.shape[0] / g.shape[1] - h / w) > 0.08 * h / w:
                    continue
                cy = (np.arange(g.shape[0]) + 0.5) * h / g.shape[0]
                cx = (np.arange(g.shape[1]) + 0.5) * w / g.shape[1]
                sample = box[np.minimum(cy.astype(int), h - 1)][:, np.minimum(cx.astype(int), w - 1)]
                miss = int((sample != g).sum())
                if miss == 0 and (best is None or miss < best[0]):
                    best = (miss, ver, k, flip)
    if best:
        rec.update(version=best[1], k=best[2], flip=best[3], rect=[float(bx0), float(by0), float(bx0 + w), float(by0 + h)])
    return rec


# -- render -------------------------------------------------------------------------------------
def blank(png, rect, margin=1):
    """The stamp crop with the raster matrix painted out (a pixel of margin for resampling fringes)."""
    im = Image.open(io.BytesIO(png)).convert("RGB")
    x0, y0, x1, y1 = rect
    ImageDraw.Draw(im).rectangle([int(x0) - margin, int(y0) - margin, math.ceil(x1) + margin - 1, math.ceil(y1) + margin - 1],
                                 fill=(255, 255, 255))
    out = io.BytesIO(); im.save(out, "PNG")
    return out.getvalue()


def svg_path(grid, x, y, w, h):
    """One path of squares (horizontal runs merged) covering the rectangle x, y, w, h."""
    rows, cols = grid.shape
    cw, ch = w / cols, h / rows
    parts = []
    for i in range(rows):
        j = 0
        while j < cols:
            if grid[i, j]:
                k = j
                while k < cols and grid[i, k]:
                    k += 1
                parts.append(f"M{x + j * cw:.4f} {y + i * ch:.4f}h{(k - j) * cw:.4f}v{ch:.4f}h{-(k - j) * cw:.4f}z")
                j = k
            else:
                j += 1
    return "".join(parts)
