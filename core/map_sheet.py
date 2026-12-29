"""Cartographic sheet layout and plotter-ready export for contour maps.

The sheet composer turns a gridded surface and its contour lines into a
scaled, labelled topographic plan with a neatline, coordinate grid, scale bar,
north arrow, spot heights, and a title block.  Everything is emitted as plain
millimetre polylines so the same drawing can go to SVG, HPGL, or the plotter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from typing import Iterable, Sequence

from core.contour_engine import ContourSet, format_level, polyline_length
from core.converter import paths_to_hpgl
from core.hpgl import HPGLBuilder
from core.shapes import vector_text, vector_text_width
from core.surface import TerrainGrid
from core.survey import SurveyDataset

Point = tuple[float, float]
LinePath = list[Point]

PAPER_SIZES = {
    "A4": (297.0, 210.0),
    "A3": (420.0, 297.0),
    "A2": (594.0, 420.0),
    "A1": (841.0, 594.0),
    "A0": (1189.0, 841.0),
    "LETTER": (279.4, 215.9),
    "TABLOID": (431.8, 279.4),
}

LAYER_ORDER = (
    "grid",
    "contours",
    "index_contours",
    "labels",
    "annotations",
    "frame",
    "title_block",
)

STROKE_STYLES = {
    "grid": ("#c9c3b6", 0.12, "1.4 1.4"),
    "contours": ("#7a4b2f", 0.22, None),
    "index_contours": ("#4a2a18", 0.45, None),
    "labels": ("#2b1d14", 0.18, None),
    "annotations": ("#1f1f1f", 0.25, None),
    "frame": ("#1b1b1b", 0.5, None),
    "title_block": ("#1b1b1b", 0.25, None),
}

STANDARD_SCALES = (
    50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 750,
    1000, 1250, 1500, 2000, 2500, 3000, 4000, 5000, 7500,
    10000, 12500, 15000, 20000, 25000, 30000, 50000,
)


@dataclass(frozen=True)
class MapSpec:
    page_width_mm: float = 420.0
    page_height_mm: float = 297.0
    margin_mm: float = 10.0
    title: str = "SURVEY CONTOUR PLAN"
    subtitle: str = ""
    datum_note: str = "LOCAL GRID / ELEVATIONS IN METRES"
    scale_denominator: int = 0  # 0 = choose automatically
    grid_spacing_m: float = 0.0  # 0 = choose automatically
    label_contours: bool = True
    label_all: bool = False
    label_spacing_mm: float = 120.0
    label_height_mm: float = 2.6
    show_grid: bool = True
    show_spot_heights: bool = True
    show_north_arrow: bool = True
    show_scale_bar: bool = True
    monochrome: bool = False
    generated_on: str = ""

    def __post_init__(self) -> None:
        if not (50.0 <= self.page_width_mm <= 2000.0):
            raise ValueError("Page width must be between 50 and 2000 mm.")
        if not (50.0 <= self.page_height_mm <= 2000.0):
            raise ValueError("Page height must be between 50 and 2000 mm.")
        if not (4.0 <= self.margin_mm <= min(self.page_width_mm, self.page_height_mm) * 0.15):
            raise ValueError("Sheet margin is outside a sensible range.")
        if self.scale_denominator and not (20 <= self.scale_denominator <= 100000):
            raise ValueError("Scale denominator must be between 20 and 100000.")
        if self.grid_spacing_m < 0:
            raise ValueError("Grid spacing cannot be negative.")
        if not 20.0 <= self.label_spacing_mm <= 600.0:
            raise ValueError("Contour label spacing must be between 20 and 600 mm.")
        if not 1.2 <= self.label_height_mm <= 8.0:
            raise ValueError("Contour label height must be between 1.2 and 8 mm.")


@dataclass(frozen=True)
class MapTransform:
    data_left: float
    data_bottom: float
    data_right: float
    data_top: float
    sheet_left: float
    sheet_top: float
    scale_mm_per_m: float

    def __post_init__(self) -> None:
        if self.data_right <= self.data_left or self.data_top <= self.data_bottom:
            raise ValueError("Map data extent must be greater than zero.")
        if self.scale_mm_per_m <= 0:
            raise ValueError("Map scale must be greater than zero.")

    @property
    def width_mm(self) -> float:
        return (self.data_right - self.data_left) * self.scale_mm_per_m

    @property
    def height_mm(self) -> float:
        return (self.data_top - self.data_bottom) * self.scale_mm_per_m

    @property
    def frame(self) -> tuple[float, float, float, float]:
        return (
            self.sheet_left,
            self.sheet_top,
            self.sheet_left + self.width_mm,
            self.sheet_top + self.height_mm,
        )

    def to_sheet(self, x: float, y: float) -> Point:
        return (
            self.sheet_left + (x - self.data_left) * self.scale_mm_per_m,
            self.sheet_top + (self.data_top - y) * self.scale_mm_per_m,
        )

    def to_data(self, sheet_x: float, sheet_y: float) -> Point:
        return (
            self.data_left + (sheet_x - self.sheet_left) / self.scale_mm_per_m,
            self.data_top - (sheet_y - self.sheet_top) / self.scale_mm_per_m,
        )

    def contains(self, sheet_x: float, sheet_y: float) -> bool:
        left, top, right, bottom = self.frame
        return left <= sheet_x <= right and top <= sheet_y <= bottom


@dataclass
class MapSheet:
    spec: MapSpec
    dataset: SurveyDataset
    grid: TerrainGrid
    contours: ContourSet
    transform: MapTransform
    layers: dict[str, list[LinePath]]
    stats: dict[str, object]
    generated_on: str

    @property
    def frame(self) -> tuple[float, float, float, float]:
        return self.transform.frame

    def paths(self, visible: Iterable[str] | None = None) -> list[LinePath]:
        enabled = set(LAYER_ORDER) if visible is None else set(visible)
        return [
            path
            for layer in LAYER_ORDER
            if layer in enabled
            for path in self.layers.get(layer, [])
            if path
        ]

    def layer_paths(self, layer: str, visible: Iterable[str] | None = None) -> list[LinePath]:
        enabled = set(LAYER_ORDER) if visible is None else set(visible)
        return list(self.layers.get(layer, [])) if layer in enabled else []

    @property
    def contour_path_count(self) -> int:
        return len(self.layers.get("contours", [])) + len(self.layers.get("index_contours", []))

    def write_svg(self, destination: str | Path, visible: Iterable[str] | None = None) -> None:
        write_map_svg(self, destination, visible=visible)

    def write_hpgl(
        self,
        destination: str | Path,
        builder: HPGLBuilder | None = None,
        *,
        optimize: bool = True,
        visible: Iterable[str] | None = None,
    ) -> None:
        write_map_hpgl(self, destination, builder=builder, optimize=optimize, visible=visible)


def paper_size(name: str, orientation: str = "landscape") -> tuple[float, float]:
    key = name.strip().upper()
    if key not in PAPER_SIZES:
        raise ValueError(f"Unknown paper size: {name}")
    width, height = PAPER_SIZES[key]
    if orientation.casefold() == "portrait":
        return (height, width)
    return (width, height)


def build_map_sheet(
    dataset: SurveyDataset,
    grid: TerrainGrid,
    contours: ContourSet,
    spec: MapSpec,
) -> MapSheet:
    """Lay out a complete contour sheet in page millimetres."""
    if spec.page_width_mm < 120 or spec.page_height_mm < 120:
        raise ValueError("The sheet is too small for a contour map.")
    width, height = spec.page_width_mm, spec.page_height_mm
    margin = spec.margin_mm
    title_height = 34.0
    left_gutter = 22.0
    bottom_gutter = 10.0
    map_left = margin + left_gutter
    map_top = margin + 8.0
    map_right = width - margin - 6.0
    map_bottom = height - margin - title_height - bottom_gutter
    if map_right - map_left < 60 or map_bottom - map_top < 60:
        raise ValueError("The page margin and title block leave too little map area.")

    data_left, data_bottom, data_right, data_top = dataset.bounds
    data_width = data_right - data_left
    data_height = data_top - data_bottom
    available_width = map_right - map_left
    available_height = map_bottom - map_top
    denominator = spec.scale_denominator or _auto_scale(
        data_width, data_height, available_width, available_height
    )
    scale = 1000.0 / denominator
    map_width = data_width * scale
    map_height = data_height * scale
    if map_width > available_width + 0.01 or map_height > available_height + 0.01:
        required = int(math.ceil(1000.0 * max(data_width / available_width, data_height / available_height)))
        raise ValueError(
            f"Scale 1:{denominator} does not fit this sheet. "
            f"Use 1:{required} or larger, or choose a larger paper size."
        )
    sheet_left = map_left + (available_width - map_width) / 2.0
    sheet_top = map_top + (available_height - map_height) / 2.0
    transform = MapTransform(
        data_left, data_bottom, data_right, data_top,
        sheet_left, sheet_top, scale,
    )

    layers: dict[str, list[LinePath]] = {layer: [] for layer in LAYER_ORDER}
    stats: dict[str, object] = {}
    generated_on = spec.generated_on or date.today().strftime("%d %b %Y").upper()
    frame = transform.frame

    _build_border(layers, spec, transform, title_height)
    collisions: list[tuple[float, float, float, float]] = []
    if spec.show_grid:
        _build_grid(layers, spec, dataset, transform, collisions)
    if spec.show_spot_heights:
        _build_spot_heights(layers, grid, transform, collisions)
    _build_contours(layers, spec, contours, transform, collisions)
    if spec.show_north_arrow:
        _build_north_arrow(layers, transform)
    _build_title_block(
        layers,
        spec,
        dataset,
        contours,
        transform,
        denominator,
        title_height,
        generated_on,
        collisions,
    )

    stats.update(
        {
            "map_width_mm": round(transform.width_mm, 2),
            "map_height_mm": round(transform.height_mm, 2),
            "scale_denominator": denominator,
            "point_count": dataset.count,
            "grid_nx": grid.nx,
            "grid_ny": grid.ny,
            "contour_count": len(contours.lines),
            "index_count": contours.index_count,
            "contour_length_m": round(contours.total_length_m, 1),
            "elevation_min": round(dataset.z_range[0], 2),
            "elevation_max": round(dataset.z_range[1], 2),
            "interval": contours.interval,
            "index_every": contours.index_every,
        }
    )
    return MapSheet(spec, dataset, grid, contours, transform, layers, stats, generated_on)


def _auto_scale(
    data_width: float,
    data_height: float,
    available_width: float,
    available_height: float,
) -> int:
    required = 1000.0 * max(data_width / available_width, data_height / available_height) * 1.04
    for candidate in STANDARD_SCALES:
        if candidate >= required:
            return candidate
    return int(math.ceil(required / 1000.0) * 1000)


def _build_border(
    layers: dict[str, list[LinePath]],
    spec: MapSpec,
    transform: MapTransform,
    title_height: float,
) -> None:
    left, top, right, bottom = transform.frame
    margin = spec.margin_mm
    width, height = spec.page_width_mm, spec.page_height_mm
    layers["frame"].append(_rect(margin, margin, width - margin, height - margin))
    layers["frame"].append(_rect(left, top, right, bottom))
    # Corner ticks on the map neatline.
    tick = 2.5
    for x in (left, right):
        for y in (top, bottom):
            layers["frame"].append([(x - tick, y), (x + tick, y)])
            layers["frame"].append([(x, y - tick), (x, y + tick)])
    # Title-block band outline.
    band_top = height - margin - title_height
    layers["frame"].append(
        _rect(margin, band_top, width - margin, height - margin)
    )
    layers["frame"].append(
        [(width - margin - 102.0, band_top), (width - margin - 102.0, height - margin)]
    )


def _build_grid(
    layers: dict[str, list[LinePath]],
    spec: MapSpec,
    dataset: SurveyDataset,
    transform: MapTransform,
    collisions: list[tuple[float, float, float, float]],
) -> None:
    left, top, right, bottom = transform.frame
    data_left, data_bottom, data_right, data_top = dataset.bounds
    if spec.grid_spacing_m > 0:
        spacing = spec.grid_spacing_m
    else:
        spacing = _nice_step(25.0 / transform.scale_mm_per_m)
    spacing = max(spacing, 0.01)
    text_height = 2.0
    tick = 1.8

    easting = math.ceil((data_left - spacing * 1e-9) / spacing) * spacing
    while easting <= data_right + spacing * 1e-9:
        x, _y = transform.to_sheet(easting, data_bottom)
        layers["grid"].append([(x, top), (x, bottom)])
        layers["grid"].append([(x, bottom), (x, bottom + tick)])
        label = _format_coordinate(easting, spacing)
        layers["grid"].extend(
            _text_paths(label, text_height, x, bottom + 3.2, valign="top")
        )
        easting += spacing

    northing = math.ceil((data_bottom - spacing * 1e-9) / spacing) * spacing
    while northing <= data_top + spacing * 1e-9:
        _x, y = transform.to_sheet(data_left, northing)
        layers["grid"].append([(left, y), (right, y)])
        layers["grid"].append([(left - tick, y), (left, y)])
        label = _format_coordinate(northing, spacing)
        layers["grid"].extend(
            _text_paths(label, text_height, left - 2.2, y, anchor="right", valign="center")
        )
        northing += spacing

    axis_y = bottom + 7.6
    layers["grid"].extend(
        _text_paths("EASTING (M)", 2.2, (left + right) / 2.0, axis_y, anchor="center")
    )
    layers["grid"].extend(
        _text_paths(
            "NORTHING (M)", 2.2, spec.margin_mm + 3.6, (top + bottom) / 2.0,
            angle=-90.0, anchor="center", valign="center",
        )
    )

    collisions.append((left, bottom + 1.5, right, bottom + 9.5))
    collisions.append((spec.margin_mm, top, left - 0.5, bottom))


def _build_spot_heights(
    layers: dict[str, list[LinePath]],
    grid: TerrainGrid,
    transform: MapTransform,
    collisions: list[tuple[float, float, float, float]],
) -> None:
    left, top, right, bottom = transform.frame
    candidates: list[tuple[float, float, float]] = []
    for j in range(1, grid.ny - 1):
        for i in range(1, grid.nx - 1):
            if not grid.mask[j][i]:
                continue
            value = grid.z[j][i]
            neighbours = [
                grid.z[j + dj][i + di]
                for dj in (-1, 0, 1)
                for di in (-1, 0, 1)
                if (di, dj) != (0, 0) and grid.mask[j + dj][i + di]
            ]
            if neighbours and value > max(neighbours) + 0.05:
                candidates.append((value, grid.x0 + i * grid.dx, grid.y0 + j * grid.dy))
    candidates.sort(reverse=True)
    chosen: list[Point] = []
    for value, x, y in candidates:
        sheet = transform.to_sheet(x, y)
        if not (left + 8 <= sheet[0] <= right - 8 and top + 8 <= sheet[1] <= bottom - 8):
            continue
        if any(math.hypot(sheet[0] - other[0], sheet[1] - other[1]) < 26.0 for other in chosen):
            continue
        chosen.append(sheet)
        size = 1.4
        layers["annotations"].append(
            [(sheet[0] - size, sheet[1]), (sheet[0] + size, sheet[1])]
        )
        layers["annotations"].append(
            [(sheet[0], sheet[1] - size), (sheet[0], sheet[1] + size)]
        )
        text = f"{value:.1f}"
        label_paths = _text_paths(text, 2.1, sheet[0] + 2.4, sheet[1] - 0.2, valign="center")
        layers["annotations"].extend(label_paths)
        width = vector_text_width(text, 2.1)
        collisions.append(
            (sheet[0] + 2.0, sheet[1] - 1.4, sheet[0] + 2.4 + width, sheet[1] + 1.4)
        )
        if len(chosen) >= 4:
            break


def _build_contours(
    layers: dict[str, list[LinePath]],
    spec: MapSpec,
    contours: ContourSet,
    transform: MapTransform,
    collisions: list[tuple[float, float, float, float]],
) -> None:
    left, top, right, bottom = transform.frame
    for line in contours.lines:
        sheet_points = [transform.to_sheet(x, y) for x, y in line.closed_points()]
        target = "index_contours" if line.index else "contours"
        if not spec.label_contours or (not spec.label_all and not line.index):
            layers[target].append(sheet_points)
            continue
        text = format_level(line.level, contours.interval)
        pieces, labels = _label_and_split_line(
            sheet_points,
            text,
            spec.label_height_mm,
            spec.label_spacing_mm,
            (left + 2, top + 2, right - 2, bottom - 2),
            collisions,
        )
        layers[target].extend(pieces or [sheet_points])
        layers["labels"].extend(labels)


def _label_and_split_line(
    points: list[Point],
    text: str,
    text_height: float,
    spacing_mm: float,
    bounds: tuple[float, float, float, float],
    collisions: list[tuple[float, float, float, float]],
) -> tuple[list[LinePath], list[LinePath]]:
    total = polyline_length(points)
    if total < 24.0:
        return [points], []
    positions: list[float] = []
    if total <= spacing_mm:
        positions = [total / 2.0]
    else:
        position = min(spacing_mm * 0.55, total / 2.0)
        while position < total - 12.0 and len(positions) < 4:
            positions.append(position)
            position += spacing_mm
    if not positions:
        return [points], []

    width = vector_text_width(text, text_height)
    cap_height = 6.0 * text_height / 7.0
    gaps: list[tuple[float, float]] = []
    labels: list[LinePath] = []
    for position in positions:
        point, tangent = _point_and_tangent(points, position)
        angle = math.degrees(math.atan2(tangent[1], tangent[0]))
        if angle > 90.0:
            angle -= 180.0
        elif angle < -90.0:
            angle += 180.0
        gap = width + 2.4
        if position - gap / 2.0 < 2.0 or position + gap / 2.0 > total - 2.0:
            continue
        bbox = _rotated_bbox(point[0], point[1], width + 1.2, cap_height + 1.2, angle)
        if not _inside(bbox, bounds, 1.0):
            continue
        if any(_overlaps(bbox, other, 1.2) for other in collisions):
            continue
        gaps.append((position - gap / 2.0, position + gap / 2.0))
        labels.extend(
            _text_paths(
                text,
                text_height,
                point[0],
                point[1],
                angle=angle,
                anchor="center",
                valign="center",
            )
        )
        collisions.append(bbox)
    if not gaps:
        return [points], []
    return _split_polyline(points, gaps), labels


def _split_polyline(points: list[Point], gaps: list[tuple[float, float]]) -> list[LinePath]:
    total = polyline_length(points)
    if total <= 0:
        return []
    merged = _merge_gaps(gaps, total)
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in merged:
        if start > cursor:
            keep.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < total:
        keep.append((cursor, total))

    cumulative = [0.0]
    for a, b in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    pieces: list[LinePath] = []
    for start, end in keep:
        if end - start < 0.5:
            continue
        piece: LinePath = [_point_at_length(points, cumulative, start)]
        for index in range(1, len(points) - 1):
            if start < cumulative[index] < end:
                piece.append(points[index])
        piece.append(_point_at_length(points, cumulative, end))
        cleaned: LinePath = []
        for point in piece:
            if not cleaned or math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) > 1e-9:
                cleaned.append(point)
        if len(cleaned) >= 2:
            pieces.append(cleaned)
    return pieces


def _merge_gaps(gaps: list[tuple[float, float]], total: float) -> list[tuple[float, float]]:
    ordered = sorted((max(0.0, a), min(total, b)) for a, b in gaps)
    merged: list[tuple[float, float]] = []
    for start, end in ordered:
        if end <= start:
            continue
        if merged and start <= merged[-1][1] + 0.01:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _point_at_length(points: list[Point], cumulative: list[float], distance: float) -> Point:
    if distance <= 0:
        return points[0]
    if distance >= cumulative[-1]:
        return points[-1]
    low, high = 0, len(cumulative) - 1
    while low + 1 < high:
        middle = (low + high) // 2
        if cumulative[middle] <= distance:
            low = middle
        else:
            high = middle
    segment = cumulative[high] - cumulative[low]
    if segment <= 0:
        return points[low]
    t = (distance - cumulative[low]) / segment
    ax, ay = points[low]
    bx, by = points[high]
    return (ax + (bx - ax) * t, ay + (by - ay) * t)


def _point_and_tangent(points: list[Point], distance: float) -> tuple[Point, Point]:
    cumulative = [0.0]
    for a, b in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    point = _point_at_length(points, cumulative, distance)
    index = 1
    while index < len(cumulative) - 1 and cumulative[index] < distance:
        index += 1
    ax, ay = points[index - 1]
    bx, by = points[index]
    length = math.hypot(bx - ax, by - ay) or 1.0
    return point, ((bx - ax) / length, (by - ay) / length)


def _build_north_arrow(layers: dict[str, list[LinePath]], transform: MapTransform) -> None:
    left, top, right, bottom = transform.frame
    tip_x = right - 14.0
    tip_y = top + 20.0
    layers["annotations"].append([(tip_x, tip_y), (tip_x, tip_y + 17.0)])
    layers["annotations"].append(
        [(tip_x - 3.6, tip_y + 6.0), (tip_x, tip_y), (tip_x + 3.6, tip_y + 6.0)]
    )
    layers["annotations"].extend(
        _text_paths("N", 4.0, tip_x, tip_y - 4.0, anchor="center")
    )


def _build_title_block(
    layers: dict[str, list[LinePath]],
    spec: MapSpec,
    dataset: SurveyDataset,
    contours: ContourSet,
    transform: MapTransform,
    denominator: int,
    title_height: float,
    generated_on: str,
    collisions: list[tuple[float, float, float, float]],
) -> None:
    width = spec.page_width_mm
    height = spec.page_height_mm
    margin = spec.margin_mm
    band_top = height - margin - title_height
    band_bottom = height - margin
    left = margin + 4.0
    divider = width - margin - 102.0
    right_column = divider + 4.0

    title, title_height_mm = _fit_text(spec.title, 5.4, divider - left - 4.0, minimum=2.8)
    layers["title_block"].extend(_text_paths(title, title_height_mm, left, band_top + 4.6))
    subtitle = spec.subtitle.strip()
    if subtitle:
        subtitle, subtitle_h = _fit_text(subtitle, 2.8, divider - left - 4.0, minimum=1.8)
        layers["title_block"].extend(_text_paths(subtitle, subtitle_h, left, band_top + 14.2))
    datum, datum_h = _fit_text(spec.datum_note, 2.3, divider - left - 4.0, minimum=1.6)
    layers["title_block"].extend(_text_paths(datum, datum_h, left, band_top + 19.0))
    summary = (
        f"POINTS {dataset.count}   ELEV {dataset.z_range[0]:.1f}-{dataset.z_range[1]:.1f} M   "
        f"INTERVAL {contours.interval:g} M"
    )
    summary, summary_h = _fit_text(summary, 2.2, divider - left - 4.0, minimum=1.5)
    layers["title_block"].extend(_text_paths(summary, summary_h, left, band_top + 24.0))
    layers["title_block"].extend(
        _text_paths(f"GENERATED {generated_on}", 1.9, left, band_bottom - 4.2)
    )

    scale_text = f"SCALE 1:{denominator}"
    layers["title_block"].extend(_text_paths(scale_text, 3.2, right_column, band_top + 5.0))
    layers["title_block"].extend(
        _text_paths(
            f"CONTOUR {contours.interval:g} M  /  INDEX {contours.interval * contours.index_every:g} M",
            2.3,
            right_column,
            band_top + 19.0,
        )
    )
    layers["title_block"].extend(
        _text_paths(
            f"SHEET {spec.page_width_mm:.0f} X {spec.page_height_mm:.0f} MM  /  GRID "
            f"{_grid_label(transform, spec)}",
            2.1,
            right_column,
            band_top + 23.5,
        )
    )
    layers["title_block"].extend(
        _text_paths("AMBY TRACES / CONTOUR PLOT", 1.9, width - margin - 4.0, band_bottom - 4.2, anchor="right")
    )
    if spec.show_scale_bar:
        _build_scale_bar(layers, transform, right_column, band_top + 11.0, width - margin - 4.0)


def _grid_label(transform: MapTransform, spec: MapSpec) -> str:
    spacing = spec.grid_spacing_m or _nice_step(25.0 / transform.scale_mm_per_m)
    return f"{spacing:g} M"


def _build_scale_bar(
    layers: dict[str, list[LinePath]],
    transform: MapTransform,
    x: float,
    y: float,
    max_right: float,
) -> None:
    raw = 50.0 / transform.scale_mm_per_m
    distance = _nice_near(raw, minimum=raw * 0.45, maximum=raw * 1.8)
    length = distance * transform.scale_mm_per_m
    if x + length > max_right:
        length = max_right - x
        distance = length / transform.scale_mm_per_m
    if length < 15:
        return
    layers["title_block"].append([(x, y), (x + length, y)])
    layers["title_block"].append([(x, y - 2.2), (x, y + 2.2)])
    layers["title_block"].append([(x + length / 2, y - 1.6), (x + length / 2, y + 1.6)])
    layers["title_block"].append([(x + length, y - 2.2), (x + length, y + 2.2)])
    layers["title_block"].append([(x + length / 4, y + 1.9), (x + length / 4, y + 2.9)])
    layers["title_block"].append([(x + 3 * length / 4, y + 1.9), (x + 3 * length / 4, y + 2.9)])
    labels = [("0", x), (_short_number(distance / 2), x + length / 2), (_short_number(distance), x + length)]
    for text, position in labels:
        layers["title_block"].extend(
            _text_paths(text, 2.0, position, y + 3.2, anchor="center")
        )
    layers["title_block"].extend(_text_paths("M", 1.9, x + length + 2.0, y + 3.1))


def _short_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value))}"
    return f"{value:.1f}"


def _format_coordinate(value: float, spacing: float) -> str:
    if spacing >= 1:
        return f"{int(round(value))}"
    decimals = 1 if spacing >= 0.1 else 2
    return f"{value:.{decimals}f}"


def _nice_step(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    magnitude = 10.0 ** exponent
    for multiple in (1.0, 2.0, 2.5, 5.0, 10.0):
        candidate = multiple * magnitude
        if candidate >= value - 1e-9:
            return candidate
    return 10.0 * magnitude


def _nice_near(value: float, minimum: float, maximum: float) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    candidates = []
    for shift in (-1, 0, 1):
        magnitude = 10.0 ** (exponent + shift)
        for multiple in (1.0, 2.0, 2.5, 5.0, 10.0):
            candidate = multiple * magnitude
            if minimum <= candidate <= maximum:
                candidates.append(candidate)
    if not candidates:
        return value
    return min(candidates, key=lambda candidate: abs(candidate - value))


def _rect(left: float, top: float, right: float, bottom: float) -> LinePath:
    return [(left, top), (right, top), (right, bottom), (left, bottom), (left, top)]


def _text_paths(
    text: str,
    height_mm: float,
    x: float,
    y: float,
    *,
    anchor: str = "left",
    valign: str = "top",
    angle: float = 0.0,
) -> list[LinePath]:
    if not text.strip():
        return []
    paths = vector_text(text, height_mm)
    width = vector_text_width(text, height_mm)
    cap_height = 6.0 * height_mm / 7.0
    if anchor == "center":
        x_offset = -width / 2.0
    elif anchor == "right":
        x_offset = -width
    else:
        x_offset = 0.0
    if valign == "center":
        y_offset = -cap_height / 2.0
    elif valign == "bottom":
        y_offset = -cap_height
    else:
        y_offset = 0.0
    radians = math.radians(angle)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    result: list[LinePath] = []
    for path in paths:
        transformed: LinePath = []
        for px, py in path:
            lx, ly = px + x_offset, py + y_offset
            transformed.append(
                (x + lx * cos_a - ly * sin_a, y + lx * sin_a + ly * cos_a)
            )
        result.append(transformed)
    return result


def _text_width(text: str, height_mm: float) -> float:
    return vector_text_width(text, height_mm)


def _rotated_bbox(
    cx: float,
    cy: float,
    width: float,
    height: float,
    angle_degrees: float,
) -> tuple[float, float, float, float]:
    radians = math.radians(angle_degrees)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    corners = [
        (-width / 2, -height / 2),
        (width / 2, -height / 2),
        (width / 2, height / 2),
        (-width / 2, height / 2),
    ]
    points = [
        (cx + x * cos_a - y * sin_a, cy + x * sin_a + y * cos_a)
        for x, y in corners
    ]
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _overlaps(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
    padding: float,
) -> bool:
    return not (
        first[2] + padding < second[0]
        or first[0] - padding > second[2]
        or first[3] + padding < second[1]
        or first[1] - padding > second[3]
    )


def _inside(
    box: tuple[float, float, float, float],
    bounds: tuple[float, float, float, float],
    padding: float,
) -> bool:
    return (
        box[0] >= bounds[0] + padding
        and box[1] >= bounds[1] + padding
        and box[2] <= bounds[2] - padding
        and box[3] <= bounds[3] - padding
    )


def _fit_text(
    text: str,
    preferred_height: float,
    max_width: float,
    *,
    minimum: float,
) -> tuple[str, float]:
    clean = text.strip().upper()
    if not clean:
        return "", preferred_height
    height = preferred_height
    while height > minimum and _text_width(clean, height) > max_width:
        height -= 0.15
    height = max(minimum, height)
    while len(clean) > 4 and _text_width(clean, height) > max_width:
        clean = clean[:-2].rstrip()
    return clean, height


def write_map_svg(
    sheet: MapSheet,
    destination: str | Path,
    *,
    visible: Iterable[str] | None = None,
) -> None:
    """Write a layered, scaled SVG of the map sheet."""
    enabled = set(LAYER_ORDER) if visible is None else set(visible)
    width = sheet.spec.page_width_mm
    height = sheet.spec.page_height_mm
    monochrome = sheet.spec.monochrome
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            f'width="{width:.3f}mm" height="{height:.3f}mm" '
            f'viewBox="0 0 {width:.3f} {height:.3f}">'
        ),
        f"<title>{escape(sheet.spec.title)}</title>",
        (
            "<desc>AMBY TRACES contour plan. "
            f"Scale 1:{sheet.stats['scale_denominator']}; "
            f"contour interval {sheet.stats['interval']} m; "
            f"{sheet.stats['point_count']} survey points.</desc>"
        ),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for layer in LAYER_ORDER:
        if layer not in enabled or not sheet.layers.get(layer):
            continue
        color, width_mm, dash = STROKE_STYLES[layer]
        if monochrome and layer not in ("grid",):
            color = "#1b1b1b"
        dash_attribute = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<g id="{layer}" fill="none" stroke="{color}" stroke-width="{width_mm}"{dash_attribute} stroke-linecap="round" stroke-linejoin="round">')
        for path in sheet.layers[layer]:
            if len(path) < 2:
                continue
            points = " ".join(f"{x:.3f},{y:.3f}" for x, y in path)
            parts.append(f'<polyline points="{points}"/>')
        parts.append("</g>")
    parts.append("</svg>")
    Path(destination).write_text("\n".join(parts) + "\n", encoding="utf-8")


def write_map_hpgl(
    sheet: MapSheet,
    destination: str | Path,
    *,
    builder: HPGLBuilder | None = None,
    optimize: bool = True,
    visible: Iterable[str] | None = None,
) -> None:
    """Write HPGL for the sheet, optionally optimising pen-up travel."""
    enabled = set(LAYER_ORDER) if visible is None else set(visible)
    groups = [
        sheet.layers[layer]
        for layer in LAYER_ORDER
        if layer in enabled
    ]
    if optimize:
        groups = [optimise_path_order(paths) for paths in groups]
    paths = [path for group in groups for path in group if len(path) >= 2]
    if not paths:
        raise ValueError("There are no visible paths to plot.")
    hpgl = paths_to_hpgl(paths, builder or HPGLBuilder(scale=40.0, speed=10, force=10))
    Path(destination).write_text(hpgl, encoding="ascii")


def optimise_path_order(paths: Sequence[Sequence[Point]]) -> list[LinePath]:
    """Greedy nearest-neighbour ordering, reversing paths where useful."""
    remaining = [list(path) for path in paths if len(path) >= 2]
    ordered: list[LinePath] = []
    current: Point = (0.0, 0.0)
    while remaining:
        best_index = 0
        best_reverse = False
        best_distance = float("inf")
        for index, path in enumerate(remaining):
            for reverse, endpoint in ((False, path[0]), (True, path[-1])):
                distance = math.hypot(endpoint[0] - current[0], endpoint[1] - current[1])
                if distance < best_distance:
                    best_distance = distance
                    best_index = index
                    best_reverse = reverse
        path = remaining.pop(best_index)
        if best_reverse:
            path.reverse()
        ordered.append(path)
        current = path[-1]
    return ordered


@dataclass
class PreviewImage:
    width: int
    height: int
    rows: list[str]

    def tk_data(self) -> str:
        return " ".join(self.rows)


def render_preview(sheet: MapSheet, width_px: int, height_px: int) -> PreviewImage:
    """Render a shaded, hypsometrically tinted raster of the map frame."""
    width_px = max(24, min(int(width_px), 1600))
    height_px = max(24, min(int(height_px), 1600))
    left, top, right, bottom = sheet.frame
    grid = sheet.grid
    transform = sheet.transform
    zmin, zmax = grid.zmin, grid.zmax
    span = max(zmax - zmin, 1e-9)
    left_data = transform.data_left
    top_data = transform.data_top
    scale = transform.scale_mm_per_m
    dx_data = (right - left) / width_px / scale
    dy_data = (bottom - top) / height_px / scale
    ramp = _colour_ramp(32)
    paper = "#f6f3ea"
    light_azimuth = math.radians(315.0)
    light_altitude = math.radians(45.0)
    lx = math.cos(light_altitude) * math.sin(light_azimuth)
    ly = math.cos(light_altitude) * math.cos(light_azimuth)
    lz = math.sin(light_altitude)

    rows: list[str] = []
    gx0, gy0 = grid.x0, grid.y0
    gdx, gdy = grid.dx, grid.dy
    nx, ny = grid.nx, grid.ny
    zrows, masks = grid.z, grid.mask
    for py in range(height_px):
        y = top_data - (py + 0.5) * dy_data
        fy = (y - gy0) / gdy
        j = int(fy)
        if j < 0:
            j = 0
        elif j > ny - 2:
            j = ny - 2
        ty = fy - j
        row_cells: list[str] = []
        for px in range(width_px):
            x = left_data + (px + 0.5) * dx_data
            fx = (x - gx0) / gdx
            i = int(fx)
            if i < 0:
                i = 0
            elif i > nx - 2:
                i = nx - 2
            tx = fx - i
            if not (masks[j][i] and masks[j][i + 1] and masks[j + 1][i] and masks[j + 1][i + 1]):
                row_cells.append(paper)
                continue
            z00, z10 = zrows[j][i], zrows[j][i + 1]
            z01, z11 = zrows[j + 1][i], zrows[j + 1][i + 1]
            z_bottom = z00 + (z10 - z00) * tx
            z_top = z01 + (z11 - z01) * tx
            value = z_bottom + (z_top - z_bottom) * ty
            dzdx = ((z10 - z00) * (1 - ty) + (z11 - z01) * ty) / gdx
            dzdy = ((z01 - z00) * (1 - tx) + (z11 - z10) * tx) / gdy
            nxv, nyv, nzv = -dzdx, -dzdy, 1.0
            length = math.sqrt(nxv * nxv + nyv * nyv + nzv * nzv)
            shade = 0.58 + 0.42 * max(
                0.0,
                (nxv * lx + nyv * ly + nzv * lz) / length,
            )
            t = (value - zmin) / span
            index = int(t * (len(ramp) - 1))
            index = 0 if index < 0 else (len(ramp) - 1 if index >= len(ramp) else index)
            red, green, blue = ramp[index]
            row_cells.append(
                "#{:02x}{:02x}{:02x}".format(
                    min(255, int(red * shade)),
                    min(255, int(green * shade)),
                    min(255, int(blue * shade)),
                )
            )
        rows.append("{" + " ".join(row_cells) + "}")
    return PreviewImage(width_px, height_px, rows)


def _colour_ramp(steps: int) -> list[tuple[int, int, int]]:
    stops = [
        (0.00, (204, 222, 184)),
        (0.18, (181, 209, 156)),
        (0.36, (214, 216, 150)),
        (0.54, (223, 196, 137)),
        (0.70, (205, 173, 128)),
        (0.84, (182, 149, 119)),
        (1.00, (238, 235, 226)),
    ]
    ramp: list[tuple[int, int, int]] = []
    for step in range(steps):
        t = step / (steps - 1)
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                f = (t - t0) / (t1 - t0) if t1 > t0 else 0
                ramp.append(
                    (
                        int(c0[0] + (c1[0] - c0[0]) * f),
                        int(c0[1] + (c1[1] - c0[1]) * f),
                        int(c0[2] + (c1[2] - c0[2]) * f),
                    )
                )
                break
        else:
            ramp.append(stops[-1][1])
    return ramp
