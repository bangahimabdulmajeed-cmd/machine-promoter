class HPGLBuilder:
    def __init__(self, scale: float = 40.0, speed: int = 10, force: int = 10):
        if scale <= 0:
            raise ValueError("Scale must be greater than zero.")
        if not 1 <= speed <= 20 or not 1 <= force <= 20:
            raise ValueError("Speed and force must be between 1 and 20.")
        self.scale = scale
        self.speed = speed
        self.force = force
        self.commands: list[str] = []

    def initialize(self) -> "HPGLBuilder":
        self.commands.extend(
            ["PA;", "SP1;", f"VS{self.speed};", f"FS{self.force};"]
        )
        return self

    def move_to(self, x_mm: float, y_mm: float) -> "HPGLBuilder":
        self.commands.append(f"PU{round(x_mm * self.scale)},{round(y_mm * self.scale)};")
        return self

    def line_to(self, x_mm: float, y_mm: float) -> "HPGLBuilder":
        self.commands.append(f"PD{round(x_mm * self.scale)},{round(y_mm * self.scale)};")
        return self

    def cut_path(self, points_mm: list[tuple[float, float]]) -> "HPGLBuilder":
        if not points_mm:
            return self
        self.move_to(*points_mm[0])
        for point in points_mm[1:]:
            self.line_to(*point)
        self.commands.append("PU;")
        return self

    def finalize(self) -> "HPGLBuilder":
        self.commands.extend(["PU;", "SP0;"])
        return self

    def build(self) -> str:
        return "".join(self.commands)
