import type { ReactNode } from "react"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import type { Schemas } from "@/services/api"
import { cost, day, LIMITS, limit, money } from "./billing"

type Subscription = Schemas["SubscriptionOut"]

/** The plan an organization has now, and how much of it is used. */
export function Standing({ subscription: { plan, usage, ended, ended_plan, ends_on } }: { subscription: Subscription }) {
  return (
    <section aria-labelledby="plan-name" className="bg-card grid gap-5 rounded-lg border p-5">
      <div className="grid gap-1">
        <h2 id="plan-name">{plan?.name ?? "No plan"}</h2>
        <p>{plan ? cost(plan) : "Nothing is limited, because no plan has been set up."}</p>
        {plan?.description && <p className="text-muted-foreground max-w-prose break-words">{plan.description}</p>}
        {ends_on && (ended ? <p className="text-destructive">{ended_plan} ended on {day(ends_on)}.</p> : <p>Until {day(ends_on)}, that day included.</p>)}
      </div>
      <dl className="grid gap-x-10 gap-y-5 sm:grid-cols-2">
        {LIMITS.map(({ key, label, used, write }) => {
          const [now, most] = [used(usage), plan ? plan[key] : null]
          const full = most !== null && now >= most
          return (
            <div key={key} className="grid gap-1.5">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="grid gap-1.5">
                <span><span className="text-xl font-semibold">{write(now)}</span>{most !== null && ` of ${write(most)}`}</span>
                {most !== null && (
                  <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={most} aria-valuenow={Math.round(now * 10) / 10} className="bg-secondary h-1.5 overflow-hidden rounded-full">
                    <div className={full ? "bg-destructive h-full" : "bg-primary h-full"} style={{ width: `${most === 0 ? 100 : Math.min(100, (now / most) * 100)}%` }} />
                  </div>
                )}
                {full && <span className="text-sm">{now > most ? "More than the plan includes. What is there stays, but nothing can be added." : "Nothing left."}</span>}
              </dd>
            </div>
          )
        })}
      </dl>
    </section>
  )
}

export function Records({ subscription: { records, balance }, action }: { subscription: Subscription; action?: (record: Schemas["BillingRecordOut"]) => ReactNode }) {
  return (
    <section aria-labelledby="records" className="grid gap-3">
      <h2 id="records">Invoices and payments</h2>
      {balance.map(({ currency, due }) => (
        <p key={currency} className="font-medium">{due.startsWith("-") ? `Paid in advance: ${money(due.slice(1), currency)}` : `To pay: ${money(due, currency)}`}</p>
      ))}
      {records.length === 0 ? <p className="text-muted-foreground">Nothing has been billed yet.</p> : (
        <div className="bg-card overflow-x-auto rounded-lg border">
          <Table aria-label="Invoices and payments">
            <TableHeader>
              <TableRow>
                <TableHead>Date</TableHead><TableHead>What</TableHead><TableHead>Number</TableHead><TableHead className="text-right">Amount</TableHead><TableHead>Due</TableHead><TableHead>Note</TableHead>
                {action && <TableHead><span className="sr-only">Actions</span></TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {records.map((r) => (
                <TableRow key={r.id} className={r.void_reason ? "text-muted-foreground" : ""}>
                  <TableCell>{day(r.issued_on)}</TableCell>
                  <TableCell>{r.kind === "invoice" ? "Invoice" : "Payment"}</TableCell>
                  <TableCell className="min-w-28 break-words whitespace-normal">{r.number}</TableCell>
                  <TableCell className={`text-right tabular-nums ${r.void_reason ? "line-through" : ""}`}>{money(r.amount, r.currency)}</TableCell>
                  <TableCell>{r.due_on ? day(r.due_on) : ""}</TableCell>
                  <TableCell className="max-w-64 break-words whitespace-normal">{r.void_reason ? `Void: ${r.void_reason}` : r.note}</TableCell>
                  {action && <TableCell className="text-right">{!r.void_reason && action(r)}</TableCell>}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  )
}

export function PlanTable({ plans, extra, title }: { plans: Schemas["PlanOut"][]; extra: (plan: Schemas["PlanOut"]) => ReactNode; title: string }) {
  return (
    <div className="bg-card overflow-x-auto rounded-lg border">
      <Table aria-label="Plans">
        <TableHeader>
          <TableRow>
            <TableHead>Plan</TableHead><TableHead>Price</TableHead>
            {LIMITS.map((l) => <TableHead key={l.key} className="text-right">{l.key === "max_runs_a_month" ? "Simulations a month" : l.label}</TableHead>)}
            <TableHead>{title}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {plans.map((p) => (
            <TableRow key={p.id}>
              <TableHead scope="row" className="max-w-72 min-w-44 py-2.5 align-top whitespace-normal">
                <span className="break-words">{p.name}</span>
                {p.description && <span className="text-muted-foreground block text-sm font-normal break-words">{p.description}</span>}
              </TableHead>
              <TableCell className="align-top">{cost(p)}</TableCell>
              {LIMITS.map((l) => <TableCell key={l.key} className="text-right align-top tabular-nums">{limit(p[l.key], l.write)}</TableCell>)}
              <TableCell className="align-top">{extra(p)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
