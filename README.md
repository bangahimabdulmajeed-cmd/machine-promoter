# AMBY TRACES

A desktop vector workspace for the plotter, with a **real survey contour
engine**: import X/Y/Z survey shots, triangulate the surface, trace labelled
contour lines, lay out a scaled topographic sheet, and send it to a pen plotter
as HPGL — or export it as a record SVG.

Two tools share one codebase:

* **Contour Studio** — survey points → triangulated surface → labelled contour
  sheet → SVG / HPGL / plotter.
* **Design & Cut** — import SVG artwork, edit objects and layers, and drive a
  cutter with manual-registration contour cutting.

## Setup

Use Python 3.11 or newer. Install dependencies and launch:

```powershell
python -m pip install -r requirements.txt
python main.py
```

`openpyxl` is only needed for Excel `.xlsx` survey imports; CSV/TXT work with
the standard library alone.

## Contour Studio

Open it from the main window's **Contour studio** button, or run the CLI
described below. On launch it loads the bundled synthetic terrain so you can
see a finished sheet immediately.

### Survey data

Import CSV, TSV, whitespace-delimited text, or Excel. The importer recognises
Easting/Northing/Elevation columns in any order, with or without a header, plus
an optional point id. A headerless `point id, easting, northing, elevation`
layout is detected automatically. Duplicate plan positions are averaged and
invalid rows are skipped.

### Pipeline

1. **Data** — import a survey file or use the sample terrain.
2. **Surface** — triangulate (TIN, the survey standard: the surface passes
   through every shot) or interpolate with inverse-distance weighting (IDW).
   Choose the grid resolution.
3. **Contours** — pick an interval (or auto), index spacing, smoothing, and
   labelling. Index contours are drawn heavier and labelled with a gap in the
   line; optional spot heights mark local summits.
4. **Sheet** — choose paper, orientation, scale (auto or `1:N`), title block,
   coordinate grid, north arrow and scale bar.
5. **Export / plot** — write SVG, write HPGL, add the sheet to the design
   canvas, or send it straight to the connected plotter. All linework is
   vector, so the print is resolution-independent and plotter-ready.

The sheet carries a neatline, coordinate grid with tick labels, hypsometric
preview tint, a north arrow, a scale bar, spot heights, and a title block with
scale, contour interval, point count, and elevation range.

### Command line

```powershell
# Write the bundled sample survey
python contour_cli.py --make-sample sample_data/amby_survey.csv

# Plot a contour sheet from any survey CSV
python contour_cli.py survey.csv --interval 5 --page A3 --scale auto `
    --svg site-contours.svg --hpgl site-contours.hpgl

# Just inspect the computed surface and levels
python contour_cli.py survey.csv --interval 10 --info
```

See `python contour_cli.py --help` for all options (TIN/IDW, resolution,
smoothing, labels, grid, paper, orientation, HPGL units/speed/force).

### Sample terrain

`core/sample_terrain.py` generates a deterministic rolling landscape — two
hills, a ridge, and a stream valley — with irregular survey sampling.
`sample_data/amby_survey.csv` is the pre-generated copy.

## File manager

The separate file manager automatically organises visible files directly inside
the Windows Desktop, Downloads, Documents, Pictures, Videos, and Music folders
when it is open. It sorts files into `Sorted` category folders every 30 seconds,
does not scan subfolders or delete files, and keeps an undo history. Launch it
with `python -m file_manager` or double-click `Run File Manager.bat`.

## Design and manual contour-cut workflow

1. Open one or more SVG files containing path elements. Imported paths become
   separate editable objects. Drag on the canvas; use Ctrl-click/Shift-click or
   the object list to select multiple objects.
2. Add vector text (built-in single-stroke A-Z, 0-9 font), rectangles, and
   ellipses. Resize one selected object by width or height, duplicate with
   Ctrl+D, delete with Delete, and align multiple objects to the left.
3. Add layers, assign objects to layers, choose cut/draw/score organisation,
   hide layers, or lock them against editing. The canvas colours distinguish
   these operation labels.
4. Set work-area dimensions in millimetres. The canvas supports zoom and fit.
5. Export the registration sheet and print at 100% / actual size. Red crosses
   are manual alignment references; black paths are the artwork.
6. Open **Job setup & preview** to set media size, start position, origin,
   rotation, mirroring, copy count, spacing, travel order, and closed-path
   overcut. Review the media preview, then explicitly confirm before sending.
   The test-square and direct send controls are also available.
7. Save an editable `.amby` project with **Save project**, or export the visible
   artwork as a plain SVG with **Export SVG**.

This is manual alignment, not optical registration: the KH-720 label and the
reported lack of an optical reader mean the application cannot detect marks or
correct sheet skew automatically. The four crosses are printed in a 10 mm
border around the configured work area. Align the top-left cross with the
plotter origin; the cut coordinates correspond to the area inside the crosses.

## Hardware and limitations

The current implemented adapter is generic HPGL over serial (Windows COM ports
and macOS/Linux serial device paths). The KH-720's serial settings, HPGL dialect,
force/speed commands, and origin behaviour have not been verified against the
actual machine. Confirm those settings with cutter documentation and test with
the blade lifted or a safe pen before cutting material. The app does not
interpret cutter responses.

The driver registry is an extension point, not universal cutter compatibility.
GP-GL and the operating-system vendor-printer adapters are listed as planned
but are not implemented. AMBY TRACES does not copy or bundle drivers from
commercial cutter programs; vendor drivers must be installed and licensed by
the user, and an adapter still needs the relevant documented protocol.

Cut/draw/score layer types are currently organisational and preview labels.
The generic HPGL adapter uses one tool profile for every layer, so selecting a
layer mode does not change the cutter's blade, tool, speed, or force. Those
per-operation controls require an appropriate, verified cutter adapter.

The SVG parser handles `<path>` elements and root `viewBox` scaling. It flattens
curves to sampled points; nested SVG transforms and non-path shapes are not
converted. Layers and whole-object editing are supported; node-level path
editing is not implemented. Cut-job transformations are applied to the
prepared output and do not alter the saved artwork.

### Contour-surface caveats

* TIN interpolation passes through every survey shot, but the interpolated
  footprint is the triangulation (a convex hull for a simple point set), so
  contours may extend across a concave or unsampled area between boundary
  shots. Add enough boundary and breakline shots to define the true site edge.
* Contour smoothing rounds sharp TIN facets; it is a cartographic refinement,
  not a change to the surveyed elevations.
* A contour interval larger than the elevation range produces no lines; use a
  smaller interval. Flat or collinear input is rejected.

## Testing

```powershell
python -m unittest discover -s tests -v
```

The suite covers survey import, TIN/IDW interpolation, contour extraction,
labelling, sheet layout, SVG/HPGL export, and the CLI.
