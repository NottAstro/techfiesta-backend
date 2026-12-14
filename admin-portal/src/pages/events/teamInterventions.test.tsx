import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { cancelTeam, removeTeamMember, transferTeamLeader } from '../../api/teams'
import type { AdminTeam, AdminTeamMember, TeamInterventionOutcome } from '../../api/teams'
import type { Role } from '../../api/types'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler } from '../../test/fetchMock'
import { CancelTeamDialog, RemoveMemberDialog, TransferLeaderDialog } from './TeamInterventions'

// Slice 4.6d2 (plan 4.6d section 14; ED-08, ED-09, RL-13 to RL-16): Admin team intervention dialogs and API.

const TEAM_ID = 'TM-7K3M9Q2D'
const LEADER_ID = 'IV-1A2B3C4D'
const MEMBER_ID = 'IV-2B3C4D5E'
const THIRD_ID = 'IV-3C4D5E6F'

const TEAM: AdminTeam = {
  team_id: TEAM_ID,
  name: 'Byte Runners',
  state: 'CONFIRMED',
  held_reason: null,
  roster_lock_at: '2027-02-15T23:59:00+05:30',
  roster_locked: true,
  roster_locked_at: '2027-02-16T00:00:00+05:30',
  leader_changed_at: null,
  size: { current: 2, min: 2, max: 4, slots_open: 2 },
  members: [
    {
      member_id: LEADER_ID,
      role: 'LEADER',
      name: 'Ada Leader',
      unique_user_id: 'TF26-00000001',
      account_state: 'ACTIVE',
      invitation_state: 'ACCEPTED',
      is_leader: true,
    },
    {
      member_id: MEMBER_ID,
      role: 'MEMBER',
      name: 'Ben Member',
      unique_user_id: 'TF26-00000002',
      account_state: 'ACTIVE',
      invitation_state: 'ACCEPTED',
      is_leader: false,
    },
    {
      member_id: THIRD_ID,
      role: 'MEMBER',
      name: null,
      unique_user_id: null,
      account_state: 'NOT_ACTIVATED',
      invitation_state: 'INVITED',
      is_leader: false,
    },
  ],
}

function hold() {
  let release: () => void = () => undefined
  const delay = new Promise<void>((resolve) => {
    release = resolve
  })
  return { delay, release }
}

const escCancel = (dialog: HTMLElement) => fireEvent(dialog, new Event('cancel', { cancelable: true }))
function backdropClick(dialog: HTMLElement) {
  dialog.getBoundingClientRect = () => ({ left: 100, right: 300, top: 100, bottom: 300, width: 200, height: 200, x: 100, y: 100, toJSON: () => ({}) })
  fireEvent.click(dialog, { clientX: 5, clientY: 5 })
}

function setup(routes: Record<string, Handler>) {
  setCsrfCookie('tok')
  const fetch = installFetch(routes)
  const user = userEvent.setup()
  return { ...fetch, user }
}

describe('teams API ref validation', () => {
  it('rejects malformed team and member refs cleanly before HTTP', async () => {
    const { calls } = setup({})
    await expect(removeTeamMember('bad-team', MEMBER_ID, { reason: 'x' })).rejects.toThrow('Invalid team reference')
    await expect(removeTeamMember('TM-0000000I', MEMBER_ID, { reason: 'x' })).rejects.toThrow('Invalid team reference')
    await expect(removeTeamMember(TEAM_ID, 'bad-member', { reason: 'x' })).rejects.toThrow('Invalid member reference')
    await expect(transferTeamLeader('../events', { member_id: MEMBER_ID, reason: 'x' })).rejects.toThrow('Invalid team reference')
    await expect(transferTeamLeader(TEAM_ID, { member_id: 'IV-0000000O', reason: 'x' })).rejects.toThrow('Invalid member reference')
    await expect(cancelTeam('TM-SHORT', { reason: 'x' })).rejects.toThrow('Invalid team reference')
    expect(calls).toHaveLength(0)
  })
})

describe('Admin-only capability gating', () => {
  const nonAdminRoles: Role[] = ['EVENT_COORDINATOR', 'VOLUNTEER', 'COIN_MANAGER', 'SIDEQUEST_MANAGER', 'VENDOR', 'PARTICIPANT']

  it.each(nonAdminRoles)('hides all three intervention dialogs for %s', (role) => {
    render(
      <>
        <RemoveMemberDialog role={role} team={TEAM} member={TEAM.members[1] as AdminTeamMember} open onClose={() => undefined} onDone={() => undefined} />
        <TransferLeaderDialog role={role} team={TEAM} open onClose={() => undefined} onDone={() => undefined} />
        <CancelTeamDialog role={role} team={TEAM} open onClose={() => undefined} onDone={() => undefined} />
      </>,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('RemoveMemberDialog', () => {
  function Host({
    team = TEAM,
    member = TEAM.members[1] as AdminTeamMember,
    onDone = () => undefined,
  }: {
    team?: AdminTeam
    member?: AdminTeamMember
    onDone?: (outcome: TeamInterventionOutcome) => void
  }) {
    const [open, setOpen] = useState(true)
    return (
      <RemoveMemberDialog
        role="ADMIN"
        team={team}
        member={member}
        open={open}
        onClose={() => setOpen(false)}
        onDone={onDone}
      />
    )
  }

  it('shows the participant reason hint, validates non-empty reason, and posts exact path and trimmed body', async () => {
    const updated: AdminTeam = { ...TEAM, members: [TEAM.members[0] as AdminTeamMember] }
    const { user, calls } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/members/${MEMBER_ID}/remove`]: { json: { ok: true, replayed: false, team: updated } },
    })
    const onDone = vi.fn()
    render(<Host onDone={onDone} />)

    const dialog = await screen.findByRole('dialog', { name: /Remove Ben Member/ })
    const reason = within(dialog).getByLabelText('Reason')
    expect(reason).toHaveAccessibleDescription(/The participants see this reason\. No personal or health data\./)

    await user.type(reason, '   ')
    await user.click(within(dialog).getByRole('button', { name: 'Remove member' }))
    expect(reason).toHaveAttribute('aria-invalid', 'true')
    expect(reason).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls).toHaveLength(0)

    await user.clear(reason)
    await user.type(reason, '  Disqualified for rule breach.  ')
    await user.click(within(dialog).getByRole('button', { name: 'Remove member' }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]?.method).toBe('POST')
    expect(calls[0]?.path).toBe(`/api/admin/teams/${TEAM_ID}/members/${MEMBER_ID}/remove`)
    expect(calls[0]?.body).toEqual({ reason: 'Disqualified for rule breach.' })
    expect(onDone).toHaveBeenCalledWith({ ok: true, replayed: false, team: updated })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('guards Escape, backdrop and Cancel while in flight and releases on failure', async () => {
    const gate = hold()
    const { user } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/members/${MEMBER_ID}/remove`]: {
        delay: gate.delay,
        status: 500,
        json: envelope('SERVER_ERROR', 'Error.'),
      },
    })
    render(<Host />)

    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'Hold test')
    await user.click(within(dialog).getByRole('button', { name: 'Remove member' }))

    const cancelBtn = within(dialog).getByRole('button', { name: 'Cancel' })
    await waitFor(() => expect(cancelBtn).toBeDisabled())
    expect(within(dialog).getByRole('button', { name: 'Remove member' })).toBeDisabled()
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(false)
    escCancel(dialog)
    backdropClick(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    await act(async () => gate.release())
    await waitFor(() => expect(cancelBtn).toBeEnabled())
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(true)
    escCancel(dialog)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it.each([
    ['below minimum', { team: 'Removing this member would leave the team below its minimum size. Cancel the team instead.' }],
    ['founding payer', { member: "The paying member holds the team's place; cancel the team instead." }],
    ['current leader', { team: 'Transfer leadership first.' }],
    ['RESULTS_PENDING', { team: 'Teams cannot be changed once results are pending.' }],
  ])('renders 409 refusal (%s) cleanly without clearing the reason input', async (_label, errors) => {
    const expectedText = Object.values(errors)[0] as string
    const { user } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/members/${LEADER_ID}/remove`]: {
        status: 409,
        json: envelope('VALIDATION_FAILED', 'The request is invalid.', errors),
      },
    })
    render(<Host member={TEAM.members[0] as AdminTeamMember} />)

    const dialog = await screen.findByRole('dialog')
    const reason = within(dialog).getByLabelText('Reason')
    await user.type(reason, 'Admin note that stays')
    await user.click(within(dialog).getByRole('button', { name: 'Remove member' }))

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent(expectedText)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(reason).toHaveValue('Admin note that stays')
  })
})

describe('TransferLeaderDialog', () => {
  function Host({
    team = TEAM,
    onDone = () => undefined,
  }: {
    team?: AdminTeam
    onDone?: (outcome: TeamInterventionOutcome) => void
  }) {
    const [open, setOpen] = useState(true)
    return <TransferLeaderDialog role="ADMIN" team={team} open={open} onClose={() => setOpen(false)} onDone={onDone} />
  }

  it('requires a chosen member and non-empty reason, then posts exact path and body', async () => {
    const updated: AdminTeam = { ...TEAM, leader_changed_at: '2027-02-16T10:00:00+05:30' }
    const { user, calls } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/leader`]: { json: { ok: true, replayed: false, team: updated } },
    })
    const onDone = vi.fn()
    render(<Host onDone={onDone} />)

    const dialog = await screen.findByRole('dialog', { name: /Transfer leadership: Byte Runners/ })
    const select = within(dialog).getByLabelText('New leader')
    const reason = within(dialog).getByLabelText('Reason')
    expect(reason).toHaveAccessibleDescription(/The participants see this reason\. No personal or health data\./)

    await user.click(within(dialog).getByRole('button', { name: 'Make leader' }))
    expect(select).toHaveAttribute('aria-invalid', 'true')
    expect(select).toHaveAccessibleDescription(/Choose a member\./)
    expect(reason).toHaveAttribute('aria-invalid', 'true')
    expect(reason).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls).toHaveLength(0)

    await user.selectOptions(select, MEMBER_ID)
    await user.type(reason, '  Original leader withdrew.  ')
    await user.click(within(dialog).getByRole('button', { name: 'Make leader' }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]?.method).toBe('POST')
    expect(calls[0]?.path).toBe(`/api/admin/teams/${TEAM_ID}/leader`)
    expect(calls[0]?.body).toEqual({ member_id: MEMBER_ID, reason: 'Original leader withdrew.' })
    expect(onDone).toHaveBeenCalledWith({ ok: true, replayed: false, team: updated })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('guards Escape and Cancel while in flight', async () => {
    const gate = hold()
    const { user } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/leader`]: { delay: gate.delay, json: { ok: true, replayed: false, team: TEAM } },
    })
    render(<Host />)

    const dialog = await screen.findByRole('dialog')
    await user.selectOptions(within(dialog).getByLabelText('New leader'), MEMBER_ID)
    await user.type(within(dialog).getByLabelText('Reason'), 'Handover')
    await user.click(within(dialog).getByRole('button', { name: 'Make leader' }))

    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled())
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(false)
    escCancel(dialog)
    backdropClick(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    await act(async () => gate.release())
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('renders 409 member_id and team errors without clearing the selection or reason', async () => {
    const { user } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/leader`]: {
        status: 409,
        json: envelope('VALIDATION_FAILED', 'The request is invalid.', {
          member_id: 'Only an accepted member can become the team leader.',
        }),
      },
    })
    render(<Host />)

    const dialog = await screen.findByRole('dialog')
    const select = within(dialog).getByLabelText('New leader')
    const reason = within(dialog).getByLabelText('Reason')
    await user.selectOptions(select, LEADER_ID)
    await user.type(reason, 'Keep typed reason')
    await user.click(within(dialog).getByRole('button', { name: 'Make leader' }))

    await waitFor(() =>
      expect(select).toHaveAccessibleDescription('Only an accepted member can become the team leader.'),
    )
    expect(select).toHaveValue(LEADER_ID)
    expect(reason).toHaveValue('Keep typed reason')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

describe('CancelTeamDialog', () => {
  function Host({
    team = TEAM,
    onDone = () => undefined,
  }: {
    team?: AdminTeam
    onDone?: (outcome: TeamInterventionOutcome) => void
  }) {
    const [open, setOpen] = useState(true)
    return <CancelTeamDialog role="ADMIN" team={team} open={open} onClose={() => setOpen(false)} onDone={onDone} />
  }

  it('requires reason, shows participant hint, and posts exact path and body', async () => {
    const updated: AdminTeam = { ...TEAM, state: 'CANCELLED' }
    const { user, calls } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/cancel`]: { json: { ok: true, replayed: false, team: updated } },
    })
    const onDone = vi.fn()
    render(<Host onDone={onDone} />)

    const dialog = await screen.findByRole('dialog', { name: /Cancel team: Byte Runners/ })
    const reason = within(dialog).getByLabelText('Reason')
    expect(reason).toHaveAccessibleDescription(/The participants see this reason\. No personal or health data\./)

    await user.click(within(dialog).getByRole('button', { name: 'Cancel team' }))
    expect(reason).toHaveAttribute('aria-invalid', 'true')
    expect(reason).toHaveAccessibleDescription(/A reason is required\./)
    expect(calls).toHaveLength(0)

    await user.type(reason, '  Team withdrew before check-in.  ')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel team' }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]?.method).toBe('POST')
    expect(calls[0]?.path).toBe(`/api/admin/teams/${TEAM_ID}/cancel`)
    expect(calls[0]?.body).toEqual({ reason: 'Team withdrew before check-in.' })
    expect(onDone).toHaveBeenCalledWith({ ok: true, replayed: false, team: updated })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('guards Escape, backdrop and Keep team while in flight', async () => {
    const gate = hold()
    const { user } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/cancel`]: { delay: gate.delay, json: { ok: true, replayed: false, team: { ...TEAM, state: 'CANCELLED' } } },
    })
    render(<Host />)

    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Reason'), 'Hold cancel')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel team' }))

    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Keep team' })).toBeDisabled())
    expect(fireEvent.keyDown(dialog, { key: 'Escape' })).toBe(false)
    escCancel(dialog)
    backdropClick(dialog)
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    await act(async () => gate.release())
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('renders 409 RESULTS_PENDING refusal cleanly without clearing the reason input', async () => {
    const { user } = setup({
      [`POST /api/admin/teams/${TEAM_ID}/cancel`]: {
        status: 409,
        json: envelope('VALIDATION_FAILED', 'The request is invalid.', {
          team: 'Teams cannot be changed once results are pending.',
        }),
      },
    })
    render(<Host />)

    const dialog = await screen.findByRole('dialog')
    const reason = within(dialog).getByLabelText('Reason')
    await user.type(reason, 'Late cancel attempt')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel team' }))

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent('Teams cannot be changed once results are pending.')
    expect(reason).toHaveValue('Late cancel attempt')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})
