// The layout of a report. Every word and number comes from book.json; nothing is decided here but how it looks.
#let book = json("book.json")
#let (ink, soft, teal, night, rule-colour, wash) = (
  rgb("#17262b"), rgb("#52656a"), rgb("#0f5c63"), rgb("#0c3a40"), rgb("#c5d0d0"), rgb("#f0f4f4"),
)
#let fonts = ("Anek Latin", "Anek Latin Ext", "Anek Devanagari")
#let made = datetime(year: book.made.at(0), month: book.made.at(1), day: book.made.at(2))

#set document(title: book.title, author: book.author, date: made)
#set text(font: fonts, size: 9.5pt, fill: ink, lang: "en", region: "GB")
#set par(leading: 0.62em, spacing: 0.95em)
#set table(stroke: none)

// A drawing, with its words set over it in the type of the report
#let drawn(d, alt: none) = box(width: d.width * 1pt, height: d.height * 1pt, {
  place(top + left, image(bytes(d.svg), width: d.width * 1pt, height: d.height * 1pt, alt: alt))
  for l in d.labels {
    let words = text(
      size: l.size * 1pt, fill: rgb(l.color), weight: if l.bold { "semibold" } else { "regular" }, l.text,
    )
    place(top + left, dx: l.x * 1pt, dy: l.y * 1pt, context {
      let size = measure(words)
      let back = if l.anchor == "middle" { size.width / 2 } else if l.anchor == "end" { size.width } else { 0pt }
      move(dx: -back, dy: -size.height / 2, box(width: size.width, words))
    })
  }
})

#let caption(words) = if words != "" { text(size: 8pt, fill: soft, words) }

// Cells between two stars are bold
#let cell(words, bold) = {
  let marked = bold and words.starts-with("**") and words.ends-with("**") and words.len() > 4
  if marked { strong(words.slice(2, -2)) } else { words }
}

#let grid-of(b) = {
  let sides = b.columns.map(c => if c.align == "right" { right } else { left })
  set text(size: 8.3pt)
  set par(leading: 0.5em)
  table(
    columns: b.columns.map(c => c.width * 1fr),
    align: (x, y) => sides.at(x) + if y == 0 { bottom } else { top },
    inset: (x, y) => (left: if x == 0 { 0pt } else { 5pt }, right: if x == sides.len() - 1 { 0pt } else { 5pt }, y: 4pt),
    stroke: (x, y) => (bottom: if y == 0 { 0.8pt + ink } else { 0.4pt + rule-colour }),
    table.header(..b.columns.map(c => text(weight: "semibold", c.title))),
    ..b.rows.flatten().map(words => [#cell(words, b.at("bold", default: false))]),
  )
  if b.note != "" { caption(b.note) }
}

#let show-block(b) = {
  if b.type == "heading" { heading(level: b.level, b.text) }
  else if b.type == "paragraph" { block(width: 100%, sticky: b.sticky, if b.soft { text(size: 8.3pt, fill: soft, b.text) } else { b.text }) }
  else if b.type == "note" {
    block(width: 100%, fill: wash, inset: (x: 10pt, y: 8pt), stroke: (left: 2pt + teal), breakable: false, b.text)
  }
  else if b.type == "bullets" {
    list(marker: text(fill: teal, "•"), indent: 0pt, body-indent: 7pt, spacing: 0.75em, ..b.items.map(i => [#i]))
  }
  else if b.type == "facts" {
        block(breakable: b.rows.len() > 14, grid(columns: (112pt, 1fr), column-gutter: 10pt, row-gutter: 6.5pt,
      ..b.rows.map(r => (text(fill: soft, r.at(0)), [#r.at(1)])).flatten()))
  }
  else if b.type == "table" { // A table that fits on a page stays in one piece
    block(width: 100%, above: 1.1em, below: 1.1em, breakable: b.rows.len() > 30, grid-of(b)) }
  else if b.type == "figure" {
        // A scale stays with the maps it is for
    block(breakable: false, sticky: "title" in b, above: 1.2em, below: 1.2em, {
      if "title" in b { block(below: 5pt, text(size: 8.3pt, weight: "semibold", b.title)) }
      drawn(b, alt: b.alt)
      if b.caption != "" { block(above: 5pt, caption(b.caption)) }
    })
  }
  else if b.type == "figures" {
    // Drawings stand on one line, whatever their height, with their captions under them
    for some in b.figures.chunks(b.columns) {
      block(breakable: false, below: 14pt, grid(
        columns: (1fr,) * b.columns, column-gutter: 16pt, row-gutter: 5pt,
        ..range(b.columns).map(n => if n < some.len() { align(bottom, drawn(some.at(n), alt: some.at(n).alt)) }),
        ..some.map(f => caption(f.caption)),
      ))
    }
  }
}

// The cover
#page(margin: 0pt, fill: night, {
  set text(fill: white)
  place(top + left, dx: 56pt, dy: 56pt, text(size: 11pt, weight: "semibold", "UrbanClime"))
  place(top + left, dx: 56pt, dy: 100pt, box(width: 483pt, {
    set par(leading: 0.35em)
    text(size: if book.title.len() > 60 { 26pt } else { 36pt }, weight: "semibold", book.title)
  }))
  if book.cover.hero != none {
    place(bottom + center, dy: -210pt, drawn(book.cover.hero, alt: "The main design, seen from the south-east"))
  }
  place(bottom + left, dx: 56pt, dy: -52pt, box(width: 483pt, {
    line(length: 100%, stroke: 0.5pt + rgb("#4f8086"))
    v(8pt)
    grid(columns: (100pt, 1fr), align: top + left, row-gutter: 8pt,
      ..book.cover.facts.map(r => (text(fill: rgb("#a9c8cb"), r.at(0)), [#r.at(1)])).flatten())
  }))
})

#set page(
  margin: (left: 59pt, right: 54pt, top: 62pt, bottom: 60pt),
  footer: context {
    set text(size: 7.5pt, fill: soft)
    grid(columns: (1fr, auto), book.title, [#counter(page).display() of #counter(page).final().first()])
  },
)
#show heading.where(level: 1): it => {
  pagebreak(weak: true)
  block(below: 16pt, text(size: 22pt, weight: "semibold", it.body))
}
#show heading.where(level: 2): it => block(above: 20pt, below: 9pt, sticky: true, text(size: 13pt, weight: "semibold", fill: teal, it.body))
#show heading.where(level: 3): it => block(above: 14pt, below: 7pt, sticky: true, text(size: 10pt, weight: "semibold", it.body))
#show strong: set text(weight: "semibold")

#{
  show outline.entry.where(level: 1): it => { v(6pt); strong(it) }
  outline(title: "Contents", depth: 2, indent: 12pt)
}

#for chapter in book.chapters {
  heading(level: 1, chapter.title)
  if chapter.about != "" { block(below: 12pt, text(fill: soft, size: 10.5pt, chapter.about)) }
  for b in chapter.blocks { show-block(b) }
}
#context [#metadata(counter(page).final().first()) <pages>]
