"""Contour-line extraction from a regular elevation grid.

The extractor uses marching squares with consistent saddle resolution, joins
the per-cell segments into open polylines or closed rings, then applies corner
smoothing and point simplification so the result is suitable for a pen plotter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

from core.surface import TerrainGrid

Point = tuple[float, float]


@dataclass(frozen=True)
class ContourLine:
    """One plotted contour line at a single elevation."""

    level: float
    points: tuple[Point, ...]
    closed: bool = False
    index: bool = False

    def __post_init__(self) -> None:
        if len(self.points) < (3 if self.closed else 2):
            raise ValueError("A contour line requires at least two distinct points.")
        if not self.closed and self.points[0] == self.points[-1]:
            object.__setattr__(self, "closed", True)

    @property
    def length_m(self) -> float:
        return polyline_length(self.points, self.closed)

    def closed_points(self) -> tuple[Point, ...]:
        if self.closed and self.points[0] != self.points[-1]:
            return self.points + (self.points[0],)
        return self.points


@dataclass
class ContourSet:
    lines: list[ContourLine]
    levels: tuple[float, ...]
    index_levels: frozenset[float]
    interval: float
    index_every: int
    smooth_passes: int = 0
    simplify_tolerance_m: float = 0.0

    @property
    def index_count(self) -> int:
        return sum(1 for line in self.lines if line.index)

    @property
    def intermediate_count(self) -> int:
        return sum(1 for line in self.lines if not line.index)

    @property
    def total_length_m(self) -> float:
        return sum(line.length_m for line in self.lines)

    def lines_at(self, level: float) -> list[ContourLine]:
        return [line for line in self.lines if math.isclose(line.level, level, abs_tol=1e-9)]

    def level_summary(self) -> list[tuple[float, int, float]]:
        summary = []
        for level in self.levels:
            matches = self.lines_at(level)
            if matches:
                summary.append((level, len(matches), sum(line.length_m for line in matches)))
        return summary


@dataclass(frozen=True)
class _Segment:
    a: Point
    b: Point


def suggest_interval(zmin: float, zmax: float, target_levels: int = 9) -> float:
    """Choose a readable contour interval for the elevation range."""
    span = zmax - zmin
    if span <= 0:
        raise ValueError("Elevation range must be greater than zero.")
    raw = span / max(2, target_levels)
    exponent = math.floor(math.log10(raw))
    magnitude = 10.0 ** exponent
    for multiple in (1.0, 2.0, 2.5, 5.0, 10.0):
        candidate = multiple * magnitude
        if candidate >= raw:
            return candidate
    return 10.0 * magnitude


def contour_levels(
    zmin: float,
    zmax: float,
    interval: float,
    index_every: int = 5,
) -> tuple[tuple[float, ...], frozenset[float]]:
    """Return evenly spaced contour levels and the index-level subset."""
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("Contour interval must be greater than zero.")
    if index_every < 1:
        raise ValueError("Index contour spacing must be at least one level.")
    if not math.isfinite(zmin) or not math.isfinite(zmax) or zmax <= zmin:
        raise ValueError("Elevation range must be greater than zero.")
    start = math.ceil((zmin - interval * 1e-9) / interval) * interval
    levels: list[float] = []
    step = 0
    tolerance = max(1e-9, abs(interval) * 1e-9)
    while True:
        value = start + step * interval
        if value > zmax + interval * 1e-9:
            break
        # A level exactly at the minimum or maximum is a point, not a line.
        if value > zmin + tolerance and value < zmax - tolerance:
            levels.append(round(value, 9))
        step += 1
        if step > 100000:
            break
    if not levels:
        raise ValueError(
            f"No contour levels fall between {zmin:.2f} and {zmax:.2f} m at a "
            f"{interval:g} m interval. Use a smaller interval."
        )
    index_unit = interval * index_every
    index_levels = frozenset(
        level
        for level in levels
        if abs(level / index_unit - round(level / index_unit)) < 1e-6
    )
    return tuple(levels), index_levels


def extract_contours(
    grid: TerrainGrid,
    interval: float,
    *,
    index_every: int = 5,
    smooth_passes: int = 2,
    simplify_tolerance_m: float = 0.0,
    min_length_m: float = 0.0,
) -> ContourSet:
    """Extract smoothed, joined contour lines from *grid*."""
    if smooth_passes < 0 or smooth_passes > 8:
        raise ValueError("Contour smoothing passes must be between 0 and 8.")
    levels, index_levels = contour_levels(grid.zmin, grid.zmax, interval, index_every)
    tolerance = simplify_tolerance_m or grid.cell_size() * 0.08
    lines: list[ContourLine] = []
    level_offset = max(1e-12, (grid.zmax - grid.zmin) * 1e-10)

    for level in levels:
        segments = _march(grid, level + level_offset)
        for points, closed in _join_segments(segments, grid):
            if closed:
                points = points[:-1] if points[0] == points[-1] else points
            points = _dedupe(points)
            if len(points) < (3 if closed else 2):
                continue
            if smooth_passes:
                points = _chaikin(points, closed, smooth_passes)
            points = _simplify(points, tolerance, closed)
            if len(points) < (3 if closed else 2):
                continue
            line = ContourLine(
                level=level,
                points=tuple(points),
                closed=closed,
                index=level in index_levels,
            )
            if line.length_m + 1e-9 < min_length_m:
                continue
            lines.append(line)

    if not lines:
        raise ValueError(
            "No contour lines were produced. Reduce the interval or check the survey surface."
        )
    lines.sort(key=lambda line: (line.level, -line.length_m))
    return ContourSet(
        lines,
        levels,
        index_levels,
        interval,
        index_every,
        smooth_passes,
        tolerance,
    )


def _march(grid: TerrainGrid, level: float) -> list[_Segment]:
    segments: list[_Segment] = []
    for j in range(grid.ny - 1):
        y0 = grid.y0 + j * grid.dy
        y1 = y0 + grid.dy
        row0, row1 = grid.z[j], grid.z[j + 1]
        mask0, mask1 = grid.mask[j], grid.mask[j + 1]
        for i in range(grid.nx - 1):
            if not (mask0[i] and mask0[i + 1] and mask1[i] and mask1[i + 1]):
                continue
            x0 = grid.x0 + i * grid.dx
            x1 = x0 + grid.dx
            bl = (x0, y0)
            br = (x1, y0)
            tr = (x1, y1)
            tl = (x0, y1)
            zbl, zbr = row0[i], row0[i + 1]
            ztr, ztl = row1[i + 1], row1[i]
            code = (
                (1 if zbl >= level else 0)
                | (2 if zbr >= level else 0)
                | (4 if ztr >= level else 0)
                | (8 if ztl >= level else 0)
            )
            if code in (0, 15):
                continue

            cache: dict[str, Point] = {}

            def edge_point(name: str) -> Point:
                cached = cache.get(name)
                if cached is not None:
                    return cached
                if name == "bottom":
                    point = _interpolate(bl, br, zbl, zbr, level)
                elif name == "right":
                    point = _interpolate(br, tr, zbr, ztr, level)
                elif name == "top":
                    point = _interpolate(tl, tr, ztl, ztr, level)
                else:
                    point = _interpolate(bl, tl, zbl, ztl, level)
                cache[name] = point
                return point

            pairs = _case_pairs(code, (zbl + zbr + ztr + ztl) / 4.0, level)
            for first, second in pairs:
                a, b = edge_point(first), edge_point(second)
                if _key(*a, grid) == _key(*b, grid):
                    continue
                if math.hypot(b[0] - a[0], b[1] - a[1]) > grid.cell_size() * 1e-9:
                    segments.append(_Segment(a, b))
    return segments


def _interpolate(a: Point, b: Point, za: float, zb: float, level: float) -> Point:
    denominator = zb - za
    if abs(denominator) < 1e-15:
        return a
    t = (level - za) / denominator
    t = min(1.0, max(0.0, t))
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _case_pairs(code: int, centre: float, level: float) -> tuple[tuple[str, str], ...]:
    simple = {
        1: (("left", "bottom"),),
        2: (("bottom", "right"),),
        3: (("left", "right"),),
        4: (("right", "top"),),
        6: (("bottom", "top"),),
        7: (("left", "top"),),
        8: (("top", "left"),),
        9: (("bottom", "top"),),
        11: (("right", "top"),),
        12: (("left", "right"),),
        13: (("bottom", "right"),),
        14: (("left", "bottom"),),
    }
    if code in simple:
        return simple[code]
    if code == 5:
        # High at bottom-left and top-right.
        if centre >= level:
            return (("bottom", "right"), ("top", "left"))
        return (("left", "bottom"), ("right", "top"))
    if code == 10:
        # High at bottom-right and top-left.
        if centre >= level:
            return (("left", "bottom"), ("right", "top"))
        return (("bottom", "right"), ("top", "left"))
    return ()


def _key(x: float, y: float, grid: TerrainGrid) -> tuple[int, int]:
    scale = 1.0 / max(grid.cell_size() * 1e-7, 1e-12)
    return (round((x - grid.x0) * scale), round((y - grid.y0) * scale))


def _join_segments(segments: Sequence[_Segment], grid: TerrainGrid) -> list[tuple[list[Point], bool]]:
    if not segments:
        return []
    adjacency: dict[tuple[int, int], list[tuple[int, int]]] = {}
    endpoints: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for index, segment in enumerate(segments):
        a = _key(*segment.a, grid)
        b = _key(*segment.b, grid)
        endpoints.append((a, b))
        adjacency.setdefault(a, []).append((index, 0))
        adjacency.setdefault(b, []).append((index, 1))

    unused = set(range(len(segments)))
    result: list[tuple[list[Point], bool]] = []

    while unused:
        start_index = min(unused)
        start_end = 0
        for index in unused:
            for end, key in enumerate(endpoints[index]):
                if len(adjacency[key]) == 1:
                    start_index, start_end = index, end
                    break
            else:
                continue
            break
        start_key = endpoints[start_index][start_end]
        points: list[Point] = []
        current = start_index
        current_key = start_key
        closed = False

        while True:
            unused.discard(current)
            a_key, b_key = endpoints[current]
            segment = segments[current]
            if a_key == current_key:
                outgoing = segment.b
                next_key = b_key
            else:
                outgoing = segment.a
                next_key = a_key
            if not points:
                points.append(segment.a if a_key == current_key else segment.b)
            points.append(outgoing)
            if next_key == start_key:
                closed = True
                break
            candidates = [
                (index, end)
                for index, end in adjacency.get(next_key, ())
                if index in unused
            ]
            if not candidates:
                break
            if len(candidates) > 1:
                previous = points[-2] if len(points) >= 2 else points[-1]
                in_x, in_y = outgoing[0] - previous[0], outgoing[1] - previous[1]
                in_length = math.hypot(in_x, in_y) or 1.0

                def continuity(candidate: tuple[int, int]) -> float:
                    index, end = candidate
                    segment_a, segment_b = segments[index].a, segments[index].b
                    target = segment_b if end == 0 else segment_a
                    out_x, out_y = target[0] - outgoing[0], target[1] - outgoing[1]
                    out_length = math.hypot(out_x, out_y) or 1.0
                    return (in_x * out_x + in_y * out_y) / (in_length * out_length)

                candidates.sort(key=continuity, reverse=True)
            current, _end = candidates[0]
            current_key = next_key

        result.append((points, closed))
    return result


def _dedupe(points: Iterable[Point]) -> list[Point]:
    cleaned: list[Point] = []
    for point in points:
        if not cleaned or point != cleaned[-1]:
            cleaned.append(point)
    return cleaned


def polyline_length(points: Sequence[Point], closed: bool = False) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        total += math.hypot(x2 - x1, y2 - y1)
    if closed and len(points) >= 2:
        total += math.hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1])
    return total


def _chaikin(points: Sequence[Point], closed: bool, iterations: int) -> list[Point]:
    current = list(points)
    for _ in range(iterations):
        if len(current) < 3 or len(current) > 6000:
            break
        if closed:
            refined: list[Point] = []
            count = len(current)
            for index in range(count):
                x0, y0 = current[index]
                x1, y1 = current[(index + 1) % count]
                refined.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
                refined.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
            current = refined
        else:
            refined = [current[0]]
            for (x0, y0), (x1, y1) in zip(current, current[1:]):
                refined.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
                refined.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
            refined.append(current[-1])
            current = refined
    return _dedupe(current)


def _simplify(points: Sequence[Point], tolerance: float, closed: bool) -> list[Point]:
    if tolerance <= 0 or len(points) < 4:
        return list(points)
    if closed:
        ring = list(points) + [points[0]]
        simplified = _rdp(ring, tolerance)
        if simplified and simplified[0] == simplified[-1]:
            simplified.pop()
        return simplified if len(simplified) >= 3 else list(points)
    return _rdp(list(points), tolerance)


def _rdp(points: list[Point], tolerance: float) -> list[Point]:
    if len(points) < 3:
        return points
    squared = tolerance * tolerance
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        ax, ay = points[start]
        bx, by = points[end]
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        farthest = -1.0
        farthest_index = -1
        for index in range(start + 1, end):
            px, py = points[index]
            if length2 <= 1e-18:
                distance2 = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = ((px - ax) * dx + (py - ay) * dy) / length2
                t = min(1.0, max(0.0, t))
                qx, qy = ax + t * dx, ay + t * dy
                distance2 = (px - qx) ** 2 + (py - qy) ** 2
            if distance2 > farthest:
                farthest = distance2
                farthest_index = index
        if farthest > squared and farthest_index > 0:
            keep[farthest_index] = True
            stack.append((start, farthest_index))
            stack.append((farthest_index, end))
    return [point for point, accepted in zip(points, keep) if accepted]


def format_level(value: float, interval: float) -> str:
    """Format an elevation label without unnecessary decimals."""
    if interval >= 1.0 and abs(value - round(value)) < 1e-6:
        return f"{int(round(value))}"
    decimals = 0
    for candidate in range(0, 5):
        scaled = interval * (10 ** candidate)
        if abs(scaled - round(scaled)) < 1e-9:
            decimals = candidate
            break
    else:
        decimals = 3
    text = f"{value:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text
