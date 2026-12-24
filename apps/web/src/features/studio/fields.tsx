import { useId, useState, type ReactNode } from "react"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"

type NumberProps = {
  label: string
  unit?: string
  value: number | null
  onCommit: (value: number) => void
  onClear?: () => void // allows an empty field
  min?: number
  max?: number
  disabled?: boolean
}

const tidy = (value: number | null) => (value === null ? "" : String(Math.round(value * 1000) / 1000))

/** Changes the design when you leave the field or press Enter, so half-typed numbers never reach it. */
export function NumberField({ label, unit, value, onCommit, onClear, min = -Infinity, max = Infinity, disabled }: NumberProps) {
  const id = useId()
  const [text, setText] = useState(tidy(value))
  const [shown, setShown] = useState(value)
  if (shown !== value) {
    setShown(value)
    setText(tidy(value))
  }
  const commit = () => {
    if (text === tidy(value)) return
    const typed = Number(text)
    if (text.trim() === "" && onClear) onClear()
    else if (text.trim() === "" || !Number.isFinite(typed)) setText(tidy(value))
    else {
      const kept = Math.min(max, Math.max(min, typed))
      setText(tidy(kept))
      onCommit(kept)
    }
  }
  return (
    <div className="grid content-end gap-1">
      <Label htmlFor={id} className="text-muted-foreground text-[0.8125rem] font-normal">
        {label}
        {unit && ` (${unit})`}
      </Label>
      <Input
        id={id}
        inputMode="decimal"
        className="h-8 tabular-nums"
        value={text}
        disabled={disabled}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit()
          if (e.key === "Escape") setText(tidy(value))
          e.stopPropagation() // keep the studio's one-key shortcuts out of text fields
        }}
      />
    </div>
  )
}

export function TextField(props: { label: string; value: string; onCommit: (value: string) => void; disabled?: boolean }) {
  const id = useId()
  return (
    <div className="grid gap-1">
      <Label htmlFor={id} className="text-muted-foreground text-[0.8125rem] font-normal">
        {props.label}
      </Label>
      <Input
        id={id}
        key={props.value}
        className="h-8"
        defaultValue={props.value}
        maxLength={120}
        disabled={props.disabled}
        onBlur={(e) => e.target.value.trim() && e.target.value !== props.value && props.onCommit(e.target.value.trim())}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur()
          e.stopPropagation()
        }}
      />
    </div>
  )
}

type SelectProps<T extends string> = {
  label: string
  value: T
  options: readonly (readonly [T, string])[]
  onChange: (value: T) => void
  hint?: ReactNode
  disabled?: boolean
}

export function SelectField<T extends string>({ label, value, options, onChange, hint, disabled }: SelectProps<T>) {
  const id = useId()
  return (
    <div className="grid gap-1">
      <Label htmlFor={id} className="text-muted-foreground text-[0.8125rem] font-normal">
        {label}
      </Label>
      <NativeSelect id={id} value={value} disabled={disabled} className="w-full" onChange={(e) => onChange(e.target.value as T)}>
        {options.map(([key, text]) => (
          <NativeSelectOption key={key} value={key}>
            {text}
          </NativeSelectOption>
        ))}
      </NativeSelect>
      {hint && <p className="text-muted-foreground text-[0.8125rem]">{hint}</p>}
    </div>
  )
}
