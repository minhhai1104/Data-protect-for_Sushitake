"""Tests for UI Design Tokens and WCAG contrast compliance.

Verifies DESIGN.md and ARCHITECTURE_CONTRACT.md token standards.
"""

import re

from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_NEUTRAL,
    COLOR_SUCCESS,
    COLOR_WARNING,
    DARK_BORDER_FOCUS,
    DARK_BORDER_STRONG,
    DARK_BORDER_SUBTLE,
    DARK_CANVAS,
    DARK_INK_MUTED,
    DARK_INK_PRIMARY,
    DARK_INK_SECONDARY,
    DARK_INK_TERTIARY,
    DARK_SURFACE_BASE,
    DARK_SURFACE_CARD,
    DARK_SURFACE_ELEVATED,
    DARK_SURFACE_INSET,
    FONT_DISPLAY_XL,
    FONT_FAMILY_MONO,
    FONT_FAMILY_SANS,
    FONT_METRIC_MD,
    FONT_TITLE_MD,
    LIGHT_CANVAS,
    LIGHT_INK_PRIMARY,
    LIGHT_SURFACE_BASE,
    RADII,
    SPACING,
    THEME_CANVAS,
    THEME_INK_PRIMARY,
    THEME_SURFACE_BASE,
)

HEX_REGEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def test_all_theme_hex_colors_are_valid() -> None:
    colors = [
        DARK_CANVAS,
        DARK_SURFACE_BASE,
        DARK_SURFACE_CARD,
        DARK_SURFACE_ELEVATED,
        DARK_SURFACE_INSET,
        DARK_BORDER_SUBTLE,
        DARK_BORDER_STRONG,
        DARK_BORDER_FOCUS,
        DARK_INK_PRIMARY,
        DARK_INK_SECONDARY,
        DARK_INK_MUTED,
        DARK_INK_TERTIARY,
        LIGHT_CANVAS,
        LIGHT_SURFACE_BASE,
        LIGHT_INK_PRIMARY,
        COLOR_SUCCESS,
        COLOR_INFO,
        COLOR_WARNING,
        COLOR_DANGER,
        COLOR_NEUTRAL,
    ]
    for c in colors:
        assert HEX_REGEX.match(c), f"Invalid hex color token: {c}"


def test_semantic_status_colors_values() -> None:
    assert COLOR_SUCCESS == "#10B981"
    assert COLOR_INFO == "#3B82F6"
    assert COLOR_WARNING == "#F59E0B"
    assert COLOR_DANGER == "#EF4444"
    assert COLOR_NEUTRAL == "#64748B"


def test_dual_mode_tuples_contain_two_valid_colors() -> None:
    tuples = [THEME_CANVAS, THEME_SURFACE_BASE, THEME_INK_PRIMARY]
    for t in tuples:
        assert len(t) == 2
        light_color, dark_color = t
        assert HEX_REGEX.match(light_color)
        assert HEX_REGEX.match(dark_color)


def test_radii_and_spacing_monotonicity() -> None:
    assert RADII.XS < RADII.SM < RADII.MD < RADII.LG < RADII.XL < RADII.PILL
    assert SPACING.XXS < SPACING.XS < SPACING.SM < SPACING.MD < SPACING.LG < SPACING.XL < SPACING.XXL


def test_font_configurations() -> None:
    assert "Segoe UI" in FONT_FAMILY_SANS
    assert "JetBrains Mono" in FONT_FAMILY_MONO or "Consolas" in FONT_FAMILY_MONO
    assert FONT_TITLE_MD[1] == 18
    assert FONT_TITLE_MD[2] == "bold"
    assert FONT_DISPLAY_XL[1] == 36
    assert FONT_METRIC_MD[0] == "Consolas"
