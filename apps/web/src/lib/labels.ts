import type { Schemas } from "@/services/api"

type Role = Schemas["Role"]
type ProjectType = Schemas["ProjectType"]

export const PROJECT_TYPES: Record<ProjectType, { label: string; short: string; about: string }> = {
  site_analysis: { label: "New site analysis", short: "Site analysis", about: "Study a plot and what surrounds it before you design." },
  building_design: { label: "New building design", short: "Building design", about: "Design a building and its grounds with the climate in mind." },
  existing_building: { label: "Existing building assessment", short: "Existing building", about: "Find out how a standing building performs." },
  urban_heat_study: { label: "Urban heat study", short: "Urban heat study", about: "Look at heat across a neighbourhood or city." },
  iot_monitoring: { label: "IoT monitoring project", short: "IoT monitoring", about: "Record real conditions with sensors on site." },
}

export const ROLES: Record<Role, { label: string; about: string }> = {
  owner: { label: "Owner", about: "Everything, including other owners" },
  admin: { label: "Admin", about: "Every project, plus people, roles and the subscription" },
  project_manager: { label: "Project manager", about: "Every project, but not people's roles" },
  designer: { label: "Architect or designer", about: "Edits the projects they're added to" },
  analyst: { label: "Analyst", about: "Views the projects they're added to" },
  viewer: { label: "Viewer", about: "Views the projects they're added to" },
}

/** These only decide what to show. The API enforces the same rules. */
export const managesPeople = (role: Role) => role === "owner" || role === "admin"
export const createsProjects = (role: Role) => managesPeople(role) || role === "project_manager"
export const seesEveryProject = createsProjects
export const mayChange = (actor: Role, target: Role) => actor === "owner" || (actor === "admin" && target !== "owner")
export const grantable = (actor: Role) => (Object.keys(ROLES) as Role[]).filter((role) => mayChange(actor, role))
