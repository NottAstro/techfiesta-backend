import { useState } from 'react'
import { bindRow, listUnmatched } from '../../../api/sidequest'
import type { OpenAttempt, UnmatchedRow } from '../../../api/sidequest'
import { can } from '../../../auth/capabilities'
import { DataTable } from '../../../components/DataTable'
import { NavGate } from '../../../components/NavGate'
import { PageHeading } from '../../../components/PageHeading'
import { ReasonDialog } from '../../../components/ReasonDialog'
import { SelectField } from '../../../components/Field'
import { Empty, ErrorState, Loading } from '../../../components/states/States'
import { useLoad } from '../../../hooks/useLoad'
import { checkLabel } from './shared'

// Slice 4.8b (plan B.8, FR-SQ-35d): the queue of rows whose handle matched no attempt. A SideQuest Manager or an
// Admin picks one of the session's open attempts and states a reason; the attempt then needs a review before any
// reward. Only the handle and the numbers of the row are shown, never a name or an identifier.

export function Unmatched() {
  return (
    <NavGate path="/sidequest">
      {(role) =>
        can(role, 'VIEW_RESULT_FILES') ? (
          <Queue canBind={can(role, 'BIND_RESULT_ROWS')} />
        ) : (
          <>
            <PageHeading>Unmatched rows</PageHeading>
            <p>You may not see result rows.</p>
          </>
        )
      }
    </NavGate>
  )
}

function Queue({ canBind }: { canBind: boolean }) {
  const queue = useLoad(listUnmatched, [])
  const [choice, setChoice] = useState<Record<number, string>>({})
  const [binding, setBinding] = useState<UnmatchedRow | null>(null)

  return (
    <>
      <PageHeading>Unmatched rows</PageHeading>
      {queue.state.kind === 'loading' && <Loading />}
      {queue.state.kind === 'error' && <ErrorState message={queue.state.message} onRetry={() => queue.reload({ quiet: false })} />}
      {queue.state.kind === 'ready' && queue.state.data.results.length === 0 && <Empty>No row waits to be matched.</Empty>}
      {queue.state.kind === 'ready' && queue.state.data.results.length > 0 && (
        <DataTable<UnmatchedRow>
          caption="Rows waiting to be matched"
          rowKey={(r) => r.id}
          rows={queue.state.data.results}
          columns={[
            { header: 'File', cell: (r) => r.result_file_ref },
            { header: 'Row', cell: (r) => r.row_number },
            { header: 'Handle', cell: (r) => r.handle ?? '' },
            { header: 'Attempt no.', cell: (r) => r.attempt_number ?? '' },
            { header: 'Why', cell: (r) => checkLabel(r.check_failed) },
            {
              header: 'Bind to',
              cell: (r) => {
                if (!canBind) return 'A SideQuest Manager binds rows.'
                const open: OpenAttempt[] = queue.state.kind === 'ready' ? (queue.state.data.open_attempts[r.session_ref] ?? []) : []
                return (
                  <>
                    <SelectField
                      id={`sq-bind-${r.id}`}
                      label={`Attempt for row ${r.row_number}`}
                      value={choice[r.id] ?? ''}
                      onChange={(value) => setChoice({ ...choice, [r.id]: value })}
                      options={[{ value: '', label: 'Choose an attempt' }, ...open.map((a) => ({ value: a.ref, label: `${a.ref}, no. ${a.attempt_number}, ${a.tier}, ${a.terminal}` }))]}
                    />
                    <button type="button" disabled={(choice[r.id] ?? '') === ''} onClick={() => setBinding(r)}>
                      Bind row {r.row_number}
                    </button>
                  </>
                )
              },
            },
          ]}
        />
      )}
      <ReasonDialog
        open={binding !== null}
        title={binding === null ? '' : `Bind row ${binding.row_number} to ${choice[binding.id] ?? ''}`}
        submitLabel="Bind"
        onClose={() => setBinding(null)}
        onSubmit={async (reason) => {
          if (binding === null) return
          await bindRow(binding.id, choice[binding.id] ?? '', reason)
          setBinding(null)
          queue.reload()
        }}
      />
    </>
  )
}
