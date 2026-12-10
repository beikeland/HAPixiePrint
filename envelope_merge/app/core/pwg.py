"""PDF -> PWG raster (image/pwg-raster, PWG 5102.4) / JPEG pages, for printers that do not accept PDF."""
import io, struct
import fitz
import numpy as np


def render_pages(pdf_bytes, dpi):
    """-> list of (rgb uint8 array h*w*3, width_pt, height_pt), page rotation applied."""
    out = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).copy()
            out.append((a, page.rect.width, page.rect.height))
    return out


def _encode_row(row):
    """PackBits-like pixel coding of one RGB row: control 0..127 repeat next pixel n+1 times, 129..255 literal 257-c pixels."""
    w = row.shape[0]
    change = np.flatnonzero(np.any(row[1:] != row[:-1], axis=1)) + 1
    bounds = [0, *change.tolist(), w]
    out, literal = bytearray(), []

    def flush():
        while literal:
            chunk, rest = literal[:128], literal[128:]
            if len(chunk) == 1:
                out.extend(b"\x00" + chunk[0])
            else:
                out.append(257 - len(chunk)); out.extend(b"".join(chunk))
            literal[:] = rest

    for s, e in zip(bounds[:-1], bounds[1:]):
        n, px = e - s, row[s].tobytes()
        if n == 1:
            literal.append(px)
        else:
            flush()
            while n > 0:
                k = min(n, 128); out.append(k - 1); out.extend(px); n -= k
    flush()
    return bytes(out)


def _header(w, h, dpi, wpt, hpt, total, media_type="", size_name=""):
    hdr = bytearray(1796)
    def s(off, text): hdr[off:off + len(text)] = text.encode("ascii")[:63]
    def u(off, v): struct.pack_into(">I", hdr, off, int(v))
    s(0, "PwgRaster"); s(128, media_type); s(1732, size_name)
    u(276, dpi); u(280, dpi)                       # HWResolution
    u(340, 1)                                       # NumCopies
    u(352, round(wpt)); u(356, round(hpt))          # PageSize (points)
    u(372, w); u(376, h)                            # Width, Height (pixels)
    u(384, 8); u(388, 24); u(392, w * 3)            # bits per colour, per pixel, bytes per line
    u(396, 0); u(400, 19); u(420, 3)                # chunky, sRGB, 3 colours
    u(452, total); u(456, 1); u(460, 1)             # TotalPageCount, cross/feed transform
    u(464, 0); u(468, 0); u(472, w); u(476, h)      # ImageBox
    u(480, 0xFFFFFF)                                # AlternatePrimary (white)
    return bytes(hdr)


def pwg_raster(pdf_bytes, dpi=300, media_type="", size_name=""):
    pages = render_pages(pdf_bytes, dpi)
    out = bytearray(b"RaS2")
    for a, wpt, hpt in pages:
        h, w, _ = a.shape
        out += _header(w, h, dpi, wpt, hpt, len(pages), media_type, size_name)
        y = 0
        while y < h:
            n = 1
            while y + n < h and n < 256 and np.array_equal(a[y + n], a[y]):
                n += 1
            out.append(n - 1); out += _encode_row(a[y]); y += n
    return bytes(out), len(pages)


def jpeg_pages(pdf_bytes, dpi=300, quality=95):
    from PIL import Image
    res = []
    for a, _, _ in render_pages(pdf_bytes, dpi):
        buf = io.BytesIO()
        Image.fromarray(a).save(buf, "JPEG", quality=quality, dpi=(dpi, dpi))
        res.append(buf.getvalue())
    return res
