"""Image helpers (Pillow)."""
from __future__ import annotations

import base64
import io

from PIL import Image


def prepare_image(png: bytes, max_width: int = 1600) -> str:
    """Shrinks a screenshot if needed and returns it as base64 PNG for the AI."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if img.width > max_width:
        h = int(img.height * max_width / img.width)
        img = img.resize((max_width, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def thumbnail(png: bytes, width: int = 260) -> Image.Image:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    h = max(1, int(img.height * width / img.width))
    return img.resize((width, h), Image.LANCZOS)
