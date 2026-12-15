"""Startup window-geometry rules, exercised without Qt.

The real MainWindow cannot be imported on a headless machine with no
libGL/display libraries, so the size/position decisions live in the pure
helpers in ``app.ui.window_geometry`` (plain ``(x, y, width, height)``
tuples) and are tested here.  A few source checks then pin the Qt glue in
``main_window.py`` to those helpers, so this file fails if the main window
ever goes back to a blind fixed resize with no minimum size.
"""
from pathlib import Path

from app.ui.window_geometry import (
    DEFAULT_WINDOW_SIZE,
    MIN_WINDOW_SIZE,
    clamp_geometry,
    clean_rect,
    default_geometry,
    rect_fits_inside,
    resolve_geometry,
)

MAIN_WINDOW = Path(__file__).resolve().parents[1] / "app" / "ui" / "main_window.py"

# A 1920x1080 panel with a taskbar: available area is what Qt reports.
SCREEN = (0, 0, 1920, 1040)
# The same physical panel at 125% display scaling reports fewer logical
# pixels; geometry must still fit (this is the "larger than my monitor" case).
SCALED_SCREEN = (0, 0, 1536, 832)
SECONDARY = (1920, 0, 1280, 1024)


def test_minimum_size_allows_half_screen_snap():
    # 640px is under half of a scaled 1920px-wide screen (768px), so
    # Windows can snap the window to half width instead of maximising it.
    assert MIN_WINDOW_SIZE == (640, 480)
    assert MIN_WINDOW_SIZE[0] * 2 < SCALED_SCREEN[2]
    assert DEFAULT_WINDOW_SIZE == (1280, 800)


def test_default_geometry_is_preferred_size_centred_on_screen():
    assert default_geometry(SCREEN) == (320, 120, 1280, 800)


def test_default_geometry_shrinks_to_eighty_percent_on_scaled_screen():
    rect = default_geometry(SCALED_SCREEN)
    assert rect_fits_inside(rect, SCALED_SCREEN)
    assert rect[2] <= int(SCALED_SCREEN[2] * 0.8)
    assert rect[3] <= int(SCALED_SCREEN[3] * 0.8)
    # Centred: equal margins on both sides (within a pixel of rounding).
    assert abs(2 * rect[0] + rect[2] - SCALED_SCREEN[2]) <= 1
    assert abs(2 * rect[1] + rect[3] - SCALED_SCREEN[3]) <= 1


def test_default_geometry_respects_nonzero_screen_origin():
    # A monitor left of the primary has negative logical coordinates.
    left = (-1920, 0, 1920, 1080)
    assert default_geometry(left) == (-1600, 140, 1280, 800)


def test_default_geometry_on_tiny_screen_fills_screen_instead_of_exceeding_it():
    tiny = (0, 0, 320, 200)
    assert default_geometry(tiny) == tiny


def test_saved_geometry_that_fits_is_kept_unchanged():
    saved = (100, 50, 900, 600)
    assert resolve_geometry(saved, [SCREEN]) == saved


def test_saved_snapped_half_screen_geometry_is_kept_unchanged():
    snapped = (0, 0, 960, 1040)
    assert resolve_geometry(snapped, [SCREEN]) == snapped


def test_saved_maximised_geometry_is_kept_unchanged():
    assert resolve_geometry(SCREEN, [SCREEN]) == SCREEN


def test_saved_geometry_on_secondary_monitor_is_kept_unchanged():
    saved = (2000, 10, 800, 600)
    assert resolve_geometry(saved, [SCREEN, SECONDARY]) == saved


def test_offscreen_saved_geometry_falls_back_to_centred_default():
    # The reported bug: saved on a bigger/other monitor, title bar off the
    # right-hand edge of the screen it is now restored on.
    offscreen = (5000, 0, 1050, 700)
    assert resolve_geometry(offscreen, [SCREEN]) == default_geometry(SCREEN)


def test_saved_geometry_from_disconnected_monitor_falls_back_to_primary():
    saved_on_secondary = (2000, 10, 800, 600)
    assert resolve_geometry(saved_on_secondary, [SCREEN]) == default_geometry(SCREEN)


def test_partly_offscreen_saved_geometry_is_clamped_back_on_screen():
    partly_off = (1700, 50, 1050, 700)
    resolved = resolve_geometry(partly_off, [SCREEN])
    assert resolved == (870, 50, 1050, 700)
    assert rect_fits_inside(resolved, SCREEN)


def test_oversized_saved_geometry_is_clamped_to_the_screen():
    oversized = (0, 0, 2500, 1200)
    resolved = resolve_geometry(oversized, [SCREEN])
    assert resolved == SCREEN


def test_negative_position_is_clamped_on_screen():
    assert clamp_geometry((-200, 40, 900, 600), SCREEN) == (0, 40, 900, 600)


def test_too_small_saved_geometry_is_raised_to_the_minimum():
    assert resolve_geometry((100, 100, 300, 200), [SCREEN]) == (100, 100, 640, 480)


def test_missing_or_corrupt_saved_geometry_uses_default():
    for saved in (None, (), (0, 0, 0, 0), (1, 2, -5, 10), "garbage", (1, 2, 3)):
        assert resolve_geometry(saved, [SCREEN]) == default_geometry(SCREEN)


def test_clean_rect_rejects_implausible_values():
    assert clean_rect((10, 20, 300, 200)) == (10, 20, 300, 200)
    assert clean_rect((-10, -20, 300, 200)) == (-10, -20, 300, 200)
    for bad in (None, (0, 0, 0, 100), (0, 0, 100, 0), ("a", 0, 100, 100), (0, 0, 100)):
        assert clean_rect(bad) is None


def test_resolve_needs_at_least_one_screen():
    try:
        resolve_geometry((0, 0, 800, 600), [])
    except ValueError:
        return
    raise AssertionError("expected ValueError when no screen geometry is available")


def test_every_resolved_geometry_fits_a_connected_screen():
    candidates = [
        None,
        (0, 0, 1050, 700),
        (5000, 5000, 1050, 700),
        (-3000, 0, 900, 600),
        (1800, 0, 4000, 3000),
        (10, 10, 50, 50),
    ]
    for saved in candidates:
        for screens in ([SCREEN], [SCALED_SCREEN], [SCREEN, SECONDARY]):
            resolved = resolve_geometry(saved, screens)
            assert any(rect_fits_inside(resolved, s) for s in screens), (saved, screens, resolved)


def test_main_window_uses_validated_geometry_and_no_fixed_main_window_size():
    source = MAIN_WINDOW.read_text(encoding="utf-8")
    # The minimum that lets Windows Snap work, and geometry persistence.
    assert "setMinimumSize(MIN_WINDOW_SIZE[0],MIN_WINDOW_SIZE[1])" in source
    assert "restoreGeometry" in source
    assert "saveGeometry" in source
    assert "availableGeometry" in source
    assert "_restore_window_geometry" in source
    assert "_save_window_geometry" in source
    # Regression guards for the original bug: no blind pre-layout resize of
    # the main window, and no fixed size on the main window itself.  (The
    # sidebar's fixed width is a different widget and is fine.)
    assert "resize(1050,700)" not in source
    assert "self.setFixedSize" not in source
    assert "FramelessWindowHint" not in source
