# Climate variables

These are different physical quantities. Each has its own field name, unit and source. None may be used as
a stand-in for another, in code, in the interface or in reports.

| Field | Quantity | Unit | Valid source |
|---|---|---|---|
| `land_surface_temperature` | Radiometric skin temperature seen by satellite | °C | Landsat or similar thermal retrieval |
| `air_temperature` | Near-surface air temperature | °C | Shielded sensor, weather dataset |
| `zone_air_temperature` | Mean air temperature of a room | °C | EnergyPlus zone, indoor sensor |
| `zone_radiant_temperature` | Mean temperature of the surfaces around a person indoors | °C | EnergyPlus zone |
| `operative_temperature` | Combined air and radiant temperature felt indoors | °C | EnergyPlus zone |
| `mean_radiant_temperature` | Uniform surround giving the same radiant exchange | °C | SOLWEIG, globe thermometer |
| `utci` | Universal Thermal Climate Index: how hot it feels outdoors | °C | SOLWEIG |
| `strong_heat_stress` | Hours in a day with a UTCI of 32 °C or more | h | SOLWEIG |
| `shade` | Direct sun kept off a spot outdoors | % | SOLWEIG |
| `global_radiation` | Direct and scattered sunlight reaching the ground | W/m² | SOLWEIG |
| `surface_temperature` | Temperature of one modelled or measured surface | °C | EnergyPlus surface, contact or IR sensor |
| `relative_humidity` | Relative humidity | % | Sensor, weather dataset |
| `solar_irradiance` | Radiant flux on a stated plane | W/m² | Pyranometer, weather dataset, model |
| `solar_gain` | Sunlight that comes through a room's windows | W | EnergyPlus zone |
| `internal_gain` | Heat from people, lights and equipment | W | EnergyPlus zone |
| `cooling_load`, `heating_load` | Heat taken out of or put into a room to hold its setting. Not electricity | W | EnergyPlus zone |
| `daylight_illuminance` | Luminous flux on a stated plane | lx | Radiance, lux meter |
| `daylight_factor` | Indoor share of outdoor light under an overcast sky | % | Radiance |
| `daylight_autonomy` | Share of working hours with 300 lx or more | % | Radiance and a year of weather |
| `useful_daylight` | Share of working hours from 300 to 3,000 lx | % | Radiance and a year of weather |
| `sunlight_hours` | Working hours a year above 1,000 lx straight from the sun, indoors | h | Radiance and a year of weather |
| `glare_probability` | Daylight glare probability for one seat and direction | 0 to 1 | Radiance's evalglare |
| `direct_sun_hours` | Hours with an unobstructed line to the sun | h | Geometry only. Not daylight, not heat |

## Provenance

Every stored value or map carries its origin: `measured`, `remotely_sensed`, `modelled` or `user_supplied`.
Modelled values also carry method, input geometry and materials, location, weather, period, model version,
assumptions, spatial and temporal resolution, and validation status.

## Limits we state openly

- A single EnergyPlus zone gives one air temperature for the zone. It says nothing about corners of a room.
- Low-cost sensors such as the SHT31 are not reference instruments. Their raw values, corrections and calibration dates are
  [stored side by side](measurements.md).
- A simulated improvement is never described as verified. Verification needs before and after measurements
  and a control location.
