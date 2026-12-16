/** Read the server's own CSV (every cell quoted, `""` for a quote, CRLF rows, an optional byte-order mark). */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  for (const match of text.replace(/^﻿/, '').matchAll(/"((?:[^"]|"")*)"(,|\r\n|$)/g)) {
    row.push((match[1] ?? '').replaceAll('""', '"'))
    if (match[2] !== ',') {
      rows.push(row)
      row = []
    }
  }
  return rows
}
