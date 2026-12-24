import { useMutation } from "@tanstack/react-query"
import { useState } from "react"
import { toast } from "sonner"
import { ErrorMessage } from "@/components/feedback"
import { Field } from "@/components/field"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { call, http, type Schemas } from "@/services/api"

type Library = Schemas["LibraryOut"]
type Props = { organizationId: string; library: Library; canAdd: boolean; open: boolean; onClose: () => void }

export function LibraryDialog({ organizationId, library, canAdd, open, onClose }: Props) {
  const [adding, setAdding] = useState<"material" | "layers" | "glazing" | null>(null)
  const done = (name: string) => {
    toast.success(`${name} added to your library`)
    setAdding(null)
  }
  return (
    <Dialog open={open} onOpenChange={(now) => !now && onClose()}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>Materials</DialogTitle>
          <DialogDescription>
            Heat values come from the sources shown. Colours are only for drawing and never affect a result.
          </DialogDescription>
        </DialogHeader>
        {canAdd && !adding && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => setAdding("material")}>Add a material</Button>
            <Button variant="outline" size="sm" onClick={() => setAdding("layers")}>Add a wall, floor or roof</Button>
            <Button variant="outline" size="sm" onClick={() => setAdding("glazing")}>Add glass</Button>
          </div>
        )}
        {adding && <AddForm kind={adding} organizationId={organizationId} library={library} onDone={done} onCancel={() => setAdding(null)} />}
        <h3 className="mt-2 font-semibold">Walls, floors, roofs and glass</h3>
        <Table>
          <TableHeader>
            <TableRow><TableHead>Name</TableHead><TableHead>Heat loss (W/m²K)</TableHead><TableHead>Solar heat</TableHead><TableHead>Light</TableHead><TableHead>Source</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {library.constructions.map((c) => (
              <TableRow key={c.id}>
                <TableCell><Swatch color={c.color} />{c.name}</TableCell>
                <TableCell>{c.u_value.toFixed(2)}</TableCell>
                <TableCell>{c.shgc == null ? "" : `${Math.round(c.shgc * 100)}%`}</TableCell>
                <TableCell>{c.visible_transmittance == null ? "" : `${Math.round(c.visible_transmittance * 100)}%`}</TableCell>
                <TableCell className="text-muted-foreground max-w-72 whitespace-normal">{c.source}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <h3 className="mt-2 font-semibold">Materials</h3>
        <Table>
          <TableHeader>
            <TableRow><TableHead>Name</TableHead><TableHead>Conducts (W/mK)</TableHead><TableHead>Density (kg/m³)</TableHead><TableHead>Specific heat (J/kgK)</TableHead><TableHead>Absorbs sun</TableHead><TableHead>Radiates heat</TableHead><TableHead>Source</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {library.materials.map((m) => (
              <TableRow key={m.id}>
                <TableCell><Swatch color={m.color} />{m.name}</TableCell>
                <TableCell>{m.conductivity ?? ""}</TableCell>
                <TableCell>{m.density ?? ""}</TableCell>
                <TableCell>{m.specific_heat ?? ""}</TableCell>
                <TableCell>{m.solar_absorptance.toFixed(2)}</TableCell>
                <TableCell>{m.thermal_emittance.toFixed(2)}</TableCell>
                <TableCell className="text-muted-foreground max-w-72 whitespace-normal">{m.source}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </DialogContent>
    </Dialog>
  )
}

const Swatch = ({ color }: { color: string }) => (
  <span aria-hidden className="mr-2 inline-block size-3 rounded-sm border align-[-1px]" style={{ background: color }} />
)

type FormProps = { kind: "material" | "layers" | "glazing"; organizationId: string; library: Library; onDone: (name: string) => void; onCancel: () => void }

function AddForm({ kind, organizationId, library, onDone, onCancel }: FormProps) {
  const params = { path: { organization_id: organizationId } }
  const solids = library.materials.filter((m) => m.conductivity)
  const [layers, setLayers] = useState([{ material_id: solids[0]!.id, thickness_mm: "100" }])
  const add = useMutation({
    mutationFn: async (form: FormData) => {
      const text = (name: string) => String(form.get(name))
      const number = (name: string) => Number(form.get(name))
      const common = { name: text("name"), color: text("color") }
      if (kind === "material") {
        return call(http.POST("/api/v1/organizations/{organization_id}/materials", { params, body: {
          ...common, category: "masonry", source: text("source"), conductivity: number("conductivity"), density: number("density"),
          specific_heat: number("specific_heat"), solar_absorptance: number("solar_absorptance"), thermal_emittance: number("thermal_emittance"),
        } })) // prettier-ignore
      }
      return call(http.POST("/api/v1/organizations/{organization_id}/constructions", { params, body: kind === "glazing"
        ? { ...common, kind, source: text("source"), u_value: number("u_value"), shgc: number("shgc") / 100, visible_transmittance: number("light") / 100 }
        : { ...common, kind: "opaque", layers: layers.map((l) => ({ material_id: l.material_id, thickness_m: Number(l.thickness_mm) / 1000 })) },
      })) // prettier-ignore
    },
    onSuccess: ({ name }) => onDone(name),
  })
  const num = { type: "number", step: "any", required: true } as const
  return (
    <form className="grid gap-3 rounded-md border p-4" onSubmit={(e) => { e.preventDefault(); add.mutate(new FormData(e.currentTarget)) }}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Name" name="name" required maxLength={120} />
        <Field label="Colour in drawings" name="color" type="color" defaultValue="#b0a090" className="h-9 p-1" />
        {kind !== "layers" && <Field label="Source of these values" name="source" required minLength={3} maxLength={500} placeholder="Datasheet or test report" />}
        {kind === "material" && (
          <>
            <Field label="Conductivity (W/mK)" name="conductivity" {...num} min={0.001} max={500} />
            <Field label="Density (kg/m³)" name="density" {...num} min={1} max={25000} />
            <Field label="Specific heat (J/kgK)" name="specific_heat" {...num} min={100} max={10000} />
            <Field label="Share of sunlight absorbed (0–1)" name="solar_absorptance" {...num} min={0.01} max={0.99} />
            <Field label="Share of heat radiated (0–1)" name="thermal_emittance" {...num} min={0.01} max={0.99} />
          </>
        )}
        {kind === "glazing" && (
          <>
            <Field label="Heat loss, U-value (W/m²K)" name="u_value" {...num} min={0.1} max={7} />
            <Field label="Solar heat let in (%)" name="shgc" {...num} min={1} max={99} />
            <Field label="Light let in (%)" name="light" {...num} min={1} max={99} />
          </>
        )}
      </div>
      {kind === "layers" && (
        <fieldset className="grid gap-2">
          <legend className="mb-1 font-medium">Layers, from outside to inside</legend>
          {layers.map((layer, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <div className="grid gap-1">
                <Label htmlFor={`layer-${i}`}>Material {i + 1}</Label>
                <NativeSelect id={`layer-${i}`} value={layer.material_id} onChange={(e) => setLayers(layers.map((l, j) => (j === i ? { ...l, material_id: e.target.value } : l)))}>
                  {solids.map((m) => <NativeSelectOption key={m.id} value={m.id}>{m.name}</NativeSelectOption>)}
                </NativeSelect>
              </div>
              <Field label="Thickness (mm)" {...num} min={0.5} max={3000} value={layer.thickness_mm} onChange={(e) => setLayers(layers.map((l, j) => (j === i ? { ...l, thickness_mm: e.target.value } : l)))} />
              {layers.length > 1 && <Button type="button" variant="ghost" size="sm" onClick={() => setLayers(layers.filter((_, j) => j !== i))}>Remove layer</Button>}
            </div>
          ))}
          {layers.length < 10 && <Button type="button" variant="outline" size="sm" className="justify-self-start" onClick={() => setLayers([...layers, { material_id: solids[0]!.id, thickness_mm: "12" }])}>Add layer</Button>}
        </fieldset>
      )}
      <ErrorMessage error={add.error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={add.isPending}>Add to library</Button>
        <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  )
}
