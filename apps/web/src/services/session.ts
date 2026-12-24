import { createContext, use } from "react"
import { useParams } from "react-router"
import type { Schemas } from "@/services/api"

export const SessionContext = createContext<Schemas["MeOut"] | null>(null)

/** The signed-in person. Only for screens inside RequireSession. */
export function useSession() {
  const me = use(SessionContext)
  if (!me) throw new Error("useSession needs a signed-in screen")
  return me
}

/** The organization in the address. Only for screens inside OrganizationLayout. */
export function useOrganization() {
  const { organizationId } = useParams()
  const organization = useSession().organizations.find((o) => o.id === organizationId)
  if (!organization) throw new Error("useOrganization needs an organization screen")
  return organization
}
