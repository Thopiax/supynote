"""Render one page for the reader: ink only, on white, at 2/3 scale."""
from PIL import Image
from supernotelib.converter import ImageConverter, VisibilityOverlay, build_visibility_overlay

SCALE = 2 / 3


def render_page(notebook, index: int) -> Image.Image:
    overlay = build_visibility_overlay(background=VisibilityOverlay.INVISIBLE)
    page = ImageConverter(notebook).convert(index, visibility_overlay=overlay).convert("RGBA")
    white = Image.new("RGBA", page.size, (255, 255, 255, 255))
    flat = Image.alpha_composite(white, page).convert("RGB")
    return flat.resize((round(page.width * SCALE), round(page.height * SCALE)), Image.LANCZOS)
