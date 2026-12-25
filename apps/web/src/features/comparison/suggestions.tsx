import { useQuery } from "@tanstack/react-query"
import { useId, useState } from "react"
import { Link } from "react-router"
import { Loaded } from "@/components/feedback"
import { Button } from "@/components/ui/button"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { call, http, type Schemas } from "@/services/api"
import { queries, useAction } from "@/services/queries"
import { amount, type Compared } from "./compare"

const SURE = {
  well_known: "It works like this almost everywhere.",
  depends: "How much it helps depends on the place and the design.",
}

type Props = { project: Schemas["ProjectDetailOut"]; data: Compared; canMake: boolean; onMade: (id: string) => void }

export function Suggestions({ project, data, canMake, onMade }: Props) {
  const id = useId()
  const [picked, setPicked] = useState("")
  const design = data.designs.find((d) => d.id === picked) ?? data.designs[0]!
  const suggestions = useQuery(queries.suggestions(project.id, design.id))
  const make = useAction(async (key: string) => {
    const path = { project_id: project.id, design_id: design.id, key }
    onMade((await call(http.POST("/api/v1/projects/{project_id}/designs/{design_id}/suggestions/{key}", { params: { path } }))).id)
  }, "Design made. Run the studies for it to see what the change does.")
  return (
    <section className="grid gap-4" aria-labelledby="suggestions">
      <div className="grid gap-1">
        <h2 id="suggestions">What to try next</h2>
        <p className="text-muted-foreground max-w-prose">These are rules, not results. Each one makes a copy of the design with one change. Only a simulation of that copy tells what the change brings.</p>
      </div>
      {data.designs.length > 1 && (
        <div className="flex flex-wrap items-center gap-3">
          <label htmlFor={id} className="font-medium">For</label>
          <NativeSelect id={id} value={design.id} onChange={(e) => setPicked(e.target.value)}>
            {data.designs.map((d) => <NativeSelectOption key={d.id} value={d.id}>{d.name}</NativeSelectOption>)}
          </NativeSelect>
        </div>
      )}
      <Loaded query={suggestions}>
        {({ items }) =>
          items.length === 0 ? (
            <p>None of the rules finds anything to change in {design.name}.</p>
          ) : (
            <div className="bg-card divide-y rounded-lg border">
              {items.map((s) => (
                <article key={s.key} aria-labelledby={`${id}-${s.key}`} className="grid gap-x-8 gap-y-3 p-4 sm:p-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">
                  <div className="grid content-start gap-1">
                    <h3 id={`${id}-${s.key}`} className="font-semibold">{s.title}</h3>
                    <p>{s.why}</p>
                    <ul className="text-muted-foreground grid gap-1 pt-1 text-sm">{s.evidence.map((e) => <li key={e}>{e}</li>)}</ul>
                  </div>
                  <dl className="grid content-start gap-2 text-sm">
                    <Told name="Should bring">{s.expect} {SURE[s.confidence]}</Told>
                    <Told name="In return">{s.trade_off}</Told>
                    {s.can_make && <Told name="Construction cost">{s.cost_change === null ? "Not known until everything in it has a price." : s.cost_change === 0 ? "No change." : `${amount(Math.abs(s.cost_change), data.settings.currency)} ${s.cost_change > 0 ? "more" : "less"}, at your prices.`}</Told>}
                  </dl>
                  <div className="flex flex-wrap items-start gap-2 lg:w-40 lg:flex-col">
                    {canMake && s.can_make && <Button size="sm" disabled={make.isPending} onClick={() => make.mutate(s.key)}>Make this design</Button>}
                    <Button asChild size="sm" variant="ghost">
                      <Link to={`/o/${project.organization_id}/projects/${project.id}/designs/${design.id}?select=${s.objects.slice(0, 50).join(",")}`}>Show where</Link>
                    </Button>
                    {!s.can_make && <p className="text-muted-foreground text-sm">You have to draw this one yourself.</p>}
                  </div>
                </article>
              ))}
            </div>
          )
        }
      </Loaded>
    </section>
  )
}

function Told({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="font-medium">{name}</dt>
      <dd>{children}</dd>
    </div>
  )
}
