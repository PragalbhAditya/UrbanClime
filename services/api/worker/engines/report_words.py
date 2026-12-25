"""What a report says about the methods behind its numbers. Each line is taken from docs/scientific-methodology,
where the sources are. Change both together."""

VALIDATION = {
    "unvalidated": "Not checked against a reference",
    "benchmarked": "Checked against reference cases, not against measurements here",
    "field_validated": "Checked against measurements on this site",
}

STUDIES: dict[str, dict] = {
    "solar": {
        "title": "Sun and shadows",
        "method": "The sun's position comes from NREL's Solar Position Algorithm. From each point on the ground, "
        "roofs and walls, an exact line to the sun is tested against every building, wall and tree crown.",
        "checks": [
            ("Sun position against the worked example in NREL/TP-560-34302", "Within 0.0002°"),
            ("Blocks, trees, canopies and overhangs against answers worked out by hand", "Match"),
            ("6,000 rays through random boxes against a separately written ray tracer", "Match"),
        ],
        "uncertainty": "The geometry is exact for the model it is given. What isn't in the model isn't in the "
        "shadows: missing neighbours, nearby trees, and slopes.",
        "limits": [
            "Hours of direct sun are geometry under a clear sky. They are not daylight, temperature or heat.",
            "Clouds, haze and reflected light are left out, and the ground is flat.",
        ],
    },
    "daylight": {
        "title": "Daylight through a year",
        "method": "Radiance follows light from the sky and the sun into each room, with every reflection, and gives "
        "the light on a level plane for each working hour of a year of weather.",
        "checks": [
            ("Skylight through a window against a separate integration of the CIE sky", "Within 1% on average"),
            ("Outdoor light against the formula of the CIE overcast sky", "Within 1%"),
            ("The yearly method against single hours with their sky drawn exactly", "Room averages within 12%"),
        ],
        "uncertainty": "Room averages for a year are within about 12% of an exact sky in our tests. The light "
        "surfaces reflect was entered, not measured, and changes results directly.",
        "limits": [
            "Rooms are empty, glass is clean and blinds stay open, so results are higher than in daily use.",
            "These are not LM-83 certificates: that method closes the blinds when the sun comes in.",
        ],
    },
    "energy": {
        "title": "Heat in rooms",
        "method": "EnergyPlus calculates the heat balance of every room, hour by hour through a year of weather. "
        "Shadows on each outside surface are worked out separately and exactly.",
        "checks": [
            ("ASHRAE Standard 140, cases 600, 620, 900 and 920: yearly heating and cooling",
             "Inside the published range of other programs, each time"),
            ("ASHRAE Standard 140, cases 600FF and 900FF: highest, lowest and average temperature",
             "Inside the published range"),
            ("Steady heat loss against a hand calculation", "Within 1%"),
            ("Heat lost through a floor on the ground against ISO 13370", "Within 20%"),
        ],
        "uncertainty": "Programs like this differ from each other by about 10 to 30% on the same simple building, as "
        "the published ranges of Standard 140 show. How people really use a building adds to that.",
        "limits": [
            "Each room is one average. Warm and cool spots within a room don't show.",
            "Heating and cooling always manage to reach their setting, at one efficiency all year. Real machines "
            "do worse on hot days.",
            "Hours too hot are counted above a limit someone chose. That is not a comfort standard.",
            "Doors stay closed, and no air moves between rooms.",
        ],
    },
    "outdoor": {
        "title": "Heat outdoors",
        "method": "SOLWEIG calculates the sun and warmth that reach someone standing at each spot, hour by hour "
        "through one day. With air temperature, humidity and wind this becomes UTCI: how hot it feels.",
        "checks": [
            ("Mean radiant temperature measured on a square in Gothenburg, 43 hours on 3 days",
             "Typical error (RMSE) 3.7 °C, on average 1.8 °C too warm, r² 0.97"),
            ("UTCI against a published table", "Within 0.1 °C"),
            ("Shadows against our exact ones", "0.3 to 2.7% of cells differ"),
        ],
        "uncertainty": "Expect mean radiant temperature to be off by about 4 °C, and more in a hot climate, where it "
        "has not been checked. Differences between designs are more certain than the temperatures themselves.",
        "limits": [
            "Air temperature, humidity and wind are the same everywhere on the site. Wind around buildings and air "
            "cooled by plants or water are not calculated.",
            "How hot it feels is not the air temperature, and not the temperature of the ground.",
        ],
    },
}  # fmt: skip

LIMITS = [
    "All results are simulated. A simulated improvement is not a verified one: that takes measurements before and "
    "after, at this place and at a place where nothing changed.",
    "Nothing here checks a design against building rules, or for structural safety.",
    "Outlines drawn on a map are not a land survey.",
    "The weather is one year for a wide area. It is not a forecast, and may leave out the extra heat of a city.",
]

VARIABLES = [
    ("Hours of direct sun", "h a day", "Time with an open line to the sun. Geometry only"),
    ("Enough daylight (daylight autonomy)", "% of working hours", "Time with 300 lux or more"),
    ("Floor with enough daylight (sDA 300/50%)", "% of floor", "Floor with that for half the hours or more"),
    ("Floor with too much sun (ASE 1000/250)", "% of floor",
     "Floor with more than 250 working hours a year above 1,000 lux straight from the sun"),
    ("Useful daylight", "% of working hours", "Time from 300 to 3,000 lux"),
    ("Operative temperature", "°C", "Average of the air and the surfaces around you, close to what people feel"),
    ("Heat taken out by cooling", "kWh", "What cooling removes from the rooms. Not electricity, which is less"),
    ("Electricity", "kWh", "Lights, equipment, and heating and cooling divided by their efficiency"),
    ("Mean radiant temperature", "°C", "Sun and warmth from every direction as one number"),
    ("How hot it feels (UTCI)", "°C", "Air, sun, warmth, humidity and wind together, for someone walking"),
    ("Strong heat stress", "h a day", "Hours with a UTCI of 32 °C or more"),
]  # fmt: skip

SURROUNDINGS = {
    "building": "Buildings",
    "road": "Roads",
    "footpath": "Footpaths",
    "tree": "Trees",
    "vegetation": "Plants and parks",
    "water": "Water",
    "adjacent_plot": "Neighbouring plots",
    "infrastructure": "Infrastructure",
    "elevation": "Ground heights",
}
PROJECT = {
    "site_analysis": "Site analysis",
    "building_design": "Building design",
    "existing_building": "Existing building",
    "urban_heat_study": "Urban heat study",
    "iot_monitoring": "Monitoring",
}
PLOT = {
    "drawn": "Drawn on a map",
    "dimensions": "Entered as dimensions",
    "geojson": "From an uploaded GeoJSON file",
}
HIDDEN = ("weather_id", "room_ids", "mode", "date", "time", "sky", "without_shading", "glare")
