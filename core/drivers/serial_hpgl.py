from collections.abc import Sequence

from core.contour import Point
from core.converter import paths_to_hpgl
from core.drivers.base import DriverAdapter
from core.hpgl import HPGLBuilder
from core.serial_link import PlotterLink


class HPGLSerialAdapter:
    """Documented adapter boundary for a generic HPGL serial connection."""

    profile_id = "serial-hpgl"

    def __init__(self, port: str, baudrate: int = 9600):
        self.link = PlotterLink(port, baudrate=baudrate)

    def connect(self) -> "HPGLSerialAdapter":
        self.link.connect()
        return self

    def send_paths(
        self,
        paths_mm: Sequence[Sequence[Point]],
        builder: HPGLBuilder,
    ) -> None:
        self.link.send(paths_to_hpgl(paths_mm, builder))

    def disconnect(self) -> None:
        self.link.disconnect()


DRIVER_ADAPTERS: dict[str, type[DriverAdapter]] = {
    HPGLSerialAdapter.profile_id: HPGLSerialAdapter,
}


def create_driver_adapter(profile_id: str, port: str, baudrate: int) -> DriverAdapter:
    try:
        adapter = DRIVER_ADAPTERS[profile_id]
    except KeyError as error:
        raise ValueError(f"No adapter is available for {profile_id!r}.") from error
    return adapter(port, baudrate)
