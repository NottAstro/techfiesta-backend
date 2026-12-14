import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode, RefObject } from 'react'
import { cancelTeam, MEMBER_REF, removeTeamMember, transferTeamLeader } from '../../api/teams'
import type { AdminTeam, AdminTeamMember, TeamInterventionOutcome } from '../../api/teams'
import type { Role } from '../../api/types'
import { can } from '../../auth/capabilities'
import { Dialog } from '../../components/Dialog'
import { SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { ReasonField } from '../../components/ReasonField'
import { RetryAfter } from '../../components/RetryAfter'
import { useApiForm } from '../../hooks/useApiForm'

// Slice 4.6d2 (plan 4.6d section 14; ED-08, ED-09, RL-13 to RL-16): Admin-only team roster interventions.
// `RemoveMemberDialog` and `TransferLeaderDialog` are gated by `MANAGE_TEAM_ROSTERS`; `CancelTeamDialog` is
// gated by `CANCEL_REGISTRATIONS`. Every route enforces the capability server-side (FR-RBAC-3).

export const PARTICIPANT_REASON_LEAD = 'The participants see this reason. No personal or health data.'

function memberLabel(member: AdminTeamMember): string {
  const name = member.name ?? 'Awaiting sign-up'
  return member.unique_user_id ? `${name} (${member.unique_user_id})` : `${name} (${member.member_id})`
}

function focusInvalid(formRef: RefObject<HTMLFormElement | null>) {
  window.setTimeout(() => {
    formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, 0)
}

function InterventionDialog({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean
  title: string
  onClose: () => void
  children: (onBusy: (busy: boolean) => void) => ReactNode
}) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog
      open={open}
      title={title}
      onClose={() => {
        if (!busy) onClose()
      }}
      dismissOnBackdrop={!busy}
      dismissOnEscape={!busy}
    >
      {children(setBusy)}
    </Dialog>
  )
}

function useResetBusyOnUnmount(onBusy: (busy: boolean) => void) {
  useEffect(() => () => onBusy(false), [onBusy])
}

// --- Reason-only team interventions (remove member, cancel team) -------------------------------------------

interface ReasonOnlyFormProps {
  reasonId: string
  description: string
  submitLabel: string
  cancelLabel: string
  onClose: () => void
  onBusy: (busy: boolean) => void
  onDone: (outcome: TeamInterventionOutcome) => void
  submitAction: (reason: string) => Promise<TeamInterventionOutcome>
}

function TeamReasonForm({
  reasonId,
  description,
  submitLabel,
  cancelLabel,
  onClose,
  onBusy,
  onDone,
  submitAction,
}: ReasonOnlyFormProps) {
  const form = useApiForm(['reason'])
  const [reason, setReason] = useState('')
  const [localError, setLocalError] = useState<string | undefined>()
  useResetBusyOnUnmount(onBusy)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const text = reason.trim()
    if (text === '') {
      form.clearErrors()
      setLocalError('A reason is required.')
      focusInvalid(form.formRef)
      return
    }
    setLocalError(undefined)
    let outcome: TeamInterventionOutcome | null = null
    onBusy(true)
    const ok = await form.run(async () => {
      outcome = await submitAction(text)
    })
    onBusy(false)
    if (ok && outcome !== null) {
      onDone(outcome)
      onClose()
    }
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>{description}</p>
      <ReasonField
        id={reasonId}
        value={reason}
        onChange={(value) => {
          setReason(value)
          if (localError !== undefined) setLocalError(undefined)
        }}
        error={localError ?? form.fieldErrors.reason}
        lead={PARTICIPANT_REASON_LEAD}
      />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" className="button-danger" disabled={form.disabled}>
          {submitLabel}
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          {cancelLabel}
        </button>
      </p>
    </form>
  )
}

// --- Remove member -----------------------------------------------------------------------------------------

export interface RemoveMemberDialogProps {
  role: Role
  team: AdminTeam
  member: AdminTeamMember | null
  open: boolean
  onClose: () => void
  onDone: (outcome: TeamInterventionOutcome) => void
}

/** Remove an accepted member or open invitation from a team (MANAGE_TEAM_ROSTERS; Admin only). */
export function RemoveMemberDialog({ role, team, member, open, onClose, onDone }: RemoveMemberDialogProps) {
  if (!can(role, 'MANAGE_TEAM_ROSTERS')) return null
  const active = open && member !== null
  return (
    <InterventionDialog
      open={active}
      title={member ? `Remove ${memberLabel(member)}` : ''}
      onClose={onClose}
    >
      {(onBusy) =>
        active && (
          <TeamReasonForm
            reasonId="remove-member-reason"
            description={`Remove ${memberLabel(member)} from ${team.name} (${team.team_id}). Their registration is cancelled, any Base Coins awarded are reversed, and their check-in QR is invalidated. Nothing is refunded.`}
            submitLabel="Remove member"
            cancelLabel="Cancel"
            onClose={onClose}
            onBusy={onBusy}
            onDone={onDone}
            submitAction={(reason) => removeTeamMember(team.team_id, member.member_id, { reason })}
          />
        )
      }
    </InterventionDialog>
  )
}

// --- Transfer leadership -----------------------------------------------------------------------------------

export interface TransferLeaderDialogProps {
  role: Role
  team: AdminTeam
  open: boolean
  initialMemberId?: string
  onClose: () => void
  onDone: (outcome: TeamInterventionOutcome) => void
}

/** Transfer team leadership to an accepted member (MANAGE_TEAM_ROSTERS; Admin only). */
export function TransferLeaderDialog({
  role,
  team,
  open,
  initialMemberId = '',
  onClose,
  onDone,
}: TransferLeaderDialogProps) {
  if (!can(role, 'MANAGE_TEAM_ROSTERS')) return null
  return (
    <InterventionDialog open={open} title={`Transfer leadership: ${team.name}`} onClose={onClose}>
      {(onBusy) =>
        open && (
          <TransferLeaderForm
            team={team}
            initialMemberId={initialMemberId}
            onClose={onClose}
            onBusy={onBusy}
            onDone={onDone}
          />
        )
      }
    </InterventionDialog>
  )
}

function TransferLeaderForm({
  team,
  initialMemberId,
  onClose,
  onBusy,
  onDone,
}: {
  team: AdminTeam
  initialMemberId: string
  onClose: () => void
  onBusy: (busy: boolean) => void
  onDone: (outcome: TeamInterventionOutcome) => void
}) {
  const form = useApiForm(['member_id', 'reason'])
  const [memberId, setMemberId] = useState(initialMemberId)
  const [reason, setReason] = useState('')
  const [localErrors, setLocalErrors] = useState<{ member_id?: string; reason?: string }>({})
  useResetBusyOnUnmount(onBusy)

  const candidates = team.members.filter((m) => m.invitation_state === 'ACCEPTED')
  const options = [
    { value: '', label: candidates.length === 0 ? 'No eligible members' : 'Choose a member' },
    ...candidates.map((m) => ({
      value: m.member_id,
      label: m.is_leader ? `${memberLabel(m)} (current leader)` : memberLabel(m),
    })),
  ]

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const next: { member_id?: string; reason?: string } = {}
    if (!MEMBER_REF.test(memberId)) next.member_id = 'Choose a member.'
    const text = reason.trim()
    if (text === '') next.reason = 'A reason is required.'
    if (next.member_id !== undefined || next.reason !== undefined) {
      form.clearErrors()
      setLocalErrors(next)
      focusInvalid(form.formRef)
      return
    }
    setLocalErrors({})
    let outcome: TeamInterventionOutcome | null = null
    onBusy(true)
    const ok = await form.run(async () => {
      outcome = await transferTeamLeader(team.team_id, { member_id: memberId, reason: text })
    })
    onBusy(false)
    if (ok && outcome !== null) {
      onDone(outcome)
      onClose()
    }
  }

  return (
    <form ref={form.formRef} onSubmit={onSubmit} noValidate>
      <p>
        Transfer team leadership on {team.name} ({team.team_id}) to an accepted member. The founding paying member still holds the team&rsquo;s place.
      </p>
      <SelectField
        id="transfer-leader-member"
        label="New leader"
        value={memberId}
        onChange={(value) => {
          setMemberId(value)
          if (localErrors.member_id !== undefined) setLocalErrors((prev) => ({ ...prev, member_id: undefined }))
        }}
        options={options}
        error={localErrors.member_id ?? form.fieldErrors.member_id}
      />
      <ReasonField
        id="transfer-leader-reason"
        value={reason}
        onChange={(value) => {
          setReason(value)
          if (localErrors.reason !== undefined) setLocalErrors((prev) => ({ ...prev, reason: undefined }))
        }}
        error={localErrors.reason ?? form.fieldErrors.reason}
        lead={PARTICIPANT_REASON_LEAD}
      />
      <FormError message={form.formError} />
      <RetryAfter message={form.retry.message} wait={form.retry.wait} />
      <p>
        <button type="submit" disabled={form.disabled}>
          Make leader
        </button>{' '}
        <button type="button" className="button-secondary" disabled={form.busy} onClick={onClose}>
          Cancel
        </button>
      </p>
    </form>
  )
}

// --- Cancel team -------------------------------------------------------------------------------------------

export interface CancelTeamDialogProps {
  role: Role
  team: AdminTeam
  open: boolean
  onClose: () => void
  onDone: (outcome: TeamInterventionOutcome) => void
}

/** Cancel an entire team and return its place (CANCEL_REGISTRATIONS; Admin only). */
export function CancelTeamDialog({ role, team, open, onClose, onDone }: CancelTeamDialogProps) {
  if (!can(role, 'CANCEL_REGISTRATIONS')) return null
  return (
    <InterventionDialog open={open} title={`Cancel team: ${team.name}`} onClose={onClose}>
      {(onBusy) =>
        open && (
          <TeamReasonForm
            reasonId="cancel-team-reason"
            description={`Cancelling ${team.name} (${team.team_id}) ends every live registration on the team, expires open invitations, reverses awarded Base Coins, invalidates check-in QRs, and returns the team's place. Nothing is refunded.`}
            submitLabel="Cancel team"
            cancelLabel="Keep team"
            onClose={onClose}
            onBusy={onBusy}
            onDone={onDone}
            submitAction={(reason) => cancelTeam(team.team_id, { reason })}
          />
        )
      }
    </InterventionDialog>
  )
}
