import { useMutation } from "@tanstack/react-query"
import { useState } from "react"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { call, http, type Schemas } from "@/services/api"
import type { Compared } from "./compare"

type Limit = keyof Schemas["Limits"]
const LIMITS: [Limit, string][] = [
  ["budget", "Construction cost, at most"],
  ["coverage_percent", "Share of the plot built on, at most (%)"],
  ["floor_area_ratio", "Floor area ratio, at most"],
  ["green_percent", "Green share of the plot, at least (%)"],
  ["room_m2", "Smallest room, at least (m²)"],
  ["room_width_m", "Narrowest room, at least (m)"],
  ["door_width_m", "Narrowest door, at least (m)"],
]

export function PricesDialog({ project, data }: { project: string; data: Compared }) {
  const [open, setOpen] = useState(false)
  const { settings } = data
  const items = [...new Map(data.designs.flatMap((d) => d.amounts.items).map((i) => [i.key, i])).values()].toSorted((a, b) => a.name.localeCompare(b.name))
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const number = (name: string) => (form.get(name) ? Number(form.get(name)) : undefined)
      const given = <K extends string>(names: K[], prefix = "") =>
        Object.fromEntries(names.flatMap((n) => (number(prefix + n) === undefined ? [] : [[n, number(prefix + n)]]))) as Partial<Record<K, number>>
      const onScreen = new Set(items.map((i) => i.key))
      const priced = items.map((i) => [i.key, given(["build", "upkeep"], `${i.key} `)] as const).filter(([, price]) => Object.keys(price).length > 0)
      const others = Object.entries(settings.prices).filter(([key]) => !onScreen.has(key)) // of designs not on this page
      const body = {
        currency: String(form.get("currency")),
        electricity_price: number("electricity"),
        limits: given(LIMITS.map(([key]) => key), "limit "),
        prices: Object.fromEntries([...priced, ...others.map(([key, { build, upkeep }]) => [key, { build: build ?? undefined, upkeep: upkeep ?? undefined }] as const)]),
      }
      return call(http.PUT("/api/v1/projects/{project_id}/comparison/settings", { params: { path: { project_id: project } }, body }))
    },
    onSuccess: () => setOpen(false),
  })
  const box = { type: "number", min: 0, step: "any" } as const
  return (
    <Dialog open={open} onOpenChange={(next) => (setOpen(next), save.reset())}>
      <DialogTrigger asChild><Button variant="outline">Prices and limits</Button></DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <form className="grid gap-6" onSubmit={(e) => (e.preventDefault(), save.mutate(new FormData(e.currentTarget)))}>
          <DialogHeader>
            <DialogTitle>Prices and limits</DialogTitle>
            <DialogDescription>They are yours: the app has no prices of its own and doesn't know the building rules where you are. They count for the whole project.</DialogDescription>
          </DialogHeader>
          <ErrorMessage error={save.error} />
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <Field label="Currency" name="currency" defaultValue={settings.currency} pattern="[A-Z]{3}" maxLength={3} title="Three capital letters, such as INR" required />
            <Field label="Electricity, for one kWh" name="electricity" {...box} defaultValue={settings.electricity_price ?? ""} />
          </div>
          <fieldset className="grid gap-3">
            <legend className="mb-1 font-semibold">Prices</legend>
            <p className="text-muted-foreground text-sm">For one square metre, or for one of a thing. A cost shows only when everything in the design has a price. Columns, beams, foundations, pipes, wires and work on site aren't in it, unless you count them in.</p>
            <div className="grid grid-cols-[minmax(0,1fr)_5.5rem_5.5rem] items-center gap-x-3 gap-y-2 sm:grid-cols-[minmax(0,1fr)_8rem_8rem]">
              <span />
              <span className="text-sm font-medium">To build</span>
              <span className="text-sm font-medium">Each year</span>
              {items.map(({ key, name, unit }) => (
                <div key={key} className="contents">
                  <span className="min-w-0 break-words">{name} <span className="text-muted-foreground text-sm">{unit === "each" ? "for one" : `for 1 ${unit}`}</span></span>
                  <Input aria-label={`${name}, to build`} name={`${key} build`} {...box} defaultValue={settings.prices[key]?.build ?? ""} />
                  <Input aria-label={`${name}, each year`} name={`${key} upkeep`} {...box} defaultValue={settings.prices[key]?.upkeep ?? ""} />
                </div>
              ))}
            </div>
          </fieldset>
          <fieldset className="grid gap-3">
            <legend className="mb-1 font-semibold">Limits</legend>
            <p className="text-muted-foreground text-sm">Look up the rules for your plot and enter them here. Leave a field empty when there is no limit.</p>
            <div className="grid items-end gap-4 sm:grid-cols-2">
              {LIMITS.map(([key, label]) => <Field key={key} label={label} name={`limit ${key}`} {...box} defaultValue={settings.limits[key] ?? ""} />)}
            </div>
          </fieldset>
          <DialogFooter><Button type="submit" disabled={save.isPending}>Save</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
