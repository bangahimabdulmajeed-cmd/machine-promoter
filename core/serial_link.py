import time

import serial


class PlotterLink:
    def __init__(self, port: str, baudrate: int = 9600, timeout: float = 2):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.ser: serial.Serial | None = None

    def connect(self) -> "PlotterLink":
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            timeout=self.timeout,
            write_timeout=self.timeout,
        )
        time.sleep(0.5)
        return self

    def send(self, hpgl_string: str) -> None:
        if self.ser is None or not self.ser.is_open:
            raise RuntimeError("Plotter not connected.")
        self.ser.write(hpgl_string.encode("ascii"))
        self.ser.flush()

    def disconnect(self) -> None:
        if self.ser is not None and self.ser.is_open:
            self.ser.close()
        self.ser = None
