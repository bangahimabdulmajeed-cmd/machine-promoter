from collections.abc import Sequence

from core.contour import CutPath
from core.hpgl import HPGLBuilder


def paths_to_hpgl(
    paths_mm: Sequence[Sequence[tuple[float, float]]],
    builder: HPGLBuilder,
) -> str:
    builder.initialize()
    for points in paths_mm:
        builder.cut_path(points)
    builder.finalize()
    return builder.build()
