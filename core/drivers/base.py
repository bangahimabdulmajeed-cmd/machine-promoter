"""Capability declarations for protocol/transport adapters."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from core.contour import Point
from core.hpgl import HPGLBuilder


@dataclass(frozen=True)
class DriverProfile:
    id: str
    name: str
    transport: str
    protocol: str
    implemented: bool
    note: str


class DriverAdapter(Protocol):
    profile_id: str

    def connect(self) -> "DriverAdapter": ...

    def send_paths(
        self,
        paths_mm: Sequence[Sequence[Point]],
        builder: HPGLBuilder,
    ) -> None: ...

    def disconnect(self) -> None: ...


SUPPORTED_DRIVER_PROFILES = (
    DriverProfile(
        id="serial-hpgl",
        name="Generic HPGL over serial",
        transport="USB serial / COM / tty",
        protocol="HPGL",
        implemented=True,
        note="Generic serial transport; cutter dialect and coordinate units must be confirmed.",
    ),
    DriverProfile(
        id="serial-gpgl",
        name="GP-GL over serial",
        transport="USB serial / COM / tty",
        protocol="GP-GL",
        implemented=False,
        note="Adapter not implemented; add only with reliable public protocol documentation.",
    ),
    DriverProfile(
        id="os-printer",
        name="Installed operating-system printer driver",
        transport="Windows printer queue / macOS CUPS",
        protocol="Vendor-specific",
        implemented=False,
        note="Future adapter; uses a driver installed by the user and is not bundled by AMBY TRACES.",
    ),
)
