"""Design tokens for DATA PROTECT v3.0 GUI.

Strictly adheres to DESIGN.md (v3.0.0) and ARCHITECTURE_CONTRACT.md (v3.0.0):
- Carbon Obsidian (Dark) and Clean Daylight (Light) surface hierarchy.
- Semantic status colors (Emerald=Safe/Locked, Amber=Open/Warn, Cobalt=Primary, Crimson=Panic/Error).
- Subtle semantic badge backgrounds for 1-layer flat cards.
- Recursive Windows MouseWheel binder for CTkScrollableFrame.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

# ============================================================================
# 1. RAW COLOR VALUES (Hex Palettes v3.0)
# ============================================================================

# Dark Mode (Carbon Obsidian - Default)
DARK_CANVAS: Final[str] = "#0B0F17"
DARK_SIDEBAR: Final[str] = "#0D131F"
DARK_SURFACE_BASE: Final[str] = "#0D131F"
DARK_SURFACE_CARD: Final[str] = "#131B2E"
DARK_SURFACE_ELEVATED: Final[str] = "#1B253B"
DARK_SURFACE_INSET: Final[str] = "#080C14"
DARK_BORDER_SUBTLE: Final[str] = "#1E293B"
DARK_BORDER_STRONG: Final[str] = "#334155"
DARK_BORDER_FOCUS: Final[str] = "#3B82F6"

DARK_INK_PRIMARY: Final[str] = "#F8FAFC"
DARK_INK_SECONDARY: Final[str] = "#CBD5E1"
DARK_INK_MUTED: Final[str] = "#94A3B8"
DARK_INK_TERTIARY: Final[str] = "#64748B"

# Light Mode (Clean Daylight)
LIGHT_CANVAS: Final[str] = "#F8FAFC"
LIGHT_SIDEBAR: Final[str] = "#F1F5F9"
LIGHT_SURFACE_BASE: Final[str] = "#FFFFFF"
LIGHT_SURFACE_CARD: Final[str] = "#FFFFFF"
LIGHT_SURFACE_ELEVATED: Final[str] = "#FFFFFF"
LIGHT_SURFACE_INSET: Final[str] = "#E2E8F0"
LIGHT_BORDER_SUBTLE: Final[str] = "#E2E8F0"
LIGHT_BORDER_STRONG: Final[str] = "#CBD5E1"
LIGHT_BORDER_FOCUS: Final[str] = "#2563EB"

LIGHT_INK_PRIMARY: Final[str] = "#0F172A"
LIGHT_INK_SECONDARY: Final[str] = "#334155"
LIGHT_INK_MUTED: Final[str] = "#64748B"
LIGHT_INK_TERTIARY: Final[str] = "#94A3B8"

# Semantic Status Colors (Invariant between modes)
COLOR_SUCCESS: Final[str] = "#10B981"          # Emerald Green (Locked / Clean / Online)
COLOR_SUCCESS_HOVER: Final[str] = "#059669"
COLOR_INFO: Final[str] = "#3B82F6"             # Cobalt Blue (Primary Action / Active)
COLOR_INFO_HOVER: Final[str] = "#2563EB"
COLOR_WARNING: Final[str] = "#F59E0B"          # Amber Gold (Unlocked on PC / Attention)
COLOR_WARNING_HOVER: Final[str] = "#D97706"
COLOR_DANGER: Final[str] = "#EF4444"           # Crimson Red (Panic Hover / Error / PARTIAL)
COLOR_DANGER_HOVER: Final[str] = "#DC2626"
COLOR_NEUTRAL: Final[str] = "#64748B"          # Slate Gray (Idle / Disabled)
COLOR_NEUTRAL_HOVER: Final[str] = "#475569"


# ============================================================================
# 2. DUAL-THEME COLOR TUPLES FOR CUSTOMTKINTER: (light_color, dark_color)
# ============================================================================

THEME_CANVAS: Final[tuple[str, str]] = (LIGHT_CANVAS, DARK_CANVAS)
THEME_SIDEBAR: Final[tuple[str, str]] = (LIGHT_SIDEBAR, DARK_SIDEBAR)
THEME_SURFACE_BASE: Final[tuple[str, str]] = (LIGHT_SURFACE_BASE, DARK_SURFACE_BASE)
THEME_SURFACE_CARD: Final[tuple[str, str]] = (LIGHT_SURFACE_CARD, DARK_SURFACE_CARD)
THEME_SURFACE_ELEVATED: Final[tuple[str, str]] = (LIGHT_SURFACE_ELEVATED, DARK_SURFACE_ELEVATED)
THEME_SURFACE_INSET: Final[tuple[str, str]] = (LIGHT_SURFACE_INSET, DARK_SURFACE_INSET)

THEME_BORDER_SUBTLE: Final[tuple[str, str]] = (LIGHT_BORDER_SUBTLE, DARK_BORDER_SUBTLE)
THEME_BORDER_STRONG: Final[tuple[str, str]] = (LIGHT_BORDER_STRONG, DARK_BORDER_STRONG)
THEME_BORDER_FOCUS: Final[tuple[str, str]] = (LIGHT_BORDER_FOCUS, DARK_BORDER_FOCUS)

THEME_INK_PRIMARY: Final[tuple[str, str]] = (LIGHT_INK_PRIMARY, DARK_INK_PRIMARY)
THEME_INK_SECONDARY: Final[tuple[str, str]] = (LIGHT_INK_SECONDARY, DARK_INK_SECONDARY)
THEME_INK_MUTED: Final[tuple[str, str]] = (LIGHT_INK_MUTED, DARK_INK_MUTED)
THEME_INK_TERTIARY: Final[tuple[str, str]] = (LIGHT_INK_TERTIARY, DARK_INK_TERTIARY)

# Subtle Badge & Semantic Surface Backgrounds
THEME_BADGE_SUCCESS_BG: Final[tuple[str, str]] = ("#ECFDF5", "#0E2923")
THEME_BADGE_INFO_BG: Final[tuple[str, str]] = ("#EFF6FF", "#10233D")
THEME_BADGE_WARNING_BG: Final[tuple[str, str]] = ("#FFFBEB", "#2B2110")
THEME_BADGE_DANGER_BG: Final[tuple[str, str]] = ("#FEF2F2", "#2A1215")
THEME_BADGE_NEUTRAL_BG: Final[tuple[str, str]] = ("#F1F5F9", "#1E293B")
THEME_PANIC_IDLE_BG: Final[tuple[str, str]] = ("#FEF2F2", "#2A1215")

THEME_NAV_ACTIVE_BG: Final[tuple[str, str]] = ("#DBEAFE", "#16243D")
THEME_NAV_ACTIVE_FG: Final[tuple[str, str]] = ("#1D4ED8", "#60A5FA")


# ============================================================================
# 3. TYPOGRAPHY CONFIGURATION (Zero-Jitter Tabular Numbers & Clean UI)
# ============================================================================

FONT_FAMILY_SANS: Final[str] = "Segoe UI Variable, Segoe UI, Inter, Arial, sans-serif"
FONT_FAMILY_MONO: Final[str] = "JetBrains Mono, Cascadia Code, Consolas, Courier New, monospace"

FONT_DISPLAY_XL: Final[tuple[str, int, str]] = ("Segoe UI Variable", 36, "bold")
FONT_DISPLAY_LG: Final[tuple[str, int, str]] = ("Segoe UI Variable", 24, "bold")
FONT_TITLE_MD: Final[tuple[str, int, str]] = ("Segoe UI Variable", 18, "bold")
FONT_TITLE_SM: Final[tuple[str, int, str]] = ("Segoe UI Variable", 15, "bold")
FONT_BODY_MD: Final[tuple[str, int, str]] = ("Segoe UI Variable", 13, "normal")
FONT_BODY_BOLD: Final[tuple[str, int, str]] = ("Segoe UI Variable", 13, "bold")
FONT_BODY_SM: Final[tuple[str, int, str]] = ("Segoe UI Variable", 11, "normal")
FONT_CAPTION: Final[tuple[str, int, str]] = ("Segoe UI Variable", 10, "bold")

# Tabular Monospace Fonts for zero-jitter real-time updates & paths
FONT_METRIC_LG: Final[tuple[str, int, str]] = ("Consolas", 32, "bold")
FONT_METRIC_MD: Final[tuple[str, int, str]] = ("Consolas", 15, "bold")
FONT_METRIC_SM: Final[tuple[str, int, str]] = ("Consolas", 12, "bold")
FONT_LOG_CONSOLE: Final[tuple[str, int, str]] = ("Consolas", 11, "normal")


# ============================================================================
# 4. RADII & SPACING CONSTANTS
# ============================================================================

@dataclass(frozen=True)
class Radii:
    NONE: int = 0
    XS: int = 4
    SM: int = 6
    MD: int = 8
    LG: int = 12
    XL: int = 16
    PILL: int = 9999


@dataclass(frozen=True)
class Spacing:
    XXS: int = 4
    XS: int = 8
    SM: int = 12
    MD: int = 16
    LG: int = 24
    XL: int = 32
    XXL: int = 48


RADII = Radii()
SPACING = Spacing()


# ============================================================================
# 5. SCROLLING ERGONOMICS HELPER
# ============================================================================

def bind_mousewheel_recursive(widget: Any, scrollable_frame: Any) -> None:
    """Forward MouseWheel events from child widgets up to a CTkScrollableFrame.

    Prevents Windows scroll stalling when the pointer hovers over cards, labels,
    switches, or buttons nested inside a CTkScrollableFrame.
    """
    canvas = getattr(scrollable_frame, "_parent_canvas", None)
    if canvas is None:
        return

    def _scroll_units(units: int) -> None:
        try:
            lo, hi = canvas.yview()
            if lo <= 0.0 and hi >= 1.0:
                return
            canvas.yview_scroll(units, "units")
        except Exception:
            pass

    def _on_mousewheel(event: Any) -> None:
        delta = getattr(event, "delta", 0)
        if delta:
            step = -1 if delta > 0 else 1
            count = max(1, abs(int(delta)) // 120)
            _scroll_units(step * count * 2)

    def _on_linux_up(_event: Any) -> None:
        _scroll_units(-2)

    def _on_linux_down(_event: Any) -> None:
        _scroll_units(2)

    def _bind_node(node: Any) -> None:
        cls_name = type(node).__name__
        if "Textbox" in cls_name or cls_name == "Text":
            return
        try:
            node.bind("<MouseWheel>", _on_mousewheel, add="+")
            node.bind("<Button-4>", _on_linux_up, add="+")
            node.bind("<Button-5>", _on_linux_down, add="+")
        except Exception:
            pass
        try:
            children = node.winfo_children()
        except Exception:
            return
        for child in children:
            _bind_node(child)

    _bind_node(widget)
