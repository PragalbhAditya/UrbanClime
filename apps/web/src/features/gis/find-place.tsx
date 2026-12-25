import { useMutation } from "@tanstack/react-query"
import { Search } from "lucide-react"
import { useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { parseCoordinates } from "@/lib/units"
import { call, http, type Schemas } from "@/services/api"

/** Search by name, or go to typed coordinates. A town or city also comes with the box around it. */
export function FindPlace({ onGo }: { onGo: (at: [number, number], found?: Schemas["PlaceOut"]) => void }) {
  const [text, setText] = useState("")
  const search = useMutation({
    mutationFn: (q: string) => call(http.GET("/api/v1/geo/search", { params: { query: { q } } })),
  })
  return (
    <form
      role="search"
      className="grid gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        const typed = parseCoordinates(text)
        if (typed) {
          search.reset()
          onGo(typed)
        } else if (text.trim().length > 1) search.mutate(text)
      }}
    >
      <div className="flex gap-2">
        <Input
          aria-label="Find a place or coordinates"
          placeholder="Place, or 25.617, 85.143"
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={200}
        />
        <Button type="submit" variant="outline" size="icon" aria-label="Search" disabled={search.isPending}>
          <Search aria-hidden />
        </Button>
      </div>
      <ErrorMessage error={search.error} />
      {search.data && (
        <ul className="divide-y rounded-md border" aria-label="Places found">
          {search.data.items.length === 0 && <li className="p-3">No place found. Try coordinates instead.</li>}
          {search.data.items.map((place, index) => (
            <li key={index}>
              <button
                type="button"
                className="hover:bg-accent grid w-full px-3 py-2 text-left"
                onClick={() => {
                  search.reset()
                  onGo([place.longitude, place.latitude], place)
                }}
              >
                <span className="font-medium">{place.name}</span>
                <span className="text-muted-foreground text-sm">{place.detail}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </form>
  )
}
