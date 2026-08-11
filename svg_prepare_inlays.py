# SVG Inlay Preparer - prepare SVG artwork for CNC and laser-cut wood inlays.
# Copyright (C) 2026 James Walker
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#
# ChatGPT by OpenAI was used to assist in the creation of this software.

"""Prepare SVG artwork as non-overlapping geometry for CNC and laser inlays."""

from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path as FilePath

from lxml import etree
from shapely.geometry import GeometryCollection, LineString, MultiPolygon, Polygon
from shapely.ops import polygonize, unary_union
from svgpathtools import Arc, CubicBezier, Line, Path, QuadraticBezier, parse_path

SVG = "http://www.w3.org/2000/svg"
NS = f"{{{SVG}}}"
SUPPORTED = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
STYLE_KEYS = {"fill", "fill-rule", "fill-opacity", "opacity", "display", "visibility",
              "stroke", "stroke-width", "stroke-opacity", "vector-effect"}
DEFAULT_STYLE = {"fill": "black", "fill-rule": "nonzero", "fill-opacity": "1",
                 "opacity": "1", "display": "inline", "visibility": "visible",
                 "stroke": "none", "stroke-width": "1", "stroke-opacity": "1"}
NUMBER = r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
MM_PER_UNIT = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4/72,
               "pc": 25.4/6, "px": 25.4/96, "": 25.4/96}
SIMPLE_COLORS = {
    "black": (0,0,0), "silver": (192,192,192), "gray": (128,128,128),
    "white": (255,255,255), "maroon": (128,0,0), "red": (255,0,0),
    "purple": (128,0,128), "fuchsia": (255,0,255), "green": (0,128,0),
    "lime": (0,255,0), "olive": (128,128,0), "yellow": (255,255,0),
    "navy": (0,0,128), "blue": (0,0,255), "teal": (0,128,128),
    "aqua": (0,255,255), "orange": (255,165,0),
}


@dataclass
class Item:
    element: etree._Element
    geometry: object
    style: dict[str, str]


def mul(a, b):
    """Compose SVG affine matrices: result applies b, then a."""
    aa, ab, ac, ad, ae, af = a
    ba, bb, bc, bd, be, bf = b
    return (aa*ba+ac*bb, ab*ba+ad*bb, aa*bc+ac*bd, ab*bc+ad*bd,
            aa*be+ac*bf+ae, ab*be+ad*bf+af)


def transform_matrix(value: str | None):
    out = (1., 0., 0., 1., 0., 0.)
    for name, raw in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", value or ""):
        v = [float(x) for x in re.findall(NUMBER, raw)]
        name = name.lower()
        if name == "matrix" and len(v) == 6: m = tuple(v)
        elif name == "translate" and v: m = (1, 0, 0, 1, v[0], v[1] if len(v)>1 else 0)
        elif name == "scale" and v: m = (v[0], 0, 0, v[1] if len(v)>1 else v[0], 0, 0)
        elif name == "rotate" and v:
            c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            r = (c, s, -s, c, 0, 0)
            if len(v) >= 3:
                m = mul((1,0,0,1,v[1],v[2]), mul(r, (1,0,0,1,-v[1],-v[2])))
            else: m = r
        elif name == "skewx" and v: m = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewy" and v: m = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else: continue
        out = mul(out, m)
    return out


def xy(m, z: complex):
    a,b,c,d,e,f = m
    return (a*z.real+c*z.imag+e, b*z.real+d*z.imag+f)


def styles(el, inherited):
    result = dict(inherited)
    inline = {}
    for declaration in (el.get("style") or "").split(";"):
        if ":" in declaration:
            k, v = declaration.split(":", 1); inline[k.strip()] = v.strip()
    for key in STYLE_KEYS:
        if el.get(key) is not None: result[key] = el.get(key)
        if key in inline: result[key] = inline[key]
    return result


def num(el, key, default=0.):
    value = el.get(key)
    if value is None: return default
    match = re.match(NUMBER, value.strip())
    if not match: raise ValueError(f"non-numeric {key}={value!r}")
    return float(match.group())


def element_path(el):
    tag = etree.QName(el).localname
    if tag == "path": return parse_path(el.get("d") or "")
    if tag in {"polygon", "polyline"}:
        vals = [float(x) for x in re.findall(NUMBER, el.get("points") or "")]
        pts = [complex(vals[i], vals[i+1]) for i in range(0, len(vals)-1, 2)]
        if len(pts) < 2: return Path()
        segs = [Line(a,b) for a,b in zip(pts, pts[1:])]
        if tag == "polygon" and pts[-1] != pts[0]: segs.append(Line(pts[-1], pts[0]))
        return Path(*segs)
    if tag == "line": return Path(Line(complex(num(el,"x1"),num(el,"y1")), complex(num(el,"x2"),num(el,"y2"))))
    if tag == "rect":
        x,y,w,h = num(el,"x"),num(el,"y"),num(el,"width"),num(el,"height")
        if w <= 0 or h <= 0: return Path()
        rx = min(num(el,"rx", num(el,"ry",0)), w/2); ry = min(num(el,"ry", rx), h/2)
        if rx == 0 or ry == 0:
            p=[complex(x,y),complex(x+w,y),complex(x+w,y+h),complex(x,y+h)]
            return Path(*(Line(p[i],p[(i+1)%4]) for i in range(4)))
        return parse_path(f"M{x+rx},{y} H{x+w-rx} A{rx},{ry} 0 0 1 {x+w},{y+ry} V{y+h-ry} A{rx},{ry} 0 0 1 {x+w-rx},{y+h} H{x+rx} A{rx},{ry} 0 0 1 {x},{y+h-ry} V{y+ry} A{rx},{ry} 0 0 1 {x+rx},{y} Z")
    if tag in {"circle", "ellipse"}:
        cx,cy=num(el,"cx"),num(el,"cy"); rx=num(el,"r") if tag=="circle" else num(el,"rx"); ry=rx if tag=="circle" else num(el,"ry")
        return parse_path(f"M{cx-rx},{cy} A{rx},{ry} 0 1 0 {cx+rx},{cy} A{rx},{ry} 0 1 0 {cx-rx},{cy} Z") if rx>0 and ry>0 else Path()
    return Path()


def flatten_segment(seg, matrix, tolerance):
    p0, p1 = xy(matrix, seg.point(0)), xy(matrix, seg.point(1))
    points = [p0]
    def visit(t0, a, t1, b, depth=0):
        tm=(t0+t1)/2; mid=xy(matrix, seg.point(tm))
        chord=((a[0]+b[0])/2,(a[1]+b[1])/2)
        if depth < 18 and math.hypot(mid[0]-chord[0], mid[1]-chord[1]) > tolerance:
            visit(t0,a,tm,mid,depth+1); visit(tm,mid,t1,b,depth+1)
        else: points.append(b)
    visit(0,p0,1,p1)
    return points


def rings_from_path(path, matrix, tolerance):
    rings=[]
    for sub in path.continuous_subpaths():
        pts=[]
        for seg in sub:
            part=flatten_segment(seg,matrix,tolerance)
            pts.extend(part if not pts else part[1:])
        if len(pts)>=3:
            if pts[0] != pts[-1]: pts.append(pts[0])  # SVG fill implicitly closes subpaths
            rings.append(pts)
    return rings


def winding(point, ring):
    x,y=point; n=0
    for (x1,y1),(x2,y2) in zip(ring,ring[1:]):
        if y1<=y<y2 and (x2-x1)*(y-y1)-(x-x1)*(y2-y1)>0: n+=1
        elif y2<=y<y1 and (x2-x1)*(y-y1)-(x-x1)*(y2-y1)<0: n-=1
    return n


def filled_geometry(rings, rule):
    if not rings: return GeometryCollection()
    lines=unary_union([LineString(r) for r in rings])
    faces=[]
    for face in polygonize(lines):
        p=face.representative_point().coords[0]
        winds=[winding(p,r) for r in rings]
        if (sum(abs(w) for w in winds)%2 if rule=="evenodd" else sum(winds)!=0): faces.append(face)
    return unary_union(faces) if faces else GeometryCollection()


def fmt(value, precision):
    s=f"{value:.{precision}f}".rstrip("0").rstrip(".")
    return "0" if s in {"-0",""} else s


def geometry_d(geometry, precision):
    polygons=[]
    if isinstance(geometry, Polygon): polygons=[geometry]
    elif isinstance(geometry, MultiPolygon): polygons=list(geometry.geoms)
    elif hasattr(geometry,"geoms"): polygons=[g for g in geometry.geoms if isinstance(g,Polygon)]
    chunks=[]
    for poly in polygons:
        for ring in [poly.exterior, *poly.interiors]:
            pts=list(ring.coords)
            if len(pts)>1:
                chunks.append("M"+" L".join(f"{fmt(x,precision)},{fmt(y,precision)}" for x,y in pts[:-1])+" Z")
    return " ".join(chunks)


def opacity(style, key):
    try: return float(style.get(key,"1").rstrip("%"))/(100 if "%" in style.get(key,"1") else 1)
    except ValueError: return 1


def physical_mm(value):
    """Return an SVG absolute length in millimetres, or None for relative units."""
    if not value: return None
    match=re.fullmatch(rf"\s*({NUMBER})\s*([A-Za-z]*)\s*",value)
    if not match or match.group(2).lower() not in MM_PER_UNIT: return None
    return float(match.group(1))*MM_PER_UNIT[match.group(2).lower()]


def user_units_per_mm(root):
    """Determine drawing user units per physical mm from viewBox and page size."""
    viewbox=[float(x) for x in re.findall(NUMBER,root.get("viewBox") or "")]
    width_mm,height_mm=physical_mm(root.get("width")),physical_mm(root.get("height"))
    scales=[]
    if len(viewbox)==4 and width_mm and width_mm>0: scales.append(viewbox[2]/width_mm)
    if len(viewbox)==4 and height_mm and height_mm>0: scales.append(viewbox[3]/height_mm)
    if len(scales)==2 and not math.isclose(scales[0],scales[1],rel_tol=1e-3):
        raise ValueError("corner rounding requires an isotropic viewBox/page scale")
    return sum(scales)/len(scales) if scales else 96/25.4


def round_exposed_silhouette(geometries, radius):
    """Round exposed convex corners without changing boundaries between pieces."""
    if radius<=0 or not geometries: return geometries
    silhouette=unary_union(geometries)
    inset=silhouette.buffer(-radius,join_style="round")
    if inset.is_empty:
        raise ValueError("corner radius is too large for the drawing's narrowest regions")
    rounded=inset.buffer(radius,join_style="round")
    return [geometry.intersection(rounded) for geometry in geometries]


def solid_rgb(value):
    """Parse the common solid-color syntaxes needed for separation filenames."""
    value=(value or "").strip().lower()
    if value in SIMPLE_COLORS: return SIMPLE_COLORS[value]
    match=re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})",value)
    if match:
        digits=match.group(1)
        if len(digits) in {3,4}: digits="".join(c*2 for c in digits)
        return tuple(int(digits[i:i+2],16) for i in (0,2,4))
    match=re.fullmatch(r"rgba?\s*\(([^)]*)\)",value)
    if match:
        parts=[x.strip() for x in re.split(r"\s*,\s*|\s+",match.group(1).replace("/",",")) if x.strip()]
        if len(parts)>=3:
            try:
                rgb=[]
                for part in parts[:3]:
                    n=round(float(part.rstrip("%"))*2.55) if part.endswith("%") else round(float(part))
                    rgb.append(max(0,min(255,n)))
                return tuple(rgb)
            except ValueError: pass
    return None


def safe_name(value):
    name=re.sub(r"[^a-z0-9]+","-",value.lower()).strip("-")
    return name or None


def online_color_names(colors):
    """Look up nearest human-readable names; return an empty dict on any failure."""
    if not colors: return {}
    values=",".join("%02X%02X%02X"%rgb for rgb in colors)
    query=urllib.parse.urlencode({"values":values,"noduplicates":"true","goodnamesonly":"true"})
    request=urllib.request.Request("https://api.color.pizza/v1/?"+query,
                                   headers={"Accept":"application/json",
                                            "User-Agent":"svg-prepare-inlays/0.1",
                                            "X-Referrer":"svg-prepare-inlays"})
    try:
        with urllib.request.urlopen(request,timeout=5) as response:
            data=json.load(response)
        entries=data.get("colors",[]) if isinstance(data,dict) else []
        if len(entries)!=len(colors): return {}
        return {rgb:safe_name(str(entry.get("name",""))) for rgb,entry in zip(colors,entries)
                if safe_name(str(entry.get("name","")))}
    except (OSError,ValueError,TypeError,json.JSONDecodeError):
        return {}


def clean_svg(root, paths, outline=False):
    """Create a standalone SVG containing already-globalized path geometry."""
    result=etree.Element(root.tag,nsmap=root.nsmap)
    result.attrib.update(root.attrib)
    for d,fill in paths:
        el=etree.SubElement(result,NS+"path")
        el.set("d",d); el.set("fill-rule","evenodd")
        if outline:
            el.set("fill","none"); el.set("stroke",fill); el.set("stroke-width","1")
        else:
            el.set("fill",fill)
    return etree.ElementTree(result)


def write_separations(output_path, root, items, results, precision, warnings):
    groups={}
    for item,result in zip(items,results):
        if result.is_empty: continue
        fill=item.style.get("fill","black").strip()
        rgb=solid_rgb(fill)
        if rgb is None:
            warnings.append(f"could not separate unsupported fill color {fill!r}")
            continue
        groups.setdefault(rgb,[]).append((geometry_d(result,precision),fill))
    names=online_color_names(list(groups))
    used={"background"}; output_path=FilePath(output_path)
    for rgb,paths in groups.items():
        fallback="%03d%03d%03d"%rgb
        name=names.get(rgb) or fallback
        if name in used: name=f"{name}-{fallback}"
        used.add(name)
        target=output_path.with_name(f"{output_path.stem}-{name}{output_path.suffix}")
        clean_svg(root,paths,outline=True).write(
            str(target),encoding="utf-8",xml_declaration=True,pretty_print=True)
    silhouette=unary_union(results)
    background=output_path.with_name(f"{output_path.stem}-background{output_path.suffix}")
    clean_svg(root,[(geometry_d(silhouette,precision),"black")]).write(
        str(background),encoding="utf-8",xml_declaration=True,pretty_print=True)
    return len(groups)+1


def prepare_svg(input_path, output_path, tolerance=.1, precision=4, corner_radius_mm=None,
                separation=False):
    parser=etree.XMLParser(remove_blank_text=False)
    tree=etree.parse(str(input_path),parser); root=tree.getroot(); items=[]; warnings=[]
    def walk(el, matrix, inherited):
        tag=etree.QName(el).localname if isinstance(el.tag,str) else ""
        style=styles(el,inherited); matrix=mul(matrix,transform_matrix(el.get("transform")))
        hidden=style.get("display")=="none" or style.get("visibility") in {"hidden","collapse"} or opacity(style,"opacity")==0
        if tag in SUPPORTED and not hidden:
            try:
                rings=rings_from_path(element_path(el),matrix,tolerance)
                geom=filled_geometry(rings,style.get("fill-rule","nonzero")) if style.get("fill","black")!="none" and opacity(style,"fill-opacity")>0 else GeometryCollection()
                if not geom.is_empty: items.append(Item(el,geom,style))
                elif tag in {"line","polyline"}: warnings.append(f"preserved unfilled <{tag}>; strokes are not Booleanized")
            except Exception as exc: warnings.append(f"preserved <{tag}>: {exc}")
        elif tag in {"text","image","use","foreignObject"} and not hidden:
            warnings.append(f"preserved unsupported <{tag}>; it does not occlude shapes behind it")
        for child in el:
            if isinstance(child.tag,str): walk(child,matrix,style)
    walk(root,(1,0,0,1,0,0),DEFAULT_STYLE)
    front=GeometryCollection(); results=[]
    for item in reversed(items):
        results.append(item.geometry.difference(front))
        front=unary_union([front,item.geometry])
    results=list(reversed(results))
    if corner_radius_mm is not None:
        results=round_exposed_silhouette(results,corner_radius_mm*user_units_per_mm(root))
    for item,result in zip(items,results):
        el=item.element
        el.tag=NS+"path"; el.attrib.pop("transform",None)
        for key in ("x","y","width","height","rx","ry","cx","cy","r","x1","y1","x2","y2","points"):
            el.attrib.pop(key,None)
        el.set("d",geometry_d(result,precision)); el.set("fill-rule","evenodd")
    tree.write(str(output_path),encoding="utf-8",xml_declaration=True,pretty_print=True)
    if separation:
        write_separations(output_path,root,items,results,precision,warnings)
    return len(items), sorted(set(warnings))


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input",type=FilePath); ap.add_argument("output",type=FilePath)
    ap.add_argument("--tolerance",type=float,default=.1,help="maximum curve-flattening error in SVG units (default: 0.1)")
    ap.add_argument("--precision",type=int,default=4,help="decimal places in output coordinates (default: 4)")
    ap.add_argument("--corner-radius",type=float,metavar="MM",
                    help="round exposed outer corners to this radius in millimetres")
    ap.add_argument("--separation",action="store_true",
                    help="also write one SVG per color and a background silhouette SVG")
    args=ap.parse_args(argv)
    if args.tolerance<=0: ap.error("--tolerance must be positive")
    if args.corner_radius is not None and args.corner_radius<=0: ap.error("--corner-radius must be positive")
    try:
        count,warnings=prepare_svg(args.input,args.output,args.tolerance,args.precision,
                                   args.corner_radius,args.separation)
    except ValueError as exc:
        ap.error(str(exc))
    print(f"Wrote {args.output} ({count} filled shapes processed)")
    for warning in warnings: print("warning:",warning,file=sys.stderr)


if __name__ == "__main__": main()
