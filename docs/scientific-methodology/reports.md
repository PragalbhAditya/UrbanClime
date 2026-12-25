# Reports

A report describes one design, or compares several, for someone who doesn't use UrbanClime. It repeats what the studies
found. It calculates nothing about climate itself.

**What is in it:** the site, the design, the climate studies, the comparison if there are several designs, and always a scientific appendix.
Each part can be left out except the appendix. The PDF comes with `data.zip`: the same numbers as
tables, and a list of the simulations with their engines and checksums.

**It can be repeated.** Making a report freezes everything it needs into one `input.json` with a SHA-256: the plot, surroundings, saved versions
of the designs, materials, prices, limits and the results. Running it again from that file gives the same report, even after the design was changed.
The checksum and the version of the program are printed on the last pages.

**What it says about certainty**

- Every result carries its method, engine and version, weather, period, resolution, assumptions and validation status.
- Results are compared only if they were calculated under equal conditions. Others are listed with the reason.
- It says which studies are missing, unfinished, or older than the design or its surroundings.
- One design is only named as better than the rest if it is at least as good as each of them on every goal, and better on some. Otherwise the
  report says which designs are each better at something.
- A saving is always called simulated. Only a check of a [real intervention](interventions.md) says something about reality, and that isn't in a report.
- Costs come from prices the user entered. Without a price for everything, no cost is given.

**Limits:** at most 24 floor plans, 12 daylight maps and 120 rows for each table on paper. The rest is in `data.zip`. Drawings are plans and views from
the side, without perspective. Widths of roads nobody recorded are drawn at 4 m, footpaths at 1.5 m, and the caption says so.
A report isn't a certificate, a permit drawing or a structural check.
