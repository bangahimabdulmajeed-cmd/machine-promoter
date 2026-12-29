"""AMBY TRACES Contour Studio — survey-to-plotter contour mapping UI."""

from __future__ import annotations

import re
import time
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from core.contour_engine import extract_contours, format_level, suggest_interval
from core.map_sheet import (
    LAYER_ORDER,
    MapSpec,
    STROKE_STYLES,
    build_map_sheet,
    paper_size,
    render_preview,
)
from core.sample_terrain import generate_sample_dataset
from core.surface import build_surface
from core.survey import read_survey_file

LAYER_LABELS = {
    "grid": "Grid & coordinates",
    "contours": "Contour lines",
    "index_contours": "Index contours",
    "labels": "Contour labels",
    "annotations": "Spot heights & north arrow",
    "frame": "Border & neatline",
    "title_block": "Title block",
}

METHOD_LABELS = {
    "TIN (survey standard)": "tin",
    "IDW (inverse distance)": "idw",
}


class ContourStudio:
    def __init__(self, app) -> None:
        self.app = app
        self.alive = True
        self.root = tk.Toplevel(app.root)
        self.root.title("AMBY TRACES | Contour Studio")
        self.root.geometry("1360x760")
        self.root.minsize(1080, 680)
        self.root.configure(bg=app.COLORS["background"])
        self.root.transient(app.root)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.dataset = None
        self.grid = None
        self.contours = None
        self.sheet = None
        self.source_name = ""
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._pan_anchor: tuple[int, int] | None = None
        self._pan_origin = (0.0, 0.0)
        self._last_canvas = (0, 0)
        self._render_after = None
        self._preview_after = None
        self._preview_photo = None
        self._preview_key = None
        self._page_geometry = (0.0, 0.0, 1.0)
        self._scroll_canvases: list[tk.Canvas] = []

        self.method_var = tk.StringVar(value="TIN (survey standard)")
        self.resolution_var = tk.StringVar(value="200")
        self.power_var = tk.StringVar(value="2.0")
        self.interval_var = tk.StringVar(value="10")
        self.index_var = tk.StringVar(value="5")
        self.smooth_var = tk.StringVar(value="2")
        self.labels_var = tk.BooleanVar(value=True)
        self.label_all_var = tk.BooleanVar(value=False)
        self.label_spacing_var = tk.StringVar(value="120")
        self.paper_var = tk.StringVar(value="A3")
        self.orientation_var = tk.StringVar(value="landscape")
        self.scale_var = tk.StringVar(value="Auto")
        self.title_var = tk.StringVar(value="AMBY SITE CONTOUR PLAN")
        self.subtitle_var = tk.StringVar(value="")
        self.grid_var = tk.BooleanVar(value=True)
        self.spot_var = tk.BooleanVar(value=True)
        self.north_var = tk.BooleanVar(value=True)
        self.scale_bar_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Ready. Load survey data or use the sample terrain.")
        self.cursor_var = tk.StringVar(value="")
        self.file_var = tk.StringVar(value="NO DATA LOADED")
        self.data_stats_var = tk.StringVar(value="CSV, TXT, TSV or XLSX with X, Y, Z columns.")
        self.data_note_var = tk.StringVar(value="")
        self.preview_summary_var = tk.StringVar(value="No sheet generated")
        self.layer_vars = {
            layer: tk.BooleanVar(value=True) for layer in LAYER_ORDER
        }
        self.summary_vars = {
            key: tk.StringVar(value="—")
            for key in (
                "scale", "sheet", "map", "points", "elevation",
                "interval", "contours", "linework",
            )
        }

        self._configure_styles()
        self._build_layout()
        self._bind_shortcuts()
        self.root.after(160, self._load_sample_quiet)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _configure_styles(self) -> None:
        colors = self.app.COLORS
        style = ttk.Style(self.root)
        style.configure(
            "StudioTitle.TLabel",
            background=colors["background"],
            foreground=colors["text"],
            font=("Segoe UI Semibold", 20),
        )
        style.configure(
            "StudioAccent.TLabel",
            background=colors["background"],
            foreground=colors["accent"],
            font=("Segoe UI Semibold", 20),
        )
        style.configure(
            "StudioTag.TLabel",
            background=colors["background"],
            foreground=colors["muted"],
            font=("Segoe UI", 9),
        )
        style.configure(
            "Value.TLabel",
            background=colors["panel"],
            foreground=colors["text"],
            font=("Segoe UI Semibold", 9),
        )
        style.configure(
            "Data.TLabel",
            background=colors["panel"],
            foreground=colors["text"],
            font=("Segoe UI Semibold", 9),
        )
        style.configure(
            "Card.TButton",
            padding=(9, 6),
            background=colors["panel_alt"],
            foreground=colors["text"],
        )
        style.map("Card.TButton", background=[("active", colors["line"])])
        style.configure(
            "Small.TButton",
            padding=(7, 4),
            background=colors["panel_alt"],
            foreground=colors["text"],
            font=("Segoe UI", 8),
        )
        style.map("Small.TButton", background=[("active", colors["line"])])
        style.configure(
            "Studio.Horizontal.TProgressbar",
            background=colors["accent"],
            troughcolor=colors["panel_alt"],
            borderwidth=0,
        )
        style.map(
            "TCombobox",
            foreground=[("readonly", colors["text"]), ("disabled", colors["muted"])],
            fieldbackground=[("readonly", colors["panel_alt"])],
            selectbackground=[("readonly", colors["accent_dark"])],
            selectforeground=[("readonly", colors["text"])],
        )
        style.configure(
            "Treeview",
            background=colors["panel_alt"],
            fieldbackground=colors["panel_alt"],
            foreground=colors["text"],
            bordercolor=colors["line"],
            rowheight=21,
        )
        style.map(
            "Treeview",
            background=[("selected", colors["accent_dark"])],
            foreground=[("selected", colors["text"])],
        )
        style.configure(
            "Treeview.Heading",
            background=colors["panel"],
            foreground=colors["muted"],
            font=("Segoe UI Semibold", 8),
        )

    def _build_layout(self) -> None:
        colors = self.app.COLORS
        shell = ttk.Frame(self.root, style="TFrame")
        shell.pack(fill="both", expand=True)
        shell.rowconfigure(1, weight=1)
        shell.columnconfigure(0, weight=1)

        header = ttk.Frame(shell, style="TFrame", padding=(18, 12, 18, 6))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(3, weight=1)
        ttk.Label(header, text="AMBY", style="StudioTitle.TLabel").grid(row=0, column=0, rowspan=2, sticky="w")
        ttk.Label(header, text=" CONTOUR STUDIO", style="StudioAccent.TLabel").grid(
            row=0, column=1, rowspan=2, sticky="w"
        )
        ttk.Label(
            header,
            text="SURVEY  →  TRIANGULATED SURFACE  →  LABELLED CONTOURS  →  PLOTTER",
            style="StudioTag.TLabel",
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(header, textvariable=self.file_var, style="StudioTag.TLabel").grid(
            row=0, column=3, sticky="e", padx=12
        )
        ttk.Button(header, text="Load sample", command=self.load_sample).grid(
            row=1, column=4, padx=(4, 0), pady=(2, 0)
        )
        ttk.Button(header, text="Import data", command=self.import_data).grid(
            row=1, column=5, padx=(6, 0), pady=(2, 0)
        )
        ttk.Button(
            header,
            text="GENERATE PLOT",
            style="Accent.TButton",
            command=self.generate,
        ).grid(row=1, column=6, padx=(10, 0), pady=(2, 0))
        ttk.Button(header, text="Close", command=self.close).grid(
            row=1, column=7, padx=(6, 0), pady=(2, 0)
        )

        body = ttk.Frame(shell, style="TFrame", padding=(12, 0, 12, 6))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=0)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=0)
        body.rowconfigure(0, weight=1)

        left_outer, left = self._scroll_panel(body, 318)
        left_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._build_left_panel(left)

        center = ttk.Frame(body, style="Panel.TFrame", padding=8)
        center.grid(row=0, column=1, sticky="nsew")
        center.rowconfigure(1, weight=1)
        center.columnconfigure(0, weight=1)
        toolbar = ttk.Frame(center, style="Panel.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        ttk.Label(toolbar, text="SHEET PREVIEW", style="Section.TLabel").pack(side="left", padx=6)
        ttk.Label(toolbar, textvariable=self.preview_summary_var, style="Muted.TLabel").pack(
            side="left", padx=10
        )
        ttk.Button(toolbar, text="Fit", command=self.fit_view).pack(side="right", padx=3)
        ttk.Button(toolbar, text="+", width=3, command=lambda: self._zoom_by(1.2)).pack(side="right", padx=2)
        ttk.Button(toolbar, text="−", width=3, command=lambda: self._zoom_by(0.8)).pack(side="right", padx=2)
        self.zoom_label = ttk.Label(toolbar, text="100%", style="Muted.TLabel")
        self.zoom_label.pack(side="right", padx=6)
        self.canvas = tk.Canvas(
            center,
            background=colors["background"],
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<MouseWheel>", self._on_canvas_wheel)
        self.canvas.bind("<ButtonPress-1>", self._pan_start)
        self.canvas.bind("<B1-Motion>", self._pan_move)
        self.canvas.bind("<ButtonRelease-1>", self._pan_end)
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        ttk.Label(
            center,
            text="Scroll to zoom  •  drag to pan  •  move over the map for easting / northing / elevation",
            style="Muted.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(5, 0))

        right_outer, right = self._scroll_panel(body, 306)
        right_outer.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        self._build_right_panel(right)

        footer = ttk.Frame(shell, style="Panel.TFrame", padding=(14, 7))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.status_var, style="Muted.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(footer, textvariable=self.cursor_var, style="Muted.TLabel").grid(
            row=0, column=1, sticky="e", padx=(10, 0)
        )
        self._bind_scroll_wheels(left, left_outer)
        self._bind_scroll_wheels(right, right_outer)

    def _scroll_panel(self, parent: ttk.Frame, width: int) -> tuple[ttk.Frame, ttk.Frame]:
        outer = ttk.Frame(parent, style="Panel.TFrame", width=width)
        outer.grid_propagate(False)
        canvas = tk.Canvas(
            outer,
            background=self.app.COLORS["panel"],
            highlightthickness=0,
            width=width - 14,
        )
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        inner = ttk.Frame(canvas, style="Panel.TFrame", padding=12)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(window, width=event.width),
        )
        self._scroll_canvases.append(canvas)
        return outer, inner

    def _bind_scroll_wheels(self, widget: tk.Misc, panel: ttk.Frame) -> None:
        canvas = next(
            (child for child in panel.winfo_children() if isinstance(child, tk.Canvas)),
            None,
        )
        if canvas is None:
            return
        for target in self._descendants(widget):
            target.bind(
                "<MouseWheel>",
                lambda event, c=canvas: c.yview_scroll(
                    int(-event.delta / 120) or (-1 if event.delta > 0 else 1),
                    "units",
                ),
                add="+",
            )

    @staticmethod
    def _descendants(widget: tk.Misc):
        yield widget
        for child in widget.winfo_children():
            yield from ContourStudio._descendants(child)

    def _section(self, parent: ttk.Frame, title: str) -> ttk.Frame:
        ttk.Label(parent, text=title.upper(), style="Section.TLabel").pack(
            anchor="w", pady=(2, 6)
        )
        body = ttk.Frame(parent, style="Panel.TFrame")
        body.pack(fill="x")
        ttk.Separator(parent).pack(fill="x", pady=(10, 8))
        return body

    def _build_left_panel(self, panel: ttk.Frame) -> None:
        ttk.Label(panel, text="DATA", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        ttk.Label(panel, textvariable=self.file_var, style="Data.TLabel", wraplength=278, justify="left").pack(anchor="w")
        ttk.Label(
            panel,
            textvariable=self.data_stats_var,
            style="Muted.TLabel",
            wraplength=278,
            justify="left",
        ).pack(anchor="w", pady=(3, 2))
        ttk.Label(
            panel,
            textvariable=self.data_note_var,
            style="Muted.TLabel",
            wraplength=278,
            justify="left",
        ).pack(anchor="w")
        data_actions = ttk.Frame(panel, style="Panel.TFrame")
        data_actions.pack(fill="x", pady=(7, 0))
        ttk.Button(data_actions, text="Import CSV / XLSX", command=self.import_data).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(data_actions, text="Sample", command=self.load_sample).pack(
            side="left", padx=(5, 0)
        )
        ttk.Separator(panel).pack(fill="x", pady=(12, 8))

        surface = self._section(panel, "Surface")
        self._combo_row(surface, "Method", self.method_var, list(METHOD_LABELS), width=22)
        self._combo_row(surface, "Grid resolution", self.resolution_var, ("120", "160", "200", "260", "320"), width=8)
        self._entry_row(surface, "IDW power", self.power_var)
        ttk.Label(
            surface,
            text="TIN respects every survey shot and site boundary. Use IDW for sparse, noisy shots.",
            style="Muted.TLabel",
            wraplength=270,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        contour = self._section(panel, "Contours")
        interval_row = ttk.Frame(contour, style="Panel.TFrame")
        interval_row.pack(fill="x", pady=3)
        ttk.Label(interval_row, text="Interval (m)").pack(side="left")
        ttk.Entry(interval_row, textvariable=self.interval_var, width=8).pack(side="right")
        ttk.Button(interval_row, text="Auto", style="Small.TButton", command=self.auto_interval).pack(
            side="right", padx=(0, 4)
        )
        self._entry_row(contour, "Index every", self.index_var)
        self._entry_row(contour, "Smoothing passes", self.smooth_var)
        ttk.Checkbutton(contour, text="Label index contours", variable=self.labels_var).pack(
            anchor="w", pady=(5, 0)
        )
        ttk.Checkbutton(contour, text="Label every contour", variable=self.label_all_var).pack(
            anchor="w"
        )
        self._entry_row(contour, "Label spacing (mm)", self.label_spacing_var)

        sheet = self._section(panel, "Sheet")
        self._combo_row(sheet, "Paper", self.paper_var, list(("A4", "A3", "A2", "A1", "A0", "LETTER")))
        self._combo_row(sheet, "Orientation", self.orientation_var, ("landscape", "portrait"))
        ttk.Label(sheet, text="Scale").pack(anchor="w", pady=(4, 2))
        ttk.Combobox(
            sheet,
            textvariable=self.scale_var,
            values=("Auto", "1:250", "1:500", "1:1000", "1:2000", "1:2500", "1:5000", "1:10000"),
            width=18,
        ).pack(fill="x")
        self._text_row(sheet, "Title", self.title_var)
        self._text_row(sheet, "Subtitle", self.subtitle_var)
        ttk.Checkbutton(sheet, text="Coordinate grid", variable=self.grid_var).pack(anchor="w", pady=(4, 0))
        ttk.Checkbutton(sheet, text="Spot heights", variable=self.spot_var).pack(anchor="w")
        ttk.Checkbutton(sheet, text="North arrow", variable=self.north_var).pack(anchor="w")
        ttk.Checkbutton(sheet, text="Scale bar", variable=self.scale_bar_var).pack(anchor="w")

        actions = ttk.Frame(panel, style="Panel.TFrame")
        actions.pack(fill="x", pady=(4, 12))
        ttk.Button(
            actions,
            text="GENERATE CONTOUR SHEET",
            style="Accent.TButton",
            command=self.generate,
        ).pack(fill="x")
        ttk.Label(
            panel,
            text="Contour sheets are plotted as vector linework. Export SVG for records, HPGL for the plotter.",
            style="Muted.TLabel",
            wraplength=278,
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

    def _build_right_panel(self, panel: ttk.Frame) -> None:
        ttk.Label(panel, text="MAP SUMMARY", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        grid = ttk.Frame(panel, style="Panel.TFrame")
        grid.pack(fill="x")
        rows = (
            ("scale", "Scale"),
            ("sheet", "Sheet"),
            ("map", "Map frame"),
            ("points", "Survey points"),
            ("elevation", "Elevation"),
            ("interval", "Contour interval"),
            ("contours", "Contour lines"),
            ("linework", "Linework"),
        )
        for row, (key, label) in enumerate(rows):
            ttk.Label(grid, text=label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="w", pady=1
            )
            ttk.Label(grid, textvariable=self.summary_vars[key], style="Value.TLabel").grid(
                row=row, column=1, sticky="e", pady=1, padx=(8, 0)
            )
        grid.columnconfigure(0, weight=1)
        ttk.Separator(panel).pack(fill="x", pady=(12, 8))

        ttk.Label(panel, text="VISIBLE LAYERS", style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        for layer in LAYER_ORDER:
            ttk.Checkbutton(
                panel,
                text=LAYER_LABELS[layer],
                variable=self.layer_vars[layer],
                command=self._render_now,
            ).pack(anchor="w")
        ttk.Separator(panel).pack(fill="x", pady=(10, 8))

        ttk.Label(panel, text="CONTOUR LEVELS", style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        tree_frame = ttk.Frame(panel, style="Panel.TFrame")
        tree_frame.pack(fill="x")
        self.level_tree = ttk.Treeview(
            tree_frame,
            columns=("lines", "length"),
            show="tree headings",
            height=7,
            selectmode="browse",
        )
        self.level_tree.heading("#0", text="Level (m)")
        self.level_tree.heading("lines", text="Lines")
        self.level_tree.heading("length", text="Length")
        self.level_tree.column("#0", width=110, stretch=True)
        self.level_tree.column("lines", width=48, stretch=False, anchor="center")
        self.level_tree.column("length", width=64, stretch=False, anchor="e")
        self.level_tree.pack(side="left", fill="x", expand=True)
        tree_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.level_tree.yview)
        tree_scroll.pack(side="right", fill="y")
        self.level_tree.configure(yscrollcommand=tree_scroll.set)
        ttk.Separator(panel).pack(fill="x", pady=(10, 8))

        ttk.Label(panel, text="EXPORT & PLOT", style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        ttk.Button(panel, text="Export SVG (record copy)", command=self.export_svg).pack(
            fill="x", pady=2
        )
        ttk.Button(panel, text="Export HPGL (plotter file)", command=self.export_hpgl).pack(
            fill="x", pady=2
        )
        ttk.Button(
            panel,
            text="Add sheet to design canvas",
            style="Card.TButton",
            command=self.add_to_design,
        ).pack(fill="x", pady=(8, 2))
        ttk.Button(
            panel,
            text="SEND SHEET TO PLOTTER",
            style="Accent.TButton",
            command=self.send_to_plotter,
        ).pack(fill="x", pady=2)
        ttk.Label(
            panel,
            text="Sending uses the cutter connection and HPGL settings from the main window. "
            "Use a pen or lifted blade for a contour proof.",
            style="Muted.TLabel",
            wraplength=275,
            justify="left",
        ).pack(anchor="w", pady=(6, 4))
        ttk.Label(panel, text="SHEET LAYERS", style="Section.TLabel").pack(anchor="w", pady=(12, 4))
        ttk.Label(
            panel,
            text="The sheet is one plotter job: grid, contours, labels, frame and title block.",
            style="Muted.TLabel",
            wraplength=275,
            justify="left",
        ).pack(anchor="w")

    def _entry_row(self, parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        row = ttk.Frame(parent, style="Panel.TFrame")
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label).pack(side="left")
        ttk.Entry(row, textvariable=variable, width=9).pack(side="right")

    def _text_row(self, parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        ttk.Label(parent, text=label).pack(anchor="w", pady=(5, 2))
        ttk.Entry(parent, textvariable=variable).pack(fill="x")

    def _combo_row(
        self,
        parent: ttk.Frame,
        label: str,
        variable: tk.StringVar,
        values,
        *,
        width: int = 10,
    ) -> None:
        row = ttk.Frame(parent, style="Panel.TFrame")
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label).pack(side="left")
        ttk.Combobox(row, textvariable=variable, values=tuple(values), state="readonly", width=width).pack(
            side="right"
        )

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-o>", lambda _event: self.import_data())
        self.root.bind("<Control-g>", lambda _event: self.generate())
        self.root.bind("<Control-e>", lambda _event: self.export_svg())
        self.root.bind("<Escape>", lambda _event: self.fit_view())

    # ------------------------------------------------------------------
    # Data and generation
    # ------------------------------------------------------------------

    def _load_sample_quiet(self) -> None:
        if not self.alive or self.dataset is not None:
            return
        try:
            dataset = generate_sample_dataset()
        except Exception as error:  # pragma: no cover - defensive UI path
            self.status_var.set(f"Sample terrain failed: {error}")
            return
        self._set_dataset(dataset, "SAMPLE TERRAIN / GENERATED")
        self.interval_var.set(self._format_interval(suggest_interval(*dataset.z_range, target_levels=20)))
        self.generate()

    def load_sample(self) -> None:
        try:
            dataset = generate_sample_dataset()
        except Exception as error:  # pragma: no cover - defensive UI path
            messagebox.showerror("Sample terrain", str(error), parent=self.root)
            return
        self._set_dataset(dataset, "SAMPLE TERRAIN / GENERATED")
        self.interval_var.set(self._format_interval(suggest_interval(*dataset.z_range, target_levels=20)))
        self.scale_var.set("Auto")
        self.title_var.set("AMBY SAMPLE TERRAIN")
        self.subtitle_var.set("SYNTHETIC SURVEY / CONTOUR DEMONSTRATION")
        self.generate()

    def import_data(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[
                ("Survey data", "*.csv *.txt *.tsv *.xyz *.asc *.dat *.xlsx *.xlsm"),
                ("Delimited text", "*.csv *.txt *.tsv *.xyz *.asc *.dat"),
                ("Excel workbook", "*.xlsx *.xlsm"),
                ("All files", "*.*"),
            ],
        )
        if not filename:
            return
        self.status_var.set(f"Reading {Path(filename).name}…")
        self.root.update_idletasks()
        try:
            dataset = read_survey_file(filename)
        except (OSError, ValueError, RuntimeError) as error:
            messagebox.showerror("Survey import", str(error), parent=self.root)
            self.status_var.set("Import failed.")
            return
        self._set_dataset(dataset, Path(filename).name)
        self.interval_var.set(
            self._format_interval(suggest_interval(*dataset.z_range, target_levels=10))
        )
        self.title_var.set(Path(filename).stem.upper().replace("_", " ")[:60])
        self.subtitle_var.set("")
        self.scale_var.set("Auto")
        self.generate()

    def _set_dataset(self, dataset, source_name: str) -> None:
        self.dataset = dataset
        self.source_name = source_name
        self.sheet = None
        self.grid = None
        self.contours = None
        self.zoom = 1.0
        self.pan_x = self.pan_y = 0.0
        self._preview_key = None
        self._preview_photo = None
        self.file_var.set(source_name.upper())
        west, south, east, north = dataset.bounds
        zmin, zmax = dataset.z_range
        self.data_stats_var.set(
            f"{dataset.count} points  •  E {west:.1f} to {east:.1f} m  •  "
            f"N {south:.1f} to {north:.1f} m  •  Z {zmin:.1f} to {zmax:.1f} m"
        )
        notes = []
        if dataset.duplicate_points:
            notes.append(f"{dataset.duplicate_points} duplicate position(s) averaged")
        if dataset.skipped_rows:
            notes.append(f"{dataset.skipped_rows} invalid row(s) skipped")
        notes.extend(dataset.notes)
        self.data_note_var.set("  •  ".join(notes))
        self._update_summary()
        self._update_levels()
        self._render_now()

    def generate(self) -> None:
        if self.dataset is None:
            messagebox.showinfo("Contour studio", "Load survey data first.", parent=self.root)
            return
        try:
            settings = self._read_settings()
        except ValueError as error:
            messagebox.showerror("Contour settings", str(error), parent=self.root)
            return
        self.status_var.set("Building triangulated surface…")
        self.root.update_idletasks()
        started = time.perf_counter()
        try:
            grid = build_surface(
                self.dataset,
                resolution=settings["resolution"],
                method=settings["method"],
                power=settings["power"],
            )
            self.status_var.set("Tracing contour lines…")
            self.root.update_idletasks()
            contours = extract_contours(
                grid,
                settings["interval"],
                index_every=settings["index_every"],
                smooth_passes=settings["smooth"],
                min_length_m=0.0,
            )
            self.status_var.set("Composing map sheet…")
            self.root.update_idletasks()
            spec = MapSpec(
                page_width_mm=settings["page_width"],
                page_height_mm=settings["page_height"],
                margin_mm=10.0,
                title=settings["title"],
                subtitle=settings["subtitle"],
                scale_denominator=settings["scale"],
                label_contours=settings["labels"],
                label_all=settings["label_all"],
                label_spacing_mm=settings["label_spacing"],
                show_grid=settings["grid"],
                show_spot_heights=settings["spot"],
                show_north_arrow=settings["north"],
                show_scale_bar=settings["scale_bar"],
                generated_on=date.today().strftime("%d %b %Y").upper(),
            )
            sheet = build_map_sheet(self.dataset, grid, contours, spec)
        except (ValueError, OverflowError) as error:
            messagebox.showerror("Contour sheet", str(error), parent=self.root)
            self.status_var.set("Generation failed.")
            return
        self.grid = grid
        self.contours = contours
        self.sheet = sheet
        self._preview_key = None
        self._preview_photo = None
        self._update_summary()
        self._update_levels()
        self._render_now()
        elapsed = time.perf_counter() - started
        self.status_var.set(
            f"Sheet ready: {grid.nx} × {grid.ny} grid, {len(contours.lines)} contour lines, "
            f"1:{sheet.stats['scale_denominator']} — {elapsed:.2f} s"
        )

    def _read_settings(self) -> dict:
        try:
            resolution = int(self.resolution_var.get())
            power = float(self.power_var.get())
            interval = float(self.interval_var.get())
            index_every = int(self.index_var.get())
            smooth = int(self.smooth_var.get())
            label_spacing = float(self.label_spacing_var.get())
        except ValueError as error:
            raise ValueError("Numeric contour settings must be valid numbers.") from error
        if interval <= 0:
            raise ValueError("Contour interval must be greater than zero.")
        if index_every < 1:
            raise ValueError("Index contour spacing must be at least one level.")
        if smooth < 0 or smooth > 8:
            raise ValueError("Smoothing passes must be between 0 and 8.")
        if label_spacing < 20:
            raise ValueError("Label spacing must be at least 20 mm.")
        method = METHOD_LABELS.get(self.method_var.get(), "tin")
        page_width, page_height = paper_size(self.paper_var.get(), self.orientation_var.get())
        scale_text = self.scale_var.get().strip().lower()
        if scale_text in ("", "auto"):
            scale = 0
        else:
            cleaned = scale_text.replace("1:", "").replace(" ", "").replace(",", "")
            try:
                scale = int(round(float(cleaned)))
            except ValueError as error:
                raise ValueError("Scale must be Auto or a number such as 1:2500.") from error
            if scale < 20:
                raise ValueError("Scale denominator must be at least 20.")
        title = self.title_var.get().strip() or "SURVEY CONTOUR PLAN"
        if len(title) > 80:
            title = title[:80]
        subtitle = self.subtitle_var.get().strip()
        if len(subtitle) > 80:
            subtitle = subtitle[:80]
        return {
            "resolution": resolution,
            "method": method,
            "power": power,
            "interval": interval,
            "index_every": index_every,
            "smooth": smooth,
            "label_spacing": label_spacing,
            "page_width": page_width,
            "page_height": page_height,
            "scale": scale,
            "title": title,
            "subtitle": subtitle,
            "labels": self.labels_var.get() or self.label_all_var.get(),
            "label_all": self.label_all_var.get(),
            "grid": self.grid_var.get(),
            "spot": self.spot_var.get(),
            "north": self.north_var.get(),
            "scale_bar": self.scale_bar_var.get(),
        }

    def auto_interval(self) -> None:
        if self.grid is not None:
            zmin, zmax = self.grid.zmin, self.grid.zmax
        elif self.dataset is not None:
            zmin, zmax = self.dataset.z_range
        else:
            return
        self.interval_var.set(
            self._format_interval(suggest_interval(zmin, zmax, target_levels=10))
        )
        if self.dataset is not None:
            self.generate()

    @staticmethod
    def _format_interval(value: float) -> str:
        if abs(value - round(value)) < 1e-9:
            return f"{int(round(value))}"
        return f"{value:g}"

    def _update_summary(self) -> None:
        if self.sheet is None:
            for variable in self.summary_vars.values():
                variable.set("—")
            self.preview_summary_var.set("No sheet generated")
            return
        stats = self.sheet.stats
        self.summary_vars["scale"].set(f"1:{stats['scale_denominator']}")
        self.summary_vars["sheet"].set(
            f"{self.sheet.spec.page_width_mm:.0f} × {self.sheet.spec.page_height_mm:.0f} mm"
        )
        self.summary_vars["map"].set(
            f"{stats['map_width_mm']:.0f} × {stats['map_height_mm']:.0f} mm"
        )
        self.summary_vars["points"].set(str(stats["point_count"]))
        self.summary_vars["elevation"].set(
            f"{stats['elevation_min']:.1f} – {stats['elevation_max']:.1f} m"
        )
        self.summary_vars["interval"].set(
            f"{stats['interval']:g} m / {stats['interval'] * stats['index_every']:g} m"
        )
        self.summary_vars["contours"].set(
            f"{stats['contour_count']} ({stats['index_count']} index)"
        )
        self.summary_vars["linework"].set(f"{stats['contour_length_m'] / 1000:.1f} km")
        self.preview_summary_var.set(
            f"1:{stats['scale_denominator']}  •  {stats['contour_count']} lines  •  "
            f"{stats['point_count']} points"
        )

    def _update_levels(self) -> None:
        if not hasattr(self, "level_tree"):
            return
        self.level_tree.delete(*self.level_tree.get_children())
        if self.contours is None:
            return
        for level, count, length in self.contours.level_summary():
            suffix = " •" if level in self.contours.index_levels else ""
            self.level_tree.insert(
                "",
                "end",
                text=f"{format_level(level, self.contours.interval)}{suffix}",
                values=(count, f"{length:.0f} m"),
            )

    # ------------------------------------------------------------------
    # Canvas rendering
    # ------------------------------------------------------------------

    def _visible_layers(self) -> set[str]:
        return {layer for layer, variable in self.layer_vars.items() if variable.get()}

    def _on_canvas_configure(self, event: tk.Event) -> None:
        if (event.width, event.height) == self._last_canvas:
            return
        self._last_canvas = (event.width, event.height)
        self._schedule_render(90)

    def _schedule_render(self, delay: int = 60) -> None:
        if self._render_after is not None:
            try:
                self.root.after_cancel(self._render_after)
            except tk.TclError:
                pass
        self._render_after = self.root.after(delay, self._render_now)

    def _render_now(self) -> None:
        self._render_after = None
        if not self.alive:
            return
        self._render_canvas()

    def _zoom_by(self, factor: float) -> None:
        self.zoom = max(0.35, min(5.0, self.zoom * factor))
        self._render_now()

    def fit_view(self) -> None:
        self.zoom = 1.0
        self.pan_x = self.pan_y = 0.0
        self._render_now()

    def _on_canvas_wheel(self, event: tk.Event) -> None:
        if self.sheet is None:
            return
        factor = 1.12 if event.delta > 0 else 0.89
        self.zoom = max(0.35, min(5.0, self.zoom * factor))
        self._render_now()

    def _pan_start(self, event: tk.Event) -> None:
        if self.sheet is None:
            return
        self._pan_anchor = (event.x, event.y)
        self._pan_origin = (self.pan_x, self.pan_y)
        self.canvas.config(cursor="fleur")

    def _pan_move(self, event: tk.Event) -> None:
        if self._pan_anchor is None:
            return
        self.pan_x = self._pan_origin[0] + event.x - self._pan_anchor[0]
        self.pan_y = self._pan_origin[1] + event.y - self._pan_anchor[1]
        self._render_now()

    def _pan_end(self, _event: tk.Event) -> None:
        self._pan_anchor = None
        self.canvas.config(cursor="crosshair")

    def _page_transform(self) -> tuple[float, float, float]:
        canvas_width = max(self.canvas.winfo_width(), 200)
        canvas_height = max(self.canvas.winfo_height(), 200)
        page_width = self.sheet.spec.page_width_mm if self.sheet else 420.0
        page_height = self.sheet.spec.page_height_mm if self.sheet else 297.0
        margin = 42
        base = min(
            (canvas_width - margin) / page_width,
            (canvas_height - margin) / page_height,
        )
        scale = max(0.05, base * self.zoom)
        left = (canvas_width - page_width * scale) / 2.0 + self.pan_x
        top = (canvas_height - page_height * scale) / 2.0 + self.pan_y
        self._page_geometry = (left, top, scale)
        return left, top, scale

    def _render_canvas(self) -> None:
        if not hasattr(self, "canvas"):
            return
        self.canvas.delete("all")
        left, top, scale = self._page_transform()
        if self.sheet is None:
            page_width, page_height = 420.0, 297.0
            self._draw_page_sheet(left, top, scale, page_width, page_height)
            self.canvas.create_text(
                left + page_width * scale / 2,
                top + page_height * scale / 2 - 12,
                text="CONTOUR STUDIO",
                fill="#334050",
                font=("Segoe UI Semibold", 20),
            )
            self.canvas.create_text(
                left + page_width * scale / 2,
                top + page_height * scale / 2 + 20,
                text="Load a survey CSV / XLSX, or press “Load sample” to generate a demonstration sheet.",
                fill="#5c6a7a",
                font=("Segoe UI", 10),
            )
            self.zoom_label.config(text=f"{self.zoom * 100:.0f}%")
            return
        page_width = self.sheet.spec.page_width_mm
        page_height = self.sheet.spec.page_height_mm
        self._draw_page_sheet(left, top, scale, page_width, page_height)
        self._draw_preview_image(left, top, scale)
        self._draw_sheet_paths(left, top, scale)
        self.zoom_label.config(text=f"{self.zoom * 100:.0f}%")

    def _draw_page_sheet(
        self,
        left: float,
        top: float,
        scale: float,
        page_width: float,
        page_height: float,
    ) -> None:
        shadow = 7
        self.canvas.create_rectangle(
            left + shadow,
            top + shadow,
            left + page_width * scale + shadow,
            top + page_height * scale + shadow,
            fill="#05080c",
            outline="",
        )
        self.canvas.create_rectangle(
            left,
            top,
            left + page_width * scale,
            top + page_height * scale,
            fill="#f6f3ea",
            outline="#6e7b8a",
            width=1,
        )

    def _draw_preview_image(self, left: float, top: float, scale: float) -> None:
        frame_left, frame_top, frame_right, frame_bottom = self.sheet.frame
        px0 = int(round(left + frame_left * scale))
        py0 = int(round(top + frame_top * scale))
        px1 = int(round(left + frame_right * scale))
        py1 = int(round(top + frame_bottom * scale))
        width = max(8, px1 - px0)
        height = max(8, py1 - py0)
        key = (id(self.sheet), width, height)
        if key != self._preview_key:
            self._preview_key = key
            self._preview_photo = None
            if self._preview_after is not None:
                try:
                    self.root.after_cancel(self._preview_after)
                except tk.TclError:
                    pass
            self._preview_after = self.root.after(
                160, lambda: self._build_preview(key, width, height)
            )
        if self._preview_photo is not None:
            self.canvas.create_image(px0, py0, anchor="nw", image=self._preview_photo)
        else:
            self.canvas.create_rectangle(
                px0, py0, px0 + width, py0 + height, fill="#e8e4d8", outline=""
            )
            self.canvas.create_text(
                px0 + width / 2,
                py0 + height / 2,
                text="RENDERING TERRAIN…",
                fill="#6a6a63",
                font=("Segoe UI Semibold", 10),
            )

    def _build_preview(self, key, width: int, height: int) -> None:
        self._preview_after = None
        if not self.alive or self.sheet is None or key != self._preview_key:
            return
        try:
            image = render_preview(self.sheet, width, height)
            photo = tk.PhotoImage(width=image.width, height=image.height)
            photo.put(image.tk_data())
        except Exception as error:  # pragma: no cover - defensive UI path
            self.status_var.set(f"Preview failed: {error}")
            return
        self._preview_photo = photo
        self._render_canvas()

    def _draw_sheet_paths(self, left: float, top: float, scale: float) -> None:
        enabled = self._visible_layers()
        for layer in LAYER_ORDER:
            if layer not in enabled:
                continue
            color, stroke_mm, dash = STROKE_STYLES[layer]
            width = 1
            if layer == "index_contours":
                width = 2
            elif layer == "frame":
                width = 2
            if layer == "grid":
                width = 1
            dash_pattern = (2, 3) if layer == "grid" else None
            for path in self.sheet.layers.get(layer, []):
                if len(path) < 2:
                    continue
                coords = []
                for x, y in path:
                    coords.append(left + x * scale)
                    coords.append(top + y * scale)
                self.canvas.create_line(
                    *coords,
                    fill=color,
                    width=width,
                    capstyle="round",
                    joinstyle="round",
                    dash=dash_pattern,
                )

    def _on_canvas_motion(self, event: tk.Event) -> None:
        if self.sheet is None:
            return
        left, top, scale = self._page_geometry
        sheet_x = (event.x - left) / scale
        sheet_y = (event.y - top) / scale
        if not self.sheet.transform.contains(sheet_x, sheet_y):
            self.cursor_var.set("")
            return
        x, y = self.sheet.transform.to_data(sheet_x, sheet_y)
        value = self.grid.value_at(x, y) if self.grid else None
        elevation = f"{value:.2f} m" if value is not None else "outside surface"
        self.cursor_var.set(f"E {x:.2f}   N {y:.2f}   Z {elevation}")

    # ------------------------------------------------------------------
    # Export and integration
    # ------------------------------------------------------------------

    def _require_sheet(self) -> bool:
        if self.sheet is None:
            messagebox.showinfo("Contour studio", "Generate a contour sheet first.", parent=self.root)
            return False
        return True

    def _default_name(self, suffix: str) -> str:
        stem = re.sub(r"[^a-z0-9]+", "-", self.sheet.spec.title.casefold()).strip("-")
        return f"{stem or 'contour-sheet'}{suffix}"

    def export_svg(self) -> None:
        if not self._require_sheet():
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".svg",
            initialfile=self._default_name(".svg"),
            filetypes=[("SVG files", "*.svg")],
        )
        if not destination:
            return
        try:
            self.sheet.write_svg(destination, visible=self._visible_layers())
        except (OSError, ValueError) as error:
            messagebox.showerror("Export SVG", str(error), parent=self.root)
            return
        self.status_var.set(f"Exported {Path(destination).name}.")

    def export_hpgl(self) -> None:
        if not self._require_sheet():
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".hpgl",
            initialfile=self._default_name(".hpgl"),
            filetypes=[("HPGL files", "*.hpgl *.plt"), ("All files", "*.*")],
        )
        if not destination:
            return
        try:
            builder = self.app._builder()
        except ValueError as error:
            messagebox.showerror("HPGL settings", str(error), parent=self.root)
            return
        try:
            self.sheet.write_hpgl(
                destination,
                builder=builder,
                optimize=True,
                visible=self._visible_layers(),
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Export HPGL", str(error), parent=self.root)
            return
        self.status_var.set(f"Exported {Path(destination).name}.")

    def add_to_design(self) -> None:
        if not self._require_sheet():
            return
        try:
            self.app.add_contour_map(self.sheet, self._visible_layers())
        except ValueError as error:
            messagebox.showerror("Add to design", str(error), parent=self.root)
            return
        self.status_var.set("Contour sheet added to the design canvas.")
        self.app.root.lift()

    def send_to_plotter(self) -> None:
        if not self._require_sheet():
            return
        try:
            self.app.send_contour_sheet(self.sheet, self._visible_layers())
        except ValueError as error:
            messagebox.showerror("Send contour sheet", str(error), parent=self.root)
            return
        self.status_var.set("Plot command sent. Completion is not confirmed by the cutter.")

    def lift(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def close(self) -> None:
        if not self.alive:
            return
        self.alive = False
        if self._render_after is not None:
            try:
                self.root.after_cancel(self._render_after)
            except tk.TclError:
                pass
        if self._preview_after is not None:
            try:
                self.root.after_cancel(self._preview_after)
            except tk.TclError:
                pass
        self.app._contour_studio = None
        self.root.destroy()
