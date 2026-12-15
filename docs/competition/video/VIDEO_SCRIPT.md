# UrbanClime: 5-minute video script

*eYIC 2026 · EYICPS#40. Pairs with [UrbanClime_pitch.pptx](UrbanClime_pitch.pptx); the same text is in each slide's speaker notes.*

About 710 words: 5:00 at a calm 145 words a minute. Replace **[your team name]** on slide 1.

## Running order

| # | Time | Slide | Optional live-app cut |
|---|---|---|---|
| 1 | 0:00–0:15 | UrbanClime | — |
| 2 | 0:15–0:50 | 51 days at or above 40 °C in 2024 | — |
| 3 | 0:50–1:15 | Four planning questions, one tool | — |
| 4 | 1:15–1:50 | Physics first, ML only where it helps | — |
| 5 | 1:50–2:20 | The hottest surfaces are empty sandbanks | Heat Atlas: drag the hour slider to 15:00 |
| 6 | 2:20–2:55 | 1.7 million people in high-risk zones | Heat Vulnerability: click the top zone |
| 7 | 2:55–3:30 | Answers in a tenth of a second | Cooling Planner: Plant trees, draw, Run, toggle Change |
| 8 | 3:30–4:05 | Four exact plans for ₹5 crore | Budget Optimizer: ₹5 crore, switch the four plan tabs |
| 9 | 4:05–4:40 | Tested on days the model never saw | Validation Lab |
| 10 | 4:40–5:00 | Free data. A laptop. Honest numbers. | — |

## Script

### 1. Title (0:00–0:15)

Hi, we're team [your team name], and this is UrbanClime: a heat-intelligence platform for Patna. It maps how hot every 100-metre block of the city gets, hour by hour, and helps planners decide where to cool it first.

### 2. Problem (0:15–0:50)

In 2024, Patna airport recorded fifty-one days at or above forty degrees, and in June 2023 one hot spell lasted fourteen days. But heat isn't uniform. It changes street by street, and so does who suffers.

Today a city has three tools: an IMD forecast that gives one number for the whole city, a satellite map that is a single morning snapshot, and generic advice like 'plant trees'. None of them answers the real questions: where, for whom, with which measure, and how sure are we?

### 3. Solution (0:50–1:15)

UrbanClime answers all four. The Heat Atlas shows where it's hot, every hour. Heat Vulnerability and Thermal Comfort show who is at risk. The Cooling Planner and Budget Optimizer show what to build. And the Validation Lab shows how sure we are. Eleven modules in all, including a heat forecast, a grounded AI assistant and one-click reports.

### 4. How it works (1:15–1:50)

Here's how it works. We use only free, open data: Landsat, land cover, building footprints and heights, population and weather. No logins, nothing paid.

A physics engine solves the surface energy balance every ten minutes for six surface types in each 100-metre cell, calibrated to Landsat. That's why we can show 3 p.m. or 3 a.m., when no satellite passes.

A machine-learning layer then corrects only what the physics misses, and it ships only if it beats physics on data it never saw.

### 5. Heat Atlas (1:50–2:20)

This is Patna on 9 June 2024, the hottest day we modelled. Our first surprise: the hottest surfaces, almost fifty-six degrees, are dry fields and river sandbanks, where almost nobody lives. The dense central blocks are a little cooler at the surface, around forty-eight, but each one holds thirty to forty thousand people. So UrbanClime ranks places by risk, heat times people, not by temperature alone.

### 6. Vulnerability (2:20–2:55)

That's what the Heat Vulnerability Index does. It combines heat, how many people live there, the share of young children and older residents, and the lack of shade and greenery. On that day, 128 of 320 populated zones, home to 1.7 million people, scored High or Very high.

At 2 p.m. in the sun, all 2.7 million residents faced extreme heat stress. Shade alone moves 2.4 million of them down a class. The ranking is stress-tested: the top zones stay in the top twenty in 94 to 99 percent of 200 random runs.

### 7. Cooling Planner (2:55–3:30)

Now a planner can test a fix. Pick one of seven measures, here street trees over 0.87 square kilometres of central Patna, draw the area and press run. The model re-runs exactly those 108 cells with full physics in about a tenth of a second.

Surface temperature drops 1.1 degrees on average, up to 2.3, for about 7,200 residents. And we're honest: daytime air temperature barely changes, because local measures mainly cut radiant heat. We show that rather than inflate it.

### 8. Budget Optimizer (3:30–4:05)

Given a budget, an exact optimiser searches every zone and every measure and returns four plans. For five crore rupees, the equity plan cools the most residents and puts 82 percent of the cooling in high-risk areas, compared with 66 for maximum cooling, for only a few percent less total cooling. The water-wise plan uses a quarter of the water, which matters when summer water is rationed. The costs are placeholders until we get the municipal schedule of rates, and the app says so.

### 9. Validation (4:05–4:40)

We held out four Landsat days the model never saw: almost 138,000 pixels. Our maps get the spatial pattern of heat right to 1.6 degrees, half the error of a land-cover baseline. Air temperature matches the airport station to 1.67 degrees, better than the weather data alone.

Where we fall short, we say so: the absolute surface error is 3.5 degrees, above our 2.5-degree target, and night maps and street-level air are not validated yet.

### 10. Close (4:40–5:00)

UrbanClime runs on a laptop, from free data, and every number traces to a run ID. Next, we need the city's schedule of rates, ward boundaries, and a street-level sensor campaign. Free data, a laptop, honest numbers: a heat tool a heat action plan can actually use. Thank you.

## Recording tips

- **Live cuts (slides 5–9).** If you show the app instead of the slide, run it on real data for **2024-06-09** and warm each module first (see [DEMONSTRATION_SCRIPT.md](../DEMONSTRATION_SCRIPT.md)). If a number on screen differs from the script, say what is on screen.
- **Screenshots and recording.** The deck's maps come from `screenshots/` (17 captures of the current app, real data, 9 June 2024). `demo/UrbanClime_demo.mp4` is a 3-minute silent walkthrough with captions, and `demo/clips/` has one clip per module, ready to drop in as the live-app cuts above.
- **Pace.** Record one slide per take and join them; it is easier than one 5-minute take.

## Do not say

- "Accurate to 1.6 °C" without "for the spatial pattern". The absolute error is 3.5 °C.
- "Validated" about night maps, street-level air temperature, comfort, what-if sizes or the forecast.
- Any rupee figure as a real cost. Unit costs are placeholders.
- "Heat warning" about the outlook. It is model output, not an IMD warning.
- Anything implying a partnership, pilot or endorsement.
