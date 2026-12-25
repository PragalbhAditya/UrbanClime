import type { LayerName } from "./city"
import { colorOf } from "./city"
import type { Scale } from "@/features/studio/results"

/** Pictures that hold numbers: red and green are the number, blue says whether there is one. */
export type Numbers = { width: number; height: number; values: Float32Array }

async function pixels(url: string): Promise<HTMLCanvasElement> {
  const response = await fetch(url)
  if (!response.ok) throw new Error("The map's picture couldn't be loaded. Try again.")
  // Without this a browser may adjust colours for the screen, which would change the numbers.
  const image = await createImageBitmap(await response.blob(), { colorSpaceConversion: "none", premultiplyAlpha: "none" })
  const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height })
  canvas.getContext("2d", { willReadFrequently: true })!.drawImage(image, 0, 0)
  image.close()
  return canvas
}

export async function readNumbers(url: string, scale: number): Promise<Numbers> {
  const canvas = await pixels(url)
  const { width, height } = canvas
  const { data } = canvas.getContext("2d")!.getImageData(0, 0, width, height)
  const values = new Float32Array(width * height)
  for (let i = 0, p = 0; i < values.length; i++, p += 4) values[i] = data[p + 2] ? (data[p]! * 256 + data[p + 1]! - 32768) / scale : NaN
  return { width, height, values }
}

export const readPhoto = pixels

/** Colours the numbers. Equal numbers get their colour worked out once. */
export function paint({ width, height, values }: Numbers, name: LayerName, scale: Scale | null): HTMLCanvasElement {
  const canvas = Object.assign(document.createElement("canvas"), { width, height })
  const image = new ImageData(width, height)
  const known = new Map<number, readonly number[] | null>()
  values.forEach((value, i) => {
    let color = known.get(value)
    if (color === undefined) known.set(value, (color = colorOf(name, value, scale)))
    if (color) image.data.set([color[0]!, color[1]!, color[2]!, 255], i * 4)
  })
  canvas.getContext("2d")!.putImageData(image, 0, 0)
  return canvas
}
