"""Template filling and PDF/PNG rendering (adapted from merge_envelopes.py)."""
import base64, os, re, shutil, subprocess, tempfile
import fitz
from lxml import etree

from . import matrix

SVG = "http://www.w3.org/2000/svg"
NS = {"svg": SVG, "inkscape": "http://www.inkscape.org/namespaces/inkscape",
      "xlink": "http://www.w3.org/1999/xlink"}
LABEL = f"{{{NS['inkscape']}}}label"


def by_label(root, label):
    for e in root.xpath("//*[@inkscape:label]", namespaces=NS):
        if e.get(LABEL).lower() == label.lower():
            return e
    raise ValueError(f"Template has no element labelled '{label}'")


def template_slots(template):
    root = etree.parse(template).getroot()
    nums = sorted(int(m[1]) for e in root.xpath("//*[@inkscape:label]", namespaces=NS)
                  if (m := re.fullmatch(r"[Aa](\d+)", e.get(LABEL))))
    if not nums or nums != list(range(1, len(nums) + 1)):
        raise ValueError(f"Template text labels must be A1, A2, ... without gaps; found {nums}")
    by_label(etree.parse(template).getroot(), "Stamp")
    return [f"A{n}" for n in nums]


def _set_text(el, value):
    tspans = el.findall(f".//{{{SVG}}}tspan")
    if tspans:
        for t in tspans[1:]:
            t.getparent().remove(t)
        tspans[0].text = value
    else:
        el.text = value


def pad_lines(lines, slots, who=""):
    lines = [l.strip() for l in lines if l and l.strip()]
    if len(lines) > len(slots):
        raise ValueError(f"{who or lines[0]}: {len(lines)} address lines but the template has "
                         f"{len(slots)} (add an A{len(slots) + 1} line to the template or shorten the address)")
    return lines + [""] * (len(slots) - len(lines))


def build_svg(template, lines, slots, stamp, tf=None):
    tree = etree.parse(template); root = tree.getroot()
    for slot, text in zip(slots, lines):
        _set_text(by_label(root, slot), text)
    rect = by_label(root, "Stamp")
    x, y, w, h = (float(rect.get(k)) for k in ("x", "y", "width", "height"))
    s = min(w / stamp["w"], h / stamp["h"])
    iw, ih = stamp["w"] * s, stamp["h"] * s
    img = etree.Element(f"{{{SVG}}}image")
    img.set("x", f"{x + (w - iw) / 2:.4f}"); img.set("y", f"{y + (h - ih) / 2:.4f}")
    img.set("width", f"{iw:.4f}"); img.set("height", f"{ih:.4f}")
    img.set("preserveAspectRatio", "none"); img.set(LABEL, "Stamp")
    png, overlay = stamp["png"], None
    dm = stamp.get("dm")
    if dm and dm.get("vector"):                              # redraw the Data Matrix crisply instead of resampling its bitmap
        try:
            grid = matrix.page_grid(dm)
            png = matrix.blank(png, dm["rect"])
            x0, y0, x1, y1 = dm["rect"]
            kx, ky = iw / stamp["w"], ih / stamp["h"]
            overlay = etree.Element(f"{{{SVG}}}path")
            overlay.set("d", matrix.svg_path(grid, float(img.get("x")) + x0 * kx, float(img.get("y")) + y0 * ky,
                                             (x1 - x0) * kx, (y1 - y0) * ky))
            overlay.set("fill", "#000000"); overlay.set("stroke", "none"); overlay.set(LABEL, "Matrix")
        except Exception:                                    # noqa: BLE001  (keep the raster matrix)
            png, overlay = stamp["png"], None
    img.set(f"{{{NS['xlink']}}}href", "data:image/png;base64," + base64.b64encode(png).decode())
    rect.getparent().replace(rect, img)
    if overlay is not None:
        img.addnext(overlay)
    if tf:
        g = etree.Element(f"{{{SVG}}}g")
        g.set("transform", f"translate({tf[1]:.4f} {tf[2]:.4f}) scale({tf[0]:.5f})")
        keep = {"defs", "namedview", "metadata", "title", "desc"}
        for ch in list(root):
            if isinstance(ch.tag, str) and etree.QName(ch).localname not in keep:
                g.append(ch)
        root.append(g)
    return etree.tostring(tree, xml_declaration=True, encoding="utf-8")


def svg_to_pdf(svg_bytes, tmp, name="x"):
    svg, pdf = os.path.join(tmp, name + ".svg"), os.path.join(tmp, name + ".pdf")
    open(svg, "wb").write(svg_bytes)
    exe = shutil.which("inkscape")
    if exe:
        subprocess.run([exe, svg, "--export-type=pdf", f"--export-filename={pdf}"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        import cairosvg
        cairosvg.svg2pdf(url=svg, write_to=pdf)
    return pdf


def svg_to_png(svg_bytes, width=900):
    import cairosvg
    return cairosvg.svg2png(bytestring=svg_bytes, output_width=width, background_color="white")


def safe_transform(template, lines, slots, stamp, safe, tmp):
    import numpy as np
    pdf = svg_to_pdf(build_svg(template, lines, slots, stamp), tmp, "measure")
    page = fitz.open(pdf)[0]
    W, H = page.rect.width * 25.4 / 72, page.rect.height * 25.4 / 72
    pix = page.get_pixmap(dpi=100, colorspace=fitz.csGRAY)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    ys, xs = np.where(img < 250)
    k = 25.4 / 100
    l, r, t, b = xs.min() * k, (xs.max() + 1) * k, ys.min() * k, (ys.max() + 1) * k
    f = min(1.0, (W - 2 * safe) / (r - l), (H - 2 * safe) / (b - t))
    return f, min(max(0, safe - f * l), (W - safe) - f * r), min(max(0, safe - f * t), (H - safe) - f * b)


def render_pdf(template, rows_lines, stamps, rotate=90, safe=0.0):
    """rows_lines: list of address line lists; stamps: one stamp dict per row -> PDF bytes."""
    slots = template_slots(template)
    padded = [pad_lines(l, slots, l[0] if l else "") for l in rows_lines]
    merged = fitz.open()
    with tempfile.TemporaryDirectory() as tmp:
        tf = safe_transform(template, padded[0], slots, stamps[0], safe, tmp) if safe else None
        for i, (lines, st) in enumerate(zip(padded, stamps), 1):
            with fitz.open(svg_to_pdf(build_svg(template, lines, slots, st, tf), tmp, f"{i:03d}")) as one:
                merged.insert_pdf(one)
    if rotate:
        for p in merged:
            p.set_rotation(rotate)
    return merged.tobytes()


def template_info(path):
    """{slots, width_mm, height_mm} or {error}."""
    try:
        slots = template_slots(path)
        root = etree.parse(path).getroot()

        def mm(v):
            m = re.match(r"\s*([\d.]+)\s*(mm|cm|in|px|pt)?", v or "")
            if not m:
                return None
            f = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4 / 72, "px": 25.4 / 96, None: 25.4 / 96}[m[2]]
            return round(float(m[1]) * f, 1)
        w, h = mm(root.get("width")), mm(root.get("height"))
        if not (w and h) and root.get("viewBox"):
            vb = [float(x) for x in root.get("viewBox").replace(",", " ").split()]
            w, h = vb[2], vb[3]
        return {"slots": len(slots), "width_mm": w, "height_mm": h}
    except Exception as e:                                   # noqa: BLE001
        return {"error": str(e)}
