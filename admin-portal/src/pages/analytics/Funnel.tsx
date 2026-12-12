import { useState } from 'react'
import { getFunnel } from '../../api/analytics'
import type { FunnelEvent } from '../../api/analytics'
import { DataTable } from '../../components/DataTable'
import { Body, ComputedAt, ReportShell, number, useReport } from './shared'

const pct = (p: number | null) => (p === null ? '\u2014' : `${p}%`)

function EventFunnel({ item }: { item: FunnelEvent }) {
  return (
    <section aria-label={`Funnel for ${item.event.title}`}>
      <h2>{item.event.title}</h2>
      <DataTable
        caption={`Stages for ${item.event.title}`}
        rows={item.stages}
        rowKey={(s) => s.key}
        columns={[
          { header: 'Stage', cell: (s) => s.label },
          { header: 'Count', cell: (s) => (s.available || s.count > 0 ? number(s.count) : 'No data yet') },
        ]}
      />
      <DataTable
        caption={`Drop-off for ${item.event.title}`}
        rows={item.drop_off}
        rowKey={(d) => `${d.from}-${d.to}`}
        columns={[
          { header: 'Between', cell: (d) => d.label },
          { header: 'Lost', cell: (d) => (d.available ? number(d.count) : 'No data yet') },
          { header: 'Share of the earlier stage', cell: (d) => (d.available ? pct(d.percent) : 'No data yet') },
        ]}
      />
    </section>
  )
}

function FunnelBody() {
  const [event, setEvent] = useState('')
  const all = useReport(() => getFunnel(), [])
  const chosen = event === '' ? undefined : event
  const one = useReport(() => getFunnel(chosen), [chosen])
  return (
    <>
      <Body state={all.state} retry={all.retry}>
        {(everything) => (
          <label>
            Event{' '}
            <select value={event} onChange={(e) => setEvent(e.target.value)}>
              <option value="">All events</option>
              {everything.events.map((e) => (
                <option key={e.event.ref} value={e.event.ref}>
                  {e.event.title}
                </option>
              ))}
            </select>
          </label>
        )}
      </Body>
      <Body state={one.state} retry={one.retry}>
        {(data) => (
          <>
            <ComputedAt at={data.computed_at} onRefresh={one.retry} />
            <p>Registered counts every registration made, including cancelled and void ones.</p>
            {data.events.length === 0 ? <p>No events yet.</p> : data.events.map((e) => <EventFunnel key={e.event.ref} item={e} />)}
          </>
        )}
      </Body>
    </>
  )
}

export function Funnel() {
  return (
    <ReportShell title="Registration funnel">
      <FunnelBody />
    </ReportShell>
  )
}
