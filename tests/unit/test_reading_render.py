from PIL import Image
from supernotelib.converter import VisibilityOverlay

from supynote.reading import render


def test_render_hides_background_composites_white_and_scales(monkeypatch):
    seen = {}

    class FakeConverter:
        def __init__(self, notebook):
            seen["nb"] = notebook

        def convert(self, index, visibility_overlay=None):
            seen["index"] = index
            seen["overlay"] = visibility_overlay
            return Image.new("RGBA", (1404, 1872), (0, 0, 0, 0))  # fully transparent

    monkeypatch.setattr(render, "ImageConverter", FakeConverter)

    img = render.render_page("NB", 3)

    assert seen["nb"] == "NB" and seen["index"] == 3
    assert seen["overlay"]["BGLAYER"] == VisibilityOverlay.INVISIBLE
    assert img.mode == "RGB"
    assert img.size == (936, 1248)
    assert img.getpixel((10, 10)) == (255, 255, 255)  # alpha went onto white, not black
