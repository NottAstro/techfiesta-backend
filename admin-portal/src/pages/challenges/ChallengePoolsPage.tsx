import { useState } from 'react'
import type { FormEvent } from 'react'
import { addChallenge, applyFee, createPool, getPool, listPools, poolAction, rejectPool, updateChallenge } from '../../api/challenges'
import type { Challenge, Pool, PoolSummary } from '../../api/challenges'
import type { Role } from '../../api/types'
import { can } from '../../auth/capabilities'
import { DataTable } from '../../components/DataTable'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ReasonDialog } from '../../components/ReasonDialog'
import { Empty, ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { useAction, whole } from '../sidequest/shared'
import { ChallengeForm } from './ChallengeForm'

export function ChallengePoolsPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'MANAGE_CHALLENGE_POOLS') ? (
          <Pools role={role} />
        ) : (
          <>
            <PageHeading>Challenge pools</PageHeading>
            <p>You do not have permission to manage challenge pools.</p>
          </>
        )
      }
    </NavGate>
  )
}

const feeText = (c: Challenge) =>
  c.is_free === true ? 'Free' : c.is_free === false && c.acceptance_fee !== null ? `${c.acceptance_fee} coins` : 'Not decided'

function Pools({ role }: { role: Role }) {
  const list = useLoad(() => listPools(), [])
  const [open, setOpen] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [day, setDay] = useState('1')
  const act = useAction()

  function onCreate(e: FormEvent) {
    e.preventDefault()
    void act.run(async () => {
      const created = await createPool({ name, festival_day: whole(day) as number })
      setName('')
      setOpen(created.ref)
      list.reload()
    })
  }

  return (
    <>
      <PageHeading>Challenge pools</PageHeading>
      <form onSubmit={onCreate} aria-label="New pool">
        <Field id="pool-name" label="Pool name" value={name} onChange={setName} maxLength={120} />
        <Field id="pool-day" label="Festival day" value={day} onChange={setDay} inputMode="numeric" />
        <button type="submit" disabled={act.busy}>
          Create pool
        </button>
        <FormError message={act.error} />
      </form>
      {list.state.kind === 'loading' && <Loading />}
      {list.state.kind === 'error' && <ErrorState message={list.state.message} onRetry={() => list.reload({ quiet: false })} />}
      {list.state.kind === 'ready' &&
        (list.state.data.length === 0 ? (
          <Empty>No challenge pools yet.</Empty>
        ) : (
          <DataTable<PoolSummary>
            caption="Challenge pools"
            rows={list.state.data}
            rowKey={(p) => p.ref}
            columns={[
              { header: 'Day', cell: (p) => p.festival_day },
              { header: 'Name', cell: (p) => p.name },
              { header: 'State', cell: (p) => p.state },
              { header: 'Version', cell: (p) => p.version },
              {
                header: 'Open',
                cell: (p) => (
                  <button type="button" onClick={() => setOpen(p.ref)}>
                    Open {p.ref}
                  </button>
                ),
              },
            ]}
          />
        ))}
      {open && <PoolPanel key={open} role={role} poolRef={open} onChanged={() => list.reload()} />}
    </>
  )
}

/** The whole package Admin approves (FR-CHL-7a): every challenge with its reward and fee, what still blocks
 *  approval, and what changed since the last approval. */
function PoolPanel({ role, poolRef, onChanged }: { role: Role; poolRef: string; onChanged: () => void }) {
  const load = useLoad(() => getPool(poolRef), [poolRef])
  const act = useAction()
  const [editing, setEditing] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [retiring, setRetiring] = useState(false)
  const [fee, setFee] = useState('')

  if (load.state.kind === 'loading') return <Loading />
  if (load.state.kind === 'error') return <ErrorState message={load.state.message} onRetry={() => load.reload({ quiet: false })} />
  const pool: Pool = load.state.data

  const run = (step: () => Promise<unknown>) =>
    act.run(async () => {
      try {
        await step()
      } finally {
        load.reload() // also after a refusal: a stale version or a state change must show
        onChanged()
      }
    })

  const retired = pool.state === 'RETIRED'
  const problems = Object.values(pool.problems)
  const edited = pool.definitions.find((d) => d.ref === editing) ?? null

  return (
    <section aria-label={`Pool ${pool.ref}`}>
      <h2>
        {pool.name} (day {pool.festival_day}): {pool.state}, version {pool.version}
      </h2>
      {pool.rejection_reason && pool.state === 'DRAFT' && <p>Rejected: {pool.rejection_reason}</p>}
      {problems.length > 0 && (
        <div role="alert">
          <p>This pool cannot be approved yet:</p>
          <ul>
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      <FormError message={act.error} />

      {pool.changes.length > 0 && (
        <div>
          <h3>Changed since the last approval (version {pool.last_approved?.version})</h3>
          <ul>
            {pool.changes.map((change) => (
              <li key={change}>{change}</li>
            ))}
          </ul>
        </div>
      )}

      {pool.definitions.length === 0 ? (
        <Empty>No challenges in this pool.</Empty>
      ) : (
        <DataTable<Challenge>
          caption="Challenges, rewards and fees"
          rows={pool.definitions}
          rowKey={(c) => c.ref}
          columns={[
            { header: 'Challenge', cell: (c) => (c.active ? c.name : `${c.name} (not offered)`) },
            { header: 'Fee', cell: feeText },
            { header: 'Reward', cell: (c) => `${c.reward_coins} coins` },
            { header: 'Accept / complete (min)', cell: (c) => `${c.acceptance_offset_minutes} / ${c.completion_offset_minutes}` },
            { header: 'Needs', cell: (c) => [c.requires_registration && 'registration', c.requires_payment && 'payment', c.requires_evidence && 'evidence'].filter(Boolean).join(', ') || 'nothing else' },
            {
              header: 'Edit',
              cell: (c) =>
                retired ? null : (
                  <button type="button" onClick={() => setEditing(c.ref)}>
                    Edit {c.name}
                  </button>
                ),
            },
          ]}
        />
      )}

      {pool.definitions.map((c) => (
        <section key={c.ref} aria-label={`Terms of ${c.name}`}>
          <h3>
            {c.name}: every term{c.active ? '' : ' (not offered)'}
          </h3>
          <dl>
            {(c.described ?? []).map(([label, text]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}

      <div>
        {pool.state === 'DRAFT' && (
          <button type="button" disabled={act.busy} onClick={() => void run(() => poolAction(pool.ref, pool.version, 'submit'))}>
            Submit for approval
          </button>
        )}
        {pool.state === 'PENDING_APPROVAL' && can(role, 'APPROVE_CHALLENGE_POOLS') && (
          <>
            <button type="button" disabled={act.busy || problems.length > 0} onClick={() => void run(() => poolAction(pool.ref, pool.version, 'approve'))}>
              Approve pool, rewards and fees
            </button>
            <button type="button" disabled={act.busy} onClick={() => setRejecting(true)}>
              Reject
            </button>
          </>
        )}
        {pool.state === 'APPROVED' && can(role, 'ACTIVATE_CHALLENGE_POOLS') && (
          <button type="button" disabled={act.busy} onClick={() => void run(() => poolAction(pool.ref, pool.version, 'activate'))}>
            Activate
          </button>
        )}
        {!retired && can(role, 'ACTIVATE_CHALLENGE_POOLS') && !retiring && (
          <button type="button" disabled={act.busy} onClick={() => setRetiring(true)}>
            Retire
          </button>
        )}
        {!retired && retiring && (
          <span>
            A retired pool cannot be brought back.{' '}
            <button type="button" disabled={act.busy} onClick={() => void run(() => poolAction(pool.ref, pool.version, 'retire'))}>
              Retire this pool
            </button>
            <button type="button" onClick={() => setRetiring(false)}>
              Keep it
            </button>
          </span>
        )}
      </div>

      {!retired && (
        <>
          {(pool.state === 'APPROVED' || pool.state === 'ACTIVE') && (
            <p>Any change sends this pool back for Admin approval, and it is not offered until then.</p>
          )}
          {pool.definitions.length > 0 && (
            <form
              aria-label="Fee for every challenge"
              onSubmit={(e) => {
                e.preventDefault()
                void run(() => applyFee(pool.ref, pool.version, false, whole(fee) as number))
              }}
            >
              <Field id="pool-fee" label="Fee for every challenge (whole coins)" value={fee} onChange={setFee} inputMode="numeric" />
              <button type="submit" disabled={act.busy}>
                Apply fee to all
              </button>
              <button type="button" disabled={act.busy} onClick={() => void run(() => applyFee(pool.ref, pool.version, true))}>
                Make all free
              </button>
            </form>
          )}
          <h3>{edited ? `Edit ${edited.name}` : 'Add a challenge'}</h3>
          <ChallengeForm
            key={edited?.ref ?? 'new'}
            initial={edited}
            busy={act.busy}
            onCancel={edited ? () => setEditing(null) : undefined}
            onSave={(fields) =>
              run(async () => {
                if (edited) await updateChallenge(pool.ref, edited.ref, pool.version, fields)
                else await addChallenge(pool.ref, pool.version, fields)
                setEditing(null)
              })
            }
          />
        </>
      )}

      <ReasonDialog
        open={rejecting}
        title={`Reject ${pool.ref}`}
        submitLabel="Reject pool"
        onClose={() => setRejecting(false)}
        onSubmit={async (reason) => {
          await rejectPool(pool.ref, pool.version, reason)
          setRejecting(false)
          load.reload()
          onChanged()
        }}
      />
    </section>
  )
}
