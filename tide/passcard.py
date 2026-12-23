"""Landscape PNG admission pass. Keep the QR pixels on an integer grid."""

import math, io, hashlib, re, textwrap
from pathlib import Path
from functools import lru_cache
import qrcode, reportlab
from PIL import Image, ImageDraw, ImageFont, ImageOps
from .events import local


@lru_cache(maxsize=80)
def font(size, bold):
    return ImageFont.truetype(
        str(
            Path(reportlab.__file__).parent
            / "fonts"
            / ("VeraBd.ttf" if bold else "Vera.ttf")
        ),
        size,
    )


@lru_cache(maxsize=1)
def canvas():
    im = Image.new("RGB", (1800, 820), "#061e24")
    mask = Image.new("L", im.size)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((20, 20, 458, 799), 48, 255)
    d.rounded_rectangle((462, 20, 1779, 799), 48, 255)
    bg = ImageOps.colorize(
        Image.linear_gradient("L").resize(im.size), "#105259", "#062e35"
    )
    b = ImageDraw.Draw(bg)
    b.rectangle((0, 0, 458, 820), fill="#a1efd7")
    b.ellipse((1380, 74, 1590, 284), fill="#ff896c")
    for i in range(14):
        wave = [
            (x, int(198 + i * 12 + 34 * math.sin(x / 96 + i * 0.105)))
            for x in range(1160, 1802)
        ]
        if i == 0:
            b.polygon(wave + [(1802, 315), (1160, 315)], fill="#10494f")
        b.line(wave, fill="#88e4ce" if i < 6 else "#408984", width=3)
    for i in range(7):
        b.arc(
            (-170 - i * 23, 255 - i * 19, 106 + i * 23, 590 + i * 24),
            270,
            440,
            fill="#22ad99",
            width=4,
        )
    b.rounded_rectangle((110, 263, 368, 334), 35, fill="#ff9277")
    im.paste(bg, mask=mask)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((54, 54, 424, 229), 25, "#082f36")
    d.rounded_rectangle((54, 370, 424, 740), 25, "white")
    for y in range(78, 752, 30):
        d.line((460, y, 460, y + 11), "#95efd6", 3)
    return im


def render(r, t, token):
    e = r.show
    im = canvas().copy()
    d = ImageDraw.Draw(im)

    def label(x, y, value, size, width, bold=False, color="white", lines=1):
        value = " ".join(value.split())
        for s in range(size, 7, -1):
            f = font(s, bold)
            parts = (
                textwrap.wrap(value, max(1, int(width / f.getlength("M"))))
                if lines > 1
                else [value]
            )
            if len(parts) <= lines and all(f.getlength(p) <= width for p in parts):
                break
        for i, p in enumerate(parts[:lines]):
            d.text((x, y + i * (s + 4)), p, font=f, fill=color, anchor="lt")

    mint = "#a1efd7"
    label(82, 84, "The", 46, 300, True)
    label(82, 141, "Invitation.", 50, 320, True)
    label(159, 290, "ADMIT ONE", 23, 200, True, "#082f36")
    qr = qrcode.QRCode(box_size=8, border=4)
    qr.add_data(token)
    qr.make(fit=True)
    img = qr.make_image().convert("RGB")
    im.paste(img, (239 - img.width // 2, 555 - img.height // 2))
    label(524, 76, "TIDEHALL    /    EVENT PASS", 23, 645, True, mint)
    label(520, 138, e.name, 82, 610, True, lines=2)
    if e.brand.logo:
        logo = Image.open(io.BytesIO(e.brand.logo)).convert("RGBA")
        logo.thumbnail((148, 112))
        im.paste(logo, (1610, 48), logo)
    label(524, 352, "PARTICIPANT", 21, 520, True, mint)
    label(522, 394, r.name, 48, 1160, True)
    label(524, 485, "VENUE", 21, 450, True, mint)
    label(524, 529, e.venue, 32, 600, lines=2)
    label(1170, 485, e.zone, 21, 530, True, mint)
    for i, dt in enumerate([e.start, e.end]):
        label(
            1170,
            528 + 45 * i,
            ("From   " if not i else "Until    ")
            + local(dt, e.zone, "%d %b %Y   %I:%M %p"),
            29,
            548,
        )
    d.line((524, 635, 1710, 635), "#408984", 2)
    label(524, 666, "Ticket   " + t.ref, 23, 550, True)
    label(1110, 666, "Registration   " + r.ref, 23, 600)
    label(524, 735, "MANUAL ENTRY", 21, 230, True, mint)
    label(766, 727, t.manual_code, 36, 600, True)
    buf = io.BytesIO()
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("TidehallDesign", "lagoon-short")
    im.save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def download_bytes(r):
    t = r.ticket
    if t.pdf.startswith(b"\x89PNG"):
        with Image.open(io.BytesIO(t.pdf)) as old:
            if old.info.get("TidehallDesign") == "lagoon-short":
                return t.pdf
            import zxingcpp

            qr = zxingcpp.read_barcode(old)
            if qr and hashlib.sha256(qr.text.encode()).hexdigest() == t.qr_hash:
                return render(r, t, qr.text)
        return t.pdf
    # Older Tidehall PDFs contain the same private token under the QR.
    import pymupdf

    with pymupdf.open(stream=t.pdf, filetype="pdf") as doc:
        match = re.search(r"Manual entry\s+([\w-]{43})", doc[0].get_text())
    if match and hashlib.sha256(match[1].encode()).hexdigest() == t.qr_hash:
        return render(r, t, match[1])
    return t.pdf
