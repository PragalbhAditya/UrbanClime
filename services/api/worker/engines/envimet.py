"""The way to ENVI-met, which also calculates airflow, humidity and cooling by plants and water.

ENVI-met is a commercial program for Windows, so it isn't part of UrbanClime. This writes the site as an
ENVI-met area file (.INX), for customers with a licence to open in ENVI-met Spaces and simulate there. See
docs/scientific-methodology/outdoor-heat.md for what is missing to run it from here.
"""

import math
from xml.sax.saxutils import escape

import numpy as np

from app.scene import Tree
from worker.engines.outdoor import ASPHALT, GRASS, PAVED, ROOF, SOIL, WATER, Site, Study

BORDER_M = 10  # at least this much, or twice the tallest thing: ENVI-met needs room at the edges
# Profiles in the database that comes with ENVI-met
SOILS = {
    PAVED: "0200PP", ASPHALT: "0200ST", ROOF: "0200LO", GRASS: "0200LO", SOIL: "0200LO", WATER: "0200WW",
}  # fmt: skip
GRASS_PLANT = "0200XX"


def area_file(study: Study, site: Site) -> str:
    grid = site.grid
    # Tree crowns need a species, so they can't be written. Roofs on posts are buildings with space below.
    top = np.where(site.roofed & (site.solid == 0), site.top, site.solid)
    bottom = np.where(site.roofed & (site.solid == 0), site.bottom, 0)
    near = grid.window(study.region())
    border = max(BORDER_M, 2 * float(top[near].max(initial=0)))
    rows, columns = grid.window(study.region().buffer(border, join_style="mitre"))
    ny, nx = top[rows, columns].shape
    height = float(top[rows, columns].max())

    def matrix(tag: str, cells: np.ndarray, text) -> str:
        lines = "\n".join(
            ",".join(map(text, row)) for row in cells[rows, columns][::-1].tolist()
        )  # north first
        return f'<{tag} type="matrix-data" dataI="{nx}" dataJ="{ny}">\n{lines}\n</{tag}>'

    trees = [
        f"{t.height_m:g} m high, crown {t.crown_m:g} m, at cell "
        f"{math.floor((t.position[0] - grid.west) / grid.cell) - columns.start + 1}, "
        f"{math.floor((t.position[1] - grid.south) / grid.cell) - rows.start + 1}"
        for t in study.scene.objects
        if isinstance(t, Tree)
    ]
    about = "Written by UrbanClime. Not yet opened in ENVI-met by its makers. Check it in Spaces first."
    if trees:
        about += f" Add these trees and choose their species: {'; '.join(trees)}."
    zeros = np.zeros_like(site.kind)
    zone, origin = study.weather.zone_h, study.scene.origin
    return f"""<ENVI-MET_Datafile>
<Header>
<filetype>INPX ENVI-met Area Input File</filetype>
<version>440</version>
<revisiondate></revisiondate>
<remark>Written by UrbanClime</remark>
<encryptionlevel>0</encryptionlevel>
</Header>
<baseData>
<modelDescription>{escape(about)}</modelDescription>
<modelAuthor></modelAuthor>
</baseData>
<modelGeometry>
<grids-I>{nx}</grids-I>
<grids-J>{ny}</grids-J>
<grids-Z>{max(20, math.ceil(2 * height / grid.cell))}</grids-Z>
<dx>{grid.cell:g}</dx>
<dy>{grid.cell:g}</dy>
<dz-base>{grid.cell:g}</dz-base>
<useTelescoping_grid>0</useTelescoping_grid>
<useSplitting>1</useSplitting>
<verticalStretch>0</verticalStretch>
<startStretch>0</startStretch>
<has3DModel>0</has3DModel>
<isFull3DDesign>0</isFull3DDesign>
</modelGeometry>
<nestingArea>
<numberNestinggrids>0</numberNestinggrids>
<soilProfileA>0200LO</soilProfileA>
<soilProfileB>0200LO</soilProfileB>
</nestingArea>
<locationData>
<modelRotation>0</modelRotation>
<projectionSystem></projectionSystem>
<UTMZone>0</UTMZone>
<realworldLowerLeft_X>0</realworldLowerLeft_X>
<realworldLowerLeft_Y>0</realworldLowerLeft_Y>
<locationName>{escape(study.data["time_zone"])}</locationName>
<location_Longitude>{origin.longitude:.5f}</location_Longitude>
<location_Latitude>{origin.latitude:.5f}</location_Latitude>
<locationTimeZone_Name>UTC{zone:+g}</locationTimeZone_Name>
<locationTimeZone_Longitude>{15 * zone:g}</locationTimeZone_Longitude>
</locationData>
<defaultSettings>
<commonWallMaterial>000000</commonWallMaterial>
<commonRoofMaterial>000000</commonRoofMaterial>
</defaultSettings>
<buildings2D>
{matrix("zTop", top, lambda v: f"{v:.2f}".rstrip("0").rstrip("."))}
{matrix("zBottom", bottom, lambda v: f"{v:.2f}".rstrip("0").rstrip("."))}
{matrix("buildingNr", np.where(top > 0, site.number, 0), str)}
{matrix("fixedheight", zeros, str)}
</buildings2D>
<simpleplants2D>
{matrix("ID_plants1D", site.kind, lambda k: GRASS_PLANT if k == GRASS else "")}
</simpleplants2D>
<soils2D>
{matrix("ID_soilprofile", site.kind, SOILS.__getitem__)}
</soils2D>
<dem>
<DEMReference>0</DEMReference>
{matrix("terrainheight", zeros, str)}
</dem>
<sources2D>
{matrix("ID_sources", zeros, lambda _: "")}
</sources2D>
</ENVI-MET_Datafile>
"""
