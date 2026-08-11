# SVG Inlay Preparer

This command-line program converts common filled SVG shapes to paths, follows SVG
document paint order, and subtracts every shape painted later from the filled
geometry behind it. The resulting filled paths do not overlap and render like the
original for the supported feature set.

## Install and run

Python 3.10 or newer is required.

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e .
svg-prepare-inlays example.svg prepared.svg
```

Or run it without installing the command:

```sh
python svg_prepare_inlays.py example.svg prepared.svg
```

Use `--tolerance 0.05` for more accurate curve approximation (and larger output),
and `--precision 5` to retain more coordinate digits.

### Optional CNC corner rounding

Pass `--corner-radius` followed by a radius in millimetres:

```sh
svg-prepare-inlays drawing.svg inlay.svg --corner-radius 1.5875
```

Without this switch, corners are left as they were in the input. With it, the
program rounds convex corners on the exposed silhouette of the complete drawing.
It does not round a boundary or corner where another filled part of the drawing
is behind it. This preserves the exact mating lines between adjacent inlay pieces.

When the SVG has a `viewBox` and a physical `width`/`height` (`mm`, `cm`, `in`,
`pt`, `pc`, or `px`), those values determine the millimetre scale. Otherwise the
standard SVG scale of 96 user units per inch is used. Non-uniform physical scaling
is rejected because it would turn a circular tool radius into an ellipse.

The operation is equivalent to rounding the combined silhouette inward and then
clipping every flattened color piece to that rounded silhouette. A radius larger
than the drawing's narrow features can erase those features and is rejected if it
erases the entire drawing.

### Optional color separation

Add `--separation` to produce laser/CNC-ready companion files:

```sh
svg-prepare-inlays drawing.svg foo.svg --separation
```

This always writes the requested full-color `foo.svg`, plus:

- `foo-<color>.svg` for every solid fill color, containing outlines of all pieces
  of that color. The outlines have no fill and use the source color as their stroke.
- `foo-background.svg`, containing the union silhouette as one black path for
  carving the inlay socket.

**Internet requirement:** human-readable color filenames require an active internet
connection. With `--separation`, the program sends the drawing's RGB color values
to the [Color Pizza color-name API](https://api.color.pizza/v1/docs/) to find the
nearest curated names. No SVG geometry or drawing file is sent to the service.

The separated SVG files can still be created offline. If the computer is offline,
Color Pizza does not respond within five seconds, or no usable name is returned,
the filename uses nine zero-padded decimal RGB digits instead. For example, RGB
`(255, 0, 128)` becomes `foo-255000128.svg`. If two names collide, the RGB digits
are appended. Hex colors, `rgb()`/`rgba()`, percentages, and the basic SVG named
colors are supported. Paint servers such as gradients are skipped with a warning.

The separated color files contain clean, globally positioned outline paths and
retain the original SVG page size and `viewBox`. The full-color output remains
filled, and the background silhouette remains a solid black filled path.
`--separation` can be combined with `--corner-radius`; the background and every
color file then share the same rounded outer silhouette and unchanged internal
mating boundaries.

## Supported behavior

- `path`, `rect` (including rounded corners), `circle`, `ellipse`, `polygon`,
  `polyline`, and `line` are parsed; filled geometry is emitted as `path`.
- Nested `translate`, `scale`, `rotate`, `skewX`, `skewY`, and `matrix`
  transforms are baked into path coordinates.
- Basic inherited/presentation styles, `fill-rule`, visibility, and opacity are
  considered. Element attributes and inline styles are preserved, including fill
  and stroke paint.
- Curves and arcs are adaptively polygonized. Boolean operations use Shapely/GEOS.

## Deliberate limitations

The tool targets ordinary, static, filled artwork—not the whole SVG rendering
model. CSS stylesheets and selectors, gradients as geometry, markers, `<use>`,
text, images, clipping paths, masks, filters, patterns, blend modes, and animation
are not evaluated. Unsupported elements remain in the file but are not treated as
occluders. A warning is printed for common unsupported painted elements.



Strokes are preserved as styling but their swept outlines are not included in
Boolean subtraction, so visible strokes can still overlap. Convert strokes to
paths in a vector editor first when strict non-overlap includes strokes. Group
opacity and compositing can differ after subdivision. Percentage/CSS/calc lengths
and viewport-dependent units are unsupported. Degenerate or unfilled open shapes
are preserved rather than rewritten.

For best results, first expand text, `<use>` references, strokes, masks, and clips
to ordinary filled paths in an SVG editor.

## Test

```sh
python -m unittest -v
```

The included `example.svg` has three overlapping shapes; the test verifies both
area subtraction, transformed coordinates, optional rounding, millimetre scaling,
and preservation of internal piece boundaries.

## Author, license, and development disclosure

Copyright © 2026 James Walker.

SVG Inlay Preparer is free software licensed under the GNU General Public License,
version 3 or (at your option) any later version (`GPL-3.0-or-later`). See
[`LICENSE`](LICENSE) for the complete license terms. The software is provided
without warranty, as described by the license.

ChatGPT by OpenAI was used to assist James Walker in the creation of this
software. James Walker is the author and copyright holder.
