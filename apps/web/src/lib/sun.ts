/** Sun geometry in local solar time (12 is when the sun is highest). Angles in degrees. */

export const DECLINATION = { june: 23.44, equinox: 0, december: -23.44 }

const rad = (degrees: number) => (degrees * Math.PI) / 180
const deg = (radians: number) => (radians * 180) / Math.PI

export function sunPosition(latitude: number, declination: number, hour: number) {
  const [phi, delta, h] = [rad(latitude), rad(declination), rad((hour - 12) * 15)]
  const altitude = Math.asin(Math.sin(phi) * Math.sin(delta) + Math.cos(phi) * Math.cos(delta) * Math.cos(h))
  const azimuth = Math.atan2(
    -Math.cos(delta) * Math.sin(h),
    Math.sin(delta) * Math.cos(phi) - Math.cos(delta) * Math.sin(phi) * Math.cos(h),
  )
  return { altitude: deg(altitude), azimuth: (deg(azimuth) + 360) % 360 }
}

export function sunriseHour(latitude: number, declination: number) {
  return 12 - deg(Math.acos(-Math.tan(rad(latitude)) * Math.tan(rad(declination)))) / 15
}
