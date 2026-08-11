import tempfile
import unittest
from pathlib import Path
from lxml import etree
from unittest.mock import patch
from svg_prepare_inlays import (prepare_svg, filled_geometry, rings_from_path,
                                element_path, user_units_per_mm, solid_rgb)


class PrepareTests(unittest.TestCase):
    def output_geometries(self, path):
        root=etree.parse(str(path)).getroot()
        result=[]
        for el in root.findall(".//{http://www.w3.org/2000/svg}path"):
            rings=rings_from_path(element_path(el),(1,0,0,1,0,0),.001)
            result.append(filled_geometry(rings,"evenodd"))
        return result

    def test_two_overlapping_rectangles_become_disjoint(self):
        source=b'''<svg xmlns="http://www.w3.org/2000/svg"><rect x="0" y="0" width="10" height="10" fill="red"/><rect x="5" y="0" width="10" height="10" fill="blue"/></svg>'''
        with tempfile.TemporaryDirectory() as td:
            inp,out=Path(td)/"in.svg",Path(td)/"out.svg"; inp.write_bytes(source)
            count,warnings=prepare_svg(inp,out)
            root=etree.parse(str(out)).getroot(); paths=root.findall("{http://www.w3.org/2000/svg}path")
            geoms=[]
            for el in paths:
                rings=rings_from_path(element_path(el),(1,0,0,1,0,0),.01)
                geoms.append(filled_geometry(rings,"evenodd"))
            self.assertEqual(count,2); self.assertFalse(warnings)
            self.assertAlmostEqual(geoms[0].area,50,places=3)
            self.assertAlmostEqual(geoms[1].area,100,places=3)
            self.assertAlmostEqual(geoms[0].intersection(geoms[1]).area,0,places=6)

    def test_transform_is_baked_into_output(self):
        source=b'''<svg xmlns="http://www.w3.org/2000/svg"><g transform="translate(20 3)"><rect x="0" y="0" width="10" height="5"/></g></svg>'''
        with tempfile.TemporaryDirectory() as td:
            inp,out=Path(td)/"in.svg",Path(td)/"out.svg"; inp.write_bytes(source); prepare_svg(inp,out)
            path=etree.parse(str(out)).find(".//{http://www.w3.org/2000/svg}path")
            self.assertNotIn("transform",path.attrib); self.assertIn("20",path.get("d"))

    def test_rounding_is_optional_and_only_changes_outer_silhouette(self):
        source=b'''<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="10mm" viewBox="0 0 20 10"><rect x="0" y="0" width="12" height="10" fill="red"/><rect x="8" y="0" width="12" height="10" fill="blue"/></svg>'''
        with tempfile.TemporaryDirectory() as td:
            inp=Path(td)/"in.svg"; plain=Path(td)/"plain.svg"; rounded=Path(td)/"rounded.svg"
            inp.write_bytes(source)
            prepare_svg(inp,plain); prepare_svg(inp,rounded,corner_radius_mm=2)
            plain_geoms=self.output_geometries(plain); rounded_geoms=self.output_geometries(rounded)
            self.assertAlmostEqual(sum(g.area for g in plain_geoms),200,places=3)
            self.assertLess(sum(g.area for g in rounded_geoms),200)
            self.assertAlmostEqual(rounded_geoms[0].intersection(rounded_geoms[1]).area,0,places=6)
            # The internal seam at x=8 remains straight and reaches the silhouette.
            self.assertAlmostEqual(rounded_geoms[0].boundary.intersection(rounded_geoms[1].boundary).length,10,places=1)

    def test_physical_scale_from_viewbox(self):
        root=etree.fromstring(b'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 200 100"/>')
        self.assertAlmostEqual(user_units_per_mm(root),2)

    def test_separation_writes_colors_and_union_background(self):
        source=b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 15 10"><rect x="0" y="0" width="10" height="10" fill="#ff0000"/><rect x="5" y="0" width="10" height="10" fill="rgb(0,0,255)"/></svg>'''
        with tempfile.TemporaryDirectory() as td, patch("svg_prepare_inlays.online_color_names",return_value={(255,0,0):"red",(0,0,255):"blue"}):
            inp=Path(td)/"in.svg"; out=Path(td)/"foo.svg"; inp.write_bytes(source)
            prepare_svg(inp,out,separation=True)
            self.assertTrue((Path(td)/"foo-red.svg").exists())
            self.assertTrue((Path(td)/"foo-blue.svg").exists())
            red_path=etree.parse(str(Path(td)/"foo-red.svg")).find(".//{http://www.w3.org/2000/svg}path")
            self.assertEqual(red_path.get("fill"),"none")
            self.assertEqual(red_path.get("stroke"),"#ff0000")
            background=Path(td)/"foo-background.svg"; self.assertTrue(background.exists())
            background_path=etree.parse(str(background)).find(".//{http://www.w3.org/2000/svg}path")
            self.assertEqual(background_path.get("fill"),"black")
            self.assertIsNone(background_path.get("stroke"))
            self.assertAlmostEqual(self.output_geometries(background)[0].area,150,places=3)
            self.assertAlmostEqual(self.output_geometries(Path(td)/"foo-red.svg")[0].area,50,places=3)

    def test_rgb_fallback_format_and_parsing(self):
        self.assertEqual(solid_rgb("#f08"),(255,0,136))
        self.assertEqual("%03d%03d%03d"%solid_rgb("rgb(255, 0, 8)"),"255000008")


if __name__ == "__main__": unittest.main()
