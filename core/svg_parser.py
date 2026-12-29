import re
import xml.etree.ElementTree as ET
from pathlib import Path

from svgpathtools import svg2paths

from core.contour import CutPath

_LENGTH_PATTERN = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-zA-Z]*)\s*$")
_MM_PER_UNIT = {
    "": 25.4 / 96.0,
    "px": 25.4 / 96.0,
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "pt": 25.4 / 72.0,
    "pc": 25.4 / 6.0,
}


def _length_mm(value: str) -> float:
    match = _LENGTH_PATTERN.match(value)
    if match is None:
        raise ValueError(f"Unsupported SVG dimension: {value!r}")
    number, unit = match.groups()
    if unit.lower() not in _MM_PER_UNIT:
        raise ValueError(f"Unsupported SVG unit: {unit!r}")
    return float(number) * _MM_PER_UNIT[unit.lower()]


def extract_paths(svg_file: str | Path, samples_per_path: int = 200) -> list[CutPath]:
    """Flatten SVG paths into millimeter coordinates.

    Supports path elements in the root viewBox. Nested SVG transforms and
    non-path shapes are intentionally not interpreted in this first version.
    """
    if samples_per_path < 2:
        raise ValueError("At least two samples per path are required.")
    source = Path(svg_file)
    root = ET.parse(source).getroot()
    view_box_text = root.attrib.get("viewBox")
    if view_box_text:
        view_box = [float(value) for value in re.split(r"[\s,]+", view_box_text.strip())]
        if len(view_box) != 4 or view_box[2] <= 0 or view_box[3] <= 0:
            raise ValueError("SVG viewBox must contain four valid values.")
        origin_x, origin_y, view_width, view_height = view_box
    else:
        origin_x = origin_y = 0.0
        view_width = view_height = 0.0

    width = root.attrib.get("width")
    height = root.attrib.get("height")
    if width and height:
        width_mm, height_mm = _length_mm(width), _length_mm(height)
        if view_width == 0:
            view_width, view_height = width_mm / (25.4 / 96), height_mm / (25.4 / 96)
    elif view_width > 0 and view_height > 0:
        width_mm = view_width * 25.4 / 96
        height_mm = view_height * 25.4 / 96
    else:
        raise ValueError("SVG must specify both physical dimensions or a viewBox.")

    if width_mm <= 0 or height_mm <= 0:
        raise ValueError("SVG physical dimensions must be greater than zero.")
    scale_x = width_mm / view_width
    scale_y = height_mm / view_height
    paths, _ = svg2paths(str(source))
    result: list[CutPath] = []
    for path in paths:
        if path.length() == 0:
            continue
        points: CutPath = []
        for index in range(samples_per_path + 1):
            point = path.point(index / samples_per_path)
            points.append(
                ((point.real - origin_x) * scale_x, (point.imag - origin_y) * scale_y)
            )
        result.append(points)
    if not result:
        raise ValueError("The SVG contains no drawable path elements.")
    return result
