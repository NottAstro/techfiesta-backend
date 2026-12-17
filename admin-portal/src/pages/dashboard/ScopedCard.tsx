import { useState } from 'react'
import { saveBlob } from '../../api/blobs'
import { exportEventRoster, getStaffDashboard } from '../../api/staffDashboard'
import type { AssignedEvent } from '../../api/staffDashboard'
import { FormError } from '../../components/FormError'
import { STATE_LABELS } from '../events/eventShared'
import { HANDLING_RULE } from '../exports/Exports'
import { refusalText } from '../reconciliation/shared'
import { Body, ComputedAt, formatValue, useReport } from '../analytics/shared'
import styles from './Dashboard.module.css'

// Slice 4.14d (C-1, C-2): the figures of the caller's own module, assigned events or stall, as the server sends
// them, and the Event Coordinator's export of an assigned event. Hiding is a convenience; the server enforces.

export function ScopedCard() {
  const { state, retry } = useReport(getStaffDashboard, [])
  return (
    <section aria-labelledby="dash-scoped" className={`${styles.card} ${styles.wide}`}>
      <h2 id="dash-scoped">Your figures</h2>
      <Body state={state} retry={retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={retry} />
            <ul className={styles.stats} aria-label="Your figures list">
              {data.figures.map((f) => (
                <li key={f.key}>
                  <span>{f.label}</span>
                  <span className={styles.num}>{formatValue(f)}</span>
                </li>
              ))}
            </ul>
            {data.role === 'EVENT_COORDINATOR' && <AssignedEvents events={data.events} />}
          </>
        )}
      </Body>
    </section>
  )
}

function AssignedEvents({ events }: { events: AssignedEvent[] }) {
  const [ticked, setTicked] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  if (events.length === 0) return <p>No event is assigned to you.</p>

  async function run(ref: string) {
    setBusy(ref)
    setError(null)
    try {
      const { blob } = await exportEventRoster(ref)
      saveBlob(blob, `tf-event-${ref}.csv`)
    } catch (e) {
      setError(refusalText(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <>
      <p>{HANDLING_RULE}</p>
      <p>
        <label>
          <input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} /> I have read the handling rule.
        </label>
      </p>
      <FormError message={error} />
      <div style={{ overflowX: 'auto' }}>
        <table>
          <caption>Your assigned events</caption>
          <thead>
            <tr>
              <th scope="col">Event</th>
              <th scope="col">Registered</th>
              <th scope="col">Confirmed</th>
              <th scope="col">Checked in</th>
              <th scope="col">Export</th>
            </tr>
          </thead>
          <tbody>
            {events.map((event) => (
              <tr key={event.ref}>
                <th scope="row">
                  {event.title} <span className={styles.muted}>({STATE_LABELS[event.state as keyof typeof STATE_LABELS] ?? event.state})</span>
                </th>
                <td>{event.registered}</td>
                <td>{event.confirmed}</td>
                <td>{event.checked_in}</td>
                <td>
                  <button type="button" disabled={!ticked || busy !== null} aria-label={`Export registrations for ${event.title}`} onClick={() => run(event.ref)}>
                    Download CSV
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
