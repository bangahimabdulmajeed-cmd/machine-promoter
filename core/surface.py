"""Surface interpolation and gridding for survey contour mapping.

Two interpolation routes are supported:

* ``tin`` - a Delaunay triangulation of the survey points, rasterised to a
  regular grid.  This is the conventional survey contouring method: the
  surface passes exactly through every observed point.
* ``idw`` - inverse-distance weighting of the nearest observations, useful
  for sparse or noisy data where a triangulated surface looks too angular.

The grid is a node grid (cells are formed by four neighbouring nodes) and uses
``nan`` plus an explicit mask for areas outside the surveyed surface.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from core.survey import SurveyDataset, SurveyPoint

_EPS = 1e-12


@dataclass
class TerrainGrid:
    """A regular elevation grid with an explicit valid-area mask."""

    x0: float
    y0: float
    dx: float
    dy: float
    z: list[list[float]]
    mask: list[list[bool]]
    method: str = "tin"
    zmin: float = field(init=False)
    zmax: float = field(init=False)

    def __post_init__(self) -> None:
        valid = [value for row, flags in zip(self.z, self.mask) for value, ok in zip(row, flags) if ok]
        if not valid:
            raise ValueError("The interpolated surface contains no valid cells.")
        self.zmin = min(valid)
        self.zmax = max(valid)

    @property
    def nx(self) -> int:
        return len(self.z[0])

    @property
    def ny(self) -> int:
        return len(self.z)

    @property
    def x1(self) -> float:
        return self.x0 + (self.nx - 1) * self.dx

    @property
    def y1(self) -> float:
        return self.y0 + (self.ny - 1) * self.dy

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def valid_count(self) -> int:
        return sum(1 for row in self.mask for ok in row if ok)

    def value_at(self, x: float, y: float) -> float | None:
        """Bilinearly sample the grid; return ``None`` outside the surface."""
        if not (self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1):
            return None
        fx = (x - self.x0) / self.dx
        fy = (y - self.y0) / self.dy
        i = min(max(int(math.floor(fx)), 0), self.nx - 2)
        j = min(max(int(math.floor(fy)), 0), self.ny - 2)
        tx = min(max(fx - i, 0.0), 1.0)
        ty = min(max(fy - j, 0.0), 1.0)
        z00, z10 = self.z[j][i], self.z[j][i + 1]
        z01, z11 = self.z[j + 1][i], self.z[j + 1][i + 1]
        m00, m10 = self.mask[j][i], self.mask[j][i + 1]
        m01, m11 = self.mask[j + 1][i], self.mask[j + 1][i + 1]
        if not (m00 and m10 and m01 and m11):
            return None
        bottom = z00 + (z10 - z00) * tx
        top = z01 + (z11 - z01) * tx
        return bottom + (top - bottom) * ty

    def cell_size(self) -> float:
        return max(self.dx, self.dy)


def build_surface(
    dataset: SurveyDataset | Iterable[SurveyPoint],
    *,
    resolution: int = 200,
    method: str = "tin",
    power: float = 2.0,
    neighbors: int = 12,
) -> TerrainGrid:
    """Interpolate survey points onto a regular node grid.

    ``resolution`` is the number of cells along the longer site dimension.
    """
    points = list(dataset.points) if isinstance(dataset, SurveyDataset) else list(dataset)
    if len(points) < 3:
        raise ValueError("At least three survey points are required.")
    method = method.casefold()
    if method not in ("tin", "idw"):
        raise ValueError("Interpolation method must be 'tin' or 'idw'.")
    if not 20 <= resolution <= 700:
        raise ValueError("Grid resolution must be between 20 and 700 cells.")
    if method == "idw":
        if not 0.5 <= power <= 6.0:
            raise ValueError("IDW power must be between 0.5 and 6.")
        if not 3 <= neighbors <= 64:
            raise ValueError("IDW neighbours must be between 3 and 64.")

    xs = [point.x for point in points]
    ys = [point.y for point in points]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0:
        raise ValueError("Survey points must span a two-dimensional area.")

    cell = max(width, height) / resolution
    nx = max(3, int(round(width / cell)) + 1)
    ny = max(3, int(round(height / cell)) + 1)
    dx = width / (nx - 1)
    dy = height / (ny - 1)
    z = [[math.nan] * nx for _ in range(ny)]
    mask = [[False] * nx for _ in range(ny)]

    if method == "tin":
        triangles = delaunay_triangles(points)
        if not triangles:
            raise ValueError("Could not triangulate the survey points.")
        _rasterise_tin(z, mask, points, triangles, x0, y0, dx, dy, nx, ny)
    else:
        hull = convex_hull(points)
        if len(hull) < 3:
            raise ValueError("Survey points do not enclose an area.")
        _mark_hull(mask, hull, x0, y0, dx, dy, nx, ny)
        index = _PointIndex(points)
        for j in range(ny):
            y = y0 + j * dy
            for i in range(nx):
                if not mask[j][i]:
                    continue
                x = x0 + i * dx
                value = index.interpolate(x, y, power=power, neighbors=neighbors)
                if value is not None:
                    z[j][i] = value
                else:
                    mask[j][i] = False

    return TerrainGrid(x0, y0, dx, dy, z, mask, method)


# ---------------------------------------------------------------------------
# Delaunay triangulation (Bowyer-Watson)
# ---------------------------------------------------------------------------


def delaunay_triangles(points: Sequence[SurveyPoint]) -> list[tuple[int, int, int]]:
    """Return counter-clockwise Delaunay triangles as point-index triples."""
    if len(points) < 3:
        return []
    xs = [point.x for point in points]
    ys = [point.y for point in points]
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    if span <= 0:
        return []
    ox, oy = min(xs), min(ys)
    # Normalise to a unit-ish box to keep the circumcircle determinant well scaled.
    vertices = [((x - ox) / span, (y - oy) / span) for x, y in zip(xs, ys)]
    vertices.extend([(-10.0, -10.0), (20.0, -10.0), (-10.0, 20.0)])
    super_start = len(points)

    triangles: list[tuple[int, int, int]] = [
        (super_start, super_start + 1, super_start + 2)
    ]
    for point_index in range(len(points)):
        px, py = vertices[point_index]
        bad: list[tuple[int, int, int]] = []
        keep: list[tuple[int, int, int]] = []
        for triangle in triangles:
            if _in_circumcircle(vertices, triangle, px, py):
                bad.append(triangle)
            else:
                keep.append(triangle)
        if not bad:
            # Numerical fallback: connect to the nearest triangle's vertices.
            nearest = min(
                triangles,
                key=lambda tri: min(
                    _distance2(vertices[point_index], vertices[index]) for index in tri
                ),
            )
            bad = [nearest]
            keep = [triangle for triangle in triangles if triangle != nearest]

        edges: dict[tuple[int, int], tuple[int, int]] = {}
        for a, b, c in bad:
            for start, end in ((a, b), (b, c), (c, a)):
                key = (start, end) if start < end else (end, start)
                if key in edges:
                    edges.pop(key)
                else:
                    edges[key] = (start, end)

        triangles = keep
        for start, end in edges.values():
            if _orient(vertices[start], vertices[end], vertices[point_index]) > _EPS:
                triangles.append((start, end, point_index))
            else:
                triangles.append((end, start, point_index))

    result: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()
    for triangle in triangles:
        if any(index >= super_start for index in triangle):
            continue
        a, b, c = triangle
        if _orient(vertices[a], vertices[b], vertices[c]) <= 0:
            b, c = c, b
        if _orient(vertices[a], vertices[b], vertices[c]) <= _EPS:
            continue
        key = tuple(sorted((a, b, c)))
        if key in seen:
            continue
        seen.add(key)
        result.append((a, b, c))
    return result


def _orient(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _in_circumcircle(
    vertices: Sequence[tuple[float, float]],
    triangle: tuple[int, int, int],
    px: float,
    py: float,
) -> bool:
    a, b, c = (vertices[index] for index in triangle)
    ax, ay = a[0] - px, a[1] - py
    bx, by = b[0] - px, b[1] - py
    cx, cy = c[0] - px, c[1] - py
    determinant = (
        (ax * ax + ay * ay) * (bx * cy - cx * by)
        - (bx * bx + by * by) * (ax * cy - cx * ay)
        + (cx * cx + cy * cy) * (ax * by - bx * ay)
    )
    return determinant > _EPS


def _distance2(a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def _rasterise_tin(
    z: list[list[float]],
    mask: list[list[bool]],
    points: Sequence[SurveyPoint],
    triangles: Sequence[tuple[int, int, int]],
    x0: float,
    y0: float,
    dx: float,
    dy: float,
    nx: int,
    ny: int,
) -> None:
    for a, b, c in triangles:
        pa, pb, pc = points[a], points[b], points[c]
        if _orient((pa.x, pa.y), (pb.x, pb.y), (pc.x, pc.y)) < 0:
            pb, pc = pc, pb
        min_x = min(pa.x, pb.x, pc.x)
        max_x = max(pa.x, pb.x, pc.x)
        min_y = min(pa.y, pb.y, pc.y)
        max_y = max(pa.y, pb.y, pc.y)
        i0 = max(0, int(math.floor((min_x - x0) / dx)))
        i1 = min(nx - 1, int(math.ceil((max_x - x0) / dx)))
        j0 = max(0, int(math.floor((min_y - y0) / dy)))
        j1 = min(ny - 1, int(math.ceil((max_y - y0) / dy)))
        denominator = (pb.y - pc.y) * (pa.x - pc.x) + (pc.x - pb.x) * (pa.y - pc.y)
        if abs(denominator) < _EPS:
            continue
        for j in range(j0, j1 + 1):
            py = y0 + j * dy
            for i in range(i0, i1 + 1):
                px = x0 + i * dx
                w0 = ((pb.y - pc.y) * (px - pc.x) + (pc.x - pb.x) * (py - pc.y)) / denominator
                w1 = ((pc.y - pa.y) * (px - pc.x) + (pa.x - pc.x) * (py - pc.y)) / denominator
                w2 = 1.0 - w0 - w1
                if w0 < -1e-9 or w1 < -1e-9 or w2 < -1e-9:
                    continue
                value = w0 * pa.z + w1 * pb.z + w2 * pc.z
                z[j][i] = value
                mask[j][i] = True


# ---------------------------------------------------------------------------
# Convex hull and IDW
# ---------------------------------------------------------------------------


def convex_hull(points: Sequence[SurveyPoint]) -> list[tuple[float, float]]:
    unique = sorted({(round(point.x, 9), round(point.y, 9)) for point in points})
    if len(unique) <= 1:
        return unique

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def _mark_hull(
    mask: list[list[bool]],
    hull: Sequence[tuple[float, float]],
    x0: float,
    y0: float,
    dx: float,
    dy: float,
    nx: int,
    ny: int,
) -> None:
    for j in range(ny):
        y = y0 + j * dy
        crossings: list[float] = []
        for index, (ax, ay) in enumerate(hull):
            bx, by = hull[(index + 1) % len(hull)]
            if (ay > y) != (by > y):
                crossings.append(ax + (y - ay) * (bx - ax) / (by - ay))
        crossings.sort()
        for left, right in zip(crossings[0::2], crossings[1::2]):
            i0 = max(0, int(math.ceil((left - x0) / dx)))
            i1 = min(nx - 1, int(math.floor((right - x0) / dx)))
            for i in range(i0, i1 + 1):
                mask[j][i] = True


class _PointIndex:
    """A uniform bucket index for fast k-nearest-neighbour queries."""

    def __init__(self, points: Sequence[SurveyPoint]) -> None:
        self.points = points
        xs = [point.x for point in points]
        ys = [point.y for point in points]
        self.x0 = min(xs)
        self.y0 = min(ys)
        width = max(xs) - self.x0
        height = max(ys) - self.y0
        self.cell = max(max(width, height) / max(1.0, math.sqrt(len(points))), 1e-6)
        self.columns = max(1, int(math.ceil(width / self.cell)) + 1)
        self.rows = max(1, int(math.ceil(height / self.cell)) + 1)
        self.buckets: dict[tuple[int, int], list[int]] = {}
        for index, point in enumerate(points):
            key = (
                min(self.columns - 1, max(0, int((point.x - self.x0) / self.cell))),
                min(self.rows - 1, max(0, int((point.y - self.y0) / self.cell))),
            )
            self.buckets.setdefault(key, []).append(index)

    def interpolate(self, x: float, y: float, *, power: float, neighbors: int) -> float | None:
        nearest = self._nearest(x, y, neighbors)
        if not nearest:
            return None
        exact = [(distance, index) for distance, index in nearest if distance <= 1e-18]
        if exact:
            return self.points[exact[0][1]].z
        weights = []
        total = 0.0
        for distance2, index in nearest:
            weight = 1.0 / (distance2 ** (power / 2.0))
            weights.append((weight, index))
            total += weight
        return sum(weight * self.points[index].z for weight, index in weights) / total

    def _nearest(self, x: float, y: float, count: int) -> list[tuple[float, int]]:
        cx = min(self.columns - 1, max(0, int((x - self.x0) / self.cell)))
        cy = min(self.rows - 1, max(0, int((y - self.y0) / self.cell)))
        found: list[tuple[float, int]] = []
        max_ring = max(self.columns, self.rows) + 2
        for ring in range(max_ring + 1):
            for bx, by in _ring_cells(cx, cy, ring):
                for index in self.buckets.get((bx, by), ()):
                    point = self.points[index]
                    distance2 = (point.x - x) ** 2 + (point.y - y) ** 2
                    found.append((distance2, index))
            if len(found) >= count:
                found.sort(key=lambda item: item[0])
                del found[count:]
                if ring == 0 or found[-1][0] <= (ring * self.cell) ** 2:
                    break
        found.sort(key=lambda item: item[0])
        return found[:count]


def _ring_cells(cx: int, cy: int, ring: int) -> Iterable[tuple[int, int]]:
    if ring == 0:
        yield (cx, cy)
        return
    for dx in range(-ring, ring + 1):
        yield (cx + dx, cy - ring)
        yield (cx + dx, cy + ring)
    for dy in range(-ring + 1, ring):
        yield (cx - ring, cy + dy)
        yield (cx + ring, cy + dy)


def hillshade(grid: TerrainGrid, x: float, y: float) -> float:
    """Return a 0..1 hillshade value for a grid position (NW light)."""
    east = grid.value_at(x + grid.dx, y)
    west = grid.value_at(x - grid.dx, y)
    north = grid.value_at(x, y + grid.dy)
    south = grid.value_at(x, y - grid.dy)
    if None in (east, west, north, south):
        return 0.85
    dzdx = (east - west) / (2.0 * grid.dx)
    dzdy = (north - south) / (2.0 * grid.dy)
    nx, ny, nz = -dzdx, -dzdy, 1.0
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny, nz = nx / length, ny / length, nz / length
    azimuth = math.radians(315.0)
    altitude = math.radians(45.0)
    lx = math.cos(altitude) * math.sin(azimuth)
    ly = math.cos(altitude) * math.cos(azimuth)
    lz = math.sin(altitude)
    return 0.62 + 0.38 * max(0.0, nx * lx + ny * ly + nz * lz)
