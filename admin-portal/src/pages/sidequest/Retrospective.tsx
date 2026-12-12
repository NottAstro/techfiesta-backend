import { useState } from 'react'
import type { FormEvent } from 'react'
import { listTiers, recordRetrospective } from '../../api/sidequest'
import type { AttemptView } from '../../api/sidequest'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { NavGate } from '../../components/NavGate'
import { PageHeading } from '../../components/PageHeading'
import { useLoad } from '../../hooks/useLoad'
import { istToIso } from '../predictions/shared'
import { useAction } from './shared'

// Slice 4.8a (plan A.8, FR-SYS-10, FR-SYS-11): the paper-record form for a SideQuest Manager or an Admin. The
// attempt is marked retrospective and needs a review before any reward. There is no offline queue: this is a
// plain online entry (FR-SYS-9).

export function Retrospective() {
  return <NavGate path="/sidequest">{(role) => (role === 'ADMIN' || role === 'SIDEQUEST_MANAGER' ? <Form /> : <NoRight />)}</NavGate>
}

function NoRight() {
  return (
    <>
      <PageHeading>Retrospective entry</PageHeading>
      <p>Only a SideQuest Manager or an Admin records a paper attempt.</p>
    </>
  )
}

function Form() {
  const tiers = useLoad(listTiers, [])
  const [key, setKey] = useState('')
  const [tier, setTier] = useState('')
  const [terminal, setTerminal] = useState('')
  const [handle, setHandle] = useState('')
  const [started, setStarted] = useState('')
  const [finished, setFinished] = useState('')
  const [reason, setReason] = useState('')
  const [saved, setSaved] = useState<AttemptView | null>(null)
  const act = useAction()

  async function submit(event: FormEvent) {
    event.preventDefault()
    const trimmed = key.trim()
    const who = /^\d{8,12}$/.test(trimmed) ? { sap_id: trimmed } : { unique_user_id: trimmed.toUpperCase() }
    await act.run(async () => {
      const body: Record<string, unknown> = { ...who, tier_id: Number(tier), terminal: terminal.trim(), started_at: istToIso(started), completed_at: istToIso(finished), reason }
      if (handle.trim() !== '') body.external_handle = handle.trim()
      setSaved((await recordRetrospective(body)).attempt)
    })
  }

  return (
    <>
      <PageHeading>Retrospective entry</PageHeading>
      <p role="note">A retrospective attempt requires review before any reward. Enter only what the paper record shows.</p>
      {saved !== null && <p role="status">Recorded {saved.ref}. It is marked retrospective and waits for review.</p>}
      <form aria-label="Retrospective attempt" onSubmit={(e) => void submit(e)}>
        <Field id="sq-r-key" label="SAP ID or Unique User ID" value={key} onChange={setKey} autoComplete="off" />
        <SelectField
          id="sq-r-tier"
          label="Tier"
          value={tier}
          onChange={setTier}
          options={[{ value: '', label: 'Choose a tier' }, ...(tiers.state.kind === 'ready' ? tiers.state.data.filter((t) => t.active).map((t) => ({ value: String(t.id), label: t.label })) : [])]}
        />
        <Field id="sq-r-terminal" label="Terminal code" value={terminal} onChange={setTerminal} autoComplete="off" />
        <Field id="sq-r-handle" label="External platform handle" value={handle} onChange={setHandle} autoComplete="off" />
        <Field id="sq-r-start" label="Started (IST)" type="datetime-local" value={started} onChange={setStarted} />
        <Field id="sq-r-end" label="Finished (IST)" type="datetime-local" value={finished} onChange={setFinished} />
        <Field id="sq-r-reason" label="Reason" multiline value={reason} onChange={setReason} hint="Why the paper record exists." />
        <FormError message={act.error} />
        <button type="submit" disabled={act.busy || tier === '' || key.trim() === '' || reason.trim() === ''}>
          Record attempt
        </button>
      </form>
    </>
  )
}
