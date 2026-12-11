#!/usr/bin/env python3
import math, re
import fitz  # pymupdf
import numpy as np
import zxingcpp

from . import matrix

DPI = 208
WEIGHT_RE = re.compile(r"Max\s*(\d+)\s*g", re.I)
SD_RE = re.compile(r"SD\s*:\s*(\S+)", re.I)
VALID_RE = re.compile(r"Validit[ée]\s*:\s*(\d{2})\s*(\d{2})\s*(\d{4})", re.I)

def centre(r):
    return ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)

def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])

def barcode_rects(page, dpi=300):
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    s = 72 / dpi
    out = []
    for r in zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.DataMatrix):
        p = r.position
        xs = [p.top_left.x, p.top_right.x, p.bottom_left.x, p.bottom_right.x]
        ys = [p.top_left.y, p.top_right.y, p.bottom_left.y, p.bottom_right.y]
        out.append(fitz.Rect(min(xs) * s, min(ys) * s, max(xs) * s, max(ys) * s))
    return out

def stamps_on_page(page):
    page_area = page.rect.get_area()
    anchors, sds, vals, items = [], [], [], []
    for blk in page.get_text("dict")["blocks"]:
        for line in blk.get("lines", []):
            txt = "".join(s["text"] for s in line["spans"]).strip()
            if not txt:
                continue
            r = fitz.Rect(line["bbox"])
            items.append(r)
            if WEIGHT_RE.search(txt):
                anchors.append({"weight": int(WEIGHT_RE.search(txt).group(1)),
                                "c": centre(r), "rect": None, "sd": None, "validity": None})
            m = SD_RE.search(txt)
            if m:
                sds.append((m.group(1), centre(r)))
            m = VALID_RE.search(txt)
            if m:
                vals.append((f"{m[3]}-{m[2]}-{m[1]}", centre(r)))
    if not anchors:
        return []
    # graphics: frames, logos, images (ignore anything near page-sized)
    for d in page.get_drawings():
        r = fitz.Rect(d["rect"])
        if 0 < r.get_area() < page_area * 0.4:
            items.append(r)
    for im in page.get_image_info():
        r = fitz.Rect(im["bbox"])
        if r.get_area() < page_area * 0.4:
            items.append(r)
    items.extend(barcode_rects(page))

    # each stamp sits in its own dashed frame; assign items by frame, not by distance
    frames = [fitz.Rect(d["rect"]) for d in page.get_drawings()
              if 0.002 * page_area < fitz.Rect(d["rect"]).get_area() < page_area * 0.4]
    def cell(c):
        hit = [f for f in frames if f.contains(fitz.Point(*c))]
        return min(hit, key=lambda f: f.get_area()) if hit else None
    def owner(c):
        f = cell(c)
        if f is not None:
            same = [a for a in anchors if f.contains(fitz.Point(*a["c"]))]
            if same:
                return same[0]
        return min(anchors, key=lambda a: dist(a["c"], c))
    for r in items:
        a = owner(centre(r))
        a["rect"] = fitz.Rect(r) if a["rect"] is None else a["rect"] | r
    for sd, c in sds:
        owner(c)["sd"] = sd
    for iso, c in vals:
        owner(c)["validity"] = iso
    return anchors

def add_borders(pix, n):
    if n <= 0:
        return pix
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    img = np.pad(img, ((n, n), (n, n), (0, 0)), constant_values=255)  # white ring
    img = np.pad(img, ((n, n), (n, n), (0, 0)), constant_values=0)    # black ring
    out = fitz.Pixmap(fitz.csRGB, img.shape[1], img.shape[0],
                      np.ascontiguousarray(img).tobytes(), False)
    out.set_dpi(DPI, DPI)
    return out


def read_stamps(pdf_path):
    """-> [{sd, weight, art (artwork hash), validity (ISO), png, w, h, dm (Data Matrix record or None)}] in sheet order."""
    out, order, pad = [], {}, 0.5 / 25.4 * 72
    for page in fitz.open(pdf_path):
        arts = [i for i in page.get_image_info(xrefs=True, hashes=True) if i["width"] > 100]
        found = sorted(stamps_on_page(page), key=lambda s: (round(s["rect"].y0), s["rect"].x0))
        for s in found:
            art = next((i for i in arts if s["rect"].contains(fitz.Rect(i["bbox"]))), None)
            art_hash = art["digest"].hex() if art and art.get("digest") else "plain"
            clip = (s["rect"] + (-pad, -pad, pad, pad)) & page.rect
            pix = page.get_pixmap(dpi=DPI, clip=clip, alpha=False)
            pix.set_dpi(DPI, DPI)
            try:                                             # the Data Matrix: payload kept, symbol redrawn exactly at render
                dm = matrix.from_page(page, s["rect"], pix, DPI, 1)
            except Exception:                                # noqa: BLE001  (a stamp without it still imports)
                dm = None
            pix = add_borders(pix, 1)
            out.append({"sd": s["sd"], "weight": s["weight"], "art": art_hash, "validity": s["validity"], "png": pix.tobytes("png"),
                        "w": pix.width, "h": pix.height, "dm": dm})
    return out
