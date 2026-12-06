"""Private preview assets for graphicx; original source and export are untouched."""
from io import BytesIO
from pathlib import Path
import hashlib
import re
import zlib

try:
    from PIL import Image
except ImportError:
    Image = None


# Leave computed paths, extension searches, custom graphics rules and
# commented/escaped commands to TeX. Match just the literal path so line
# numbers, keys and surrounding source survive unchanged in the private copy.
_GRAPHIC = re.compile(
    r"%[^\n]*|(?<!\\)\\includegraphics\*?\s*"
    r"(?:\[(?P<keys>[^\[\]%]*)\]\s*)?\{(?P<path>[\w./ -]+\.png)\}"
)
_SPECIAL_KEYS = re.compile(r"\b(?:type|ext|read|command|page|pagebox|draft)\b")
_LITERAL = re.compile(r"\\(?:verb\b|detokenize\b|begin\{(?:[vV]erbatim|lstlisting|minted|filecontents))")


def _stream(attrs, data):
    return (f"<< {attrs} /Length {len(data)} >>\nstream\n".encode("ascii")
            + data + b"\nendstream")


def _page(image, width, height):
    """Wrap compressed RGB and optional transparency as a one-page PDF.

    xdvipdfmx copies these streams directly, avoiding PNG decoding and
    recompression on every edit. PDF dimensions are physical points.
    """
    attrs = (f"/Type /XObject /Subtype /Image /Width {image.width} "
             f"/Height {image.height} /BitsPerComponent 8 /Filter /FlateDecode")
    w, h = f"{width:.8f}", f"{height:.8f}"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] "
         "/Resources << /XObject << /Im 5 0 R >> >> /Contents 4 0 R >>").encode("ascii"),
        _stream("", f"q {w} 0 0 {h} 0 0 cm /Im Do Q".encode("ascii")),
    ]
    alpha = image.getchannel("A") if image.mode == "RGBA" else None
    has_alpha = alpha is not None and alpha.getextrema()[0] < 255
    mask = " /SMask 6 0 R" if has_alpha else ""
    rgb = image.convert("RGB") if image.mode != "RGB" else image
    objects.append(_stream(attrs + " /ColorSpace /DeviceRGB" + mask, zlib.compress(rgb.tobytes(), 1)))
    if has_alpha:
        objects.append(_stream(attrs + " /ColorSpace /DeviceGray", zlib.compress(alpha.tobytes(), 1)))
    output = BytesIO()
    output.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(output.tell())
        output.write(f"{number} 0 obj\n".encode("ascii"))
        output.write(body)
        output.write(b"\nendobj\n")
    xref = output.tell()
    size = len(offsets) + 1
    output.write(f"xref\n0 {size}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return output.getvalue()


def _convert(path):
    try:
        with path.open("rb") as stream:
            header = stream.read(26)
            if header[24:] not in (b"\x08\x02", b"\x08\x06"):
                return None  # RGB(A), exactly eight bits per component
            stream.seek(0)
            with Image.open(stream, formats=["PNG"]) as image:
                if not 200_000 <= image.width * image.height <= 32_000_000:
                    return None
                # The wrapper uses DeviceRGB. Keep color-managed images and
                # unsupported transparency/frames in their original format.
                if image.info.keys() & {"gamma", "srgb", "chromaticity", "icc_profile", "transparency"}:
                    return None
                if image.n_frames != 1 or image.getexif().get(274, 1) != 1:
                    return None
                xdpi, ydpi = image.info.get("dpi", (72, 72))
                aspect_x, aspect_y = image.info.get("aspect", (1, 1))
                if xdpi <= 0 or xdpi != ydpi or aspect_x != aspect_y:
                    return None
                return _page(image, image.width * 72 / xdpi, image.height * 72 / ydpi)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


class FigureCache:
    """Lossless, full-resolution proxies, restricted to literal graphicx paths."""

    def __init__(self):
        self.entries = {}
        self.originals = {}

    def clear(self):
        self.originals = {}
        self.entries.clear()

    def prepare(self, root, inputs, rel_main, cancel):
        """Add PDF bytes and revised TeX to the private snapshot manifest."""
        self.originals = {}
        if Image is None or not any(p.suffix.lower() == ".png" for p in inputs):
            self.clear()
            return 0

        used = {}
        assets = {}
        budget = 256 * 1024 * 1024

        def replace(match):
            nonlocal budget
            if cancel.is_set():
                raise InterruptedError
            name = match["path"]
            if not name or _SPECIAL_KEYS.search(match["keys"] or ""):
                return match[0]
            rel = rel_main.parent / name
            stamp = inputs.get(rel)
            if not isinstance(stamp, tuple) or ".." in rel.parts:
                return match[0]
            digest = hashlib.sha256(str(rel).encode("utf-8")).hexdigest()[:24]
            proxy = rel_main.parent / ("folio-" + digest + ".pdf")
            if proxy in inputs:
                return match[0]
            if proxy not in assets:
                if budget <= 0:
                    return match[0]
                key = (stamp, (root / rel).stat().st_ino)
                entry = used.get(rel) or self.entries.get(rel)
                if not entry or entry[0] != key:
                    entry = (key, _convert(root / rel))
                data = entry[1]
                if data and len(data) > budget:
                    budget = 0
                    return match[0]
                used[rel] = entry
                if not data:
                    return match[0]
                budget -= len(data)
                assets[proxy] = data
            return match[0][:match.start("path") - match.start()] + proxy.name + "}"

        for rel, value in list(inputs.items()):
            if cancel.is_set():
                raise InterruptedError
            if value is None or rel.suffix.lower() != ".tex":
                continue
            if isinstance(value, str):
                source = value
            else:
                try:
                    source = (root / rel).read_bytes().decode("utf-8")
                except UnicodeError:
                    continue
            if _LITERAL.search(source) or r"\DeclareGraphicsRule" in source:
                continue
            revised = _GRAPHIC.sub(replace, source)
            if revised != source:
                self.originals[rel] = source.lstrip("\ufeff")
                inputs[rel] = revised
        self.entries = used
        inputs.update(assets)
        return len(assets)
