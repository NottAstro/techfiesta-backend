import { useState } from 'react'
import { listAccounts } from '../../api/accounts'
import type { AccountSummary } from '../../api/accounts'
import { assignVendorOperator, endVendorOperator, listVendorOperators } from '../../api/redemption'
import type { VendorOperatorRecord, VendorRecord } from '../../api/redemption'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useApiForm } from '../../hooks/useApiForm'
import { useLoad } from '../../hooks/useLoad'

/** Slice 4.12b2 (§D.8; ED-C16): Admin-only panel managing Volunteer stall operators for one stall. */
export function OperatorsPanel({
  vendor,
  onChanged,
  onClose,
}: {
  vendor: VendorRecord
  onChanged: (message: string) => void
  onClose: () => void
}) {
  const list = useLoad(() => listVendorOperators(vendor.ref), [vendor.ref])
  const volunteers = useLoad(() => listAccounts({ role: 'VOLUNTEER', page_size: 100 }), [vendor.ref])
  const [selectedId, setSelectedId] = useState('')
  const [reason, setReason] = useState('')
  const [ending, setEnding] = useState<VendorOperatorRecord | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)
  const form = useApiForm(['account_id', 'reason'])

  const liveAccountIds = new Set(
    list.state.kind === 'ready'
      ? list.state.data.operators.filter((op) => op.ended_at === null).map((op) => op.account.id)
      : [],
  )
  const candidates: AccountSummary[] =
    volunteers.state.kind === 'ready'
      ? volunteers.state.data.results.filter((a) => !liveAccountIds.has(a.id))
      : []

  async function onAssign(event: React.FormEvent) {
    event.preventDefault()
    const id = Number(selectedId)
    if (!Number.isInteger(id) || id < 1) {
      setLocalError('Select a Volunteer account.')
      return
    }
    if (!reason.trim()) {
      setLocalError('Enter a reason for assigning this Volunteer.')
      return
    }
    setLocalError(null)
    await form.run(async () => {
      await assignVendorOperator(vendor.ref, { account_id: id, reason: reason.trim() })
      setSelectedId('')
      setReason('')
      list.reload()
      onChanged(`Assigned operator to ${vendor.stall_name}.`)
    })
  }

  return (
    <section aria-labelledby="operators-panel-h" className="panel" style={{ marginTop: '1.5rem' }}>
      <div className="inline-list" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 id="operators-panel-h">Operators — {vendor.stall_name}</h2>
        <button type="button" className="button-secondary" onClick={onClose}>
          Close
        </button>
      </div>
      <p role="note">Volunteers sign in with their own accounts. Never share the stall&apos;s Vendor login.</p>

      <form ref={form.formRef} onSubmit={onAssign} noValidate aria-label="Assign Volunteer">
        <div className="inline-list" style={{ alignItems: 'flex-end', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div>
            <label htmlFor="op-volunteer">Volunteer account</label>
            <select
              id="op-volunteer"
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
            >
              <option value="">Choose a Volunteer…</option>
              {candidates.map((v) => (
                <option key={v.id} value={String(v.id)}>
                  {v.name} ({v.state})
                </option>
              ))}
            </select>
            {form.fieldErrors.account_id && (
              <p role="alert" className="form-error">
                {form.fieldErrors.account_id}
              </p>
            )}
          </div>
          <Field
            id="op-reason"
            label="Reason"
            value={reason}
            onChange={setReason}
            error={form.fieldErrors.reason}
          />
          <button type="submit" disabled={form.disabled}>
            Assign Volunteer
          </button>
        </div>
        <FormError message={localError ?? form.formError} />
      </form>

      {list.state.kind === 'loading' && <Loading />}
      {list.state.kind === 'error' && (
        <ErrorState message={list.state.message} onRetry={() => list.reload({ quiet: false })} />
      )}
      {list.state.kind === 'ready' &&
        (list.state.data.operators.length === 0 ? (
          <Empty>No operator assignments yet.</Empty>
        ) : (
          <DataTable
            caption={`Operators for ${vendor.stall_name}`}
            rows={list.state.data.operators}
            rowKey={(o) => o.ref}
            columns={[
              { header: 'Reference', cell: (o) => o.ref },
              { header: 'Volunteer', cell: (o) => o.account.full_name },
              { header: 'Account state', cell: (o) => o.account.state },
              { header: 'Assigned', cell: (o) => formatInstant(o.assigned_at) },
              {
                header: 'Status',
                cell: (o) =>
                  o.ended_at === null ? (
                    <span className="badge">Live</span>
                  ) : (
                    <span>Ended {formatInstant(o.ended_at)}</span>
                  ),
              },
              {
                header: 'Actions',
                cell: (o) =>
                  o.ended_at === null ? (
                    <button
                      type="button"
                      className="button-secondary"
                      aria-label={`End ${o.account.full_name} (${o.ref})`}
                      onClick={() => setEnding(o)}
                    >
                      End
                    </button>
                  ) : (
                    '—'
                  ),
              },
            ]}
          />
        ))}

      <ReasonDialog
        open={ending !== null}
        title={ending ? `End operator ${ending.account.full_name}` : ''}
        submitLabel="End assignment"
        onClose={() => setEnding(null)}
        onSubmit={async (endReason) => {
          if (!ending) return
          await endVendorOperator(vendor.ref, ending.ref, endReason)
          const endedRef = ending.ref
          setEnding(null)
          list.reload()
          onChanged(`Ended operator assignment ${endedRef}.`)
        }}
      >
        <p>The Volunteer immediately loses stall access on the next request.</p>
      </ReasonDialog>
    </section>
  )
}
