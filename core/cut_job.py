"""Repeat, transform and order paths for a cutter job."""

from dataclasses import dataclass
import math
from typing import Literal, Sequence

from core.contour import CutPath, Point

Origin = Literal["top-left", "top-right", "bottom-left", "bottom-right"]


@dataclass(frozen=True)
class CutJobOptions:
    media_width_mm: float
    media_height_mm: float
    origin: Origin = "top-left"
    rotation_degrees: int = 0
    mirror_horizontal: bool = False
    mirror_vertical: bool = False
    copies_x: int = 1
    copies_y: int = 1
    spacing_x_mm: float = 0.0
    spacing_y_mm: float = 0.0
    position_x_mm: float = 10.0
    position_y_mm: float = 10.0
    optimize_order: bool = True
    interior_first: bool = True
    overcut_mm: float = 0.0


@dataclass(frozen=True)
class PreparedCutJob:
    paths_mm: list[CutPath]
    width_mm: float
    height_mm: float
    copies: int


def prepare_cut_job(
    paths_mm: Sequence[Sequence[Point]],
    options: CutJobOptions,
) -> PreparedCutJob:
    _validate_options(options)
    paths = [list(path) for path in paths_mm if path]
    if not paths:
        raise ValueError("There are no paths in the selected cut job.")

    transformed = _transform(paths, options)
    width = max(x for path in transformed for x, _ in path)
    height = max(y for path in transformed for _, y in path)
    job_paths: list[CutPath] = []
    for row in range(options.copies_y):
        for column in range(options.copies_x):
            dx = column * (width + options.spacing_x_mm)
            dy = row * (height + options.spacing_y_mm)
            job_paths.extend(
                [
                    (x + dx + options.position_x_mm, y + dy + options.position_y_mm)
                    for x, y in path
                ]
                for path in transformed
            )

    if options.interior_first:
        if options.optimize_order:
            job_paths = _nearest_within_interior_order(job_paths)
        else:
            job_paths = _sort_interior_first(job_paths)
    elif options.optimize_order:
        job_paths = _nearest_path_order(job_paths)

    if options.overcut_mm:
        job_paths = [_add_overcut(path, options.overcut_mm) for path in job_paths]

    final_width = width * options.copies_x + options.spacing_x_mm * (options.copies_x - 1)
    final_height = height * options.copies_y + options.spacing_y_mm * (options.copies_y - 1)
    job_bounds = (
        min(x for path in job_paths for x, _ in path),
        min(y for path in job_paths for _, y in path),
        max(x for path in job_paths for x, _ in path),
        max(y for path in job_paths for _, y in path),
    )
    if (
        job_bounds[0] < 0
        or job_bounds[1] < 0
        or job_bounds[2] > options.media_width_mm
        or job_bounds[3] > options.media_height_mm
    ):
        raise ValueError(
            f"Job bounds are {job_bounds[0]:.1f},{job_bounds[1]:.1f} to "
            f"{job_bounds[2]:.1f},{job_bounds[3]:.1f} mm, outside the "
            f"{options.media_width_mm:.1f} × {options.media_height_mm:.1f} mm media."
        )

    if options.origin in ("top-right", "bottom-right"):
        job_paths = [
            [(options.media_width_mm - x, y) for x, y in path]
            for path in job_paths
        ]
    if options.origin in ("bottom-left", "bottom-right"):
        job_paths = [
            [(x, options.media_height_mm - y) for x, y in path]
            for path in job_paths
        ]
    final_bounds = (
        min(x for path in job_paths for x, _ in path),
        min(y for path in job_paths for _, y in path),
        max(x for path in job_paths for x, _ in path),
        max(y for path in job_paths for _, y in path),
    )
    if (
        final_bounds[0] < -1e-8
        or final_bounds[1] < -1e-8
        or final_bounds[2] > options.media_width_mm + 1e-8
        or final_bounds[3] > options.media_height_mm + 1e-8
    ):
        raise ValueError("Origin and overcut settings place part of the job outside the media.")
    return PreparedCutJob(
        job_paths,
        final_width,
        final_height,
        options.copies_x * options.copies_y,
    )


def _validate_options(options: CutJobOptions) -> None:
    if not math.isfinite(options.media_width_mm) or not math.isfinite(options.media_height_mm):
        raise ValueError("Media dimensions must be finite.")
    if options.media_width_mm <= 0 or options.media_height_mm <= 0:
        raise ValueError("Media dimensions must be greater than zero.")
    if options.origin not in ("top-left", "top-right", "bottom-left", "bottom-right"):
        raise ValueError("Choose a supported job origin.")
    if options.rotation_degrees not in (0, 90, 180, 270):
        raise ValueError("Rotation must be 0, 90, 180, or 270 degrees.")
    if not 1 <= options.copies_x <= 100 or not 1 <= options.copies_y <= 100:
        raise ValueError("Copy counts must be between 1 and 100.")
    for value, label in (
        (options.spacing_x_mm, "horizontal spacing"),
        (options.spacing_y_mm, "vertical spacing"),
        (options.position_x_mm, "horizontal position"),
        (options.position_y_mm, "vertical position"),
        (options.overcut_mm, "overcut"),
    ):
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{label.title()} must be a non-negative number.")
        if value > 100:
            raise ValueError(f"{label.title()} cannot exceed 100 mm.")


def _transform(paths: list[CutPath], options: CutJobOptions) -> list[CutPath]:
    points = [point for path in paths for point in path]
    min_x = min(x for x, _ in points)
    min_y = min(y for _, y in points)
    normalized = [[(x - min_x, y - min_y) for x, y in path] for path in paths]
    max_x = max(x for path in normalized for x, _ in path)
    max_y = max(y for path in normalized for _, y in path)

    result = []
    for path in normalized:
        current = [
            (
                max_x - x if options.mirror_horizontal else x,
                max_y - y if options.mirror_vertical else y,
            )
            for x, y in path
        ]
        if options.rotation_degrees == 90:
            current = [(max_y - y, x) for x, y in current]
        elif options.rotation_degrees == 180:
            current = [(max_x - x, max_y - y) for x, y in current]
        elif options.rotation_degrees == 270:
            current = [(y, max_x - x) for x, y in current]
        result.append(current)

    all_points = [point for path in result for point in path]
    result_min_x = min(x for x, _ in all_points)
    result_min_y = min(y for _, y in all_points)
    return [
        [(x - result_min_x, y - result_min_y) for x, y in path]
        for path in result
    ]


def _sort_interior_first(paths: list[CutPath]) -> list[CutPath]:
    closed = [
        path for path in paths
        if len(path) >= 4 and _same_point(path[0], path[-1])
    ]
    depths: dict[int, int] = {}
    for index, path in enumerate(paths):
        if path not in closed:
            depths[index] = 0
            continue
        probe = _interior_probe(path)
        depths[index] = sum(
            1
            for other_index, other in enumerate(paths)
            if other_index != index
            and len(other) >= 4
            and _same_point(other[0], other[-1])
            and _point_in_polygon(probe, other)
        )
    return [
        path
        for _, path in sorted(
            enumerate(paths),
            key=lambda item: (-depths[item[0]], _path_area(item[1])),
        )
    ]


def _nearest_path_order(paths: list[CutPath]) -> list[CutPath]:
    remaining = list(enumerate(paths))
    ordered: list[CutPath] = []
    current = (0.0, 0.0)
    while remaining:
        selected_position = min(
            range(len(remaining)),
            key=lambda index: (
                (remaining[index][1][0][0] - current[0]) ** 2
                + (remaining[index][1][0][1] - current[1]) ** 2
            ),
        )
        _, path = remaining.pop(selected_position)
        ordered.append(path)
        current = path[-1]
    return ordered


def _nearest_within_interior_order(paths: list[CutPath]) -> list[CutPath]:
    grouped: dict[int, list[CutPath]] = {}
    for path in paths:
        depth = sum(
            1
            for other in paths
            if other is not path
            and len(path) >= 4
            and len(other) >= 4
            and _same_point(path[0], path[-1])
            and _same_point(other[0], other[-1])
            and _point_in_polygon(_interior_probe(path), other)
        )
        grouped.setdefault(depth, []).append(path)
    ordered: list[CutPath] = []
    for depth in sorted(grouped, reverse=True):
        ordered.extend(_nearest_path_order(grouped[depth]))
    return ordered


def _add_overcut(path: CutPath, overcut_mm: float) -> CutPath:
    if len(path) < 3 or not _same_point(path[0], path[-1]):
        return path
    previous = path[-2]
    start = path[0]
    dx, dy = start[0] - previous[0], start[1] - previous[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return path
    return path + [(start[0] + dx / length * overcut_mm, start[1] + dy / length * overcut_mm)]


def _path_area(path: CutPath) -> float:
    if len(path) < 4 or not _same_point(path[0], path[-1]):
        return float("inf")
    return abs(
        sum(
            x1 * y2 - x2 * y1
            for (x1, y1), (x2, y2) in zip(path, path[1:])
        )
    ) / 2


def _interior_probe(path: CutPath) -> Point:
    if len(path) < 2:
        return path[0]
    x1, y1 = path[0]
    x2, y2 = path[1]
    return ((x1 + x2) / 2, (y1 + y2) / 2)


def _point_in_polygon(point: Point, path: CutPath) -> bool:
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
    return inside


def _same_point(left: Point, right: Point) -> bool:
    return math.isclose(left[0], right[0], abs_tol=1e-8) and math.isclose(
        left[1], right[1], abs_tol=1e-8
    )
