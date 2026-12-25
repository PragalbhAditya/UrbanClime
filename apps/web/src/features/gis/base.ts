import "maplibre-gl/dist/maplibre-gl.css"
import { setWorkerUrl } from "maplibre-gl"
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url"

setWorkerUrl(workerUrl)

export const STREETS = "https://tiles.openfreemap.org/styles/positron"
export const TEAL = "#0f5c63"
