"""Helpers for preparing a manually registered contour-cut job."""

from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Sequence

Point = tuple[float, float]
CutPath = list[Point]


@dataclass(frozen=True)
class ManualContourJob:
    paths_mm: list[CutPath]
    width_mm: float
    height_mm: float
    registration_marks_mm: list[Point]


def create_manual_contour_job(
    paths_mm: Sequence[Sequence[Point]], margin_mm: float = 10.0
) -> ManualContourJob:
    """Offset paths into a margin and place four printable alignment crosses."""
    if margin_mm <= 0:
        raise ValueError("Registration margin must be greater than zero.")

    nonempty_paths = [list(path) for path in paths_mm if path]
    if not nonempty_paths:
        raise ValueError("The SVG contains no drawable paths.")

    xs = [x for path in nonempty_paths for x, _ in path]
    ys = [y for path in nonempty_paths for _, y in path]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    content_width = max_x - min_x
    content_height = max_y - min_y
    if content_width <= 0 or content_height <= 0:
        raise ValueError("The artwork must have non-zero width and height.")

    width = content_width + 2 * margin_mm
    height = content_height + 2 * margin_mm
    shifted_paths = [
        [(x - min_x + margin_mm, y - min_y + margin_mm) for x, y in path]
        for path in nonempty_paths
    ]
    marks = [(0.0, 0.0), (width, 0.0), (0.0, height), (width, height)]
    return ManualContourJob(shifted_paths, width, height, marks)


def write_registration_svg(
    job: ManualContourJob, destination: str | Path, cross_size_mm: float = 5.0
) -> None:
    """Write a 1:1 printable SVG with artwork and manual alignment crosses."""
    if cross_size_mm <= 0:
        raise ValueError("Registration cross size must be greater than zero.")

    elements: list[str] = []
    half_cross = cross_size_mm / 2
    for path in job.paths_mm:
        points = " ".join(f"{x:.4f},{y:.4f}" for x, y in path)
        if len(path) == 1:
            x, y = path[0]
            elements.append(
                f'<circle cx="{x:.4f}" cy="{y:.4f}" r="0.15" '
                'fill="black" />'
            )
        else:
            elements.append(
                f'<polyline points="{points}" fill="none" stroke="black" '
                'stroke-width="0.2" />'
            )

    for x, y in job.registration_marks_mm:
        elements.append(
            f'<path d="M {x - half_cross:.4f},{y:.4f} '
            f'L {x + half_cross:.4f},{y:.4f} '
            f'M {x:.4f},{y - half_cross:.4f} '
            f'L {x:.4f},{y + half_cross:.4f}" fill="none" '
            'stroke="#e00000" stroke-width="0.25" />'
        )

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{job.width_mm:.4f}mm" height="{job.height_mm:.4f}mm" '
        f'viewBox="0 0 {job.width_mm:.4f} {job.height_mm:.4f}">\n'
        f'<title>{escape("AMBY TRACES manual contour registration")}</title>\n'
        + "\n".join(elements)
        + "\n</svg>\n"
    )
    Path(destination).write_text(svg, encoding="utf-8")


def write_registration_sheet(
    paths_mm: Sequence[Sequence[Point]],
    page_width_mm: float,
    page_height_mm: float,
    destination: str | Path,
    margin_mm: float = 10.0,
    cross_size_mm: float = 5.0,
) -> None:
    """Write a printable sheet with an inset origin cross and matching artwork."""
    if page_width_mm <= 0 or page_height_mm <= 0 or margin_mm <= 0:
        raise ValueError("Page dimensions and registration margin must be positive.")
    if cross_size_mm <= 0:
        raise ValueError("Registration cross size must be greater than zero.")

    paper_width = page_width_mm + 2 * margin_mm
    paper_height = page_height_mm + 2 * margin_mm
    elements: list[str] = []
    for path in paths_mm:
        if not path:
            continue
        points = " ".join(
            f"{x + margin_mm:.4f},{y + margin_mm:.4f}" for x, y in path
        )
        if len(path) == 1:
            x, y = path[0]
            elements.append(
                f'<circle cx="{x + margin_mm:.4f}" cy="{y + margin_mm:.4f}" '
                'r="0.15" fill="black" />'
            )
        else:
            elements.append(
                f'<polyline points="{points}" fill="none" stroke="black" '
                'stroke-width="0.2" />'
            )

    half_cross = cross_size_mm / 2
    marks = [
        (margin_mm, margin_mm),
        (margin_mm + page_width_mm, margin_mm),
        (margin_mm, margin_mm + page_height_mm),
        (margin_mm + page_width_mm, margin_mm + page_height_mm),
    ]
    for x, y in marks:
        elements.append(
            f'<path d="M {x - half_cross:.4f},{y:.4f} '
            f'L {x + half_cross:.4f},{y:.4f} '
            f'M {x:.4f},{y - half_cross:.4f} '
            f'L {x:.4f},{y + half_cross:.4f}" fill="none" '
            'stroke="#e00000" stroke-width="0.25" />'
        )

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{paper_width:.4f}mm" height="{paper_height:.4f}mm" '
        f'viewBox="0 0 {paper_width:.4f} {paper_height:.4f}">\n'
        '<title>AMBY TRACES manual registration sheet</title>\n'
        + "\n".join(elements)
        + "\n</svg>\n"
    )
    Path(destination).write_text(svg, encoding="utf-8")
