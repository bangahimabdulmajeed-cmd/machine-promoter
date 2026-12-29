"""Deterministic synthetic survey terrain for testing and demonstration.

The landscape is a plausible rolling site with two hills, a connecting ridge,
and a shallow stream valley.  Sampling is irregular, like a real total-station
or drone survey, so surface interpolation has to do real work.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from core.survey import SurveyDataset, SurveyPoint

SAMPLE_WIDTH_M = 800.0
SAMPLE_HEIGHT_M = 600.0


def sample_elevation(x: float, y: float) -> float:
    """Return the synthetic ground elevation at easting *x*, northing *y*."""
    hill_west = 96.0 * math.exp(
        -0.5 * (((x - 258.0) / 168.0) ** 2 + ((y - 392.0) / 150.0) ** 2)
    )
    hill_east = 62.0 * math.exp(
        -0.5 * (((x - 618.0) / 132.0) ** 2 + ((y - 248.0) / 118.0) ** 2)
    )
    ridge = 34.0 * math.exp(
        -0.5 * (((y - (0.48 * x + 120.0)) / 78.0) ** 2 + ((x - 430.0) / 260.0) ** 2)
    )
    stream = -27.0 * math.exp(
        -0.5 * ((y - (292.0 + 46.0 * math.sin(x / 128.0))) / 42.0) ** 2
    )
    undulation = (
        2.4 * math.sin(x / 31.0) * math.cos(y / 27.0)
        + 1.3 * math.sin((x + y) / 19.0)
        + 0.8 * math.cos((x - 2.0 * y) / 41.0)
    )
    regional = -0.018 * y + 0.004 * x
    return 58.0 + hill_west + hill_east + ridge + stream + undulation + regional


def generate_sample_dataset(seed: int = 20261201) -> SurveyDataset:
    """Create an irregular survey set over the synthetic landscape."""
    rng = random.Random(seed)
    points: list[SurveyPoint] = []
    seen: set[tuple[float, float]] = set()

    def add(x: float, y: float) -> None:
        if not (0.0 <= x <= SAMPLE_WIDTH_M and 0.0 <= y <= SAMPLE_HEIGHT_M):
            return
        key = (round(x, 2), round(y, 2))
        if key in seen:
            return
        seen.add(key)
        points.append(
            SurveyPoint(
                round(x, 2),
                round(y, 2),
                round(sample_elevation(x, y), 2),
                f"SP-{len(points) + 1:04d}",
            )
        )

    # Jittered survey grid (~40 m spacing).
    step = 40.0
    rows = int(SAMPLE_HEIGHT_M / step)
    columns = int(SAMPLE_WIDTH_M / step)
    for row in range(rows + 1):
        for column in range(columns + 1):
            x = column * step + rng.uniform(-10.0, 10.0)
            y = row * step + rng.uniform(-10.0, 10.0)
            add(x, y)

    # Additional random shots and boundary control points.
    for _ in range(150):
        add(rng.uniform(0, SAMPLE_WIDTH_M), rng.uniform(0, SAMPLE_HEIGHT_M))
    for x in range(0, int(SAMPLE_WIDTH_M) + 1, 50):
        add(float(x), 0.0)
        add(float(x), SAMPLE_HEIGHT_M)
    for y in range(0, int(SAMPLE_HEIGHT_M) + 1, 50):
        add(0.0, float(y))
        add(SAMPLE_WIDTH_M, float(y))

    # Dense shots near the main summit, as a surveyor would take.
    for _ in range(28):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        radius = rng.uniform(0.0, 55.0)
        add(258.0 + radius * math.cos(angle), 392.0 + radius * math.sin(angle))

    points.sort(key=lambda point: (point.y, point.x))
    labelled = [
        SurveyPoint(point.x, point.y, point.z, f"SP-{index:04d}")
        for index, point in enumerate(points, start=1)
    ]

    return SurveyDataset(tuple(labelled), name="Amby sample terrain", source="generated")


def write_sample_csv(path: str | Path) -> Path:
    """Write the sample dataset as a header CSV and return the path."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    dataset = generate_sample_dataset()
    lines = ["Point,Easting,Northing,Elevation"]
    lines.extend(
        f"{point.label},{point.x:.2f},{point.y:.2f},{point.z:.2f}"
        for point in dataset.points
    )
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return destination


def write_sample_grid_csv(path: str | Path, spacing: float = 40.0) -> Path:
    """Write a simple regular-grid variant, useful for interoperability tests."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    lines = ["Easting,Northing,Elevation"]
    y = 0.0
    while y <= SAMPLE_HEIGHT_M + 1e-9:
        x = 0.0
        while x <= SAMPLE_WIDTH_M + 1e-9:
            lines.append(f"{x:.2f},{y:.2f},{sample_elevation(x, y):.2f}")
            x += spacing
        y += spacing
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return destination


if __name__ == "__main__":
    target = write_sample_csv(Path(__file__).resolve().parent.parent / "sample_data" / "amby_survey.csv")
    print(f"Wrote {target}")
