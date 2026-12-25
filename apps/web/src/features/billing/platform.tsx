import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"
import { useDeferredValue, useId, useState, type FormEvent } from "react"
import { Link, Outlet, useParams } from "react-router"
import { ErrorMessage, Loaded } from "@/components/feedback"
import { Field } from "@/components/field"
import { Logo } from "@/components/logo"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { NotFound } from "@/features/auth/guards"
import { bytes, dateTime, timeAgo } from "@/lib/format"
import { call, http, type Schemas } from "@/services/api"
import { queries } from "@/services/queries"
import { useSession } from "@/services/session"
import { cost, day } from "./billing"
import { PlanTable, Records, Standing } from "./parts"

type Managed = Schemas["ManagedPlanOut"]

/** For the people who run UrbanClime. The API refuses everyone else; this only hides what they can't use. */
export function PlatformLayout() {
  if (!useSession().is_platform_admin) return <NotFound />
  return (
    <div>
      <header className="bg-card flex flex-wrap items-center gap-x-6 gap-y-2 border-b px-6 py-4 md:px-10">
        <Link to="/platform" className="rounded-md"><Logo /></Link>
        <span className="mr-auto font-medium">Platform</span>
        <Link to="/" className="text-primary font-medium hover:underline">Your dashboard</Link>
      </header>
      <main className="mx-auto grid max-w-6xl gap-8 px-6 py-8 md:px-10"><Outlet /></main>
    </div>
  )
}

export function PlatformPage() {
  const plans = useQuery(queries.plans())
  return (
    <>
      <PageHeader title="Customers and plans" intro="How much each organization uses. Their projects are theirs, so you can't open them here." />
      <Customers />
      <section aria-labelledby="plans" className="grid gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="plans">Plans</h2><PlanDialog /></div>
        <Loaded query={plans}>
          {({ items }) => items.length === 0 ? (
            <p className="max-w-prose">Until you add a plan, nothing is limited for anyone. Prices and limits are yours to set.</p>
          ) : (
            <>
              {!items.some((p) => p.is_default) && <p className="max-w-prose">No plan is set for everyone without one, so new organizations have no limits.</p>}
              <PlanTable plans={items} title="Customers" extra={(p) => <PlanState plan={p as Managed} />} />
            </>
          )}
        </Loaded>
      </section>
    </>
  )
}

function PlanState({ plan }: { plan: Managed }) {
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="tabular-nums">{plan.customers}</span>
      {plan.is_default && <span>and everyone without a plan</span>}
      {plan.retired && <span className="text-muted-foreground">No longer offered</span>}
      <PlanDialog plan={plan} />
    </span>
  )
}

const PAGE = 50

function Customers() {
  const [q, setQ] = useState("")
  const [requests, setRequests] = useState(false)
  const [offset, setOffset] = useState(0)
  const customers = useQuery({ ...queries.customers({ q: useDeferredValue(q.trim()), requests, limit: PAGE, offset }), placeholderData: keepPreviousData })
  return (
    <section aria-label="Customers" className="grid gap-3">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="w-72 max-w-full"><Field label="Find" type="search" placeholder="Name or email" value={q} onChange={(e) => (setQ(e.target.value), setOffset(0))} /></div>
        <label className="flex items-center gap-2 pb-1.5">
          <input type="checkbox" className="accent-primary size-4" checked={requests} onChange={(e) => (setRequests(e.target.checked), setOffset(0))} />
          Only those asking for a plan
        </label>
      </div>
      <Loaded query={customers}>
        {({ items, total }) => items.length === 0 ? <p className="text-muted-foreground">Nobody matches.</p> : (
          <>
            <div className="bg-card overflow-x-auto rounded-lg border">
              <Table aria-label="Organizations">
                <TableHeader>
                  <TableRow>
                    <TableHead>Organization</TableHead><TableHead>Plan</TableHead><TableHead className="text-right">People</TableHead><TableHead className="text-right">Active projects</TableHead>
                    <TableHead className="text-right">Simulations this month</TableHead><TableHead className="text-right">Files</TableHead><TableHead>Since</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((o) => (
                    <TableRow key={o.id}>
                      <TableHead scope="row" className="max-w-72 whitespace-normal"><Link to={`/platform/organizations/${o.id}`} className="text-primary break-words hover:underline">{o.name}</Link></TableHead>
                      <TableCell>
                        {o.plan ?? "No plan"}{o.ends_on && `, ${o.ended ? "own plan ended" : "until"} ${day(o.ends_on)}`}
                        {o.requested && <span className="block font-medium">Asks for {o.requested}</span>}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{o.members}</TableCell>
                      <TableCell className="text-right tabular-nums">{o.projects}</TableCell>
                      <TableCell className="text-right tabular-nums">{o.runs_this_month}</TableCell>
                      <TableCell className="text-right tabular-nums">{bytes(o.storage_bytes)}</TableCell>
                      <TableCell title={dateTime(o.created_at)}>{timeAgo(o.created_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            {total > PAGE && (
              <div className="flex items-center gap-3">
                <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>Newer</Button>
                <span className="text-muted-foreground">{offset + 1} to {offset + items.length} of {total}</span>
                <Button variant="outline" size="sm" disabled={offset + items.length >= total} onClick={() => setOffset(offset + PAGE)}>Older</Button>
              </div>
            )}
          </>
        )}
      </Loaded>
    </section>
  )
}

const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim()
const count = (form: FormData, name: string) => (text(form, name) === "" ? null : Number(text(form, name)))
const CURRENCY = { pattern: "[A-Z]{3}", maxLength: 3, title: "Three capital letters, such as INR", required: true } as const
const AMOUNT = { inputMode: "decimal", pattern: "\\d{1,10}(\\.\\d{1,2})?", title: "A number with at most two decimals", required: true } as const

/** Runs a form with what is in it. */
const sending = (send: (form: FormData) => void) => (event: FormEvent<HTMLFormElement>) => {
  event.preventDefault()
  send(new FormData(event.currentTarget))
}

function PlanDialog({ plan }: { plan?: Managed }) {
  const [open, setOpen] = useState(false)
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const body = {
        name: text(form, "name"), description: text(form, "description"), price: text(form, "price"), currency: text(form, "currency"),
        interval: text(form, "interval") as Managed["interval"], is_default: form.has("is_default"),
        max_members: count(form, "max_members"), max_projects: count(form, "max_projects"), max_runs_a_month: count(form, "max_runs_a_month"), max_storage_mb: count(form, "max_storage_mb"),
      } // prettier-ignore
      return plan
        ? call(http.PATCH("/api/v1/admin/plans/{plan_id}", { params: { path: { plan_id: plan.id } }, body: { ...body, retired: form.has("retired") } }))
        : call(http.POST("/api/v1/admin/plans", { body }))
    },
    onSuccess: () => setOpen(false),
  })
  const id = useId()
  const whole = { type: "number", min: 0, step: 1 } as const
  return (
    <Dialog open={open} onOpenChange={(next) => (setOpen(next), save.reset())}>
      <DialogTrigger asChild>{plan ? <Button size="sm" variant="outline" aria-label={`Change ${plan.name}`}>Change</Button> : <Button>Add a plan</Button>}</DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <form className="grid gap-5" onSubmit={sending(save.mutate)}>
          <DialogHeader>
            <DialogTitle>{plan ? `Change ${plan.name}` : "Add a plan"}</DialogTitle>
            <DialogDescription>{plan ? "What you change counts at once for everyone who is on it. Nothing of theirs is deleted." : "Leave a limit empty when there is none."}</DialogDescription>
          </DialogHeader>
          <ErrorMessage error={save.error} />
          <Field label="Name" name="name" defaultValue={plan?.name} maxLength={80} required />
          <Field label="Description" name="description" defaultValue={plan?.description} maxLength={500} />
          <div className="grid items-start gap-4 sm:grid-cols-3">
            <Field label="Price" name="price" defaultValue={plan?.price} {...AMOUNT} />
            <Field label="Currency" name="currency" defaultValue={plan?.currency ?? "INR"} {...CURRENCY} />
            <div className="grid content-start gap-1.5">
              <Label htmlFor={`${id}-interval`}>For each</Label>
              <NativeSelect id={`${id}-interval`} name="interval" defaultValue={plan?.interval ?? "month"}>
                <NativeSelectOption value="month">Month</NativeSelectOption>
                <NativeSelectOption value="year">Year</NativeSelectOption>
              </NativeSelect>
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="People" name="max_members" {...whole} min={1} defaultValue={plan?.max_members ?? ""} />
            <Field label="Active projects" name="max_projects" {...whole} defaultValue={plan?.max_projects ?? ""} />
            <Field label="Simulations a month" name="max_runs_a_month" {...whole} defaultValue={plan?.max_runs_a_month ?? ""} />
            <Field label="Files (MB)" name="max_storage_mb" {...whole} defaultValue={plan?.max_storage_mb ?? ""} />
          </div>
          <div className="grid gap-2">
            <label className="flex items-center gap-2"><input type="checkbox" name="is_default" className="accent-primary size-4" defaultChecked={plan?.is_default} />Everyone without a plan of their own has this one</label>
            {plan && <label className="flex items-center gap-2"><input type="checkbox" name="retired" className="accent-primary size-4" defaultChecked={plan.retired} />No longer offered</label>}
          </div>
          <DialogFooter><Button type="submit" disabled={save.isPending}>{plan ? "Save plan" : "Add plan"}</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function CustomerPage() {
  const { organizationId = "" } = useParams()
  const customer = useQuery(queries.customer(organizationId))
  const plans = useQuery(queries.plans())
  return (
    <Loaded query={customer}>
      {(data) => (
        <>
          <div className="grid gap-3">
            <Link to="/platform" className="text-primary justify-self-start font-medium hover:underline">All customers</Link>
            <PageHeader title={data.name} intro={<>Owned by {data.owners.map((o, i) => <span key={o.email}>{i > 0 && ", "}{o.name} (<a href={`mailto:${o.email}`} className="text-primary hover:underline">{o.email}</a>)</span>)}.</>} />
          </div>
          <Standing subscription={data.subscription} />
          <Loaded query={plans}>{({ items }) => <ChangePlan key={data.subscription.requested?.id ?? data.subscription.plan?.id} customer={data} plans={items} />}</Loaded>
          <Records subscription={data.subscription} action={(r) => <VoidDialog organization_id={data.id} record={r} />} />
          <AddRecord organization_id={data.id} currency={data.subscription.plan?.currency ?? "INR"} />
        </>
      )}
    </Loaded>
  )
}

function ChangePlan({ customer, plans }: { customer: Schemas["CustomerOut"]; plans: Managed[] }) {
  const id = useId()
  const { plan, requested, ends_on, ended } = customer.subscription
  const own = ends_on || ended ? customer.subscription.ended_plan ?? plan?.name : plan?.name
  const change = useMutation({
    mutationFn: (form: FormData) =>
      call(http.PUT("/api/v1/admin/organizations/{organization_id}/subscription", { params: { path: { organization_id: customer.id } }, body: { plan_id: text(form, "plan"), ends_on: text(form, "ends_on") || null } })),
  })
  const offered = plans.filter((p) => !p.retired || p.name === own)
  if (offered.length === 0) return null
  return (
    <section aria-labelledby={`${id}-change`} className="grid gap-3">
      <h2 id={`${id}-change`}>Change their plan</h2>
      {requested && <p className="font-medium">Asks for {requested.name}, {cost(requested)}.</p>}
      <form className="flex flex-wrap items-end gap-4" onSubmit={sending(change.mutate)}>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-plan`}>Plan</Label>
          <NativeSelect id={`${id}-plan`} name="plan" defaultValue={requested?.id ?? plan?.id}>
            {offered.map((p) => <NativeSelectOption key={p.id} value={p.id}>{p.name}, {cost(p)}</NativeSelectOption>)}
          </NativeSelect>
        </div>
        <Field label="Last day" name="ends_on" type="date" />
        <Button type="submit" disabled={change.isPending}>Change plan</Button>
      </form>
      <p className="text-muted-foreground max-w-prose text-sm">Leave the last day empty when it goes on. Their owners get an email. Agree the payment first: nothing is charged from here.</p>
      <ErrorMessage error={change.error} />
    </section>
  )
}

function AddRecord({ organization_id, currency }: { organization_id: string; currency: string }) {
  const id = useId()
  const [kind, setKind] = useState<Schemas["BillingKind"]>("invoice")
  const [fresh, setFresh] = useState(0) // a new key empties the form once it is saved
  const add = useMutation({
    mutationFn: (form: FormData) =>
      call(http.POST("/api/v1/admin/organizations/{organization_id}/billing-records", {
        params: { path: { organization_id } },
        body: { kind, number: text(form, "number"), amount: text(form, "amount"), currency: text(form, "currency"), issued_on: text(form, "issued_on"), due_on: text(form, "due_on") || null, note: text(form, "note") },
      })),
    onSuccess: () => setFresh(fresh + 1),
  })
  return (
    <form key={fresh} aria-labelledby={`${id}-add`} className="grid gap-3" onSubmit={sending(add.mutate)}>
      <h2 id={`${id}-add`}>Record an invoice or a payment</h2>
      <p className="text-muted-foreground max-w-prose text-sm">This writes down what you sent or received elsewhere. It isn't a tax invoice and moves no money.</p>
      <div className="grid items-start gap-4 sm:grid-cols-3">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-kind`}>What</Label>
          <NativeSelect id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value as Schemas["BillingKind"])}>
            <NativeSelectOption value="invoice">Invoice</NativeSelectOption>
            <NativeSelectOption value="payment">Payment</NativeSelectOption>
          </NativeSelect>
        </div>
        <Field label="Number" name="number" maxLength={80} required />
        <Field label="Date" name="issued_on" type="date" defaultValue={new Date().toISOString().slice(0, 10)} required />
        <Field label="Amount" name="amount" {...AMOUNT} />
        <Field label="Currency" name="currency" defaultValue={currency} {...CURRENCY} />
        {kind === "invoice" && <Field label="Due" name="due_on" type="date" />}
        <div className="sm:col-span-3"><Field label="Note" name="note" maxLength={500} /></div>
      </div>
      <ErrorMessage error={add.error} />
      <Button type="submit" variant="outline" className="justify-self-start" disabled={add.isPending}>Record it</Button>
    </form>
  )
}

function VoidDialog({ organization_id, record }: { organization_id: string; record: Schemas["BillingRecordOut"] }) {
  const [open, setOpen] = useState(false)
  const cancel = useMutation({
    mutationFn: (form: FormData) =>
      call(http.POST("/api/v1/admin/organizations/{organization_id}/billing-records/{record_id}/void", { params: { path: { organization_id, record_id: record.id } }, body: { reason: text(form, "reason") } })),
    onSuccess: () => setOpen(false),
  })
  return (
    <Dialog open={open} onOpenChange={(next) => (setOpen(next), cancel.reset())}>
      <DialogTrigger asChild><Button size="sm" variant="outline" aria-label={`Mark ${record.number} void`}>Mark void</Button></DialogTrigger>
      <DialogContent>
        <form className="grid gap-5" onSubmit={sending(cancel.mutate)}>
          <DialogHeader>
            <DialogTitle>Mark {record.number} void?</DialogTitle>
            <DialogDescription>It stays in the list with your reason, and no longer counts. This can't be undone.</DialogDescription>
          </DialogHeader>
          <ErrorMessage error={cancel.error} />
          <Field label="Reason" name="reason" maxLength={500} required />
          <DialogFooter><Button type="submit" variant="destructive" disabled={cancel.isPending}>Mark void</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
