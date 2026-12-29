"""Survey point data, delimited-file import, and validation.

The importer accepts the common exports produced by total stations, GPS
receivers, and drone processing software: CSV, TSV, whitespace-separated
text, and (when openpyxl is installed) Excel workbooks.
"""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

_NUMBER = re.compile(
    r"^[+-]?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d*)?(?:[eE][+-]?\d+)?$|^[+-]?\.\d+(?:[eE][+-]?\d+)?$"
)
_LOOSE_NUMBER = re.compile(
    r"[+-]?(?:(?:\d+\.\d*)|(?:\.\d+)|(?:\d+))(?:[eE][+-]?\d+)?"
)
_HEADER_ALIASES = {
    "x": {
        "x", "easting", "east", "e", "xcoord", "xcoordinate", "coordx",
        "longitude", "lon", "eastings", "eastingm", "x_m",
    },
    "y": {
        "y", "northing", "north", "n", "ycoord", "ycoordinate", "coordy",
        "latitude", "lat", "northings", "northingm", "y_m",
    },
    "z": {
        "z", "elevation", "elev", "elevationm", "height", "rl", "level",
        "altitude", "alt", "zcoord", "zcoordinate", "reducedlevel", "z_m",
    },
    "label": {
        "id", "point", "pointid", "pointno", "number", "no", "name",
        "label", "description", "desc", "code", "station", "shot",
    },
}
_UNIT_SUFFIX = re.compile(r"\s*(mm|cm|m|metres?|meters?|ft|feet)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class SurveyPoint:
    """A single plan position with an elevation in metres."""

    x: float
    y: float
    z: float
    label: str = ""

    def __post_init__(self) -> None:
        if not all(math.isfinite(value) for value in (self.x, self.y, self.z)):
            raise ValueError("Survey coordinates and elevations must be finite.")

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)


@dataclass(frozen=True)
class SurveyDataset:
    """A validated set of survey points covering one site."""

    points: tuple[SurveyPoint, ...]
    name: str = "Survey"
    source: str = ""
    skipped_rows: int = 0
    duplicate_points: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if len(self.points) < 3:
            raise ValueError("At least three survey points are required.")
        if len({(round(p.x, 9), round(p.y, 9)) for p in self.points}) < 3:
            raise ValueError("Survey points must occupy at least three distinct plan positions.")
        if self.z_range[1] <= self.z_range[0]:
            raise ValueError("Survey elevations must span a non-zero range.")

    @property
    def count(self) -> int:
        return len(self.points)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """Return (min easting, min northing, max easting, max northing)."""
        xs = [point.x for point in self.points]
        ys = [point.y for point in self.points]
        return (min(xs), min(ys), max(xs), max(ys))

    @property
    def z_range(self) -> tuple[float, float]:
        values = [point.z for point in self.points]
        return (min(values), max(values))

    @property
    def width_m(self) -> float:
        west, _south, east, _north = self.bounds
        return east - west

    @property
    def height_m(self) -> float:
        _west, south, _east, north = self.bounds
        return north - south

    def subset(self, predicate) -> "SurveyDataset":
        selected = tuple(point for point in self.points if predicate(point))
        return SurveyDataset(
            selected,
            name=self.name,
            source=self.source,
            skipped_rows=self.skipped_rows,
            duplicate_points=self.duplicate_points,
            notes=self.notes,
        )


def read_survey_file(path: str | Path) -> SurveyDataset:
    """Read a survey file based on its extension."""
    source = Path(path)
    suffix = source.suffix.casefold()
    if suffix in (".xlsx", ".xlsm"):
        return _read_workbook(source)
    if suffix in (".csv", ".txt", ".tsv", ".xyz", ".asc", ".dat"):
        return parse_survey_text(_decode(source.read_bytes()), name=source.stem, source=str(source))
    # Allow an unfamiliar extension when the content is plainly delimited text.
    try:
        text = _decode(source.read_bytes())
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"Unsupported survey file: {source.name}") from error
    return parse_survey_text(text, name=source.stem, source=str(source))


def parse_survey_text(
    text: str,
    *,
    name: str = "Survey",
    source: str = "",
    delimiter: str | None = None,
) -> SurveyDataset:
    """Parse delimited survey text into a validated dataset.

    Recognised columns are X/easting, Y/northing, and Z/elevation, in any
    order, with or without a header.  A leading point id column is preserved
    as the point label.
    """
    if not text or not text.strip():
        raise ValueError("The survey file is empty.")
    lines = [line for line in text.splitlines() if line.strip() and not _is_comment(line)]
    if len(lines) < 3:
        raise ValueError("The survey file must contain at least three data rows.")

    chosen_delimiter = delimiter or _sniff_delimiter(lines)
    rows = _tokenize(lines, chosen_delimiter)
    if len(rows) < 3:
        raise ValueError("The survey file must contain at least three data rows.")

    header = _looks_like_header(rows[0])
    if header:
        mapping = _map_header(rows[0], rows[1:])
        data_rows = rows[1:]
    else:
        mapping = _infer_columns(rows)
        data_rows = rows

    if data_rows and _looks_like_header(data_rows[0]):
        # A second header can appear when several exports were concatenated.
        data_rows = data_rows[1:]

    points: list[SurveyPoint] = []
    skipped = 0
    for row_number, row in enumerate(data_rows, start=1):
        values = [_parse_number(row[index]) if index < len(row) else None for index in mapping["xyz"]]
        if any(value is None for value in values):
            skipped += 1
            continue
        x, y, z = (float(value) for value in values)  # type: ignore[arg-type]
        if not all(math.isfinite(value) for value in (x, y, z)):
            skipped += 1
            continue
        label = ""
        label_index = mapping.get("label")
        if label_index is not None and label_index < len(row):
            label = row[label_index].strip()
        if not label:
            label = f"P{row_number:04d}"
        try:
            points.append(SurveyPoint(x, y, z, label))
        except ValueError:
            skipped += 1

    if len(points) < 3:
        raise ValueError(
            "Fewer than three valid X/Y/Z rows were found. "
            "Check that the file has easting, northing, and elevation columns."
        )

    unique, duplicates = _deduplicate(points)
    if len(unique) < 3:
        raise ValueError("Too many duplicate plan positions; at least three unique points are required.")
    if _collinear(unique):
        raise ValueError("All survey points fall on one line; a contour surface needs a 2D spread.")

    return SurveyDataset(
        tuple(unique),
        name=name or "Survey",
        source=source,
        skipped_rows=skipped,
        duplicate_points=duplicates,
        notes=_dataset_notes(unique),
    )


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("The survey file is not valid text.")


def _is_comment(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith(("#", "//", ";"))


def _sniff_delimiter(lines: Sequence[str]) -> str:
    sample = "\n".join(lines[:20])
    counts = {
        "\t": sample.count("\t"),
        ";": sample.count(";"),
        ",": sample.count(","),
        "|": sample.count("|"),
    }
    best = max(counts, key=counts.get)
    if counts[best] > 0:
        return best
    return "whitespace"


def _tokenize(lines: Sequence[str], delimiter: str) -> list[list[str]]:
    if delimiter == "whitespace":
        return [re.split(r"\s+", line.strip()) for line in lines]
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    return [[cell.strip().strip('"').strip("'") for cell in row] for row in reader if row]


def _normalise_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _header_role(value: str) -> str | None:
    key = _normalise_header(value)
    if not key:
        return None
    for role, aliases in _HEADER_ALIASES.items():
        if key in aliases:
            return role
    # Tolerate headers such as "Easting (m)" and "Elev_m".
    for role, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            if len(alias) >= 3 and key.startswith(alias):
                return role
    return None


def _looks_like_header(row: Sequence[str]) -> bool:
    roles = [_header_role(cell) for cell in row]
    named = sum(role is not None for role in roles)
    numeric = sum(_parse_number(cell) is not None for cell in row)
    if named >= 2:
        return True
    if named >= 1 and numeric == 0:
        return True
    # "Point, Easting, Northing, Elevation" has no numeric cells at all.
    return numeric == 0 and len(row) >= 3 and any(not cell.replace(".", "").replace("-", "").isdigit() for cell in row)


def _map_header(header: Sequence[str], data_rows: Sequence[Sequence[str]]) -> dict:
    roles = [_header_role(cell) for cell in header]
    xyz: list[int] = []
    for role in ("x", "y", "z"):
        try:
            xyz.append(roles.index(role))
        except ValueError:
            xyz.append(-1)
    if any(index < 0 for index in xyz):
        numeric_columns = _numeric_columns(data_rows)
        if len(numeric_columns) < 3:
            raise ValueError(
                "Could not identify easting, northing, and elevation columns in the header."
            )
        xyz = numeric_columns[:3]
    label = next(
        (index for index, role in enumerate(roles) if role == "label"),
        None,
    )
    if label is None:
        label = next(
            (index for index in range(len(header)) if index not in xyz and _normalise_header(header[index])),
            None,
        )
    return {"xyz": tuple(xyz), "label": label}


def _numeric_columns(rows: Sequence[Sequence[str]]) -> list[int]:
    if not rows:
        return []
    width = max(len(row) for row in rows)
    scores: list[tuple[float, int]] = []
    for index in range(width):
        samples = [row[index] for row in rows if index < len(row) and row[index].strip()]
        if not samples:
            continue
        numeric = sum(_parse_number(value) is not None for value in samples)
        scores.append((numeric / len(samples), index))
    ordered = [index for score, index in sorted(scores, reverse=True) if score >= 0.6]
    return sorted(ordered[: max(3, len(ordered))])


def _infer_columns(rows: Sequence[Sequence[str]]) -> dict:
    numeric = _numeric_columns(rows)
    if len(numeric) < 3:
        raise ValueError(
            "Could not find three numeric columns (easting, northing, elevation). "
            "Add a header row or use a comma-separated X,Y,Z file."
        )
    xyz = list(numeric[:3])
    label = next((index for index in range(len(rows[0])) if index not in numeric), None)
    # A very common headerless export is "point id, easting, northing, z".
    # When the first numeric column is a simple sequential station number and
    # at least four numeric columns exist, treat it as the label instead.
    if len(numeric) >= 4 and _is_sequential_id(rows, numeric[0]):
        label = numeric[0]
        xyz = list(numeric[1:4])
    return {"xyz": tuple(xyz), "label": label}


def _is_sequential_id(rows: Sequence[Sequence[str]], column: int) -> bool:
    values = []
    for row in rows:
        if column >= len(row):
            return False
        value = _parse_number(row[column])
        if value is None or abs(value - round(value)) > 1e-9:
            return False
        values.append(int(round(value)))
    if len(values) < 3:
        return False
    return all(current - previous == 1 for previous, current in zip(values, values[1:]))


def _parse_number(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip().strip('"').strip("'")
    if not cleaned:
        return None
    cleaned = _UNIT_SUFFIX.sub("", cleaned).strip()
    if _NUMBER.match(cleaned):
        try:
            return float(cleaned.replace(",", ""))
        except ValueError:
            return None
    # Accept values such as "E 1234.56" or "1234.56m".
    match = _LOOSE_NUMBER.search(cleaned)
    if match is None:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _deduplicate(points: Iterable[SurveyPoint]) -> tuple[list[SurveyPoint], int]:
    grouped: dict[tuple[float, float], list[SurveyPoint]] = {}
    for point in points:
        key = (round(point.x, 6), round(point.y, 6))
        grouped.setdefault(key, []).append(point)
    unique: list[SurveyPoint] = []
    duplicates = 0
    for group in grouped.values():
        if len(group) == 1:
            unique.append(group[0])
            continue
        duplicates += len(group) - 1
        mean_z = sum(point.z for point in group) / len(group)
        unique.append(
            SurveyPoint(group[0].x, group[0].y, mean_z, group[0].label)
        )
    unique.sort(key=lambda point: (point.y, point.x))
    return unique, duplicates


def _collinear(points: Sequence[SurveyPoint]) -> bool:
    if len(points) < 3:
        return True
    x0, y0 = points[0].x, points[0].y
    x1, y1 = points[1].x, points[1].y
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length == 0:
        return True
    for point in points[2:]:
        area = abs((point.x - x0) * dy - (point.y - y0) * dx) / length
        if area > 1e-6:
            return False
    return True


def _dataset_notes(points: Sequence[SurveyPoint]) -> tuple[str, ...]:
    notes: list[str] = []
    if len(points) > 1:
        ordered = sorted(points, key=lambda point: point.z)
        if ordered[-1].z - ordered[-2].z >= 60:
            notes.append("One point is an isolated high spike; check the elevation entry.")
        if ordered[1].z - ordered[0].z >= 60:
            notes.append("One point is an isolated low spike; check the elevation entry.")
    return tuple(notes)


def _read_workbook(path: Path) -> SurveyDataset:
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise ValueError(
            "Excel import needs the openpyxl package. "
            "Run: python -m pip install openpyxl"
        ) from error
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook.active
    rows: list[list[str]] = []
    for row in sheet.iter_rows(values_only=True):
        values = ["" if cell is None else str(cell) for cell in row]
        if any(value.strip() for value in values):
            rows.append(values)
    workbook.close()
    if len(rows) < 3:
        raise ValueError("The workbook must contain at least three data rows.")
    text = "\n".join(",".join(cell.replace(",", " ") for cell in row) for row in rows)
    return parse_survey_text(text, name=path.stem, source=str(path))
