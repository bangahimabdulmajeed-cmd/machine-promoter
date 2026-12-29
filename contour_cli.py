"""Command-line contour plotter for AMBY TRACES.

Examples
--------
Create the bundled sample survey file::

    python contour_cli.py --make-sample sample_data/amby_survey.csv

Plot an A3 contour sheet from a survey CSV::

    python contour_cli.py survey.csv --interval 5 --page A3 --scale auto \
        --svg site-contours.svg --hpgl site-contours.hpgl

Inspect the computed sheet without writing files::

    python contour_cli.py survey.csv --interval 10 --info
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.contour_engine import extract_contours, suggest_interval
from core.hpgl import HPGLBuilder
from core.map_sheet import MapSpec, build_map_sheet, paper_size, write_map_hpgl, write_map_svg
from core.sample_terrain import generate_sample_dataset, write_sample_csv
from core.surface import build_surface
from core.survey import read_survey_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contour_cli",
        description="Generate labelled survey contours and plotter-ready SVG/HPGL sheets.",
    )
    parser.add_argument("input", nargs="?", help="Survey CSV/TXT/XLSX with X, Y, Z columns.")
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Use the built-in synthetic terrain instead of an input file.",
    )
    parser.add_argument(
        "--make-sample",
        metavar="PATH",
        help="Write the built-in sample survey CSV to PATH and exit.",
    )
    parser.add_argument("--interval", type=float, default=0.0, help="Contour interval in metres (0 = automatic).")
    parser.add_argument("--index-every", type=int, default=5, help="One index contour every N levels.")
    parser.add_argument("--resolution", type=int, default=200, help="Grid cells across the long site dimension.")
    parser.add_argument("--method", choices=("tin", "idw"), default="tin", help="Surface interpolation method.")
    parser.add_argument("--power", type=float, default=2.0, help="IDW distance power.")
    parser.add_argument("--smooth", type=int, default=2, help="Contour smoothing passes (0-8).")
    parser.add_argument("--page", default="A3", help="Paper size: A4, A3, A2, A1, A0, LETTER, TABLOID.")
    parser.add_argument("--orientation", choices=("landscape", "portrait"), default="landscape")
    parser.add_argument("--scale", default="auto", help="auto or a denominator such as 1:5000 / 5000.")
    parser.add_argument("--title", default="SURVEY CONTOUR PLAN")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--no-grid", action="store_true", help="Hide the coordinate grid.")
    parser.add_argument("--no-labels", action="store_true", help="Hide contour elevation labels.")
    parser.add_argument("--label-all", action="store_true", help="Label every contour, not just index contours.")
    parser.add_argument("--no-spot-heights", action="store_true")
    parser.add_argument("--no-north-arrow", action="store_true")
    parser.add_argument("--no-scale-bar", action="store_true")
    parser.add_argument("--svg", metavar="PATH", help="Write an SVG sheet.")
    parser.add_argument("--hpgl", metavar="PATH", help="Write an HPGL plotter file.")
    parser.add_argument("--hpgl-units", type=float, default=40.0, help="HPGL units per millimetre.")
    parser.add_argument("--speed", type=int, default=10, help="HPGL pen speed (1-20).")
    parser.add_argument("--force", type=int, default=10, help="HPGL pen force (1-20).")
    parser.add_argument("--info", action="store_true", help="Print surface and sheet statistics.")
    return parser


def parse_scale(text: str) -> int:
    cleaned = text.strip().casefold()
    if cleaned in ("", "auto"):
        return 0
    cleaned = cleaned.replace("1:", "").replace(" ", "").replace(",", "")
    try:
        value = int(round(float(cleaned)))
    except ValueError as error:
        raise ValueError("Scale must be 'auto' or a denominator such as 1:5000.") from error
    if value < 20:
        raise ValueError("Scale denominator must be at least 20.")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.make_sample:
        target = write_sample_csv(args.make_sample)
        print(f"Wrote sample survey: {target}")
        return 0

    try:
        if args.input:
            dataset = read_survey_file(args.input)
        else:
            dataset = generate_sample_dataset()
            if not args.sample:
                print("No input file supplied; using the built-in sample terrain.")
        page_width, page_height = paper_size(args.page, args.orientation)
        grid = build_surface(
            dataset,
            resolution=args.resolution,
            method=args.method,
            power=args.power,
        )
        interval = args.interval or suggest_interval(grid.zmin, grid.zmax, target_levels=10)
        contours = extract_contours(
            grid,
            interval,
            index_every=args.index_every,
            smooth_passes=args.smooth,
        )
        spec = MapSpec(
            page_width_mm=page_width,
            page_height_mm=page_height,
            title=args.title,
            subtitle=args.subtitle,
            scale_denominator=parse_scale(args.scale),
            label_contours=not args.no_labels,
            label_all=args.label_all,
            show_grid=not args.no_grid,
            show_spot_heights=not args.no_spot_heights,
            show_north_arrow=not args.no_north_arrow,
            show_scale_bar=not args.no_scale_bar,
        )
        sheet = build_map_sheet(dataset, grid, contours, spec)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    west, south, east, north = dataset.bounds
    stats = sheet.stats
    print(f"Survey: {dataset.count} points  E {west:.1f}-{east:.1f}  N {south:.1f}-{north:.1f}  Z {dataset.z_range[0]:.2f}-{dataset.z_range[1]:.2f} m")
    print(f"Surface: {grid.nx} x {grid.ny} node grid ({grid.method.upper()})")
    print(
        f"Contours: {stats['contour_count']} lines at {stats['interval']:g} m "
        f"(index every {stats['index_every']}; {stats['index_count']} index lines); "
        f"{stats['contour_length_m'] / 1000:.2f} km of linework"
    )
    print(
        f"Sheet: {spec.page_width_mm:.0f} x {spec.page_height_mm:.0f} mm, "
        f"1:{stats['scale_denominator']}, map frame {stats['map_width_mm']:.1f} x {stats['map_height_mm']:.1f} mm"
    )
    print(f"Layers: {', '.join(f'{name} {len(paths)}' for name, paths in sheet.layers.items() if paths)}")

    if args.svg:
        try:
            write_map_svg(sheet, args.svg)
        except (OSError, ValueError) as error:
            print(f"error: could not write SVG: {error}", file=sys.stderr)
            return 2
        print(f"Wrote SVG: {Path(args.svg).resolve()}")
    if args.hpgl:
        try:
            builder = HPGLBuilder(scale=args.hpgl_units, speed=args.speed, force=args.force)
            write_map_hpgl(sheet, args.hpgl, builder=builder)
        except (OSError, ValueError) as error:
            print(f"error: could not write HPGL: {error}", file=sys.stderr)
            return 2
        print(f"Wrote HPGL: {Path(args.hpgl).resolve()}")
    if args.info or not (args.svg or args.hpgl):
        print("Contour levels:")
        for level, count, length in contours.level_summary():
            index = " *" if level in contours.index_levels else ""
            print(f"  {level:10.3f} m  {count:3d} line(s)  {length:8.1f} m{index}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
