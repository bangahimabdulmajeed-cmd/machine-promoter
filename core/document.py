"""Editable design-document objects and layers."""

from dataclasses import dataclass, field
import math
from uuid import uuid4

from core.contour import CutPath, Point

OPERATIONS = ("cut", "draw", "score")


@dataclass
class DesignLayer:
    name: str
    operation: str = "cut"
    visible: bool = True
    locked: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self) -> None:
        if self.operation not in OPERATIONS:
            raise ValueError(f"Unsupported layer operation: {self.operation}")


@dataclass
class DesignObject:
    name: str
    paths_mm: list[CutPath]
    x_mm: float
    y_mm: float
    layer_id: str
    scale: float = 1.0
    id: str = field(default_factory=lambda: uuid4().hex)

    @property
    def source_width_mm(self) -> float:
        xs = [x for path in self.paths_mm for x, _ in path]
        return max(xs) - min(xs) if xs else 0.0

    @property
    def source_height_mm(self) -> float:
        ys = [y for path in self.paths_mm for _, y in path]
        return max(ys) - min(ys) if ys else 0.0

    @property
    def width_mm(self) -> float:
        return self.source_width_mm * self.scale

    @property
    def height_mm(self) -> float:
        return self.source_height_mm * self.scale

    def positioned_paths(self) -> list[CutPath]:
        return [
            [(self.x_mm + x * self.scale, self.y_mm + y * self.scale) for x, y in path]
            for path in self.paths_mm
        ]

    def bounds(self) -> tuple[float, float, float, float]:
        return (
            self.x_mm,
            self.y_mm,
            self.x_mm + self.width_mm,
            self.y_mm + self.height_mm,
        )


class DesignDocument:
    def __init__(self) -> None:
        self.layers = [DesignLayer("Cut layer")]
        self.objects: list[DesignObject] = []

    def layer(self, layer_id: str) -> DesignLayer:
        for layer in self.layers:
            if layer.id == layer_id:
                return layer
        raise ValueError("The selected layer no longer exists.")

    def add_layer(self, name: str, operation: str = "cut") -> DesignLayer:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Layer name cannot be empty.")
        if any(layer.name.casefold() == clean_name.casefold() for layer in self.layers):
            raise ValueError(f"A layer named {clean_name!r} already exists.")
        layer = DesignLayer(clean_name, operation)
        self.layers.append(layer)
        return layer

    def add_object(
        self,
        name: str,
        paths_mm: list[CutPath],
        x_mm: float = 10.0,
        y_mm: float = 10.0,
        layer_id: str | None = None,
    ) -> DesignObject:
        if not any(path for path in paths_mm):
            raise ValueError("A design object must contain at least one path.")
        if not math.isfinite(x_mm) or not math.isfinite(y_mm):
            raise ValueError("Object position must be finite.")
        for path in paths_mm:
            for x, y in path:
                if not math.isfinite(x) or not math.isfinite(y):
                    raise ValueError("Object coordinates must be finite.")
        selected_layer = layer_id or self.layers[0].id
        if self.layer(selected_layer).locked:
            raise ValueError("Unlock the target layer before adding an object.")
        self.layer(selected_layer)
        obj = DesignObject(name, paths_mm, x_mm, y_mm, selected_layer)
        self.objects.append(obj)
        return obj

    def duplicate(self, object_id: str, offset_mm: float = 5.0) -> DesignObject:
        original = self.get_object(object_id)
        if self.layer(original.layer_id).locked:
            raise ValueError(f"Layer {self.layer(original.layer_id).name!r} is locked.")
        duplicate = DesignObject(
            name=f"{original.name} copy",
            paths_mm=[path.copy() for path in original.paths_mm],
            x_mm=original.x_mm + offset_mm,
            y_mm=original.y_mm + offset_mm,
            layer_id=original.layer_id,
            scale=original.scale,
        )
        self.objects.append(duplicate)
        return duplicate

    def get_object(self, object_id: str) -> DesignObject:
        for obj in self.objects:
            if obj.id == object_id:
                return obj
        raise ValueError("The selected design object no longer exists.")

    def delete_objects(self, object_ids: set[str]) -> None:
        self.objects = [
            obj
            for obj in self.objects
            if obj.id not in object_ids or self.layer(obj.layer_id).locked
        ]

    def visible_objects(self, operation: str | None = None) -> list[DesignObject]:
        visible_layers = {
            layer.id
            for layer in self.layers
            if layer.visible and (operation is None or layer.operation == operation)
        }
        return [obj for obj in self.objects if obj.layer_id in visible_layers]

    def move(self, object_ids: set[str], dx_mm: float, dy_mm: float) -> None:
        for obj in self.objects:
            if obj.id in object_ids:
                layer = self.layer(obj.layer_id)
                if not layer.locked:
                    obj.x_mm += dx_mm
                    obj.y_mm += dy_mm

    def resize_to_width(self, object_id: str, width_mm: float) -> None:
        if width_mm <= 0:
            raise ValueError("Object width must be greater than zero.")
        obj = self.get_object(object_id)
        if self.layer(obj.layer_id).locked:
            raise ValueError(f"Layer {self.layer(obj.layer_id).name!r} is locked.")
        if obj.source_width_mm <= 0:
            raise ValueError("Object must have non-zero width to resize.")
        obj.scale = width_mm / obj.source_width_mm

    def align_left(self, object_ids: set[str]) -> None:
        objects = self._unlocked_selected(object_ids)
        if len(objects) < 2:
            raise ValueError("Select at least two unlocked objects to align.")
        target_x = min(obj.x_mm for obj in objects)
        for obj in objects:
            obj.x_mm = target_x

    def _unlocked_selected(self, object_ids: set[str]) -> list[DesignObject]:
        selected = [obj for obj in self.objects if obj.id in object_ids]
        return [obj for obj in selected if not self.layer(obj.layer_id).locked]

    def all_positioned_paths(self, operation: str | None = None) -> list[CutPath]:
        return [
            path
            for obj in self.visible_objects(operation)
            for path in obj.positioned_paths()
        ]


def normalize_path(points: list[Point]) -> CutPath:
    if not points:
        return []
    min_x = min(x for x, _ in points)
    min_y = min(y for _, y in points)
    return [(x - min_x, y - min_y) for x, y in points]
