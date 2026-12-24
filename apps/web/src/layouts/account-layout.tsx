import type { ReactNode } from "react"
import { Logo } from "@/components/logo"
import { SunPath } from "@/components/sun-path"

export function AccountLayout({ title, intro, children }: { title: string; intro?: ReactNode; children?: ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(26rem,2fr)_3fr]">
      <main className="bg-card flex flex-col gap-12 px-6 py-8 sm:px-12">
        <Logo />
        <div className="my-auto grid w-full max-w-sm gap-6 pb-16">
          <div className="grid gap-2">
            <h1>{title}</h1>
            {intro && <div className="text-muted-foreground">{intro}</div>}
          </div>
          {children}
        </div>
      </main>
      <aside className="bg-night hidden place-items-center p-12 lg:grid">
        <SunPath />
      </aside>
    </div>
  )
}
