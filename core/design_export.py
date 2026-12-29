"""SVG export for editable AMBY TRACES vector objects."""

from html import escape
from pathlib import Path
from typing import Sequence

from core.contour import Point


def write_design_svg(
    paths_mm: Sequence[Sequence[Point]],
    page_width_mm: float,
    page_height_mm: float,
    destination: str | Path,
) -> None:
    if page_width_mm <= 0 or page_height_mm <= 0:
        raise ValueError("SVG dimensions must be greater than zero.")
    elements: list[str] = []
    for path in paths_mm:
        if not path:
            continue
        points = " ".join(f"{x:.4f},{y:.4f}" for x, y in path)
        if len(path) == 1:
            x, y = path[0]
            elements.append(
                f'<circle cx="{x:.4f}" cy="{y:.4f}" r="0.15" fill="black" />'
            )
        else:
            elements.append(
                f'<polyline points="{points}" fill="none" stroke="black" '
                'stroke-width="0.2" />'
            )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{page_width_mm:.4f}mm" height="{page_height_mm:.4f}mm" '
        f'viewBox="0 0 {page_width_mm:.4f} {page_height_mm:.4f}">\n'
        f'<title>{escape("AMBY TRACES vector design")}</title>\n'
        + "\n".join(elements)
        + "\n</svg>\n"
    )
    Path(destination).write_text(svg, encoding="utf-8")
