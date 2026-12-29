"""Versioned JSON project persistence for AMBY TRACES."""

import json
import math
from pathlib import Path

from core.contour import CutPath
from core.document import DesignDocument, DesignLayer

PROJECT_FORMAT = "amby-traces"
PROJECT_VERSION = 1


def save_project(
    document: DesignDocument,
    page_width_mm: float,
    page_height_mm: float,
    destination: str | Path,
) -> None:
    _validate_page(page_width_mm, page_height_mm)
    data = {
        "format": PROJECT_FORMAT,
        "version": PROJECT_VERSION,
        "page_mm": {"width": page_width_mm, "height": page_height_mm},
        "layers": [
            {
                "id": layer.id,
                "name": layer.name,
                "operation": layer.operation,
                "visible": layer.visible,
                "locked": layer.locked,
            }
            for layer in document.layers
        ],
        "objects": [
            {
                "id": obj.id,
                "name": obj.name,
                "layer_id": obj.layer_id,
                "x_mm": obj.x_mm,
                "y_mm": obj.y_mm,
                "scale": obj.scale,
                "paths_mm": obj.paths_mm,
            }
            for obj in document.objects
        ],
    }
    Path(destination).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def load_project(source: str | Path) -> tuple[DesignDocument, float, float]:
    try:
        data = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read AMBY project: {error}") from error
    if not isinstance(data, dict) or data.get("format") != PROJECT_FORMAT:
        raise ValueError("This file is not an AMBY TRACES project.")
    if data.get("version") != PROJECT_VERSION:
        raise ValueError(f"Unsupported AMBY project version: {data.get('version')!r}")

    page = data.get("page_mm")
    if not isinstance(page, dict):
        raise ValueError("Project work-area dimensions are missing.")
    width = _number(page.get("width"), "page width")
    height = _number(page.get("height"), "page height")
    _validate_page(width, height)

    raw_layers = data.get("layers")
    raw_objects = data.get("objects")
    if not isinstance(raw_layers, list) or not raw_layers:
        raise ValueError("Project must contain at least one layer.")
    if not isinstance(raw_objects, list):
        raise ValueError("Project objects must be a list.")

    document = DesignDocument()
    document.layers = []
    seen_layer_ids: set[str] = set()
    for row in raw_layers:
        if not isinstance(row, dict):
            raise ValueError("Project layer entry is invalid.")
        name = row.get("name")
        layer_id = row.get("id")
        operation = row.get("operation")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Project layer name is invalid.")
        if not isinstance(layer_id, str) or not layer_id or layer_id in seen_layer_ids:
            raise ValueError("Project layer identifier is invalid or duplicated.")
        if not isinstance(operation, str):
            raise ValueError("Project layer operation is invalid.")
        layer = DesignLayer(
            name=name,
            operation=operation,
            visible=_boolean(row.get("visible"), "layer visibility"),
            locked=_boolean(row.get("locked"), "layer lock"),
            id=layer_id,
        )
        document.layers.append(layer)
        seen_layer_ids.add(layer_id)

    seen_object_ids: set[str] = set()
    for row in raw_objects:
        if not isinstance(row, dict):
            raise ValueError("Project object entry is invalid.")
        object_id = row.get("id")
        name = row.get("name")
        layer_id = row.get("layer_id")
        if not isinstance(object_id, str) or not object_id or object_id in seen_object_ids:
            raise ValueError("Project object identifier is invalid or duplicated.")
        if not isinstance(name, str) or not name:
            raise ValueError("Project object name is invalid.")
        if not isinstance(layer_id, str) or layer_id not in seen_layer_ids:
            raise ValueError("Project object refers to a missing layer.")
        x = _number(row.get("x_mm"), "object x")
        y = _number(row.get("y_mm"), "object y")
        scale = _number(row.get("scale"), "object scale")
        if scale <= 0 or scale > 10000:
            raise ValueError("Project object scale is outside supported limits.")
        paths = _paths(row.get("paths_mm"))
        document.add_object(name, paths, x, y, layer_id)
        document.objects[-1].scale = scale
        document.objects[-1].id = object_id
        seen_object_ids.add(object_id)

    return document, width, height


def _paths(value: object) -> list[CutPath]:
    if not isinstance(value, list) or not value:
        raise ValueError("Project object paths are missing.")
    paths: list[CutPath] = []
    for raw_path in value:
        if not isinstance(raw_path, list) or not raw_path:
            raise ValueError("Project path must contain points.")
        path: CutPath = []
        for raw_point in raw_path:
            if not isinstance(raw_point, (list, tuple)) or len(raw_point) != 2:
                raise ValueError("Project path point must have two coordinates.")
            path.append(
                (
                    _number(raw_point[0], "point x"),
                    _number(raw_point[1], "point y"),
                )
            )
        paths.append(path)
    return paths


def _number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Project {label} must be a number.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"Project {label} must be finite.")
    return number


def _boolean(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"Project {label} must be true or false.")
    return value


def _validate_page(width: float, height: float) -> None:
    if not 20 <= width <= 5000 or not 20 <= height <= 5000:
        raise ValueError("Work-area dimensions must be between 20 and 5000 mm.")
