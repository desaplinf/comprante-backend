from io import BytesIO

from PIL import Image

from app.services.thumbs import crop_thumb


def _page() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (1000, 1400), "white").save(buf, "PNG")
    return buf.getvalue()


def test_recorte_ok():
    data = crop_thumb(_page(), [100, 100, 400, 500])
    assert data and Image.open(BytesIO(data)).size[0] <= 200


def test_recorte_invalido():
    assert crop_thumb(_page(), None) is None
    assert crop_thumb(_page(), [500, 500, 100, 100]) is None
    assert crop_thumb(_page(), [0, 0, 1000, 1000]) is None
