"""Pure helpers for choosing the main window's startup geometry.

This module deliberately has no Qt imports.  Rectangles are plain
``(x, y, width, height)`` tuples of ints in *logical* pixels -- the same
coordinate space Qt reports through ``QRect`` / ``availableGeometry()``, so
display-scaling (DPI) conversion is already handled by Qt before values
reach this code and must not be applied again here.

Keeping the rules Qt-free means they can be unit-tested on a headless
machine with no display libraries at all, which is exactly the constraint
the existing UI tests already work around.

Rules implemented here (see ``resolve_geometry``):

* A saved rectangle that fits completely on any *currently connected*
  screen is kept unchanged -- including a rectangle that fills a secondary
  monitor, or a half-screen (snapped) rectangle.
* A saved rectangle that overlaps a screen but sticks out past an edge (or
  is larger than the screen) is clamped back inside that screen, so the
  title bar and its minimize/maximize/close buttons are visible again.
* A saved rectangle that is completely off-screen (for example it was
  saved on a monitor that is no longer connected, or at a resolution that
  is no longer in use) is discarded in favour of a sensible default
  centred on the primary screen.
* With no saved rectangle (first launch, or a corrupt one) the default is
  used: 1280x800, shrunk to 80% of the available screen area when that is
  smaller (laptops with display scaling report a smaller logical screen),
  and never below the 640x480 minimum unless the screen itself is smaller.
"""
from __future__ import annotations

__all__ = [
    "MIN_WINDOW_SIZE",
    "DEFAULT_WINDOW_SIZE",
    "clean_rect",
    "rect_fits_inside",
    "default_geometry",
    "clamp_geometry",
    "resolve_geometry",
]

#: Smallest size the main window is allowed to be.  640px wide is well
#: under half of even a scaled 1920px-wide screen (960px at 100% scaling,
#: 768px at 125%), so Windows Snap can always place the window at half
#: screen width instead of being forced to maximise it.
MIN_WINDOW_SIZE = (640, 480)

#: Preferred first-launch size, before it is shrunk to fit 80% of a
#: smaller available screen area.
DEFAULT_WINDOW_SIZE = (1280, 800)

Rect = tuple[int, int, int, int]
Size = tuple[int, int]


def _clean_size(size: Size) -> Size:
    """Return ``size`` as two positive ints, raising ``ValueError``."""
    try:
        width, height = size
        width, height = int(width), int(height)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid size: {size!r}") from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid size: {size!r}")
    return (width, height)


def clean_rect(rect) -> Rect | None:
    """Return ``rect`` as ``(x, y, width, height)`` ints, or ``None``.

    ``None`` is returned for anything that is not a plausible rectangle:
    ``None`` itself, the wrong number of values, non-numeric values, or a
    zero/negative width or height.  Coordinates may be negative -- a
    monitor placed left of or above the primary one legitimately has
    negative coordinates in Qt's logical space.
    """
    try:
        x, y, width, height = rect
        x, y, width, height = int(x), int(y), int(width), int(height)
    except (TypeError, ValueError, OverflowError):
        return None
    if width <= 0 or height <= 0:
        return None
    return (x, y, width, height)


def rect_fits_inside(rect: Rect, available: Rect) -> bool:
    """True when ``rect`` lies completely inside ``available``."""
    x, y, width, height = rect
    ax, ay, aw, ah = available
    return (
        x >= ax
        and y >= ay
        and x + width <= ax + aw
        and y + height <= ay + ah
    )


def _overlap_area(rect: Rect, available: Rect) -> int:
    """Area of the intersection of ``rect`` with ``available`` (0 if none)."""
    x, y, width, height = rect
    ax, ay, aw, ah = available
    overlap_w = min(x + width, ax + aw) - max(x, ax)
    overlap_h = min(y + height, ay + ah) - max(y, ay)
    if overlap_w <= 0 or overlap_h <= 0:
        return 0
    return overlap_w * overlap_h


def default_geometry(
    available: Rect,
    *,
    minimum: Size = MIN_WINDOW_SIZE,
    preferred: Size = DEFAULT_WINDOW_SIZE,
) -> Rect:
    """A centred fallback rectangle that always fits inside ``available``.

    The size is the preferred 1280x800, shrunk to 80% of the available
    width/height when the screen is smaller than that (scaled laptop
    displays report fewer logical pixels than their physical panel), then
    raised back to the minimum size -- unless the screen itself is smaller
    than the minimum, in which case filling the screen is the only option.
    """
    cleaned = clean_rect(available)
    if cleaned is None:
        raise ValueError(f"Invalid available geometry: {available!r}")
    minimum = _clean_size(minimum)
    preferred = _clean_size(preferred)
    ax, ay, aw, ah = cleaned

    # 80% of the available area, in integer arithmetic (4/5).
    width = min(preferred[0], aw * 4 // 5)
    width = min(aw, max(width, min(minimum[0], aw)))
    height = min(preferred[1], ah * 4 // 5)
    height = min(ah, max(height, min(minimum[1], ah)))

    x = ax + (aw - width) // 2
    y = ay + (ah - height) // 2
    return (x, y, width, height)


def clamp_geometry(
    rect,
    available: Rect,
    *,
    minimum: Size = MIN_WINDOW_SIZE,
) -> Rect:
    """Move/shrink ``rect`` so it lies completely inside ``available``.

    The size is raised to the minimum (capped at the available size) and
    shrunk to the available size, and the position is shifted just enough
    to bring the whole rectangle on-screen.  A ``rect`` that overlaps the
    screen keeps its position as far as possible; a missing/invalid
    ``rect`` yields :func:`default_geometry`.
    """
    cleaned_available = clean_rect(available)
    if cleaned_available is None:
        raise ValueError(f"Invalid available geometry: {available!r}")
    minimum = _clean_size(minimum)
    cleaned = clean_rect(rect)
    if cleaned is None:
        return default_geometry(cleaned_available, minimum=minimum)
    ax, ay, aw, ah = cleaned_available
    x, y, width, height = cleaned

    width = min(aw, max(width, min(minimum[0], aw)))
    height = min(ah, max(height, min(minimum[1], ah)))
    x = min(max(x, ax), ax + aw - width)
    y = min(max(y, ay), ay + ah - height)
    return (x, y, width, height)


def resolve_geometry(
    saved,
    available_rects,
    *,
    minimum: Size = MIN_WINDOW_SIZE,
    preferred: Size = DEFAULT_WINDOW_SIZE,
) -> Rect:
    """Choose the startup rectangle for the main window.

    ``available_rects`` is the available geometry of every connected
    screen, **primary first**.  ``saved`` is the previously saved window
    rectangle, or ``None`` when there is none.

    * ``saved`` fits completely on any one screen and is at least the
      minimum size (or as large as that screen allows): returned as-is.
    * ``saved`` overlaps a screen but sticks out or is oversized:
      clamped into the screen it overlaps most.
    * ``saved`` is missing/corrupt, or overlaps no connected screen at
      all (stale second-monitor geometry): the centred default for the
      primary screen is returned.
    """
    avails = [clean_rect(r) for r in available_rects]
    avails = [a for a in avails if a is not None]
    if not avails:
        raise ValueError("At least one valid available geometry is required")
    minimum = _clean_size(minimum)
    preferred = _clean_size(preferred)

    rect = clean_rect(saved)
    if rect is None:
        return default_geometry(avails[0], minimum=minimum, preferred=preferred)

    for available in avails:
        _, _, aw, ah = available
        min_w = min(minimum[0], aw)
        min_h = min(minimum[1], ah)
        if rect[2] >= min_w and rect[3] >= min_h and rect_fits_inside(rect, available):
            return rect

    target = max(avails, key=lambda a: _overlap_area(rect, a))
    if _overlap_area(rect, target) == 0:
        return default_geometry(avails[0], minimum=minimum, preferred=preferred)
    return clamp_geometry(rect, target, minimum=minimum)
