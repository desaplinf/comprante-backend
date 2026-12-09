"""Recorta la foto del producto de la página del folleto (miniatura JPEG pequeña)."""
from io import BytesIO

MAX_SIDE = 200


def crop_thumb(page_image: bytes, box) -> bytes | None:
    """`box` = [ymin, xmin, ymax, xmax] en escala 0-1000 (formato de Gemini) o 0-1."""
    try:
        from PIL import Image

        if not isinstance(box, (list, tuple)) or len(box) != 4:
            return None
        ymin, xmin, ymax, xmax = (float(v) for v in box)
        scale = 1000.0 if max(ymin, xmin, ymax, xmax) > 1.5 else 1.0
        ymin, xmin, ymax, xmax = (v / scale for v in (ymin, xmin, ymax, xmax))
        if ymax <= ymin or xmax <= xmin:
            return None

        im = Image.open(BytesIO(page_image))
        w, h = im.size
        pad = 0.01
        left = max(0, int((xmin - pad) * w))
        top = max(0, int((ymin - pad) * h))
        right = min(w, int((xmax + pad) * w))
        bottom = min(h, int((ymax + pad) * h))
        if right - left < 20 or bottom - top < 20:
            return None
        # Descarta recortes absurdos (casi toda la página)
        if (right - left) * (bottom - top) > 0.6 * w * h:
            return None

        crop = im.crop((left, top, right, bottom)).convert("RGB")
        crop.thumbnail((MAX_SIDE, MAX_SIDE))
        out = BytesIO()
        crop.save(out, "JPEG", quality=72, optimize=True)
        return out.getvalue()
    except Exception:
        return None
