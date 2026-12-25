import type { ReactNode } from "react"

export const Fold = ({ title, children }: { title: string; children: ReactNode }) => (
  <details className="max-w-prose">
    <summary className="cursor-pointer font-medium">{title}</summary>
    <div className="pt-2">{children}</div>
  </details>
)

export const Points = ({ items }: { items: ReactNode[] }) => (
  <ul className="text-muted-foreground grid list-disc gap-1.5 pl-5">
    {items.map((item, i) => <li key={i} className="break-words">{item}</li>)}
  </ul>
)
