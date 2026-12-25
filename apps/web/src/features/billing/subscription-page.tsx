import { useQuery } from "@tanstack/react-query"
import { Loaded } from "@/components/feedback"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { call, http, type Schemas } from "@/services/api"
import { queries, useAction } from "@/services/queries"
import { useOrganization } from "@/services/session"
import { PlanTable, Records, Standing } from "./parts"

export function SubscriptionPage() {
  const { id, name } = useOrganization()
  const subscription = useQuery(queries.subscription(id))
  return (
    <>
      <PageHeader title="Subscription" intro={`What ${name} may use, and what it has used.`} />
      <Loaded query={subscription}>{(data) => <Details organization_id={id} data={data} />}</Loaded>
    </>
  )
}

function Details({ organization_id, data }: { organization_id: string; data: Schemas["SubscriptionOut"] }) {
  const path = { params: { path: { organization_id } } }
  const ask = useAction((plan_id: string) => call(http.POST("/api/v1/organizations/{organization_id}/subscription/request", { ...path, body: { plan_id } })), "We have your request")
  const withdraw = useAction(() => call(http.DELETE("/api/v1/organizations/{organization_id}/subscription/request", path)), "Request withdrawn")
  const { plan, requested, offered } = data
  return (
    <>
      <Standing subscription={data} />
      {offered.length > 0 && (
        <section aria-labelledby="plans" className="grid gap-3">
          <h2 id="plans">Plans</h2>
          <p className="max-w-prose">Nothing is paid here. When you ask for a plan, we agree the payment with you by email and then change it. A smaller plan deletes nothing.</p>
          <PlanTable plans={offered} title="Yours" extra={(p) =>
            p.id === requested?.id ? (
              <span className="flex flex-wrap items-center gap-2">
                Asked for
                <Button size="sm" variant="outline" aria-label={`Withdraw the request for ${p.name}`} disabled={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw</Button>
              </span>
            ) : p.id === plan?.id ? "Your plan" : (
              <Button size="sm" variant="outline" aria-label={`Ask for ${p.name}`} disabled={ask.isPending} onClick={() => ask.mutate(p.id)}>Ask for it</Button>
            )} />
        </section>
      )}
      <Records subscription={data} />
    </>
  )
}
