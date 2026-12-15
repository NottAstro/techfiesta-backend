import { useState } from 'react'
import { listAccounts } from '../../api/accounts'
import type { AccountSummary } from '../../api/accounts'
import { ApiError } from '../../api/errors'
import { listVendors, rotateVendorQr, setVendorState } from '../../api/redemption'
import type { VendorRecord } from '../../api/redemption'
import { can } from '../../auth/capabilities'
import { formatInstant } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Toast } from '../../components/Toast'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { VendorFormDialog } from './VendorForms'
import { OperatorsPanel } from './OperatorsPanel'

// Slice 4.12a (plan 4.12 sections 8, 9 and 14): the stalls. Admin may create, edit, suspend, reinstate and rotate
// the QR (MANAGE_VENDORS); a Coin Manager sees the list only (MANAGE_INVENTORY). The server decides either way.

const PAGE_SIZE = 25
export const ROTATE_WARNING = 'The printed code stops working immediately'

type Dialog =
  | { kind: 'form'; vendor: VendorRecord | null }
  | { kind: 'state'; vendor: VendorRecord }
  | { kind: 'rotate'; vendor: VendorRecord }
  | null

export function Vendors() {
  return <NavGate path="/vendors">{(role) => <VendorsPage canWrite={can(role, 'MANAGE_VENDORS')} />}</NavGate>
}

function VendorsPage({ canWrite }: { canWrite: boolean }) {
  const [page, setPage] = useState(1)
  const list = useLoad(() => listVendors(page, PAGE_SIZE), [page])
  const [dialog, setDialog] = useState<Dialog>(null)
  const [accounts, setAccounts] = useState<AccountSummary[]>([])
  const [operatorsVendor, setOperatorsVendor] = useState<VendorRecord | null>(null)
  const [toast, setToast] = useState('')
  const [loadError, setLoadError] = useState<string | null>(null)

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }

  /** The create form needs the VENDOR accounts that have no stall yet. The account summary carries no stall field
   *  (strict allowlist), so the accounts already shown in this list are left out; the server refuses the rest. */
  async function openCreate() {
    setLoadError(null)
    try {
      const found = await listAccounts({ role: 'VENDOR', page_size: 100 })
      const used = new Set(list.state.kind === 'ready' ? list.state.data.results.map((v) => v.account.id) : [])
      setAccounts(found.results.filter((a) => !used.has(a.id)))
      setDialog({ kind: 'form', vendor: null })
    } catch (error) {
      setLoadError(error instanceof ApiError ? error.message : 'Could not load the Vendor accounts.')
    }
  }

  const close = () => setDialog(null)
  const reload = () => list.reload()

  return (
    <>
      <PageHeading>Vendors</PageHeading>
      <p>{canWrite ? 'Stalls and their QR codes. Every change is audited.' : 'Stalls, read only. Only an Admin can change them.'}</p>
      <Toast message={toast} />
      {canWrite && (
        <p>
          <button type="button" onClick={() => void openCreate()}>
            Create a stall
          </button>
        </p>
      )}
      {loadError !== null && (
        <p role="alert" className="form-error">
          {loadError}
        </p>
      )}
      {list.state.kind === 'loading' && <Loading />}
      {list.state.kind === 'error' && <ErrorState message={list.state.message} onRetry={() => list.reload({ quiet: false })} />}
      {list.state.kind === 'ready' &&
        (list.state.data.results.length === 0 ? (
          <Empty>No stalls yet.</Empty>
        ) : (
          <>
            <DataTable
              caption="Stalls"
              rows={list.state.data.results}
              rowKey={(v) => v.ref}
              columns={[
                { header: 'Stall', cell: (v) => v.stall_name },
                { header: 'Location', cell: (v) => v.location || '—' },
                { header: 'Hours', cell: (v) => v.operating_hours || '—' },
                { header: 'State', cell: (v) => <span className={v.state === 'SUSPENDED' ? 'badge badge-warn' : 'badge'}>{v.state === 'SUSPENDED' ? 'Suspended' : 'Active'}</span> },
                { header: 'Account', cell: (v) => v.account.full_name },
                { header: 'Items', cell: (v) => v.item_count },
                { header: 'QR changed', cell: (v) => (v.qr_rotated_at ? formatInstant(v.qr_rotated_at) : '—') },
                ...(canWrite
                  ? [
                      {
                        header: 'Actions',
                        cell: (v: VendorRecord) => (
                          <span className="inline-list">
                            <button type="button" aria-label={`Edit ${v.stall_name}`} onClick={() => setDialog({ kind: 'form', vendor: v })}>
                              Edit
                            </button>{' '}
                            <button type="button" className="button-secondary" aria-label={`${v.state === 'ACTIVE' ? 'Suspend' : 'Reinstate'} ${v.stall_name}`} onClick={() => setDialog({ kind: 'state', vendor: v })}>
                              {v.state === 'ACTIVE' ? 'Suspend' : 'Reinstate'}
                            </button>{' '}
                            <button type="button" className="button-secondary" aria-label={`Rotate the QR of ${v.stall_name}`} onClick={() => setDialog({ kind: 'rotate', vendor: v })}>
                              Rotate QR
                            </button>{' '}
                            <button type="button" className="button-secondary" aria-label={`Operators for ${v.stall_name}`} onClick={() => setOperatorsVendor(v)}>
                              Operators
                            </button>
                          </span>
                        ),
                      },
                    ]
                  : []),
              ]}
            />
            <Pagination page={page} pageSize={PAGE_SIZE} count={list.state.data.count} onPage={setPage} />
          </>
        ))}

      {canWrite && operatorsVendor !== null && (
        <OperatorsPanel
          vendor={operatorsVendor}
          onChanged={(msg) => notify(msg)}
          onClose={() => setOperatorsVendor(null)}
        />
      )}

      <VendorFormDialog
        mode={dialog?.kind === 'form' ? (dialog.vendor ? { kind: 'edit', vendor: dialog.vendor } : { kind: 'create', accounts }) : null}
        onClose={close}
        onSaved={(v, created) => {
          notify(created ? `Stall created: ${v.stall_name}.` : `Saved ${v.stall_name}. Now at version ${v.version}.`)
          reload()
        }}
        onStale={() => {
          close()
          list.reload({ quiet: false })
        }}
      />
      <ReasonDialog
        open={dialog?.kind === 'state'}
        title={dialog?.kind === 'state' ? `${dialog.vendor.state === 'ACTIVE' ? 'Suspend' : 'Reinstate'} ${dialog.vendor.stall_name}` : ''}
        submitLabel={dialog?.kind === 'state' && dialog.vendor.state === 'ACTIVE' ? 'Suspend stall' : 'Reinstate stall'}
        onClose={close}
        onSubmit={async (reason) => {
          if (dialog?.kind !== 'state') return
          const next = dialog.vendor.state === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE'
          await setVendorState(dialog.vendor.ref, next, reason)
          notify(next === 'SUSPENDED' ? 'Stall suspended. Handovers are refused until it is reinstated.' : 'Stall reinstated.')
          reload()
        }}
        extraFields={['state']}
      >
        <p>{dialog?.kind === 'state' && dialog.vendor.state === 'ACTIVE' ? 'A suspended stall cannot confirm handovers. Waiting collections can still be cancelled or expire.' : 'The stall can confirm handovers again.'}</p>
      </ReasonDialog>
      <ReasonDialog
        open={dialog?.kind === 'rotate'}
        title={dialog?.kind === 'rotate' ? `Rotate the QR of ${dialog.vendor.stall_name}` : ''}
        submitLabel="Rotate QR"
        onClose={close}
        onSubmit={async (reason) => {
          if (dialog?.kind !== 'rotate') return
          await rotateVendorQr(dialog.vendor.ref, reason)
          notify('QR rotated. The old printed code no longer works.')
          reload()
        }}
      >
        <p role="note">
          <strong>{ROTATE_WARNING}.</strong> Participants cannot start a collection with the old print.
        </p>
      </ReasonDialog>
    </>
  )
}
