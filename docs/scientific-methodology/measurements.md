# Measurements from stations

A station is a small board with sensors that sends its readings to UrbanClime. The software for one, with an ESP32 and an SHT31, is in
[`firmware/station`](../../firmware/station/README.md).

## What is stored

| Variable | Unit | Believed between |
|---|---|---|
| `air_temperature` | °C | −40 and 60 |
| `relative_humidity` | % | 0 and 100 |
| `surface_temperature` | °C | −40 and 100 |
| `wind_speed` | m/s | 0 and 60 |
| `solar_irradiance` | W/m² | 0 and 1,500 |

- **The value a station sends is stored as it came and never changed.** The correction in force when it arrived is stored beside it. Calibrating
  a station later doesn't rewrite the past.
- A value outside the limits can't be true. It is kept, marked `out_of_range`, counted on screen and left out of charts and averages.
- A reading must carry its own time. Ones more than 5 minutes in the future or 90 days old are refused, because the clock is wrong.
- The same reading sent twice is stored once, and the first value stays.
- Missing readings stay missing. Charts show a gap, and nothing is filled in.

## Charts and exports

Longer periods are averaged over 5 minutes to a day, counted from midnight where the station is. The band shows the lowest and the highest
reading in each step. The CSV holds every single reading: the value as measured, the correction, the sum, and any problem, in UTC and local time.

## Health

| Shown | When |
|---|---|
| Online | It was heard within three of its intervals and a minute |
| Silent | It wasn't |
| Battery low | Under 3.5 V, for one lithium cell |
| Weak Wi-Fi | Under −85 dBm |
| Sensor couldn't be read | The station reports failed tries, even when it has no reading to send |
| May be stuck | The same value at least 12 times over 2.5 hours or more. Humidity of 99 % and up, still air and darkness are excused |

These limits are our own judgement.

## How far to trust a reading

The [SHT31's data sheet](https://sensirion.com/file/datasheet_sht3x_digital) gives a typical accuracy of ±0.2 °C and ±2 % humidity. That is for the bare chip. In use, the
place matters more. In a [2024 study](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10934819/), sensors in shields without a fan read up to 2.8 °C too warm in sunlight near a bright wall, compared with fan-ventilated
ones. Without any shield, expect at least as much. UrbanClime asks whether there is a shield, and says so beside results when there isn't.

**An uncalibrated station is not a scientific reference**, and the screen says that until a calibration is entered: a correction for each variable, the date, and what it was
compared with. Corrections of more than 10 °C, 20 % humidity, 5 m/s or 100 W/m² are refused, because such a sensor should be replaced.
One number can't correct a sensor whose error changes with temperature.

## Comparing with models

Only equal quantities for equal hours are compared.

| Station | Model | Source |
|---|---|---|
| Outdoors | Air temperature, humidity, sunlight | NASA POWER, the same hours |
| Indoors | Air temperature, humidity | The room's year in a heat study made with the real weather of that year |

- An hour counts when at least half of its expected readings exist.
- The difference is **model minus measurement**, so a positive average means the model is too warm. The mean absolute error, root mean square error and r² are shown with it.
- NASA's values are averages over an area tens of kilometres across. A difference from them shows the local climate as well as errors, so it doesn't validate or
  refute either side. NASA publishes with some days' delay.
- A study made with an uploaded weather file is refused, because such files may mix months of different years.
- Wind isn't compared: NASA's is for 10 m above open country. Surface temperature isn't compared with air temperature.
- NASA is asked for a position rounded to 0.1°, never the exact place.

## What was checked

- Every rule above has an automated test, and each test was seen to fail when its rule was broken.
- The station's software was run under MicroPython 1.29 for Linux: its checksum against the data sheet's example, its whole loop on a pretend board, and
  sending over HTTPS, where a certificate from another authority or for another host was refused. **It hasn't run on a real ESP32.**
- Two weeks of real readings from a public SHT30 near Göttingen (sensor 13796, [Sensor.Community](https://sensor.community/en/), DB Contents License) were sent through the station address: 16,400 values
  from 11 to 24 December 2026. Against NASA POWER over 311 hours, the model was 1.64 °C lower on average, with a root mean square error of 1.83 °C and r² of 0.86. That shows
  the path works from sensor to screen. It isn't a calibration of that sensor.
- With 630,000 values from one station, a chart takes about 0.1 s and a CSV of three years 1.3 s.

## Not done

- Rainfall, which needs sums and not averages. MQTT: stations use HTTPS.
- Messages when a station falls silent. The page shows it, but nobody is told.
- Days on charts begin an hour off after clocks change for summer or winter.
