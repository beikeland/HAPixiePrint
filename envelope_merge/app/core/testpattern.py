"""C6 calibration page: concentric 1-8 mm frames, 100 mm scale bars, edge labels (portrait 114 x 162 mm)."""
import fitz

K = 72 / 25.4
W, H = 114, 162                      # portrait C6, mm
HAIR = 0.15 * K
def P(x, y): return fitz.Point(x * K, y * K)

def pattern():
    doc = fitz.open(); pg = doc.new_page(width=W * K, height=H * K)
    sh = pg.new_shape()
    steps = list(range(1, 9))        # concentric frames 1..8 mm from each edge
    for d in steps:
        sh.draw_rect(fitz.Rect(d * K, d * K, (W - d) * K, (H - d) * K))
    sh.finish(width=HAIR, color=(0, 0, 0))
    # thick tick on frame d at a staggered position on every edge, number below it (inside)
    for d in steps:
        s = 12 + (d - 1) * 11        # position along the edge
        sh.draw_line(P(s, d), P(s + 6, d)); sh.draw_line(P(s, H - d), P(s + 6, H - d))
        sh.draw_line(P(d, s + 6), P(d, s + 18)); sh.draw_line(P(W - d, s + 6), P(W - d, s + 18))
    sh.finish(width=0.6 * K, color=(0, 0, 0))
    sh.commit()
    for d in steps:
        s = 12 + (d - 1) * 11
        pg.insert_text(P(s + 1, 11.5), str(d), fontsize=6)
        pg.insert_text(P(s + 1, H - 9.2), str(d), fontsize=6)
        pg.insert_text(P(10.5, s + 13.5), str(d), fontsize=6)
        pg.insert_text(P(W - 13, s + 13.5), str(d), fontsize=6)
    # 100 mm scale bars with 10 mm ticks (check scale = 100%)
    sh = pg.new_shape()
    x0, y0 = 7, 150
    sh.draw_line(P(x0, y0), P(x0 + 100, y0))
    for i in range(11):
        sh.draw_line(P(x0 + i * 10, y0), P(x0 + i * 10, y0 - (3 if i % 5 else 5)))
    ya, xa = 30, 16
    sh.draw_line(P(xa, ya), P(xa, ya + 100))
    for i in range(11):
        sh.draw_line(P(xa, ya + i * 10), P(xa + (3 if i % 5 else 5), ya + i * 10))
    sh.draw_line(P(W / 2 - 6, H / 2), P(W / 2 + 6, H / 2)); sh.draw_line(P(W / 2, H / 2 - 6), P(W / 2, H / 2 + 6))
    sh.finish(width=HAIR * 1.5, color=(0, 0, 0)); sh.commit()
    for t, (x, y, fs) in {
        "TOP": (W / 2 - 4, 22, 11), "BOTTOM": (W / 2 - 10, H - 22, 11)}.items():
        pg.insert_text(P(x, y), t, fontsize=fs)
    pg.insert_text(P(26, H / 2 - 12), "LEFT", fontsize=11)
    pg.insert_text(P(W - 40, H / 2 - 12), "RIGHT", fontsize=11)
    pg.insert_text(P(26, H / 2 + 14), "C6 114 x 162 mm, 100% scale", fontsize=7)
    pg.insert_text(P(26, H / 2 + 20), "Bars: 100 mm. Number = frame distance", fontsize=6)
    pg.insert_text(P(26, H / 2 + 25), "from the paper edge in mm", fontsize=6)
    return doc



def c6_test_pdf(rotate=90):
    """Landscape page with /Rotate like the envelope PDFs (90 or 270); other values give a plain portrait page."""
    port = pattern()
    out = fitz.open()
    if rotate in (90, 270):
        pg = out.new_page(width=H * K, height=W * K)
        pg.show_pdf_page(pg.rect, port, 0, rotate=rotate)
    else:
        pg = out.new_page(width=W * K, height=H * K)
        pg.show_pdf_page(pg.rect, port, 0)
    pg.set_rotation(rotate)
    return out.tobytes()
