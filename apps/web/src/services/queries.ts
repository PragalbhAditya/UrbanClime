import { MutationCache, QueryCache, QueryClient, queryOptions, useMutation } from "@tanstack/react-query"
import { toast } from "sonner"
import type { RoomFile, SurfaceFile } from "@/features/studio/results"
import type { Variable } from "@/features/monitoring/stations"
import type { CellFile, Dataset } from "@/features/city/city"
import type { Polygon } from "@/lib/geojson"
import { ApiError, call, http, type Schemas } from "@/services/api"

export function makeQueryClient(): QueryClient {
  const client: QueryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: (count, error) => error instanceof ApiError && error.status === 0 && count < 2 },
    },
    // Nothing here is expensive to load, so any change refreshes whatever is on screen.
    mutationCache: new MutationCache({ onSuccess: () => void client.invalidateQueries() }),
    queryCache: new QueryCache({
      onError: (error) => {
        if (error instanceof ApiError && error.status === 401) client.setQueryData(["me"], null)
      },
    }),
  })
  return client
}

/** For one-click actions. Forms use useMutation directly and show the error in place. */
export function useAction<Input = void>(run: (input: Input) => Promise<unknown>, done: string) {
  return useMutation({
    mutationFn: run,
    onSuccess: () => toast.success(done),
    onError: (error) => toast.error(error.message),
  })
}

export const isActive = (status: Schemas["JobStatus"]) => status === "queued" || status === "validating" || status === "running"

/** The last so many hours, or between two moments. */
export type Period = { hours: number } | { from: string; to: string }
const between = (period: Period) =>
  "hours" in period
    ? { start: new Date(Date.now() - period.hours * 3_600_000).toISOString() }
    : { start: period.from, end: period.to }
const LIVE = 15_000

export const queries = {
  me: () =>
    queryOptions({
      queryKey: ["me"],
      queryFn: async (): Promise<Schemas["MeOut"] | null> => {
        try {
          return await call(http.GET("/api/v1/auth/me"))
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) return null
          throw error
        }
      },
    }),
  dashboard: (organization_id: string) =>
    queryOptions({
      queryKey: ["organization", organization_id, "dashboard"],
      queryFn: () =>
        call(http.GET("/api/v1/organizations/{organization_id}/dashboard", { params: { path: { organization_id } } })),
    }),
  members: (organization_id: string) =>
    queryOptions({
      queryKey: ["organization", organization_id, "members"],
      queryFn: () =>
        call(http.GET("/api/v1/organizations/{organization_id}/members", { params: { path: { organization_id } } })),
    }),
  invitations: (organization_id: string) =>
    queryOptions({
      queryKey: ["organization", organization_id, "invitations"],
      queryFn: () =>
        call(http.GET("/api/v1/organizations/{organization_id}/invitations", { params: { path: { organization_id } } })),
    }),
  subscription: (organization_id: string) =>
    queryOptions({
      queryKey: ["organization", organization_id, "subscription"],
      queryFn: () => call(http.GET("/api/v1/organizations/{organization_id}/subscription", { params: { path: { organization_id } } })),
    }),
  plans: () => queryOptions({ queryKey: ["platform", "plans"], queryFn: () => call(http.GET("/api/v1/admin/plans")) }),
  customers: (query: { q: string; requests: boolean; limit: number; offset: number }) =>
    queryOptions({
      queryKey: ["platform", "organizations", query],
      queryFn: () => call(http.GET("/api/v1/admin/organizations", { params: { query } })),
    }),
  customer: (organization_id: string) =>
    queryOptions({
      queryKey: ["platform", "organization", organization_id],
      queryFn: () => call(http.GET("/api/v1/admin/organizations/{organization_id}", { params: { path: { organization_id } } })),
    }),
  projects: (
    organization_id: string,
    query: { q?: string; type?: Schemas["ProjectType"]; archived?: boolean; limit?: number; offset?: number },
  ) =>
    queryOptions({
      queryKey: ["organization", organization_id, "projects", query],
      queryFn: () =>
        call(
          http.GET("/api/v1/organizations/{organization_id}/projects", {
            params: { path: { organization_id }, query },
          }),
        ),
    }),
  project: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}", { params: { path: { project_id } } })),
    }),
  projectMembers: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "members"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/members", { params: { path: { project_id } } })),
    }),
  files: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "files"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/files", { params: { path: { project_id } } })),
    }),
  weather: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "weather"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/weather", { params: { path: { project_id } } })),
    }),
  site: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "site"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/site", { params: { path: { project_id } } })),
    }),
  siteFeatures: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "features"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/site/features", { params: { path: { project_id } } })),
    }),
  mapConfig: () =>
    queryOptions({
      queryKey: ["map-config"],
      queryFn: () => call(http.GET("/api/v1/geo/config")),
      staleTime: Infinity,
    }),
  measurements: (boundary: Polygon | null) =>
    queryOptions({
      queryKey: ["measure", boundary],
      queryFn: () => call(http.POST("/api/v1/geo/measure", { body: { boundary: boundary! } })),
      enabled: boundary !== null,
      staleTime: Infinity,
    }),
  library: (organization_id: string) =>
    queryOptions({
      queryKey: ["organization", organization_id, "library"],
      queryFn: () => call(http.GET("/api/v1/organizations/{organization_id}/library", { params: { path: { organization_id } } })) as Promise<Schemas["LibraryOut"]>,
    }),
  designs: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "designs"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/designs", { params: { path: { project_id } } })),
    }),
  design: (project_id: string, design_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "design", design_id],
      queryFn: () =>
        // openapi-fetch loosens [x, y] pairs to plain lists, so say again what comes back
        call(
          http.GET("/api/v1/projects/{project_id}/designs/{design_id}", { params: { path: { project_id, design_id } } }),
        ) as Promise<Schemas["DesignDetailOut"]>,
    }),
  designRevisions: (project_id: string, design_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "design", design_id, "revisions"],
      queryFn: () =>
        call(
          http.GET("/api/v1/projects/{project_id}/designs/{design_id}/revisions", {
            params: { path: { project_id, design_id } },
          }),
        ),
    }),
  simulations: (project_id: string, design_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "design", design_id, "simulations"],
      queryFn: () =>
        call(http.GET("/api/v1/projects/{project_id}/simulations", { params: { path: { project_id }, query: { design_id } } })),
      refetchInterval: ({ state }) => (state.data?.items.some((job) => isActive(job.status)) ? 1000 : false),
    }),
  /** Every study in a project, whatever its design. */
  studies: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "simulations"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/simulations", { params: { path: { project_id } } })),
    }),
  /** Designs beside one another. No goals: the API takes the usual ones that are known for all of them. */
  designComparison: (project_id: string, design: string[], goal: string[]) =>
    queryOptions({
      queryKey: ["project", project_id, "design-comparison", design, goal],
      queryFn: () =>
        call(
          http.GET("/api/v1/projects/{project_id}/comparison", {
            params: { path: { project_id }, query: { design, goal: goal.length > 0 ? goal : undefined } },
          }),
        ),
      refetchInterval: ({ state }) => (state.data?.studies.some((s) => s.runs.some((r) => r.state === "running")) ? 3000 : false),
    }),
  suggestions: (project_id: string, design_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "design", design_id, "suggestions"],
      queryFn: () =>
        call(http.GET("/api/v1/projects/{project_id}/designs/{design_id}/suggestions", { params: { path: { project_id, design_id } } })),
    }),
  stations: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "stations"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/devices", { params: { path: { project_id } } })),
      refetchInterval: LIVE,
    }),
  readings: (project_id: string, device_id: string, variable: Variable, period: Period) =>
    queryOptions({
      queryKey: ["project", project_id, "stations", device_id, "readings", variable, period],
      queryFn: () =>
        call(
          http.GET("/api/v1/projects/{project_id}/devices/{device_id}/readings", {
            params: { path: { project_id, device_id }, query: { variable, ...between(period) } },
          }),
        ),
      refetchInterval: LIVE,
    }),
  /** Beside "nasa", or beside a room, given as study/room. */
  comparison: (project_id: string, device_id: string, variable: Variable, period: Period, against: string) =>
    queryOptions({
      queryKey: ["project", project_id, "stations", device_id, "comparison", variable, period, against],
      queryFn: () => {
        const [job_id, room_id] = against === "nasa" ? [] : against.split("/")
        return call(
          http.GET("/api/v1/projects/{project_id}/devices/{device_id}/comparison", {
            params: { path: { project_id, device_id }, query: { variable, ...between(period), job_id, room_id } },
          }),
        )
      },
      staleTime: 60_000,
    }),
  /** A finished simulation never changes, so its file is fetched once. */
  output: (project_id: string, job_id: string, name = "surfaces.json") =>
    queryOptions({
      queryKey: ["project", project_id, "simulation", job_id, name],
      queryFn: () =>
        call(
          http.GET("/api/v1/projects/{project_id}/simulations/{job_id}/outputs/{name}", {
            params: { path: { project_id, job_id, name } },
          }),
        ) as unknown as Promise<SurfaceFile | RoomFile>,
      staleTime: Infinity,
    }),
  interventions: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "interventions"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/interventions", { params: { path: { project_id } } })),
    }),
  /** Worked out from the readings when it is asked for. Days change once a day, so it isn't asked for again and again. */
  interventionResult: (project_id: string, intervention_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "interventions", intervention_id, "result"],
      queryFn: () =>
        call(http.GET("/api/v1/projects/{project_id}/interventions/{intervention_id}/result", { params: { path: { project_id, intervention_id } } })),
      staleTime: 60_000,
    }),
  heatMaps: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "heat-maps"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/heat-maps", { params: { path: { project_id } } })),
      refetchInterval: ({ state }) => (state.data?.items.some((job) => isActive(job.status)) ? 2000 : false),
    }),
  heatMapFile: <Name extends "dataset.json" | "cells.geojson">(project_id: string, job_id: string, name: Name) =>
    queryOptions({
      queryKey: ["project", project_id, "heat-map", job_id, name],
      queryFn: () =>
        call(
          http.GET("/api/v1/projects/{project_id}/heat-maps/{job_id}/outputs/{name}", { params: { path: { project_id, job_id, name } } }),
        ) as unknown as Promise<Name extends "dataset.json" ? Dataset : CellFile>,
      staleTime: Infinity,
    }),
  reports: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "reports"],
      queryFn: () => call(http.GET("/api/v1/projects/{project_id}/reports", { params: { path: { project_id } } })),
      refetchInterval: ({ state }) => (state.data?.items.some((job) => isActive(job.status)) ? 1000 : false),
    }),
  designSurroundings: (project_id: string, design_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "design", design_id, "surroundings"],
      queryFn: () =>
        call(
          http.GET("/api/v1/projects/{project_id}/designs/{design_id}/surroundings", {
            params: { path: { project_id, design_id } },
          }),
        ),
    }),
}
