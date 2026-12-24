import { DECLINATION, sunPosition, sunriseHour } from "@/lib/sun"

const LATITUDE = 25.61 // Patna

/** Drawn like a site plan: north at the top, the centre is overhead, the edge is the horizon. */
function plot(altitude: number, azimuth: number): [number, number] {
  const radius = ((90 - altitude) / 90) * 100
  const angle = (azimuth * Math.PI) / 180
  return [radius * Math.sin(angle), -radius * Math.cos(angle)]
}

function dayArc(declination: number): [number, number][] {
  const rise = sunriseHour(LATITUDE, declination)
  return Array.from({ length: 97 }, (_, i) => {
    const { altitude, azimuth } = sunPosition(LATITUDE, declination, rise + ((24 - 2 * rise) * i) / 96)
    return plot(altitude, azimuth)
  })
}

function horizon(hour: (rise: number) => number): [number, number][] {
  return Array.from({ length: 25 }, (_, i) => {
    const declination = DECLINATION.june + ((DECLINATION.december - DECLINATION.june) * i) / 24
    return plot(0, sunPosition(LATITUDE, declination, hour(sunriseHour(LATITUDE, declination))).azimuth)
  })
}

const points = (list: [number, number][]) => list.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ")

const june = dayArc(DECLINATION.june)
const equinox = dayArc(DECLINATION.equinox)
const december = dayArc(DECLINATION.december)
const everySun = [
  ...june,
  ...horizon((rise) => 24 - rise),
  ...december.toReversed(),
  ...horizon((rise) => rise).toReversed(),
]
const hours = [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17]

export function SunPath() {
  return (
    <figure className="grid justify-items-center gap-6">
      <svg viewBox="-118 -118 236 236" className="w-full max-w-md" role="img" aria-labelledby="sun-path-caption">
        <g fill="none" stroke="#5f9298" strokeWidth="0.6">
          <circle r="100" />
          <circle r="66.7" strokeDasharray="1.5 2" />
          <circle r="33.3" strokeDasharray="1.5 2" />
          <path d="M0-100V100M-100 0H100" strokeOpacity="0.5" />
        </g>
        <polygon points={points(everySun)} className="fill-sun" fillOpacity="0.16" />
        <g fill="none" className="stroke-sun" strokeWidth="1.4" strokeLinecap="round">
          <polyline points={points(june)} />
          <polyline points={points(equinox)} strokeOpacity="0.75" />
          <polyline points={points(december)} />
        </g>
        <g className="fill-sun">
          {[DECLINATION.june, DECLINATION.december].flatMap((declination) =>
            hours.map((hour) => {
              const { altitude, azimuth } = sunPosition(LATITUDE, declination, hour)
              const [x, y] = plot(altitude, azimuth)
              return <circle key={`${declination} ${hour}`} cx={x} cy={y} r={hour === 12 ? 3.6 : 1.5} />
            }),
          )}
        </g>
        <g fill="#cfe3e4" fontSize="8" textAnchor="middle" dominantBaseline="central">
          <text y="-109">N</text>
          <text x="109">E</text>
          <text y="109">S</text>
          <text x="-109">W</text>
        </g>
        <g fill="#cfe3e4" fontSize="6.5" textAnchor="middle">
          <text y="-6">June</text>
          <text y="64">December</text>
        </g>
      </svg>
      <figcaption id="sun-path-caption" className="max-w-sm text-center text-balance text-[#cfe3e4]">
        Every place the sun can be in the sky over Patna, from the June solstice to the December one.
      </figcaption>
    </figure>
  )
}
