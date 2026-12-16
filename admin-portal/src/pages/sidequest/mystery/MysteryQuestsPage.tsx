import { useState } from 'react'
import type { FormEvent } from 'react'
import {
  MYSTERY_KINDS,
  activateMysteryConfig,
  approveMysteryConfig,
  createMysteryConfig,
  createMysteryLevel,
  importMysteryResults,
  listMysteryConfigs,
  listMysteryLevels,
  rejectMysteryConfig,
  retireMysteryConfig,
  submitMysteryConfig,
} from '../../../api/mystery'
import type { MysteryActivityKind, MysteryConfig, MysteryLevel } from '../../../api/mystery'
import type { Role } from '../../../api/types'
import { useAuth } from '../../../auth/AuthProvider'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { Field, SelectField } from '../../../components/Field'
import { FormError } from '../../../components/FormError'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { useAction } from '../shared'

export function MysteryQuestsPage() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'AUTHOR_MYSTERY_QUEST') ? (
          <MysteryContent role={role} />
        ) : (
          <>
            <PageHeading>Mystery Quest configuration</PageHeading>
            <p>You do not have permission to configure Mystery Quests.</p>
          </>
        )
      }
    </NavGate>
  )
}

function MysteryContent({ role }: { role: Role }) {
  const { account } = useAuth()
  const myUid = account?.unique_user_id
  const act = useAction()
  const levelsLoad = useLoad(() => (can(role, 'ACTIVATE_MYSTERY_QUEST') ? listMysteryLevels() : Promise.resolve([] as MysteryLevel[])), [role])
  const configsLoad = useLoad(() => listMysteryConfigs(), [])
  const [rejectRef, setRejectRef] = useState<string | null>(null)
  const [rejectReason, setRejectReason] = useState('')
  const [statusMsg, setStatusMsg] = useState<string | null>(null)

  // Level creation (Admin / SQM; reward only Admin)
  const [lvlCode, setLvlCode] = useState('')
  const [lvlLabel, setLvlLabel] = useState('')
  const [lvlReward, setLvlReward] = useState('0')

  // Config creation
  const [day, setDay] = useState('1')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [levelId, setLevelId] = useState('')
  const [opensLocal, setOpensLocal] = useState('09:00')
  const [closesLocal, setClosesLocal] = useState('18:00')
  const [kind, setKind] = useState<MysteryActivityKind>('CLUE')
  const [expectedAnswer, setExpectedAnswer] = useState('')
  const [targetEventId, setTargetEventId] = useState('')
  const [coinReward, setCoinReward] = useState('50')
  const [attemptLimit, setAttemptLimit] = useState('2')

  // FILE_RESULT import
  const [importRef, setImportRef] = useState<string | null>(null)
  const [importFile, setImportFile] = useState<File | null>(null)
  // One key per chosen file, so a retried upload replays instead of importing twice.
  const [importKey, setImportKey] = useState('')

  const canApprove = can(role, 'APPROVE_MYSTERY_QUEST')
  const canActivate = can(role, 'ACTIVATE_MYSTERY_QUEST')
  const canUpload = can(role, 'UPLOAD_RESULTS')
  const levels = levelsLoad.state.kind === 'ready' ? levelsLoad.state.data : []

  function onCreateLevel(e: FormEvent) {
    e.preventDefault()
    void act.run(async () => {
      const created = await createMysteryLevel({
        code: lvlCode,
        label: lvlLabel,
        reward_coins: role === 'ADMIN' ? Number(lvlReward) || 0 : 0,
      })
      setLvlCode('')
      setLvlLabel('')
      setStatusMsg(`Created Mystery level ${created.code} (#${created.id}).`)
      levelsLoad.reload()
    })
  }

  function onCreateConfig(e: FormEvent) {
    e.preventDefault()
    void act.run(async () => {
      const cfg = await createMysteryConfig({
        festival_day: Number(day),
        title,
        description,
        level_id: Number(levelId),
        opens_local: opensLocal,
        closes_local: closesLocal,
        activity_kind: kind,
        coin_reward: Number(coinReward),
        attempt_limit: attemptLimit.trim() ? Number(attemptLimit) : null,
        ...(kind === 'CLUE' ? { expected_answer: expectedAnswer } : {}),
        ...(kind === 'SESSION_ATTENDANCE' ? { target_event_id: Number(targetEventId) } : {}),
      })
      setTitle('')
      setDescription('')
      setExpectedAnswer('')
      setStatusMsg(`Created Mystery Quest draft ${cfg.ref}.`)
      configsLoad.reload()
    })
  }

  function onImportSubmit(e: FormEvent) {
    e.preventDefault()
    if (!importRef || !importFile) return
    void act.run(async () => {
      const res = await importMysteryResults(importRef, importFile, importKey)
      setStatusMsg(`Imported ${res.row_count} row(s) into ${res.result_file_ref} (${res.session_ref}).`)
      setImportRef(null)
      setImportFile(null)
    })
  }

  return (
    <>
      <PageHeading>Mystery Quest configuration</PageHeading>
      {statusMsg && <p role="status">{statusMsg}</p>}
      <FormError message={act.error} />

      {canActivate && (
        <section aria-label="Mystery difficulty levels">
          <h2>Mystery difficulty levels</h2>
          {levels.length > 0 && (
            <ul>
              {levels.map((l) => (
                <li key={l.id}>
                  #{l.id} {l.code} — {l.label} ({l.reward_coins} coins)
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={onCreateLevel}>
            <Field id="lvl-code" label="Level code" value={lvlCode} onChange={setLvlCode} />
            <Field id="lvl-label" label="Level label" value={lvlLabel} onChange={setLvlLabel} />
            {role === 'ADMIN' && (
              <Field id="lvl-reward" label="Default reward coins" value={lvlReward} onChange={setLvlReward} inputMode="numeric" />
            )}
            <button type="submit" disabled={act.busy}>
              Add Mystery level
            </button>
          </form>
        </section>
      )}

      <section aria-label="New Mystery Quest draft">
        <h2>New Mystery Quest draft</h2>
        <form onSubmit={onCreateConfig}>
          <Field id="mq-day" label="Festival day" value={day} onChange={setDay} inputMode="numeric" />
          <Field id="mq-title" label="Title" value={title} onChange={setTitle} />
          <Field id="mq-desc" label="Description" value={description} onChange={setDescription} multiline />
          <Field id="mq-level" label="Mystery level ID" value={levelId} onChange={setLevelId} inputMode="numeric" />
          <Field id="mq-opens" label="Opens (IST HH:MM)" value={opensLocal} onChange={setOpensLocal} />
          <Field id="mq-closes" label="Closes (IST HH:MM)" value={closesLocal} onChange={setClosesLocal} />
          <SelectField
            id="mq-kind"
            label="Activity kind"
            value={kind}
            onChange={(val) => setKind(val as MysteryActivityKind)}
            options={MYSTERY_KINDS.map((k) => ({ value: k, label: k }))}
          />
          {kind === 'CLUE' && (
            <Field id="mq-answer" label="Expected answer" type="password" value={expectedAnswer} onChange={setExpectedAnswer} />
          )}
          {kind === 'SESSION_ATTENDANCE' && (
            <Field id="mq-target-ev" label="Target event ID" value={targetEventId} onChange={setTargetEventId} inputMode="numeric" />
          )}
          <Field id="mq-reward" label="Coin reward" value={coinReward} onChange={setCoinReward} inputMode="numeric" />
          <Field id="mq-limit" label="Daily attempt limit" value={attemptLimit} onChange={setAttemptLimit} inputMode="numeric" />
          <button type="submit" disabled={act.busy}>
            Create Mystery draft
          </button>
        </form>
      </section>

      <section aria-label="Mystery Quest configurations">
        <h2>Configured Mystery Quests</h2>
        {configsLoad.state.kind === 'loading' && <Loading />}
        {configsLoad.state.kind === 'error' && (
          <ErrorState message={configsLoad.state.message} onRetry={() => configsLoad.reload({ quiet: false })} />
        )}
        {configsLoad.state.kind === 'ready' && configsLoad.state.data.length === 0 && <Empty>No Mystery Quest configurations yet.</Empty>}
        {configsLoad.state.kind === 'ready' && configsLoad.state.data.length > 0 && (
          <DataTable<MysteryConfig>
            caption="Mystery Quest configurations"
            rowKey={(c) => c.ref}
            rows={configsLoad.state.data}
            columns={[
              { header: 'Ref', cell: (c) => `${c.ref} (v${c.version})` },
              { header: 'Day', cell: (c) => `Day ${c.festival_day}` },
              { header: 'Title', cell: (c) => c.title },
              { header: 'Kind', cell: (c) => `${c.activity_kind} (${c.verification_method})` },
              { header: 'Reward', cell: (c) => `${c.coin_reward} coins` },
              { header: 'State', cell: (c) => c.state },
              {
                header: 'Actions',
                cell: (c) => {
                  const canSubmit = c.state === 'DRAFT' && (role !== 'COIN_MANAGER' || c.created_by_uid === myUid)
                  return (
                    <>
                      {canSubmit && (
                        <button
                          type="button"
                          disabled={act.busy}
                          onClick={() =>
                            void act.run(async () => {
                              await submitMysteryConfig(c.ref, c.version)
                              setStatusMsg(`Submitted ${c.ref} for Admin approval.`)
                              configsLoad.reload()
                            })
                          }
                        >
                          Submit
                        </button>
                      )}
                      {canApprove && c.state === 'PENDING_APPROVAL' && (
                        <>
                          {' '}
                          <button
                            type="button"
                            disabled={act.busy}
                            onClick={() =>
                              void act.run(async () => {
                                await approveMysteryConfig(c.ref, { version: c.version })
                                setStatusMsg(`Approved ${c.ref}.`)
                                configsLoad.reload()
                              })
                            }
                          >
                            Approve
                          </button>{' '}
                          <button
                            type="button"
                            disabled={act.busy}
                            onClick={() => {
                              setRejectRef(c.ref)
                              setRejectReason('')
                            }}
                          >
                            Reject
                          </button>
                        </>
                      )}
                      {canActivate && c.state === 'APPROVED' && (
                        <button
                          type="button"
                          disabled={act.busy}
                          onClick={() =>
                            void act.run(async () => {
                              await activateMysteryConfig(c.ref, c.version)
                              setStatusMsg(`Activated ${c.ref}.`)
                              configsLoad.reload()
                            })
                          }
                        >
                          Activate
                        </button>
                      )}
                      {canActivate && (c.state === 'APPROVED' || c.state === 'ACTIVE') && (
                        <>
                          {' '}
                          <button
                            type="button"
                            disabled={act.busy}
                            onClick={() =>
                              void act.run(async () => {
                                await retireMysteryConfig(c.ref, c.version)
                                setStatusMsg(`Retired ${c.ref}.`)
                                configsLoad.reload()
                              })
                            }
                          >
                            Retire
                          </button>
                        </>
                      )}
                      {canUpload && c.state === 'ACTIVE' && c.activity_kind === 'FILE_RESULT' && (
                        <>
                          {' '}
                          <button type="button" onClick={() => setImportRef(c.ref)}>
                            Import Excel
                          </button>
                        </>
                      )}
                    </>
                  )
                },
              },
            ]}
          />
        )}
      </section>

      {rejectRef && (
        <section aria-label="Reject Mystery Quest configuration">
          <h2>Reject {rejectRef}</h2>
          <Field id="mq-reject-reason" label="Rejection reason (required)" value={rejectReason} onChange={setRejectReason} multiline />
          <button
            type="button"
            disabled={act.busy || !rejectReason.trim()}
            onClick={() =>
              void act.run(async () => {
                await rejectMysteryConfig(rejectRef, { reason: rejectReason })
                setStatusMsg(`Rejected ${rejectRef} back to DRAFT.`)
                setRejectRef(null)
                setRejectReason('')
                configsLoad.reload()
              })
            }
          >
            Confirm reject
          </button>{' '}
          <button type="button" onClick={() => setRejectRef(null)}>
            Cancel
          </button>
        </section>
      )}

      {importRef && (
        <section aria-label="Import Mystery Quest Excel results">
          <h2>Import Excel results for {importRef}</h2>
          <form onSubmit={onImportSubmit}>
            <input type="file" accept=".xlsx" onChange={(e) => {
              setImportFile(e.target.files?.[0] ?? null)
              setImportKey(crypto.randomUUID())
            }} />
            <button type="submit" disabled={act.busy || !importFile}>
              Upload result workbook
            </button>{' '}
            <button type="button" onClick={() => setImportRef(null)}>
              Cancel
            </button>
          </form>
        </section>
      )}
    </>
  )
}
