import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { listAccounts } from '../../api/accounts'
import type { AccountListQuery, AccountSummary, Mechanism } from '../../api/accounts'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import type { Role } from '../../api/types'
import { actionsFor, creatableRoles } from '../../auth/accountActions'
import type { AccountAction } from '../../auth/accountActions'
import { canManageGrants } from '../../auth/grantRules'
import { ROLE_LABELS, SECURITY_LABELS, STATE_LABELS } from '../../auth/roleLabels'
import { DataTable } from '../../components/DataTable'
import { Dialog } from '../../components/Dialog'
import { Field, SelectField } from '../../components/Field'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { Pagination } from '../../components/Pagination'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { Grants } from '../permissions/Grants'
import { CreateForm, CredentialForm, ReasonForm, RoleForm } from './AccountForms'
import { RestoreForm } from './RestoreForm'
import { useDelayedToast } from '../../hooks/useDelayedToast'

// SUBJECT TO CP-Z: the Admin accounts contract (Task 10, SD-70..SD-87) is not yet ratified by the owner.
// There is no GET-by-id route, so every action opens a dialog from its list row.

const PAGE_SIZE = 25

type Dialogue =
  | { kind: 'create' }
  | { kind: 'suspend' | 'reinstate' | 'force-reset' | 'role' | 'restore'; target: AccountSummary }
  | { kind: 'credential'; target: AccountSummary; mechanism: Mechanism }
  | { kind: 'grants'; target: AccountSummary }

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; noAccess: boolean }
  | { kind: 'filter-error'; errors: Record<string, string> }
  | { kind: 'ready'; rows: AccountSummary[]; count: number }

const ROLE_FILTER = [
  { value: '', label: 'All roles' },
  ...(Object.keys(ROLE_LABELS) as Role[]).map((r) => ({ value: r, label: ROLE_LABELS[r] })),
]
const STATE_FILTER = [{ value: '', label: 'All states' }, ...Object.entries(STATE_LABELS).map(([value, label]) => ({ value, label }))]

const ACTION_LABELS: Record<AccountAction, string> = {
  suspend: 'Suspend',
  reinstate: 'Reinstate',
  role: 'Change role',
  credential: 'Credential setup',
  'force-reset': 'Force password reset',
  'reissue-link': 'Reissue setup link instead',
  restore: 'Restore taken-over account',
}

export function StaffAccounts() {
  return <NavGate path="/accounts">{(role) => <AccountsPage actor={role} />}</NavGate>
}

function AccountsPage({ actor }: { actor: Role }) {
  const [role, setRole] = useState('')
  const [stateFilter, setStateFilter] = useState('')
  const [q, setQ] = useState('')
  const [applied, setApplied] = useState<AccountListQuery>({ page: 1, page_size: PAGE_SIZE })
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [quiet, setQuiet] = useState(false) // a reload after an action, or a page change, keeps the table on screen
  const [pending, setPending] = useState(false)
  const [dialogue, setDialogue] = useState<Dialogue | null>(null)
  const [secretShown, setSecretShown] = useState(false)
  const [busy, setBusy] = useState(false) // an account action is in flight: the dialog cannot be dismissed
  const [escNote, setEscNote] = useState(false)
  const [toast, notify] = useDelayedToast()

  // Each run of this effect cancels the previous one, so only the latest request is applied: a slow earlier
  // reload can never overwrite the result of a newer one.
  useEffect(() => {
    let cancelled = false
    if (!quiet) setState({ kind: 'loading' })
    setPending(true)
    listAccounts(applied)
      .then((page) => {
        if (!cancelled) setPending(false)
        if (!cancelled) setState({ kind: 'ready', rows: page.results, count: page.count })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setPending(false)
        if (!(error instanceof ApiError)) return setState({ kind: 'error', message: 'Something went wrong. Try again.', noAccess: false })
        if (error.code === 'NOT_FOUND' && (applied.page ?? 1) > 1) {
          // A page past the end (rows were removed meanwhile): start again from page 1.
          return setApplied((a) => ({ ...a, page: 1 }))
        }
        if (error.code === 'VALIDATION_FAILED') return setState({ kind: 'filter-error', errors: error.errors })
        const shown = presentError(error)
        setState({ kind: 'error', message: shown.action === 'no-access' ? error.message : shown.message, noAccess: shown.action === 'no-access' })
      })
    return () => {
      cancelled = true
    }
    // `quiet` only says how to show a reload; it must not trigger one.
  }, [applied, reload])

  /** Reload the current page without blanking the table. Every successful action calls this, so the list
   *  converges on the server's state even if two actions finish close together. */
  const refetch = useCallback(() => {
    setQuiet(true)
    setReload((n) => n + 1)
  }, [])

  const onSecret = useCallback((shown: boolean) => setSecretShown(shown), [])
  const onBusy = useCallback((b: boolean) => setBusy(b), [])

  function closeDialogue() {
    setDialogue(null)
    setSecretShown(false)
    setEscNote(false)
  }

  /** Esc (the dialog's cancel event). It is ignored while a request is in flight (AUD-05) and while a
   *  temporary password is on screen (AUD-22); then a status line says why nothing happened. */
  function onDialogueEsc() {
    if (secretShown) setEscNote(true)
    if (busy || secretShown) return
    closeDialogue()
  }

  function patchRow(id: number, patch: Partial<AccountSummary>) {
    setState((s) => (s.kind === 'ready' ? { ...s, rows: s.rows.map((r) => (r.id === id ? { ...r, ...patch } : r)) } : s))
  }

  function onApply(event: FormEvent) {
    event.preventDefault()
    setQuiet(false)
    setApplied({ role, state: stateFilter, q, page: 1, page_size: PAGE_SIZE })
  }

  function onPage(p: number) {
    // Keep the table and the pager mounted while the next page loads, so the focused Next button survives.
    setQuiet(true)
    setApplied({ ...applied, page: p })
  }

  const page = applied.page ?? 1
  const canCreate = creatableRoles(actor).length > 0

  function title(d: Dialogue): string {
    switch (d.kind) {
      case 'create':
        return 'Create staff account'
      case 'role':
        return `Change role: ${d.target.name}`
      case 'credential':
        return `Credential setup: ${d.target.name}`
      case 'grants':
        return `Permissions: ${d.target.name}`
      case 'suspend':
        return `Suspend ${d.target.name}`
      case 'reinstate':
        return `Reinstate ${d.target.name}`
      case 'force-reset':
        return `Force password reset: ${d.target.name}`
      case 'restore':
        return `Restore account: ${d.target.name}`
    }
  }

  function renderDialogue(d: Dialogue) {
    switch (d.kind) {
      case 'grants':
        return <Grants actor={actor} target={d.target} onClose={closeDialogue} />
      case 'create':
        return (
          <CreateForm
            actor={actor}
            onCancel={closeDialogue}
            onBusy={onBusy}
            onDone={() => {
              closeDialogue()
              notify('Account created. A setup link has been emailed.')
              refetch()
            }}
          />
        )
      case 'suspend':
      case 'reinstate':
      case 'force-reset':
        return (
          <ReasonForm
            kind={d.kind}
            target={d.target}
            onCancel={closeDialogue}
            onBusy={onBusy}
            onDone={(result) => {
              if ('account' in result) patchRow(result.account.id, result.account)
              else patchRow(result.security.id, { security_state: result.security.security_state })
              closeDialogue()
              notify(d.kind === 'suspend' ? 'Account suspended.' : d.kind === 'reinstate' ? 'Account reinstated.' : 'Password reset required.')
              refetch()
            }}
          />
        )
      case 'restore':
        return (
          <RestoreForm
            target={d.target}
            onCancel={closeDialogue}
            onBusy={onBusy}
            onDone={(account) => {
              patchRow(account.id, account)
              closeDialogue()
              notify('Account restored. A reset code has been emailed to the new address.')
              refetch()
            }}
          />
        )
      case 'role':
        return (
          <RoleForm
            target={d.target}
            onCancel={closeDialogue}
            onBusy={onBusy}
            onDone={(account) => {
              patchRow(account.id, account)
              closeDialogue()
              notify('Role changed.')
              refetch()
            }}
          />
        )
      case 'credential':
        return (
          <CredentialForm
            actor={actor}
            target={d.target}
            initialMechanism={d.mechanism}
            onCancel={closeDialogue}
            onBusy={onBusy}
            onSecret={onSecret}
            // The response carries no account, so reload the list for the new security state. The dialog stays
            // open (a temporary password may be on screen); the message never carries the secret.
            onIssued={() => {
              notify('Credential issued.')
              refetch()
            }}
          />
        )
    }
  }

  return (
    <>
      <PageHeading>Accounts</PageHeading>
      <p>
        {actor === 'ADMIN' ? 'Every account. Participants appear here too, with fewer actions.' : 'Volunteer accounts.'}{' '}
        {canCreate && (
          <button type="button" onClick={() => setDialogue({ kind: 'create' })}>
            Create account
          </button>
        )}
      </p>
      <form onSubmit={onApply} noValidate>
        {actor === 'ADMIN' && <SelectField id="filter-role" label="Role" value={role} onChange={setRole} options={ROLE_FILTER} error={state.kind === 'filter-error' ? state.errors.role : undefined} />}
        <SelectField id="filter-state" label="State" value={stateFilter} onChange={setStateFilter} options={STATE_FILTER} error={state.kind === 'filter-error' ? state.errors.state : undefined} />
        <Field id="filter-q" label="Search name, email, SAP or ID" value={q} onChange={setQ} error={state.kind === 'filter-error' ? state.errors.q : undefined} />
        <button type="submit">Apply</button>
      </form>
      <Toast message={dialogue === null ? toast : ''} />
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'error' && <ErrorState message={state.message} onRetry={state.noAccess ? undefined : () => { setQuiet(false); setReload((n) => n + 1) }} />}
      {state.kind === 'ready' && state.rows.length === 0 && <Empty>No accounts match.</Empty>}
      {state.kind === 'ready' && state.rows.length > 0 && (
        <>
          <DataTable<AccountSummary>
            busy={pending}
            caption="Accounts, oldest first"
            rowKey={(r) => r.id}
            rows={state.rows}
            columns={[
              { header: 'Name', cell: (r) => r.name },
              { header: 'Email', cell: (r) => r.email ?? '—' },
              { header: 'Role', cell: (r) => ROLE_LABELS[r.role] },
              { header: 'State', cell: (r) => STATE_LABELS[r.state] ?? r.state },
              { header: 'Security state', cell: (r) => SECURITY_LABELS[r.security_state] ?? r.security_state },
              {
                header: 'Actions',
                cell: (r) => (
                  <span>
                    {actionsFor(actor, r).map((a) => (
                      <button
                        key={a}
                        type="button"
                        className="button-secondary"
                        aria-label={`${ACTION_LABELS[a]}: ${r.name}`}
                        onClick={() =>
                          setDialogue(
                            a === 'credential' || a === 'reissue-link'
                              ? { kind: 'credential', target: r, mechanism: 'SETUP_LINK' }
                              : { kind: a, target: r },
                          )
                        }
                      >
                        {ACTION_LABELS[a]}
                      </button>
                    ))}
                    {canManageGrants(actor, r) && (
                      <button type="button" className="button-secondary" aria-label={`Permissions: ${r.name}`} onClick={() => setDialogue({ kind: 'grants', target: r })}>
                        Permissions
                      </button>
                    )}
                  </span>
                ),
              },
            ]}
          />
          <Pagination page={page} pageSize={PAGE_SIZE} count={state.count} onPage={onPage} busy={pending} />
        </>
      )}
      <Dialog open={dialogue !== null} title={dialogue ? title(dialogue) : ''} onClose={onDialogueEsc} dismissOnBackdrop={!secretShown && !busy} dismissOnEscape={!secretShown && !busy} onEscapeBlocked={() => { if (secretShown) setEscNote(true) }}>
        {dialogue && (
          <>
            {renderDialogue(dialogue)}
            {secretShown && <p role="status">{escNote ? 'Use Close when you have recorded the password.' : ''}</p>}
            <Toast message={toast} />
          </>
        )}
      </Dialog>
    </>
  )
}
