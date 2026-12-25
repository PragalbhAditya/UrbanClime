import { useEffect, useRef, useState } from "react"

/** The width of an element in pixels, so a chart can keep its text at the size of the text around it. */
export function useWidth<T extends HTMLElement>(first: number) {
  const box = useRef<T>(null)
  const [width, setWidth] = useState(first)
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => entry && setWidth(Math.max(280, entry.contentRect.width)))
    watch.observe(box.current!)
    return () => watch.disconnect()
  }, [])
  return [box, width] as const
}
