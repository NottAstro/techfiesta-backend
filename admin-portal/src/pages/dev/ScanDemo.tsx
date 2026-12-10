import { useState } from 'react'
import { ScanOrEnter } from '../../components/scanner/ScanOrEnter'
import { PageHeading } from '../../components/PageHeading'

/** Development-only demo of ScanOrEnter (the route exists only when import.meta.env.DEV is true). */
export function ScanDemo() {
  const [values, setValues] = useState<string[]>([])
  return (
    <>
      <PageHeading>Scan or enter (demo)</PageHeading>
      <ScanOrEnter onValue={(v) => setValues((list) => [v, ...list].slice(0, 5))} />
      <h2>Received</h2>
      {values.length === 0 ? <p>Nothing yet.</p> : <ul>{values.map((v, i) => <li key={`${i}-${v}`}>{v}</li>)}</ul>}
    </>
  )
}
