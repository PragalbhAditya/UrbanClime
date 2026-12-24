import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query"
import { useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { call, http, type Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { SelectField } from "./fields"

const lastYear = new Date().getFullYear() - 1
const YEARS = Array.from({ length: 10 }, (_, i) => String(lastYear - i))

/** Weather belongs to the project, so every kind of study can use the same year. */
export function WeatherPicker({ project, value, onChange }: { project: string; value: string; onChange: (id: string) => void }) {
  const list = useQuery(queries.weather(project))
  const files = useQuery(queries.files(project))
  const client = useQueryClient()
  const [year, setYear] = useState(YEARS[0]!)
  const epw = files.data?.items.filter((f) => f.name.toLowerCase().endsWith(".epw")) ?? []
  const [file, setFile] = useState("")
  const add = useMutation({
    mutationFn: (body: Schemas["NasaWeatherIn"] | Schemas["WeatherFileIn"]) =>
      call(http.POST("/api/v1/projects/{project_id}/weather", { params: { path: { project_id: project } }, body })),
    onSuccess: async (made) => {
      await client.invalidateQueries({ queryKey: queries.weather(project).queryKey })
      onChange(made.id)
    },
  })
  const items = list.data?.items ?? []
  const chosen = items.find((w) => w.id === value)
  if (list.isPending) return <p className="text-muted-foreground">Loading weather</p>
  return (
    <div className="grid gap-2">
      {items.length > 0 && (
        <SelectField label="Weather" value={chosen ? value : ""} onChange={onChange} options={[...(chosen ? [] : [["", "Choose"] as const]), ...items.map((w) => [w.id, w.name] as const)]} />
      )}
      {chosen && (
        <div className="text-muted-foreground grid gap-1 text-sm">
          <p>{chosen.source}. Average air temperature {chosen.summary.mean_c as number} °C, from {chosen.summary.min_c as number} to {chosen.summary.max_c as number} °C.</p>
          <p>{chosen.notes[0]}</p>
          {(chosen.notes.length > 1 || chosen.licence) && (
            <details>
              <summary className="cursor-pointer">More about this weather</summary>
              {chosen.notes.slice(1).map((note) => <p key={note} className="pt-1">{note}</p>)}
              {chosen.licence && <p className="pt-1">{chosen.licence}</p>}
            </details>
          )}
        </div>
      )}
      <details open={items.length === 0}>
        <summary className="cursor-pointer text-sm">Add weather</summary>
        <div className="grid gap-3 pt-2">
          <div className="flex items-end gap-2">
            <div className="flex-1"><SelectField label="NASA POWER, one real year" value={year} onChange={setYear} options={YEARS.map((y) => [y, y] as const)} /></div>
            <Button type="button" variant="outline" size="sm" className="h-8" disabled={add.isPending} onClick={() => add.mutate({ source: "nasa_power", year: Number(year) })}>Get it</Button>
          </div>
          {epw.length > 0 ? (
            <div className="flex items-end gap-2">
              <div className="min-w-0 flex-1"><SelectField label="EPW file in this project" value={file || epw[0]!.id} onChange={setFile} options={epw.map((f) => [f.id, f.name] as const)} /></div>
              <Button type="button" variant="outline" size="sm" className="h-8" disabled={add.isPending} onClick={() => add.mutate({ source: "file", file_id: file || epw[0]!.id })}>Use it</Button>
            </div>
          ) : (
            <p className="text-muted-foreground text-sm">To use your own weather, upload an EPW file to the project.</p>
          )}
          {add.isPending && <p role="status" className="text-sm">Fetching a year of weather. This takes a few seconds.</p>}
          <ErrorMessage error={add.error} />
        </div>
      </details>
    </div>
  )
}
