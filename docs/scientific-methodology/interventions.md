# Did an intervention cool the place?

Someone plants trees, paints a roof white or builds a shade. UrbanClime compares stations beside it with stations where nothing changed, before and after
the works. The code is in [`app/verification.py`](../../services/api/app/verification.py) and [`app/routes/interventions.py`](../../services/api/app/routes/interventions.py).

A prediction, from a supplier or from two simulations, is shown beside the measurement with its source. It never changes the verdict.

## Method

**Difference in differences.** For each day, the average of the stations at the intervention less the average of the control stations. Then the average of those
daily differences after the works, less the average before. Weather that both places share cancels out.

- **A day counts** when every chosen station has at least 22 of the same 24 hours, on the local clock. Only hours that all of them measured are used, or a
  station that fails at night would look hot. Nothing is filled in.
- **The days of the works** count for neither side.
- **Three daily values:** average, hottest hour, coolest hour. One is chosen when the intervention is recorded, and the verdict rests on that one alone.
- **At least 14 days** on each side. This is our own judgement.
- **95% interval:** Welch's, with the number of days reduced by how much each day takes after the one before.

### Why days are counted as fewer than they are

A warm day tends to follow a warm day, so 30 days hold less than 30 independent ones. We simulated 4,000 studies for each of several lengths and strengths of that
memory, with no effect at all, and counted how often each method claimed one. A 95% interval should be wrong 5% of the time.

| Method | Wrongly claims an effect |
|---|---|
| Ordinary t-test on days | 5 to 63% |
| Newey-West | 6 to 50% |
| Averages of whole weeks | 2 to 20% |
| **Effective number of independent days (used)** | **3 to 7%** |

### Why a clear change must also be larger than the usual drift

The simulation above knows nothing of seasons. So we took pairs of airports in the same city, where nothing was built, and pretended that something was: hourly air
temperatures from January 2024 to August 2025 from [NOAA's ISD-Lite](https://registry.opendata.aws/noaa-isd/), and periods of 30, 60 and 90 days, following one another or a year apart.
There were eight pairs: London, Chicago, New York, Dallas, Phoenix, Miami, and two around Paris that share one airport. Delhi and Berlin were tried too, but had too few whole days.

- The interval alone claimed an effect in 9 to 35% of these studies of the daily average, more often in longer ones. Two places really do drift apart with the season.
- 95% of the differences were smaller than 0.7 °C for the daily average, and about 0.9 °C for the hottest and the coolest hour. These are now the smallest changes that can be called clear.
- With that rule the claim was wrong in 1 to 5% of studies.
- Before and after at one airport alone differed by more than 1 °C in 86 to 95% of them (30 and 60 days). That is why **no verdict is given without a control**.

The drift is known only for outdoor air temperature, between airports. For other variables and for rooms the page says that it hasn't been looked up. Airports are open places several
kilometres apart, so stations 50 m apart may drift less, and a courtyard against a street may drift more.

## Verdicts

| Shown | When |
|---|---|
| Not enough days yet | Fewer than 14 whole days on either side |
| No control to compare with | No station where nothing changed |
| The places were already drifting apart | The same comparison between the two halves of the time before gives a clear change |
| No clear change | The interval includes no change |
| Too small to tell | It excludes no change, but is within the usual drift |
| Measured: … | None of the above |

Beside it are warnings about what could imitate or hide an effect: a correction or the details of a station changed during the study, a control more than 2 km away,
a sensor without a shield, and weather that was 3 °C or more warmer or cooler. The thresholds are our own judgement.

## Predictions from simulations

Two finished studies of heat in rooms, of designs without and with the intervention, for the same room and with equal weather and settings. Their difference is averaged
over the same days of the year as were measured. The simulated year isn't the measured one, so a difference between the two is expected.

Outdoor studies give radiant and felt temperature, not air temperature, so they can't be used as a prediction for a thermometer. Such a prediction is entered by hand with its source.

## Money

Payback is the cost divided by the yearly saving less upkeep, all as entered. The cost for each degree is shown only for a clear cooling. No saving is worked out from a temperature.

## Limits

- The control must feel the same weather, and nothing else may change at either place. The software can't check that.
- Sensors that drift, get dirty or are moved aren't covered by the interval.
- The result holds for the measured days. Trees grow, white roofs get dirty, and other seasons can differ.
- Air temperature isn't how hot people feel. Shade changes radiation far more than the air.
- One intervention with one control is one case. It doesn't show what the next one will do.
- **No real intervention has been checked with this yet.** The method was tested with simulated days and with airports where nothing was built.
