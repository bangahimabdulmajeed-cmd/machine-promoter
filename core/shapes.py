"""Small vector primitives for quick plotter-ready designs."""

import math

from core.contour import CutPath

_GLYPHS: dict[str, tuple[tuple[tuple[int, int], ...], ...]] = {
    "A": (((0, 6), (0, 1), (2, 0), (4, 1), (4, 6)), ((0, 3), (4, 3))),
    "B": (((0, 6), (0, 0), (3, 0), (4, 1), (4, 2), (3, 3), (0, 3)), ((3, 3), (4, 4), (4, 5), (3, 6), (0, 6))),
    "C": (((4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6), (3, 6), (4, 5)),),
    "D": (((0, 6), (0, 0), (2, 0), (4, 2), (4, 4), (2, 6), (0, 6)),),
    "E": (((4, 0), (0, 0), (0, 6), (4, 6)), ((0, 3), (3, 3))),
    "F": (((0, 6), (0, 0), (4, 0)), ((0, 3), (3, 3))),
    "G": (((4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6), (4, 6), (4, 3), (2, 3)),),
    "H": (((0, 0), (0, 6)), ((4, 0), (4, 6)), ((0, 3), (4, 3))),
    "I": (((0, 0), (4, 0)), ((2, 0), (2, 6)), ((0, 6), (4, 6))),
    "J": (((0, 0), (4, 0), (4, 5), (3, 6), (1, 6), (0, 5)),),
    "K": (((0, 0), (0, 6)), ((4, 0), (0, 3), (4, 6))),
    "L": (((0, 0), (0, 6), (4, 6)),),
    "M": (((0, 6), (0, 0), (2, 3), (4, 0), (4, 6)),),
    "N": (((0, 6), (0, 0), (4, 6), (4, 0)),),
    "O": (((1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0)),),
    "P": (((0, 6), (0, 0), (3, 0), (4, 1), (4, 2), (3, 3), (0, 3)),),
    "Q": (((1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0)), ((2, 4), (4, 6))),
    "R": (((0, 6), (0, 0), (3, 0), (4, 1), (4, 2), (3, 3), (0, 3)), ((2, 3), (4, 6))),
    "S": (((4, 0), (1, 0), (0, 1), (0, 2), (1, 3), (3, 3), (4, 4), (4, 5), (3, 6), (0, 6)),),
    "T": (((0, 0), (4, 0)), ((2, 0), (2, 6))),
    "U": (((0, 0), (0, 5), (1, 6), (3, 6), (4, 5), (4, 0)),),
    "V": (((0, 0), (2, 6), (4, 0)),),
    "W": (((0, 0), (0, 6), (2, 4), (4, 6), (4, 0)),),
    "X": (((0, 0), (4, 6)), ((4, 0), (0, 6))),
    "Y": (((0, 0), (2, 3), (4, 0)), ((2, 3), (2, 6))),
    "Z": (((0, 0), (4, 0), (0, 6), (4, 6)),),
    "0": (((1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0)),),
    "1": (((1, 1), (2, 0), (2, 6)), ((0, 6), (4, 6))),
    "2": (((0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (0, 6), (4, 6)),),
    "3": (((0, 0), (4, 0), (2, 3), (4, 3), (4, 5), (3, 6), (0, 6)),),
    "4": (((0, 0), (0, 3), (4, 3)), ((3, 0), (3, 6))),
    "5": (((4, 0), (0, 0), (0, 3), (3, 3), (4, 4), (4, 5), (3, 6), (0, 6)),),
    "6": (((4, 0), (1, 0), (0, 1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)),),
    "7": (((0, 0), (4, 0), (1, 6)),),
    "8": (((1, 0), (3, 0), (4, 1), (4, 2), (3, 3), (1, 3), (0, 2), (0, 1), (1, 0)), ((1, 3), (0, 4), (0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3))),
    "9": (((4, 3), (1, 3), (0, 2), (0, 1), (1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (0, 6)),),
    "-": (((0, 3), (4, 3)),),
    ".": (((2, 6), (2, 6)),),
    "!": (((2, 0), (2, 4)), ((2, 6), (2, 6))),
    "?": (((0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (2, 4), (2, 5)), ((2, 6), (2, 6))),
    "/": (((0, 6), (4, 0)),),
    "\\": (((0, 0), (4, 6)),),
    ":": (((2, 1), (2, 2)), ((2, 4), (2, 5))),
    ";": (((2, 1), (2, 2)), ((2, 4), (1, 6))),
    ",": (((2, 5), (1, 6)),),
    "+": (((0, 3), (4, 3)), ((2, 1), (2, 5))),
    "=": (((0, 2), (4, 2)), ((0, 4), (4, 4))),
    "_": (((0, 6), (4, 6)),),
    "(": (((3, 0), (1, 2), (1, 4), (3, 6)),),
    ")": (((1, 0), (3, 2), (3, 4), (1, 6)),),
    "[": (((3, 0), (1, 0), (1, 6), (3, 6)),),
    "]": (((1, 0), (3, 0), (3, 6), (1, 6)),),
    "'": (((2, 0), (2, 2)),),
    '"': (((1, 0), (1, 2)), ((3, 0), (3, 2))),
    "#": (((1, 0), (1, 6)), ((3, 0), (3, 6)), ((0, 2), (4, 2)), ((0, 4), (4, 4))),
    "<": (((4, 1), (0, 3), (4, 5)),),
    ">": (((0, 1), (4, 3), (0, 5)),),
    "°": (((1, 0), (3, 0), (3, 2), (1, 2), (1, 0)),),
    "*": (((2, 0), (2, 4)), ((0, 1), (4, 3)), ((4, 1), (0, 3))),
}


def rectangle(width_mm: float, height_mm: float) -> list[CutPath]:
    _validate_dimensions(width_mm, height_mm)
    return [[
        (0.0, 0.0),
        (width_mm, 0.0),
        (width_mm, height_mm),
        (0.0, height_mm),
        (0.0, 0.0),
    ]]


def ellipse(width_mm: float, height_mm: float, segments: int = 72) -> list[CutPath]:
    _validate_dimensions(width_mm, height_mm)
    if segments < 12:
        raise ValueError("An ellipse requires at least 12 segments.")
    points = [
        (
            width_mm / 2 + width_mm / 2 * math.cos(2 * math.pi * index / segments),
            height_mm / 2 + height_mm / 2 * math.sin(2 * math.pi * index / segments),
        )
        for index in range(segments + 1)
    ]
    return [points]


def vector_text(text: str, height_mm: float) -> list[CutPath]:
    content = text.upper()
    if not content.strip():
        raise ValueError("Enter text before adding it.")
    if len(content) > 80:
        raise ValueError("Text is limited to 80 characters.")
    _validate_dimensions(height_mm, height_mm)
    scale = height_mm / 7
    paths: list[CutPath] = []
    cursor = 0.0
    for character in content:
        if character == " ":
            cursor += 3 * scale
            continue
        strokes = _GLYPHS.get(character, _GLYPHS["?"])
        for stroke in strokes:
            paths.append(
                [(cursor + x * scale, y * scale) for x, y in stroke]
            )
        cursor += 6 * scale
    return paths


def vector_text_width(text: str, height_mm: float) -> float:
    """Return the inked width of text drawn with :func:`vector_text`."""
    paths = vector_text(text, height_mm)
    return max((x for path in paths for x, _ in path), default=0.0)


def _validate_dimensions(width_mm: float, height_mm: float) -> None:
    if not math.isfinite(width_mm) or not math.isfinite(height_mm):
        raise ValueError("Shape dimensions must be finite numbers.")
    if width_mm <= 0 or height_mm <= 0 or width_mm > 5000 or height_mm > 5000:
        raise ValueError("Shape dimensions must be greater than zero and at most 5000 mm.")
