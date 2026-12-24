import { useMutation } from "@tanstack/react-query"
import { call, http, type Schemas } from "@/services/api"
import { useSun } from "./store"

export type RunProps = {
  project: string
  design: string
  dirty: boolean
  save: () => Promise<unknown> // a result always belongs to a saved version
}

type Settings = Schemas["SimulationIn"]["settings"]

/** Save the design if needed, start the simulation, and show its result when it is ready. */
export function useRun({ project, design, dirty, save }: RunProps) {
  return useMutation({
    mutationFn: async (settings: Settings) => {
      if (dirty) await save()
      return call(http.POST("/api/v1/projects/{project_id}/simulations", { params: { path: { project_id: project } }, body: { design_id: design, settings } }))
    },
    onSuccess: (job) => useSun.setState({ awaited: job.id }),
  })
}
