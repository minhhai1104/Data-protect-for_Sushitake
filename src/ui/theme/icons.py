"""Crisp Monochrome Vector Icons for DATA PROTECT v3.0.

Draws geometric monochrome icons using Pillow with 2x supersampling and
LANCZOS downsampling, returning dual-theme ctk.CTkImage objects that adapt
automatically to Light/Dark appearance mode or explicit accent colors.
Zero colorful Windows emojis are used anywhere in the v3.0 interface.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Final

import customtkinter as ctk
from PIL import Image, ImageDraw

from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_NEUTRAL,
    COLOR_SUCCESS,
    COLOR_WARNING,
    DARK_INK_MUTED,
    DARK_INK_PRIMARY,
    DARK_INK_SECONDARY,
    LIGHT_INK_MUTED,
    LIGHT_INK_PRIMARY,
    LIGHT_INK_SECONDARY,
)

AccentSpec = str | tuple[str, str] | None

_NAMED_ACCENTS: Final[dict[str, tuple[str, str]]] = {
    "default": (LIGHT_INK_SECONDARY, DARK_INK_SECONDARY),
    "primary": (LIGHT_INK_PRIMARY, DARK_INK_PRIMARY),
    "muted": (LIGHT_INK_MUTED, DARK_INK_MUTED),
    "white": ("#FFFFFF", "#FFFFFF"),
    "success": (COLOR_SUCCESS, COLOR_SUCCESS),
    "info": (COLOR_INFO, COLOR_INFO),
    "warning": (COLOR_WARNING, COLOR_WARNING),
    "danger": (COLOR_DANGER, COLOR_DANGER),
    "neutral": (COLOR_NEUTRAL, COLOR_NEUTRAL),
}


def _resolve_colors(accent: AccentSpec) -> tuple[str, str]:
    if accent is None:
        return _NAMED_ACCENTS["default"]
    if isinstance(accent, tuple):
        return (accent[0], accent[1])
    key = accent.strip().lower()
    if key in _NAMED_ACCENTS:
        return _NAMED_ACCENTS[key]
    return (accent, accent)


def _draw_rounded_rect(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    radius: float,
    outline: str,
    width: int,
    fill: str | None = None,
) -> None:
    draw.rounded_rectangle(
        [box[0], box[1], box[2], box[3]],
        radius=radius,
        outline=outline,
        width=width,
        fill=fill,
    )


@lru_cache(maxsize=512)
def _render_icon_pil(name: str, size: int, color: str) -> Image.Image:
    """Render a single-color monochrome icon at 2x supersampling then downsample."""
    ss = 2
    dim = max(16, size * ss)
    img = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Map normalized 24x24 coordinates into (dim x dim)
    scale = dim / 24.0
    sw = max(2, round(1.85 * scale))
    thin_sw = max(2, round(1.5 * scale))

    def x(v: float) -> float:
        return v * scale

    def pt(vx: float, vy: float) -> tuple[float, float]:
        return (vx * scale, vy * scale)

    icon = name.strip().lower()

    if icon == "shield":
        poly = [
            pt(12, 2.5),
            pt(19.5, 5.5),
            pt(19.5, 11.2),
            pt(19.0, 14.5),
            pt(17.2, 17.5),
            pt(14.8, 19.7),
            pt(12, 21.5),
            pt(9.2, 19.7),
            pt(6.8, 17.5),
            pt(5.0, 14.5),
            pt(4.5, 11.2),
            pt(4.5, 5.5),
        ]
        draw.polygon(poly, outline=color, width=sw)
        draw.line([pt(9.2, 12.2), pt(11.3, 14.3), pt(15.2, 9.8)], fill=color, width=sw, joint="curve")

    elif icon == "vault":
        _draw_rounded_rect(draw, (x(3.5), x(3.5), x(20.5), x(20.5)), x(2.5), color, sw)
        draw.ellipse([x(8.0), x(8.0), x(16.0), x(16.0)], outline=color, width=sw)
        draw.ellipse([x(11.0), x(11.0), x(13.0), x(13.0)], fill=color)
        draw.line([pt(12, 8.0), pt(12, 6.2)], fill=color, width=thin_sw)
        draw.line([pt(16.0, 12), pt(17.8, 12)], fill=color, width=thin_sw)
        draw.line([pt(3.5, 8.5), pt(5.2, 8.5)], fill=color, width=sw)
        draw.line([pt(3.5, 15.5), pt(5.2, 15.5)], fill=color, width=sw)

    elif icon == "chat_shield":
        # Rounded speech bubble with inner checkmark
        poly = [
            pt(4.0, 4.5),
            pt(20.0, 4.5),
            pt(20.0, 16.5),
            pt(10.0, 16.5),
            pt(5.2, 20.2),
            pt(5.8, 16.5),
            pt(4.0, 16.5),
        ]
        draw.polygon(poly, outline=color, width=sw)
        draw.line([pt(9.0, 10.7), pt(11.2, 12.8), pt(15.5, 8.4)], fill=color, width=sw, joint="curve")

    elif icon == "network":
        draw.ellipse([x(3.0), x(3.0), x(21.0), x(21.0)], outline=color, width=sw)
        draw.ellipse([x(8.2), x(3.0), x(15.8), x(21.0)], outline=color, width=thin_sw)
        draw.line([pt(3.4, 9.2), pt(20.6, 9.2)], fill=color, width=thin_sw)
        draw.line([pt(3.4, 14.8), pt(20.6, 14.8)], fill=color, width=thin_sw)

    elif icon == "settings":
        cx, cy = x(12.0), x(12.0)
        r_outer = x(8.8)
        r_inner = x(6.4)
        pts: list[tuple[float, float]] = []
        for i in range(16):
            ang = (i * math.pi) / 8.0
            r = r_outer if (i % 2 == 0) else r_inner
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        draw.polygon(pts, outline=color, width=thin_sw)
        draw.ellipse([x(9.0), x(9.0), x(15.0), x(15.0)], outline=color, width=sw)

    elif icon == "alert":
        tri = [pt(12.0, 3.2), pt(21.0, 19.5), pt(3.0, 19.5)]
        draw.polygon(tri, outline=color, width=sw)
        draw.line([pt(12.0, 9.2), pt(12.0, 14.2)], fill=color, width=sw)
        r_dot = max(1.2, 1.15 * scale)
        draw.ellipse([x(12.0) - r_dot, x(16.7) - r_dot, x(12.0) + r_dot, x(16.7) + r_dot], fill=color)

    elif icon == "lock":
        _draw_rounded_rect(draw, (x(4.8), x(10.5), x(19.2), x(20.8)), x(2.2), color, sw)
        draw.arc([x(7.5), x(3.5), x(16.5), x(13.0)], start=180, end=360, fill=color, width=sw)
        draw.line([pt(7.5, 8.2), pt(7.5, 10.5)], fill=color, width=sw)
        draw.line([pt(16.5, 8.2), pt(16.5, 10.5)], fill=color, width=sw)
        r_dot = max(1.3, 1.3 * scale)
        draw.ellipse([x(12.0) - r_dot, x(15.5) - r_dot, x(12.0) + r_dot, x(15.5) + r_dot], fill=color)

    elif icon == "unlock":
        _draw_rounded_rect(draw, (x(4.8), x(10.5), x(19.2), x(20.8)), x(2.2), color, sw)
        draw.arc([x(7.5), x(3.5), x(16.5), x(13.0)], start=180, end=340, fill=color, width=sw)
        draw.line([pt(7.5, 8.2), pt(7.5, 10.5)], fill=color, width=sw)
        r_dot = max(1.3, 1.3 * scale)
        draw.ellipse([x(12.0) - r_dot, x(15.5) - r_dot, x(12.0) + r_dot, x(15.5) + r_dot], fill=color)

    elif icon == "plus":
        draw.line([pt(12.0, 5.0), pt(12.0, 19.0)], fill=color, width=sw)
        draw.line([pt(5.0, 12.0), pt(19.0, 12.0)], fill=color, width=sw)

    elif icon == "more":
        r = max(1.4, 1.45 * scale)
        for dx in (5.5, 12.0, 18.5):
            draw.ellipse([x(dx) - r, x(12.0) - r, x(dx) + r, x(12.0) + r], fill=color)

    elif icon == "folder":
        poly = [
            pt(3.2, 5.2),
            pt(9.5, 5.2),
            pt(11.4, 7.6),
            pt(20.8, 7.6),
            pt(20.8, 19.2),
            pt(3.2, 19.2),
        ]
        draw.polygon(poly, outline=color, width=sw)

    elif icon == "eye":
        draw.arc([x(2.2), x(5.8), x(21.8), x(18.2)], start=195, end=345, fill=color, width=sw)
        draw.arc([x(2.2), x(5.8), x(21.8), x(18.2)], start=15, end=165, fill=color, width=sw)
        draw.ellipse([x(9.2), x(9.2), x(14.8), x(14.8)], outline=color, width=sw)

    elif icon == "eye_off":
        draw.arc([x(2.2), x(5.8), x(21.8), x(18.2)], start=195, end=345, fill=color, width=sw)
        draw.arc([x(2.2), x(5.8), x(21.8), x(18.2)], start=15, end=165, fill=color, width=sw)
        draw.ellipse([x(9.5), x(9.5), x(14.5), x(14.5)], outline=color, width=thin_sw)
        draw.line([pt(4.0, 4.0), pt(20.0, 20.0)], fill=color, width=sw)

    elif icon == "copy":
        _draw_rounded_rect(draw, (x(8.5), x(8.5), x(20.0), x(20.0)), x(2.0), color, sw)
        draw.line([pt(5.5, 15.5), pt(4.2, 15.5), pt(4.2, 4.2), pt(15.5, 4.2), pt(15.5, 5.5)], fill=color, width=sw, joint="curve")

    elif icon == "paste":
        _draw_rounded_rect(draw, (x(5.0), x(5.2), x(19.0), x(20.5)), x(2.0), color, sw)
        _draw_rounded_rect(draw, (x(8.8), x(3.0), x(15.2), x(6.8)), x(1.2), color, thin_sw)
        draw.line([pt(8.5, 11.5), pt(15.5, 11.5)], fill=color, width=thin_sw)
        draw.line([pt(8.5, 15.2), pt(13.5, 15.2)], fill=color, width=thin_sw)

    elif icon == "chevron_up":
        draw.line([pt(5.5, 15.0), pt(12.0, 8.5), pt(18.5, 15.0)], fill=color, width=sw, joint="curve")

    elif icon == "chevron_down":
        draw.line([pt(5.5, 9.0), pt(12.0, 15.5), pt(18.5, 9.0)], fill=color, width=sw, joint="curve")

    elif icon == "chevron_right":
        draw.line([pt(9.0, 5.5), pt(15.5, 12.0), pt(9.0, 18.5)], fill=color, width=sw, joint="curve")

    elif icon == "check":
        draw.line([pt(4.8, 12.5), pt(9.8, 17.5), pt(19.5, 7.0)], fill=color, width=sw, joint="curve")

    elif icon == "refresh":
        draw.arc([x(4.0), x(4.0), x(20.0), x(20.0)], start=35, end=315, fill=color, width=sw)
        draw.polygon([pt(19.5, 4.5), pt(20.2, 9.8), pt(15.0, 9.2)], fill=color)

    elif icon == "trash":
        draw.line([pt(4.0, 6.8), pt(20.0, 6.8)], fill=color, width=sw)
        draw.line([pt(9.2, 4.0), pt(14.8, 4.0)], fill=color, width=sw)
        draw.line([pt(9.2, 4.0), pt(9.2, 6.8)], fill=color, width=thin_sw)
        draw.line([pt(14.8, 4.0), pt(14.8, 6.8)], fill=color, width=thin_sw)
        draw.polygon([pt(6.0, 6.8), pt(18.0, 6.8), pt(17.0, 20.2), pt(7.0, 20.2)], outline=color, width=sw)
        draw.line([pt(10.2, 10.2), pt(10.2, 16.8)], fill=color, width=thin_sw)
        draw.line([pt(13.8, 10.2), pt(13.8, 16.8)], fill=color, width=thin_sw)

    elif icon == "edit":
        draw.polygon(
            [pt(15.8, 3.8), pt(20.2, 8.2), pt(8.8, 19.6), pt(4.0, 20.0), pt(4.4, 15.2)],
            outline=color,
            width=sw,
        )
        draw.line([pt(13.2, 6.4), pt(17.6, 10.8)], fill=color, width=thin_sw)

    elif icon in ("close", "x"):
        draw.line([pt(6.0, 6.0), pt(18.0, 18.0)], fill=color, width=sw)
        draw.line([pt(18.0, 6.0), pt(6.0, 18.0)], fill=color, width=sw)

    elif icon == "key":
        draw.ellipse([x(3.2), x(7.5), x(11.2), x(15.5)], outline=color, width=sw)
        draw.line([pt(11.2, 11.5), pt(20.8, 11.5)], fill=color, width=sw)
        draw.line([pt(17.2, 11.5), pt(17.2, 15.2)], fill=color, width=sw)
        draw.line([pt(20.4, 11.5), pt(20.4, 15.2)], fill=color, width=sw)

    elif icon == "download":
        draw.line([pt(12.0, 3.5), pt(12.0, 14.5)], fill=color, width=sw)
        draw.line([pt(7.5, 10.5), pt(12.0, 15.0), pt(16.5, 10.5)], fill=color, width=sw, joint="curve")
        draw.line([pt(4.5, 14.5), pt(4.5, 19.5), pt(19.5, 19.5), pt(19.5, 14.5)], fill=color, width=sw, joint="curve")

    else:
        # Fallback crisp square dot icon
        _draw_rounded_rect(draw, (x(4.5), x(4.5), x(19.5), x(19.5)), x(3.0), color, sw)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def get_icon(
    name: str,
    size: int = 18,
    accent: AccentSpec = None,
) -> ctk.CTkImage:
    """Return a theme-aware monochrome vector CTkImage for the requested icon name."""
    light_color, dark_color = _resolve_colors(accent)
    light_img = _render_icon_pil(name, size, light_color)
    dark_img = _render_icon_pil(name, size, dark_color)
    return ctk.CTkImage(light_image=light_img, dark_image=dark_img, size=(size, size))
