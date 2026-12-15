import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { finishAttempt, getBoard, SESSION_REF } from '../../api/sidequest'
import { formatInstant } from '../../auth/roleLabels'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { ErrorState, Loading } from '../../components/states/States'
import { useLoad } from '../../hooks/useLoad'
import { FlagForm } from './FlagForm'
import { useAction } from './shared'

// Slice 4.8a (plan A.8): the session board, a terminal grid. A terminal is free or in use; an attempt in use shows
// its reference, tier and start time and a "Mark finished" control. No participant name appears on the grid.

export function SessionBoard() {
  return <NavGate path="/sidequest">{() => <Board />}</NavGate>
}

function Board() {
  const { ref = '' } = useParams()
  const valid = SESSION_REF.test(ref)
  const load = useLoad(() => (valid ? getBoard(ref) : Promise.reject(new Error('bad'))), [ref])
  const finish = useAction()
  const [done, setDone] = useState<string | null>(null)
  const [flagging, setFlagging] = useState<string | null>(null)
  const [flagNotice, setFlagNotice] = useState<string | null>(null)
  if (!valid) return <><PageHeading>Terminal board</PageHeading><p>That is not a lab session reference.</p></>
  return (
    <>
      <PageHeading>Terminal board</PageHeading>
      <p>
        <Link to="/sidequest/desk">Back to the lab desk</Link>
      </p>
      {load.state.kind === 'loading' && <Loading />}
      {load.state.kind === 'error' && <ErrorState message={load.state.message} onRetry={load.state.noAccess ? undefined : () => load.reload({ quiet: false })} />}
      {load.state.kind === 'ready' && (
        <>
          <p>
            {load.state.data.session.label}: day {load.state.data.session.day_number}, {load.state.data.session.is_open ? 'open' : 'closed'}.
          </p>
          <ul aria-label="Terminals">
            {load.state.data.terminals.map((t) => (
              <li key={t.id}>
                <strong>{t.code}</strong>: {t.status === 'OUT_OF_SERVICE' ? 'Out of service' : t.attempt ? 'In use' : 'Free'}
                {t.attempt && (
                  <>
                    {' '}
                    ({t.attempt.ref}, {t.attempt.tier}, since {formatInstant(t.attempt.started_at)}){' '}
                    <button
                      type="button"
                      disabled={finish.busy}
                      onClick={() =>
                        void finish.run(async () => {
                          await finishAttempt(t.attempt?.ref ?? '')
                          setDone(t.attempt?.ref ?? null)
                          load.reload()
                        })
                      }
                    >
                      Mark finished
                    </button>{' '}
                    <button
                      type="button"
                      onClick={() => setFlagging(flagging === t.attempt?.ref ? null : (t.attempt?.ref ?? null))}
                    >
                      Flag
                    </button>
                    {flagging === t.attempt.ref && (
                      <FlagForm
                        attemptRef={t.attempt.ref}
                        onCancel={() => setFlagging(null)}
                        onFlagged={(flagRef) => {
                          setFlagging(null)
                          setFlagNotice(`Flag ${flagRef} raised.`)
                          load.reload()
                        }}
                      />
                    )}
                  </>
                )}
              </li>
            ))}
          </ul>
          {done !== null && <p role="status">Attempt {done} is waiting for its result.</p>}
          {flagNotice !== null && <p role="status">{flagNotice}</p>}
          <FormError message={finish.error} />
        </>
      )}
    </>
  )
}
