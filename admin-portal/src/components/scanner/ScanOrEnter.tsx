import { ManualEntry } from './ManualEntry'
import { QrScanner } from './QrScanner'

export type ScanSource = 'manual' | 'camera'

/** FR-API-31a / 31b, component level. Manual entry is always shown and is the main path; the camera is an
 *  optional extra where the browser supports it. Hands one string and where it came from to `onValue`; wiring
 *  and payload rules belong to Phase 4.
 *
 *  Both sources are untrusted input. A typed value is only trimmed, length-capped and checked for control
 *  characters ([PROP]); a camera value is the raw QR text. Phase 4 callers must validate BOTH on the server.
 *  `headingLevel` is the level of this component's own sub-heading, so the page keeps a valid outline. */
export function ScanOrEnter({
  onValue,
  headingLevel = 2,
}: {
  onValue: (value: string, source: ScanSource) => void
  headingLevel?: 2 | 3 | 4
}) {
  const Heading = `h${headingLevel}` as 'h2' | 'h3' | 'h4'
  return (
    <section aria-label="Scan or enter an ID">
      <ManualEntry onValue={onValue} />
      <Heading>Or scan a QR code</Heading>
      <QrScanner onValue={onValue} />
    </section>
  )
}
