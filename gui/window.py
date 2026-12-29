import tkinter as tk
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from serial import SerialException
from serial.tools import list_ports

from core.contour import write_registration_sheet
from core.cut_job import CutJobOptions, PreparedCutJob, prepare_cut_job
from core.drivers import DriverAdapter, SUPPORTED_DRIVER_PROFILES, create_driver_adapter
from core.document import DesignDocument, DesignLayer, DesignObject, OPERATIONS
from core.design_export import write_design_svg
from core.hpgl import HPGLBuilder
from core.project_file import load_project, save_project
from core.shapes import ellipse, rectangle, vector_text
from core.svg_parser import extract_paths


class AmbyTracesApp:
    COLORS = {
        "background": "#11151b",
        "panel": "#1b222c",
        "panel_alt": "#222c38",
        "line": "#354252",
        "text": "#e9eef5",
        "muted": "#9baabd",
        "accent": "#55d6be",
        "accent_dark": "#173b39",
        "danger": "#ff786e",
        "paper": "#f8fafc",
        "ink": "#18212b",
        "grid": "#dfe5eb",
    }

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AMBY TRACES | Design & Cut")
        self.root.geometry("1280x700")
        self.root.minsize(1000, 620)
        self.root.configure(bg=self.COLORS["background"])

        self.plotter: DriverAdapter | None = None
        self.source_file: Path | None = None
        self._contour_studio = None
        self.document = DesignDocument()
        self.selected_object_ids: set[str] = set()
        self._refreshing_objects = False
        self.layer_ids_by_name: dict[str, str] = {}
        self.operation_var = tk.StringVar(value="All visible")
        self.layer_operation_var = tk.StringVar(value="cut")
        self.page_width_var = tk.StringVar(value="300")
        self.page_height_var = tk.StringVar(value="200")
        self.art_width_var = tk.StringVar(value="0")
        self.art_height_var = tk.StringVar(value="0")
        self.port_var = tk.StringVar(value="COM3")
        self.driver_var = tk.StringVar(value="Generic HPGL over serial")
        self.baud_var = tk.StringVar(value="9600")
        self.units_var = tk.StringVar(value="40")
        self.speed_var = tk.StringVar(value="10")
        self.force_var = tk.StringVar(value="10")
        self.origin_var = tk.StringVar(value="top-left")
        self.rotation_var = tk.StringVar(value="0")
        self.mirror_var = tk.StringVar(value="None")
        self.copies_x_var = tk.StringVar(value="1")
        self.copies_y_var = tk.StringVar(value="1")
        self.spacing_x_var = tk.StringVar(value="5")
        self.spacing_y_var = tk.StringVar(value="5")
        self.job_position_x_var = tk.StringVar(value="10")
        self.job_position_y_var = tk.StringVar(value="10")
        self.overcut_var = tk.StringVar(value="0")
        self.optimize_var = tk.BooleanVar(value=True)
        self.interior_first_var = tk.BooleanVar(value=True)
        self.zoom = 1.0
        self.drag_origin: tuple[float, float] | None = None
        self.base_scale = 1.0
        self.page_origin = (0.0, 0.0)

        self._configure_style()
        self._build_layout()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Delete>", lambda _event: self.delete_selected())
        self.root.bind("<Control-d>", lambda _event: self.duplicate_selected())
        self.root.bind("<Control-o>", lambda _event: self.load_svg())
        self.root.bind("<Control-s>", lambda _event: self.save_project_file())

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            ".",
            background=self.COLORS["panel"],
            foreground=self.COLORS["text"],
            fieldbackground=self.COLORS["panel_alt"],
            bordercolor=self.COLORS["line"],
            lightcolor=self.COLORS["line"],
            darkcolor=self.COLORS["line"],
            font=("Segoe UI", 9),
        )
        style.configure("TFrame", background=self.COLORS["background"])
        style.configure("Panel.TFrame", background=self.COLORS["panel"])
        style.configure("PanelInner.TFrame", background=self.COLORS["panel_alt"])
        style.configure(
            "TLabel",
            background=self.COLORS["panel"],
            foreground=self.COLORS["text"],
        )
        style.configure(
            "Muted.TLabel",
            background=self.COLORS["panel"],
            foreground=self.COLORS["muted"],
        )
        style.configure(
            "Title.TLabel",
            background=self.COLORS["background"],
            foreground=self.COLORS["text"],
            font=("Segoe UI Semibold", 18),
        )
        style.configure(
            "Section.TLabel",
            background=self.COLORS["panel"],
            foreground=self.COLORS["accent"],
            font=("Segoe UI Semibold", 10),
        )
        style.configure(
            "TButton",
            padding=(10, 7),
            background=self.COLORS["panel_alt"],
            foreground=self.COLORS["text"],
        )
        style.map(
            "TButton",
            background=[("active", self.COLORS["line"])],
            foreground=[("disabled", self.COLORS["muted"])],
        )
        style.configure(
            "Accent.TButton",
            background=self.COLORS["accent"],
            foreground="#10201e",
            font=("Segoe UI Semibold", 10),
        )
        style.map("Accent.TButton", background=[("active", "#79e5d0")])
        style.configure("TEntry", padding=5, insertcolor=self.COLORS["text"])
        style.configure("TCombobox", padding=5)

    def _build_layout(self) -> None:
        shell = ttk.Frame(self.root)
        shell.pack(fill="both", expand=True)
        shell.rowconfigure(1, weight=1)
        shell.columnconfigure(0, weight=1)

        header = ttk.Frame(shell, padding=(18, 12))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="AMBY", style="Title.TLabel").grid(row=0, column=0)
        ttk.Label(
            header,
            text="TRACES",
            style="Title.TLabel",
            foreground=self.COLORS["accent"],
        ).grid(row=0, column=1, sticky="w", padx=(5, 0))
        self.file_label = ttk.Label(header, text="No design loaded", style="Muted.TLabel")
        self.file_label.grid(row=0, column=2, padx=14)
        ttk.Button(header, text="Open SVG", command=self.load_svg, style="Accent.TButton").grid(
            row=0, column=3, padx=(4, 0)
        )
        ttk.Button(header, text="Save project", command=self.save_project_file).grid(
            row=0, column=4, padx=(8, 0)
        )
        ttk.Button(header, text="Export SVG", command=self.export_design_svg).grid(
            row=0, column=5, padx=(8, 0)
        )
        ttk.Button(header, text="Export registration sheet", command=self.export_registration).grid(
            row=0, column=6, padx=(8, 0)
        )
        ttk.Button(
            header,
            text="Contour studio",
            command=self.open_contour_studio,
            style="Accent.TButton",
        ).grid(row=0, column=7, padx=(8, 0))

        body = ttk.Frame(shell, padding=(12, 0, 12, 8))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=0)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=0)
        body.rowconfigure(0, weight=1)

        self._build_design_panel(body)
        self._build_canvas_panel(body)
        self._build_cut_panel(body)

        footer = ttk.Frame(shell, style="Panel.TFrame", padding=(14, 8))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.status = ttk.Label(
            footer,
            text="Ready — open an SVG to start a design.",
            style="Muted.TLabel",
        )
        self.status.grid(row=0, column=0, sticky="w")
        ttk.Label(
            footer,
            text="Manual alignment  •  KH-720 command dialect unverified",
            style="Muted.TLabel",
        ).grid(row=0, column=1, sticky="e")

    def _panel(self, parent: ttk.Frame, column: int, title: str, width: int) -> ttk.Frame:
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=12, width=width)
        panel.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0))
        panel.grid_propagate(False)
        ttk.Label(panel, text=title.upper(), style="Section.TLabel").pack(
            anchor="w", pady=(1, 12)
        )
        return panel

    def _build_design_panel(self, parent: ttk.Frame) -> None:
        panel = self._panel(parent, 0, "Design", 228)
        page = ttk.Frame(panel, style="Panel.TFrame")
        page.pack(fill="x")
        ttk.Label(page, text="WORK AREA", style="Muted.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 6)
        )
        ttk.Label(page, text="Width").grid(row=1, column=0, sticky="w")
        self.page_width_entry = ttk.Entry(page, width=8, textvariable=self.page_width_var)
        self.page_width_entry.grid(row=1, column=1, padx=(4, 3))
        ttk.Label(page, text="mm", style="Muted.TLabel").grid(row=1, column=2, sticky="w")
        ttk.Label(page, text="Height").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.page_height_entry = ttk.Entry(page, width=8, textvariable=self.page_height_var)
        self.page_height_entry.grid(row=2, column=1, padx=(4, 3), pady=(6, 0))
        ttk.Label(page, text="mm", style="Muted.TLabel").grid(row=2, column=2, sticky="w", pady=(6, 0))
        ttk.Button(page, text="Apply", command=self.apply_page_size).grid(
            row=3, column=0, columnspan=3, sticky="ew", pady=(8, 12)
        )

        ttk.Separator(panel).pack(fill="x", pady=6)
        ttk.Label(panel, text="OBJECT", style="Muted.TLabel").pack(anchor="w", pady=(8, 6))
        self.object_label = ttk.Label(panel, text="No object selected", wraplength=190)
        self.object_label.pack(anchor="w")
        self.object_list = tk.Listbox(
            panel,
            height=5,
            selectmode=tk.EXTENDED,
            exportselection=False,
            bg=self.COLORS["panel_alt"],
            fg=self.COLORS["text"],
            selectbackground=self.COLORS["accent_dark"],
            selectforeground=self.COLORS["text"],
            highlightthickness=1,
            highlightbackground=self.COLORS["line"],
            relief="flat",
        )
        self.object_list.pack(fill="x", pady=(4, 5))
        self.object_list.bind("<<ListboxSelect>>", self.object_list_selected)
        ttk.Label(panel, text="Artwork width (mm)").pack(anchor="w", pady=(12, 4))
        resize_row = ttk.Frame(panel, style="Panel.TFrame")
        resize_row.pack(fill="x")
        self.art_width_entry = ttk.Entry(resize_row, textvariable=self.art_width_var, width=12)
        self.art_width_entry.pack(side="left")
        ttk.Button(resize_row, text="Set", command=self.apply_art_width).pack(
            side="left", padx=(6, 0)
        )
        ttk.Label(panel, text="Artwork height (mm)").pack(anchor="w", pady=(8, 4))
        height_row = ttk.Frame(panel, style="Panel.TFrame")
        height_row.pack(fill="x")
        self.art_height_entry = ttk.Entry(height_row, textvariable=self.art_height_var, width=12)
        self.art_height_entry.pack(side="left")
        ttk.Button(height_row, text="Set", command=self.apply_art_height).pack(
            side="left", padx=(6, 0)
        )
        self.art_size_label = ttk.Label(panel, text="—", style="Muted.TLabel")
        self.art_size_label.pack(anchor="w", pady=(5, 0))
        ttk.Label(
            panel,
            text="Drag objects on the page. Shape dimensions and position are measured in mm.",
            style="Muted.TLabel",
            wraplength=190,
            justify="left",
        ).pack(anchor="w", pady=(12, 0))

        ttk.Separator(panel).pack(fill="x", pady=(10, 6))
        ttk.Label(panel, text="QUICK OBJECTS", style="Muted.TLabel").pack(anchor="w", pady=(2, 6))
        object_actions = ttk.Frame(panel, style="Panel.TFrame")
        object_actions.pack(fill="x")
        ttk.Button(object_actions, text="Text", command=self.add_text).grid(
            row=0, column=0, sticky="ew", padx=(0, 3), pady=2
        )
        ttk.Button(object_actions, text="Rectangle", command=self.add_rectangle).grid(
            row=0, column=1, sticky="ew", padx=(3, 0), pady=2
        )
        ttk.Button(object_actions, text="Ellipse", command=self.add_ellipse).grid(
            row=1, column=0, sticky="ew", padx=(0, 3), pady=2
        )
        ttk.Button(object_actions, text="Duplicate", command=self.duplicate_selected).grid(
            row=1, column=1, sticky="ew", padx=(3, 0), pady=2
        )
        ttk.Button(object_actions, text="Delete", command=self.delete_selected).grid(
            row=2, column=0, sticky="ew", padx=(0, 3), pady=2
        )
        ttk.Button(object_actions, text="Align left", command=self.align_selected_left).grid(
            row=2, column=1, sticky="ew", padx=(3, 0), pady=2
        )
        object_actions.columnconfigure(0, weight=1)
        object_actions.columnconfigure(1, weight=1)

        ttk.Separator(panel).pack(fill="x", pady=(10, 6))
        layer_header = ttk.Frame(panel, style="Panel.TFrame")
        layer_header.pack(fill="x")
        ttk.Label(layer_header, text="LAYERS", style="Muted.TLabel").pack(side="left")
        ttk.Button(layer_header, text="Add", command=self.add_layer).pack(side="right")
        self.layer_tree = ttk.Treeview(
            panel,
            columns=("operation", "visibility", "lock"),
            show="tree headings",
            height=3,
            selectmode="browse",
        )
        self.layer_tree.heading("#0", text="Layer")
        self.layer_tree.heading("operation", text="Mode")
        self.layer_tree.heading("visibility", text="View")
        self.layer_tree.heading("lock", text="Lock")
        self.layer_tree.column("#0", width=90, stretch=True)
        self.layer_tree.column("operation", width=48, stretch=False, anchor="center")
        self.layer_tree.column("visibility", width=35, stretch=False, anchor="center")
        self.layer_tree.column("lock", width=35, stretch=False, anchor="center")
        self.layer_tree.pack(fill="x", pady=(5, 4))
        self.layer_tree.bind("<<TreeviewSelect>>", self.layer_selected)
        layer_controls = ttk.Frame(panel, style="Panel.TFrame")
        layer_controls.pack(fill="x")
        ttk.Combobox(
            layer_controls,
            textvariable=self.layer_operation_var,
            values=OPERATIONS,
            state="readonly",
            width=7,
        ).pack(side="left")
        ttk.Button(layer_controls, text="Set mode", command=self.set_layer_operation).pack(
            side="left", padx=(4, 0)
        )
        ttk.Button(layer_controls, text="Show/Hide", command=self.toggle_layer_visibility).pack(
            side="right"
        )
        ttk.Button(layer_controls, text="Lock", command=self.toggle_layer_lock).pack(
            side="right", padx=(0, 4)
        )
        ttk.Button(panel, text="Move selection to layer", command=self.assign_selected_to_layer).pack(
            fill="x", pady=(5, 0)
        )
        self.refresh_layers()

    def _build_canvas_panel(self, parent: ttk.Frame) -> None:
        center = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        center.grid(row=0, column=1, sticky="nsew")
        center.rowconfigure(1, weight=1)
        center.columnconfigure(0, weight=1)
        toolbar = ttk.Frame(center, style="Panel.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(toolbar, text="DESIGN CANVAS", style="Section.TLabel").pack(
            side="left", padx=8
        )
        ttk.Button(toolbar, text="Fit", command=self.fit_page).pack(side="right", padx=3)
        ttk.Button(toolbar, text="−", width=3, command=lambda: self.adjust_zoom(0.8)).pack(
            side="right", padx=3
        )
        ttk.Button(toolbar, text="+", width=3, command=lambda: self.adjust_zoom(1.25)).pack(
            side="right", padx=3
        )
        self.zoom_label = ttk.Label(toolbar, text="100%", style="Muted.TLabel")
        self.zoom_label.pack(side="right", padx=6)
        self.canvas = tk.Canvas(
            center,
            background=self.COLORS["background"],
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda _event: self.redraw())
        self.canvas.bind("<ButtonPress-1>", self.canvas_press)
        self.canvas.bind("<B1-Motion>", self.canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.canvas_release)
        self.canvas.bind("<MouseWheel>", self.canvas_wheel)

    def _build_cut_panel(self, parent: ttk.Frame) -> None:
        panel = self._panel(parent, 2, "Cut setup", 250)
        self.cut_button = ttk.Button(
            panel,
            text="JOB SETUP & PREVIEW",
            command=self.open_job_setup,
            style="Accent.TButton",
        )
        self.cut_button.pack(fill="x", pady=(0, 10))
        ttk.Label(panel, text="CONNECTION", style="Muted.TLabel").pack(anchor="w")
        connect_row = ttk.Frame(panel, style="Panel.TFrame")
        connect_row.pack(fill="x", pady=(5, 4))
        ttk.Label(connect_row, text="Port").pack(side="left")
        self.port_combo = ttk.Combobox(
            connect_row,
            textvariable=self.port_var,
            values=(),
            width=10,
        )
        self.port_combo.pack(side="right", padx=(5, 0))
        baud_row = ttk.Frame(panel, style="Panel.TFrame")
        baud_row.pack(fill="x")
        ttk.Label(baud_row, text="Baud").pack(side="left")
        ttk.Combobox(
            baud_row,
            textvariable=self.baud_var,
            values=("9600", "19200", "38400", "57600", "115200"),
            width=10,
            state="readonly",
        ).pack(side="right")
        self.connect_button = ttk.Button(panel, text="Connect", command=self.connect)
        self.connect_button.pack(fill="x", pady=(8, 12))
        ttk.Button(panel, text="Refresh ports", command=self.refresh_ports).pack(
            fill="x", pady=(0, 8)
        )
        driver_names = [profile.name for profile in SUPPORTED_DRIVER_PROFILES]
        ttk.Label(panel, text="Driver adapter").pack(anchor="w", pady=(0, 4))
        ttk.Combobox(
            panel,
            textvariable=self.driver_var,
            values=driver_names,
            state="readonly",
        ).pack(fill="x", pady=(0, 8))
        self.driver_note = ttk.Label(
            panel,
            text="",
            style="Muted.TLabel",
            wraplength=215,
            justify="left",
        )
        self.driver_note.pack(anchor="w", pady=(0, 8))
        self._update_driver_note()
        self.driver_var.trace_add("write", lambda *_args: self._update_driver_note())
        self.refresh_ports()

        ttk.Separator(panel).pack(fill="x", pady=4)
        ttk.Label(panel, text="PLOTTER PARAMETERS", style="Muted.TLabel").pack(
            anchor="w", pady=(8, 6)
        )
        self._setting_entry(panel, "Units per mm", self.units_var)
        self._setting_entry(panel, "Speed (HPGL)", self.speed_var)
        self._setting_entry(panel, "Force (HPGL)", self.force_var)
        ttk.Label(
            panel,
            text="HPGL serial settings are machine-dependent. KH-720 command dialect is unverified.",
            style="Muted.TLabel",
            wraplength=215,
            justify="left",
        ).pack(anchor="w", pady=(5, 10))
        ttk.Separator(panel).pack(fill="x", pady=4)
        ttk.Button(panel, text="Send 10 mm test square", command=self.send_test_square).pack(
            fill="x", pady=(9, 6)
        )
        self.operation_filter = ttk.Combobox(
            panel,
            textvariable=self.operation_var,
            values=("All visible", "Cut", "Draw", "Score"),
            state="readonly",
        )
        self.operation_filter.pack(fill="x", pady=(2, 6))
        self.connection_status = ttk.Label(panel, text="Not connected", style="Muted.TLabel")
        self.connection_status.pack(anchor="w", pady=(4, 0))

    @staticmethod
    def _setting_entry(parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        row = ttk.Frame(parent, style="Panel.TFrame")
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label).pack(side="left")
        ttk.Entry(row, textvariable=variable, width=9).pack(side="right")

    def page_dimensions(self) -> tuple[float, float]:
        try:
            width = float(self.page_width_var.get())
            height = float(self.page_height_var.get())
        except ValueError as error:
            raise ValueError("Work-area dimensions must be numbers.") from error
        if not 20 <= width <= 5000 or not 20 <= height <= 5000:
            raise ValueError("Work-area dimensions must be between 20 and 5000 mm.")
        return width, height

    def apply_page_size(self) -> None:
        try:
            self.page_dimensions()
        except ValueError as error:
            messagebox.showerror("Work area", str(error))
            return
        self.redraw()
        self.status.config(text="Work-area size updated.")

    def load_svg(self) -> None:
        filename = filedialog.askopenfilename(
            filetypes=[
                ("SVG and AMBY project", "*.svg *.amby"),
                ("SVG files", "*.svg"),
                ("AMBY project", "*.amby"),
            ]
        )
        if not filename:
            return
        if Path(filename).suffix.casefold() == ".amby":
            self.open_project_file(filename)
            return
        try:
            paths = extract_paths(filename)
        except (OSError, ValueError, ET.ParseError) as error:
            messagebox.showerror("SVG error", str(error))
            return

        target_layer = next(
            (layer for layer in self.document.layers if not layer.locked),
            None,
        )
        if target_layer is None:
            messagebox.showwarning("Import SVG", "Unlock a layer before importing artwork.")
            return
        self.selected_object_ids.clear()
        imported = 0
        for index, path in enumerate(paths, start=1):
            xs = [x for x, _ in path]
            ys = [y for _, y in path]
            if max(xs) - min(xs) <= 0 or max(ys) - min(ys) <= 0:
                continue
            obj = self.document.add_object(
                f"{Path(filename).stem} {index}",
                [[(x - min(xs), y - min(ys)) for x, y in path]],
                x_mm=10.0,
                y_mm=10.0,
                layer_id=target_layer.id,
            )
            self.selected_object_ids.add(obj.id)
            imported += 1
        if not imported:
            messagebox.showerror("SVG error", "No paths with non-zero width and height were found.")
            return
        self.source_file = Path(filename)
        self.file_label.config(text=self.source_file.name)
        self.refresh_objects()
        self.refresh_layers()
        self.update_selected_object_fields()
        self.fit_page()
        self.status.config(text=f"Imported {imported} editable path objects from {self.source_file.name}.")

    def open_project_file(self, filename: str) -> None:
        try:
            document, width, height = load_project(filename)
        except ValueError as error:
            messagebox.showerror("Open AMBY project", str(error))
            return
        self.document = document
        self.page_width_var.set(f"{width:g}")
        self.page_height_var.set(f"{height:g}")
        self.selected_object_ids = {obj.id for obj in document.objects}
        self.source_file = Path(filename)
        self.file_label.config(text=self.source_file.name)
        self.refresh_layers()
        self.refresh_objects()
        self.update_selected_object_fields()
        self.fit_page()
        self.status.config(text=f"Opened project {self.source_file.name}.")

    def save_project_file(self) -> None:
        if not self.document.objects:
            messagebox.showinfo("Save project", "Add or import artwork before saving a project.")
            return
        try:
            width, height = self.page_dimensions()
        except ValueError as error:
            messagebox.showerror("Save project", str(error))
            return
        destination = filedialog.asksaveasfilename(
            defaultextension=".amby",
            initialfile=f"{self.source_file.stem if self.source_file else 'untitled'}.amby",
            filetypes=[("AMBY project", "*.amby")],
        )
        if not destination:
            return
        try:
            save_project(self.document, width, height, destination)
        except (OSError, ValueError) as error:
            messagebox.showerror("Save project", str(error))
            return
        self.source_file = Path(destination)
        self.file_label.config(text=self.source_file.name)
        self.status.config(text=f"Saved project {self.source_file.name}.")

    def export_design_svg(self) -> None:
        objects = self.document.visible_objects()
        if not objects:
            messagebox.showinfo("Export SVG", "There are no visible objects to export.")
            return
        try:
            width, height = self.page_dimensions()
        except ValueError as error:
            messagebox.showerror("Export SVG", str(error))
            return
        if any(
            x0 < 0 or y0 < 0 or x1 > width or y1 > height
            for x0, y0, x1, y1 in (obj.bounds() for obj in objects)
        ):
            messagebox.showerror(
                "Export SVG",
                "Move or resize all visible artwork inside the configured work area before exporting.",
            )
            return
        destination = filedialog.asksaveasfilename(
            defaultextension=".svg",
            initialfile=f"{self.source_file.stem if self.source_file else 'design'}.svg",
            filetypes=[("SVG files", "*.svg")],
        )
        if not destination:
            return
        try:
            write_design_svg(
                self.document.all_positioned_paths(),
                width,
                height,
                destination,
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Export SVG", str(error))
            return
        self.status.config(text=f"Exported SVG {Path(destination).name}.")

    def _update_art_size_label(self) -> None:
        selected = self.selected_objects()
        if len(selected) != 1:
            self.art_size_label.config(text="Select one object to resize.")
            return
        obj = selected[0]
        self.art_size_label.config(text=f"Current size: {obj.width_mm:.1f} × {obj.height_mm:.1f} mm")

    def apply_art_width(self) -> None:
        selected = self.selected_objects()
        if len(selected) != 1:
            messagebox.showinfo("Resize object", "Select one object to resize.")
            return
        try:
            width = float(self.art_width_var.get())
            self.document.resize_to_width(selected[0].id, width)
        except ValueError as error:
            messagebox.showerror("Artwork size", str(error))
            return
        self.update_selected_object_fields()
        self.refresh_objects()
        self.redraw()
        self.status.config(text="Object resized proportionally.")

    def apply_art_height(self) -> None:
        selected = self.selected_objects()
        if len(selected) != 1:
            messagebox.showinfo("Resize object", "Select one object to resize.")
            return
        try:
            height = float(self.art_height_var.get())
            obj = selected[0]
            if obj.source_height_mm <= 0:
                raise ValueError("Object must have non-zero height to resize.")
            self.document.resize_to_width(
                obj.id, height * obj.source_width_mm / obj.source_height_mm
            )
        except ValueError as error:
            messagebox.showerror("Artwork size", str(error))
            return
        self.update_selected_object_fields()
        self.refresh_objects()
        self._update_art_size_label()
        self.redraw()
        self.status.config(text="Object resized proportionally.")

    def selected_objects(self) -> list[DesignObject]:
        return [
            obj for obj in self.document.objects if obj.id in self.selected_object_ids
        ]

    def refresh_objects(self) -> None:
        self._refreshing_objects = True
        try:
            self.object_list.delete(0, tk.END)
            for obj in self.document.objects:
                layer = self.document.layer(obj.layer_id)
                visibility = "" if layer.visible else " [hidden]"
                self.object_list.insert(tk.END, f"{obj.name} • {layer.name}{visibility}")
                if obj.id in self.selected_object_ids:
                    self.object_list.selection_set(tk.END)
            self.object_label.config(
                text=f"{len(self.document.objects)} object(s) • "
                f"{len(self.selected_object_ids)} selected"
            )
        finally:
            self._refreshing_objects = False

    def update_selected_object_fields(self) -> None:
        selected = self.selected_objects()
        if len(selected) == 1:
            obj = selected[0]
            self.art_width_var.set(f"{obj.width_mm:.2f}")
            self.art_height_var.set(f"{obj.height_mm:.2f}")
            self._update_art_size_label()
        else:
            self.art_width_var.set("")
            self.art_height_var.set("")
            self.art_size_label.config(text="Select one object to resize.")

    def object_list_selected(self, _event: tk.Event) -> None:
        if self._refreshing_objects:
            return
        indexes = self.object_list.curselection()
        self.selected_object_ids = {
            self.document.objects[index].id
            for index in indexes
            if index < len(self.document.objects)
        }
        self.update_selected_object_fields()
        self.object_label.config(
            text=f"{len(self.document.objects)} object(s) • "
            f"{len(self.selected_object_ids)} selected"
        )
        self.redraw()

    def refresh_layers(self) -> None:
        if not hasattr(self, "layer_tree"):
            return
        self.layer_tree.delete(*self.layer_tree.get_children())
        self.layer_ids_by_name.clear()
        for layer in self.document.layers:
            self.layer_tree.insert(
                "",
                "end",
                iid=layer.id,
                text=layer.name,
                values=(
                    layer.operation,
                    "●" if layer.visible else "○",
                    "Y" if layer.locked else "",
                ),
            )
            self.layer_ids_by_name[layer.name] = layer.id

    def selected_layer(self) -> DesignLayer | None:
        selection = self.layer_tree.selection()
        if selection:
            try:
                return self.document.layer(selection[0])
            except ValueError:
                return None
        return self.document.layers[0] if self.document.layers else None

    def layer_selected(self, _event: tk.Event) -> None:
        layer = self.selected_layer()
        if layer is not None:
            self.layer_operation_var.set(layer.operation)

    def add_layer(self) -> None:
        name = simpledialog.askstring("New layer", "Layer name:", parent=self.root)
        if name is None:
            return
        try:
            layer = self.document.add_layer(name, self.layer_operation_var.get())
        except ValueError as error:
            messagebox.showerror("New layer", str(error))
            return
        self.refresh_layers()
        self.layer_tree.selection_set(layer.id)
        self.status.config(text=f"Added {layer.name}.")

    def set_layer_operation(self) -> None:
        layer = self.selected_layer()
        if layer is None:
            return
        layer.operation = self.layer_operation_var.get()
        self.refresh_layers()
        self.refresh_objects()
        self.redraw()
        self.status.config(text=f"{layer.name} operation set to {layer.operation}.")

    def assign_selected_to_layer(self) -> None:
        target_layer = self.selected_layer()
        if target_layer is None or not self.selected_object_ids:
            return
        if target_layer.locked:
            messagebox.showwarning("Move to layer", "Unlock the destination layer first.")
            return
        selected = self.selected_objects()
        if any(self.document.layer(obj.layer_id).locked for obj in selected):
            messagebox.showwarning(
                "Move to layer",
                "Unlock the selected objects' current layers before moving them.",
            )
            return
        for obj in selected:
            obj.layer_id = target_layer.id
        self.refresh_layers()
        self.refresh_objects()
        self.redraw()
        self.status.config(text=f"Moved selection to {target_layer.name}.")

    def toggle_layer_lock(self) -> None:
        layer = self.selected_layer()
        if layer is None:
            return
        layer.locked = not layer.locked
        self.refresh_layers()
        self.status.config(
            text=f"{layer.name} {'locked' if layer.locked else 'unlocked'}."
        )

    def toggle_layer_visibility(self) -> None:
        layer = self.selected_layer()
        if layer is None:
            return
        layer.visible = not layer.visible
        self.refresh_layers()
        self.refresh_objects()
        self.redraw()

    def add_text(self) -> None:
        text = simpledialog.askstring("Add vector text", "Text (A-Z, 0-9 and basic punctuation):", parent=self.root)
        if text is None:
            return
        try:
            height = float(self.art_height_var.get() or "20")
            paths = vector_text(text, height)
            self.add_design_object(text[:24], paths)
        except ValueError as error:
            messagebox.showerror("Add text", str(error))

    def add_rectangle(self) -> None:
        self.add_primitive("Rectangle", rectangle)

    def add_ellipse(self) -> None:
        self.add_primitive("Ellipse", ellipse)

    def add_primitive(
        self,
        name: str,
        builder: Callable[[float, float], list[list[tuple[float, float]]]],
    ) -> None:
        try:
            width = float(self.art_width_var.get() or "30")
            height = float(self.art_height_var.get() or "20")
            paths = builder(width, height)
            self.add_design_object(name, paths)
        except (ValueError, TypeError) as error:
            messagebox.showerror(f"Add {name.lower()}", str(error))

    def add_design_object(self, name: str, paths: list[list[tuple[float, float]]]) -> None:
        layer = self.selected_layer() or self.document.layers[0]
        if layer.locked:
            messagebox.showwarning("Add object", "Unlock the selected layer first.")
            return
        obj = self.document.add_object(
            name,
            paths,
            x_mm=10.0,
            y_mm=10.0,
            layer_id=layer.id,
        )
        self.selected_object_ids = {obj.id}
        self.refresh_objects()
        self.update_selected_object_fields()
        self.redraw()

    def duplicate_selected(self) -> None:
        if not self.selected_object_ids:
            return
        locked = [
            obj
            for obj in self.selected_objects()
            if self.document.layer(obj.layer_id).locked
        ]
        if locked:
            messagebox.showwarning(
                "Duplicate object",
                f"Unlock layer {self.document.layer(locked[0].layer_id).name!r} first.",
            )
            return
        copies = []
        try:
            copies = [
                self.document.duplicate(obj_id)
                for obj_id in list(self.selected_object_ids)
            ]
        except ValueError as error:
            messagebox.showwarning("Duplicate object", str(error))
            return
        self.selected_object_ids = {obj.id for obj in copies}
        self.refresh_objects()
        self.update_selected_object_fields()
        self.redraw()

    def delete_selected(self) -> None:
        if not self.selected_object_ids:
            return
        self.document.delete_objects(self.selected_object_ids)
        self.selected_object_ids.clear()
        self.refresh_objects()
        self.update_selected_object_fields()
        self.redraw()
        self.status.config(text="Selected object(s) deleted.")

    def align_selected_left(self) -> None:
        try:
            self.document.align_left(self.selected_object_ids)
        except ValueError as error:
            messagebox.showinfo("Align objects", str(error))
            return
        self.refresh_objects()
        self.redraw()
        self.status.config(text="Selected objects aligned to the left edge.")

    def fit_page(self) -> None:
        self.zoom = 1.0
        self.redraw()

    def adjust_zoom(self, factor: float) -> None:
        self.zoom = max(0.25, min(5.0, self.zoom * factor))
        self.redraw()

    def canvas_wheel(self, event: tk.Event) -> None:
        self.zoom = max(0.25, min(5.0, self.zoom * (1.1 if event.delta > 0 else 0.9)))
        self.redraw()

    def redraw(self) -> None:
        if not hasattr(self, "canvas"):
            return
        self.canvas.delete("all")
        try:
            page_width, page_height = self.page_dimensions()
        except ValueError:
            return
        canvas_width = max(self.canvas.winfo_width(), 100)
        canvas_height = max(self.canvas.winfo_height(), 100)
        margin = 35
        self.base_scale = min(
            (canvas_width - margin * 2) / page_width,
            (canvas_height - margin * 2) / page_height,
        )
        scale = self.base_scale * self.zoom
        paper_width = page_width * scale
        paper_height = page_height * scale
        left = (canvas_width - paper_width) / 2
        top = (canvas_height - paper_height) / 2
        self.page_origin = (left, top)
        right, bottom = left + paper_width, top + paper_height
        self.canvas.create_rectangle(
            left + 5, top + 7, right + 5, bottom + 7, fill="#080b10", outline=""
        )
        self.canvas.create_rectangle(
            left, top, right, bottom, fill=self.COLORS["paper"], outline="#657487", width=1
        )
        self._draw_grid(left, top, page_width, page_height, scale)
        if self.document.objects:
            self._draw_artwork(left, top, scale)
        self.zoom_label.config(text=f"{int(self.zoom * 100)}%")

    def _draw_grid(
        self, left: float, top: float, page_width: float, page_height: float, scale: float
    ) -> None:
        step = 10 if scale >= 2 else 25 if scale >= 0.8 else 50
        x = step
        while x < page_width:
            px = left + x * scale
            self.canvas.create_line(px, top, px, top + page_height * scale, fill=self.COLORS["grid"])
            x += step
        y = step
        while y < page_height:
            py = top + y * scale
            self.canvas.create_line(left, py, left + page_width * scale, py, fill=self.COLORS["grid"])
            y += step
        self.canvas.create_text(
            left + 5,
            top + page_height * scale + 15,
            text=f"{page_width:g} × {page_height:g} mm",
            fill=self.COLORS["muted"],
            anchor="w",
            font=("Segoe UI", 8),
        )

    def _draw_artwork(self, left: float, top: float, scale: float) -> None:
        operation_colors = {
            "cut": self.COLORS["ink"],
            "draw": "#168f7e",
            "score": "#bb6500",
        }
        selected_points: list[tuple[float, float]] = []
        for obj in self.document.objects:
            layer = self.document.layer(obj.layer_id)
            if not layer.visible:
                continue
            for path in obj.positioned_paths():
                coords: list[float] = []
                canvas_points: list[tuple[float, float]] = []
                for x, y in path:
                    px = left + x * scale
                    py = top + y * scale
                    coords.extend((px, py))
                    canvas_points.append((px, py))
                if obj.id in self.selected_object_ids:
                    selected_points.extend(canvas_points)
                if len(coords) >= 4:
                    self.canvas.create_line(
                        *coords,
                        fill=operation_colors[layer.operation],
                        width=1.7 if obj.id in self.selected_object_ids else 1.25,
                        capstyle="round",
                        joinstyle="round",
                    )
                elif len(coords) == 2:
                    px, py = coords
                    self.canvas.create_oval(
                        px - 2, py - 2, px + 2, py + 2,
                        fill=operation_colors[layer.operation],
                        outline="",
                    )

        if selected_points:
            x_values = [point[0] for point in selected_points]
            y_values = [point[1] for point in selected_points]
            pad = max(3, scale * 1.5)
            self.canvas.create_rectangle(
                min(x_values) - pad,
                min(y_values) - pad,
                max(x_values) + pad,
                max(y_values) + pad,
                outline="#17a994",
                dash=(4, 3),
                width=1,
            )

    def canvas_press(self, event: tk.Event) -> None:
        scale = self.base_scale * self.zoom
        page_x, page_y = self.page_origin
        clicked: DesignObject | None = None
        for obj in reversed(self.document.objects):
            layer = self.document.layer(obj.layer_id)
            if not layer.visible or layer.locked:
                continue
            x0, y0, x1, y1 = obj.bounds()
            box = (
                page_x + x0 * scale - 8,
                page_y + y0 * scale - 8,
                page_x + x1 * scale + 8,
                page_y + y1 * scale + 8,
            )
            if box[0] <= event.x <= box[2] and box[1] <= event.y <= box[3]:
                clicked = obj
                break

        additive = bool(event.state & 0x0004 or event.state & 0x0001)
        if clicked is None:
            if not additive:
                self.selected_object_ids.clear()
        elif additive and clicked.id in self.selected_object_ids:
            self.selected_object_ids.remove(clicked.id)
        elif additive:
            self.selected_object_ids.add(clicked.id)
        else:
            self.selected_object_ids = {clicked.id}
        self.drag_origin = (
            (event.x, event.y)
            if clicked is not None and clicked.id in self.selected_object_ids
            else None
        )
        self.refresh_objects()
        self.update_selected_object_fields()
        self.redraw()

    def canvas_drag(self, event: tk.Event) -> None:
        if self.drag_origin is None or not self.selected_object_ids:
            return
        scale = self.base_scale * self.zoom
        if scale <= 0:
            return
        dx = (event.x - self.drag_origin[0]) / scale
        dy = (event.y - self.drag_origin[1]) / scale
        self.document.move(self.selected_object_ids, dx, dy)
        self.drag_origin = (event.x, event.y)
        self.redraw()
        self.update_selected_object_fields()

    def canvas_release(self, _event: tk.Event) -> None:
        if self.drag_origin is not None:
            self.drag_origin = None
            selected = self.selected_objects()
            if selected:
                self.status.config(
                    text=f"Position: X {selected[0].x_mm:.1f} mm, Y {selected[0].y_mm:.1f} mm"
                )

    def export_registration(self) -> None:
        visible_objects = self.document.visible_objects()
        if not visible_objects:
            messagebox.showinfo("No design", "Load an SVG before exporting a registration sheet.")
            return
        try:
            page_width, page_height = self.page_dimensions()
        except ValueError as error:
            messagebox.showerror("Work area", str(error))
            return
        bounds = [obj.bounds() for obj in visible_objects]
        if any(x0 < 0 or y0 < 0 or x1 > page_width or y1 > page_height for x0, y0, x1, y1 in bounds):
            messagebox.showerror(
                "Design outside work area",
                "Move or resize the design so it fits inside the configured work area.",
            )
            return
        destination = filedialog.asksaveasfilename(
            defaultextension=".svg",
            initialfile=f"{self.source_file.stem}_registration.svg",
            filetypes=[("SVG files", "*.svg")],
        )
        if not destination:
            return
        try:
            write_registration_sheet(
                self.document.all_positioned_paths(),
                page_width,
                page_height,
                destination,
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Export error", str(error))
            return
        self.status.config(text=f"Registration sheet saved: {destination} (print at 100%).")

    def connect(self) -> None:
        if self.plotter is not None:
            self.plotter.disconnect()
            self.plotter = None
            self.connect_button.config(text="Connect")
            self.connection_status.config(text="Not connected")
            self.status.config(text="Plotter disconnected.")
            return
        try:
            profile = next(
                item for item in SUPPORTED_DRIVER_PROFILES if item.name == self.driver_var.get()
            )
            if not profile.implemented:
                raise ValueError(f"{profile.name} is not implemented yet. {profile.note}")
            baudrate = int(self.baud_var.get())
            self.plotter = create_driver_adapter(
                profile.id,
                self.port_var.get().strip(),
                baudrate,
            ).connect()
        except (SerialException, ValueError, OSError, StopIteration) as error:
            self.plotter = None
            messagebox.showerror("Connection error", str(error))
            return
        self.connect_button.config(text="Disconnect")
        self.connection_status.config(text=f"Connected: {self.port_var.get().strip()}", foreground=self.COLORS["accent"])
        self.status.config(text=f"Serial connected via {profile.name}. Confirm cutter protocol/settings before motion.")

    def refresh_ports(self) -> None:
        port_list = list(list_ports.comports())
        values = [item.device for item in port_list]
        self.port_combo.configure(values=values)
        if self.port_var.get() not in values and values and self.port_var.get() == "COM3":
            self.port_var.set(values[0])
        if hasattr(self, "status"):
            self.status.config(
                text=f"Found {len(values)} serial port(s)."
                if values
                else "No serial ports detected; you can enter a port manually."
            )

    def _update_driver_note(self) -> None:
        selected = next(
            (profile for profile in SUPPORTED_DRIVER_PROFILES if profile.name == self.driver_var.get()),
            None,
        )
        if selected is not None:
            state = "Available now" if selected.implemented else "Planned"
            self.driver_note.config(text=f"{state}: {selected.note}")

    def _builder(self) -> HPGLBuilder:
        try:
            scale = float(self.units_var.get())
            speed = int(self.speed_var.get())
            force = int(self.force_var.get())
        except ValueError as error:
            raise ValueError("HPGL units, speed, and force must be numeric.") from error
        return HPGLBuilder(scale=scale, speed=speed, force=force)

    def _send(
        self,
        paths: list[list[tuple[float, float]]],
        title: str,
        extra_warning: str = "",
    ) -> None:
        if self.plotter is None:
            messagebox.showwarning("No plotter", "Connect to the plotter first.")
            return
        if not messagebox.askokcancel(
            title,
            f"{extra_warning}"
            "This sends motion commands to the cutter.\n\n"
            "Use a pen or safely disabled blade, keep the travel area clear, and "
            "continue only if the cutter is configured for a compatible HPGL mode. "
            "The KH-720 dialect and coordinate behavior are not verified.\n\n"
            "Send commands now?",
            icon="warning",
        ):
            return
        try:
            self.plotter.send_paths(paths, self._builder())
        except (SerialException, OSError, RuntimeError, UnicodeEncodeError, ValueError) as error:
            messagebox.showerror("Send error", str(error))
            return
        self.status.config(text=f"{title} commands sent. Completion is not confirmed by the cutter.")

    def send_test_square(self) -> None:
        try:
            self.page_dimensions()
            path = [
                (10.0, 10.0),
                (20.0, 10.0),
                (20.0, 20.0),
                (10.0, 20.0),
                (10.0, 10.0),
            ]
        except ValueError as error:
            messagebox.showerror("Test square", str(error))
            return
        self._send(
            [path],
            "Test square",
            "A 10 × 10 mm square will be sent 10 mm from the plotter origin. "
            "Confirm that area is clear.\n\n",
        )

    def send_design(self) -> None:
        filter_value = self.operation_var.get()
        operation = None if filter_value == "All visible" else filter_value.casefold()
        objects = self.document.visible_objects(operation)
        if not objects:
            messagebox.showinfo("No design", "Load an SVG before sending a design.")
            return
        try:
            page_width, page_height = self.page_dimensions()
        except ValueError as error:
            messagebox.showerror("Work area", str(error))
            return
        bounds = [obj.bounds() for obj in objects]
        if any(x0 < 0 or y0 < 0 or x1 > page_width or y1 > page_height for x0, y0, x1, y1 in bounds):
            messagebox.showerror(
                "Design outside work area",
                "Move or resize the design so it fits inside the configured work area.",
            )
            return
        selected_paths = [
            path
            for obj in objects
            for path in obj.positioned_paths()
        ]
        self._send(
            selected_paths,
            "Send design",
            "Layer modes are organizational. The current generic HPGL adapter uses the same tool profile for every layer.\n\n",
        )

    def open_job_setup(self) -> None:
        if not self.document.visible_objects():
            messagebox.showinfo("Cut job", "Add or import artwork before preparing a cut job.")
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("AMBY TRACES | Cut job setup")
        dialog.configure(bg=self.COLORS["background"])
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)
        content = ttk.Frame(dialog, style="Panel.TFrame", padding=16)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="CUT JOB", style="Section.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 12)
        )

        ttk.Label(content, text="Media width (mm)").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(content, textvariable=self.page_width_var, width=12).grid(
            row=1, column=1, sticky="w", padx=8
        )
        ttk.Label(content, text="Media height (mm)").grid(row=1, column=2, sticky="w", padx=(14, 0))
        ttk.Entry(content, textvariable=self.page_height_var, width=12).grid(
            row=1, column=3, sticky="w", padx=8
        )
        ttk.Label(content, text="Start X (mm)").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(content, textvariable=self.job_position_x_var, width=12).grid(
            row=2, column=1, sticky="w", padx=8
        )
        ttk.Label(content, text="Start Y (mm)").grid(row=2, column=2, sticky="w", padx=(14, 0))
        ttk.Entry(content, textvariable=self.job_position_y_var, width=12).grid(
            row=2, column=3, sticky="w", padx=8
        )
        ttk.Label(content, text="Origin").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(
            content,
            textvariable=self.origin_var,
            values=("top-left", "top-right", "bottom-left", "bottom-right"),
            state="readonly",
            width=14,
        ).grid(row=3, column=1, sticky="w", padx=8)
        ttk.Label(content, text="Rotate").grid(row=3, column=2, sticky="w", padx=(14, 0))
        ttk.Combobox(
            content,
            textvariable=self.rotation_var,
            values=("0", "90", "180", "270"),
            state="readonly",
            width=10,
        ).grid(row=3, column=3, sticky="w", padx=8)

        ttk.Label(content, text="Mirror").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Combobox(
            content,
            textvariable=self.mirror_var,
            values=("None", "Horizontal", "Vertical", "Both"),
            state="readonly",
            width=14,
        ).grid(row=4, column=1, sticky="w", padx=8)
        ttk.Label(content, text="Order").grid(row=4, column=2, sticky="w", padx=(14, 0))
        ttk.Checkbutton(
            content,
            text="Optimize travel",
            variable=self.optimize_var,
        ).grid(row=4, column=3, sticky="w", padx=8)

        ttk.Label(content, text="Copies across").grid(row=5, column=0, sticky="w", pady=4)
        ttk.Spinbox(content, from_=1, to=100, textvariable=self.copies_x_var, width=10).grid(
            row=5, column=1, sticky="w", padx=8
        )
        ttk.Label(content, text="Copies down").grid(row=5, column=2, sticky="w", padx=(14, 0))
        ttk.Spinbox(content, from_=1, to=100, textvariable=self.copies_y_var, width=10).grid(
            row=5, column=3, sticky="w", padx=8
        )
        ttk.Label(content, text="Spacing X (mm)").grid(row=6, column=0, sticky="w", pady=4)
        ttk.Entry(content, textvariable=self.spacing_x_var, width=12).grid(
            row=6, column=1, sticky="w", padx=8
        )
        ttk.Label(content, text="Spacing Y (mm)").grid(row=6, column=2, sticky="w", padx=(14, 0))
        ttk.Entry(content, textvariable=self.spacing_y_var, width=12).grid(
            row=6, column=3, sticky="w", padx=8
        )
        ttk.Label(content, text="Overcut (mm)").grid(row=7, column=0, sticky="w", pady=4)
        ttk.Entry(content, textvariable=self.overcut_var, width=12).grid(
            row=7, column=1, sticky="w", padx=8
        )
        ttk.Checkbutton(
            content,
            text="Interior closed paths first",
            variable=self.interior_first_var,
        ).grid(row=7, column=2, columnspan=2, sticky="w", padx=(14, 0))

        ttk.Label(
            content,
            text="Overcut and optimized path order change cutter motion. Verify support for your cutter before use.",
            style="Muted.TLabel",
            wraplength=500,
            justify="left",
        ).grid(row=8, column=0, columnspan=4, sticky="w", pady=(10, 4))

        actions = ttk.Frame(content, style="Panel.TFrame")
        actions.grid(row=9, column=0, columnspan=4, sticky="e", pady=(12, 0))
        ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right")
        ttk.Button(
            actions,
            text="Preview job",
            style="Accent.TButton",
            command=lambda: self.preview_cut_job(dialog),
        ).pack(side="right", padx=(0, 8))

        dialog.update_idletasks()
        x = self.root.winfo_rootx() + max(20, (self.root.winfo_width() - dialog.winfo_width()) // 2)
        y = self.root.winfo_rooty() + max(20, (self.root.winfo_height() - dialog.winfo_height()) // 2)
        dialog.geometry(f"+{x}+{y}")

    def build_cut_job(self) -> PreparedCutJob:
        page_width, page_height = self.page_dimensions()
        try:
            copies_x = int(self.copies_x_var.get())
            copies_y = int(self.copies_y_var.get())
            spacing_x = float(self.spacing_x_var.get())
            spacing_y = float(self.spacing_y_var.get())
            position_x = float(self.job_position_x_var.get())
            position_y = float(self.job_position_y_var.get())
            overcut = float(self.overcut_var.get())
            rotation = int(self.rotation_var.get())
        except ValueError as error:
            raise ValueError("Copies, spacing, overcut, and rotation must be valid numbers.") from error
        mirror = self.mirror_var.get()
        if mirror not in ("None", "Horizontal", "Vertical", "Both"):
            raise ValueError("Choose a supported mirror setting.")

        filter_value = self.operation_var.get()
        operation = None if filter_value == "All visible" else filter_value.casefold()
        paths = [
            path
            for obj in self.document.visible_objects(operation)
            for path in obj.positioned_paths()
        ]
        return prepare_cut_job(
            paths,
            CutJobOptions(
                media_width_mm=page_width,
                media_height_mm=page_height,
                origin=self.origin_var.get(),  # type: ignore[arg-type]
                rotation_degrees=rotation,
                mirror_horizontal=mirror in ("Horizontal", "Both"),
                mirror_vertical=mirror in ("Vertical", "Both"),
                copies_x=copies_x,
                copies_y=copies_y,
                spacing_x_mm=spacing_x,
                spacing_y_mm=spacing_y,
                position_x_mm=position_x,
                position_y_mm=position_y,
                optimize_order=self.optimize_var.get(),
                interior_first=self.interior_first_var.get(),
                overcut_mm=overcut,
            ),
        )

    def preview_cut_job(self, setup_dialog: tk.Toplevel) -> None:
        try:
            job = self.build_cut_job()
            page_width, page_height = self.page_dimensions()
        except ValueError as error:
            messagebox.showerror("Cut job", str(error), parent=setup_dialog)
            return
        setup_dialog.destroy()
        preview = tk.Toplevel(self.root)
        preview.title("AMBY TRACES | Job preview")
        preview.configure(bg=self.COLORS["background"])
        preview.transient(self.root)
        preview.grab_set()
        preview.resizable(True, True)
        preview.geometry("760x620")
        frame = ttk.Frame(preview, style="Panel.TFrame", padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="JOB PREVIEW", style="Section.TLabel").pack(anchor="w")
        summary = (
            f"{job.copies} copy/copies  •  {len(job.paths_mm)} paths  •  "
            f"job bounds {job.width_mm:.1f} × {job.height_mm:.1f} mm  •  "
            f"media {page_width:.1f} × {page_height:.1f} mm"
        )
        ttk.Label(frame, text=summary, style="Muted.TLabel").pack(anchor="w", pady=(5, 10))
        canvas = tk.Canvas(frame, bg=self.COLORS["background"], highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self._draw_job_preview(canvas, job, page_width, page_height)
        canvas.bind(
            "<Configure>",
            lambda _event: self._draw_job_preview(canvas, job, page_width, page_height),
        )
        ttk.Label(
            frame,
            text="Preview shows transformed job paths, repeat placement, and selected origin. "
            "The cutter does not confirm job completion.",
            style="Muted.TLabel",
            wraplength=700,
        ).pack(anchor="w", pady=(10, 6))
        actions = ttk.Frame(frame, style="Panel.TFrame")
        actions.pack(fill="x")
        ttk.Button(actions, text="Back to setup", command=lambda: (preview.destroy(), self.open_job_setup())).pack(side="left")
        ttk.Button(actions, text="Close", command=preview.destroy).pack(side="right")
        ttk.Button(
            actions,
            text="Send to cutter",
            style="Accent.TButton",
            command=lambda: self.send_prepared_job(job, preview),
        ).pack(side="right", padx=(0, 8))

    def _draw_job_preview(
        self,
        canvas: tk.Canvas,
        job: PreparedCutJob,
        media_width: float,
        media_height: float,
    ) -> None:
        canvas.update_idletasks()
        canvas.delete("all")
        width = max(canvas.winfo_width(), 500)
        height = max(canvas.winfo_height(), 360)
        margin = 30
        scale = min((width - 2 * margin) / media_width, (height - 2 * margin) / media_height)
        left = (width - media_width * scale) / 2
        top = (height - media_height * scale) / 2
        canvas.create_rectangle(
            left, top, left + media_width * scale, top + media_height * scale,
            fill=self.COLORS["paper"], outline="#657487",
        )
        for path in job.paths_mm:
            coords = [
                value
                for x, y in path
                for value in (left + x * scale, top + y * scale)
            ]
            if len(coords) >= 4:
                canvas.create_line(*coords, fill=self.COLORS["ink"], width=2)
        origin_points = {
            "top-left": (left, top),
            "top-right": (left + media_width * scale, top),
            "bottom-left": (left, top + media_height * scale),
            "bottom-right": (left + media_width * scale, top + media_height * scale),
        }
        origin_x, origin_y = origin_points[self.origin_var.get()]
        canvas.create_oval(
            origin_x - 4, origin_y - 4, origin_x + 4, origin_y + 4,
            fill="#e00000", outline="",
        )
        canvas.create_text(
            origin_x + (8 if "left" in self.origin_var.get() else -8),
            origin_y + (8 if "top" in self.origin_var.get() else -8),
            text=self.origin_var.get().replace("-", " ").title(),
            fill="#d00000",
            anchor="nw" if "top" in self.origin_var.get() else "se",
            font=("Segoe UI", 9),
        )

    def send_prepared_job(self, job: PreparedCutJob, preview: tk.Toplevel) -> None:
        if self.plotter is None:
            messagebox.showwarning("No plotter", "Connect to the plotter first.", parent=preview)
            return
        if not messagebox.askokcancel(
            "Send cutter job",
            f"Send {job.copies} copy/copies ({len(job.paths_mm)} paths) to the cutter?\n\n"
            "Confirm that the media origin, travel area, cutter dialect, and safe pen/blade setup are correct.",
            parent=preview,
            icon="warning",
        ):
            return
        try:
            self.plotter.send_paths(job.paths_mm, self._builder())
        except (SerialException, OSError, RuntimeError, UnicodeEncodeError, ValueError) as error:
            messagebox.showerror("Send error", str(error), parent=preview)
            return
        self.status.config(text="Cutter job sent. Completion is not confirmed by the cutter.")
        preview.destroy()

    def open_contour_studio(self) -> None:
        from gui.contour_studio import ContourStudio

        if self._contour_studio is not None and self._contour_studio.alive:
            self._contour_studio.lift()
            return
        self._contour_studio = ContourStudio(self)

    def add_contour_map(self, sheet, visible: set[str] | None = None) -> None:
        """Place a finished contour sheet on the design canvas as one object."""
        width = sheet.spec.page_width_mm
        height = sheet.spec.page_height_mm
        if not (20 <= width <= 5000 and 20 <= height <= 5000):
            raise ValueError("The contour sheet is outside the supported work-area size.")
        paths = sheet.paths(visible)
        if not paths:
            raise ValueError("No contour sheet layers are visible.")
        self.page_width_var.set(f"{width:.1f}")
        self.page_height_var.set(f"{height:.1f}")
        layer = next(
            (item for item in self.document.layers if item.name == "Contour map"),
            None,
        )
        if layer is None:
            layer = self.document.add_layer("Contour map", "draw")
        elif layer.locked:
            raise ValueError("The 'Contour map' layer is locked. Unlock it first.")
        layer.operation = "draw"
        obj = self.document.add_object(
            sheet.spec.title.strip() or "Contour map",
            paths,
            x_mm=0.0,
            y_mm=0.0,
            layer_id=layer.id,
        )
        self.selected_object_ids = {obj.id}
        self.refresh_layers()
        self.refresh_objects()
        self.update_selected_object_fields()
        self.redraw()
        self.status.config(
            text=f"Contour sheet added to design ({len(paths)} paths, "
            f"{width:.0f} × {height:.0f} mm)."
        )

    def send_contour_sheet(self, sheet, visible: set[str] | None = None) -> None:
        """Prepare and send a contour sheet directly with the current plotter."""
        paths = sheet.paths(visible)
        if not paths:
            raise ValueError("No contour sheet layers are visible.")
        width = sheet.spec.page_width_mm
        height = sheet.spec.page_height_mm
        job = prepare_cut_job(
            paths,
            CutJobOptions(
                media_width_mm=width,
                media_height_mm=height,
                origin="top-left",
                copies_x=1,
                copies_y=1,
                spacing_x_mm=0.0,
                spacing_y_mm=0.0,
                position_x_mm=0.0,
                position_y_mm=0.0,
                optimize_order=True,
                interior_first=False,
                overcut_mm=0.0,
            ),
        )
        self._send(
            job.paths_mm,
            "Contour map",
            "The contour sheet is sent as linework on the current pen/tool. "
            "Keep the pen lifted until the sheet origin is confirmed.\n\n",
        )

    def close(self) -> None:
        if self.plotter is not None:
            self.plotter.disconnect()
        self.root.destroy()
