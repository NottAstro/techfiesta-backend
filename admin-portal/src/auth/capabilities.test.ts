import { describe, expect, it } from 'vitest'
import data from './capabilities.json'
import { navItemsFor } from './capabilities'
import type { Role } from '../api/types'

const sources = import.meta.glob('../../../backend/apps/access/capabilities.py', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const ALL_ROLES = ['ADMIN', 'COIN_MANAGER', 'SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VOLUNTEER', 'VENDOR', 'PARTICIPANT']

function parseBackend(text: string): Record<string, string[]> {
  // A value the formatter wrapped over several lines (`frozenset(\n {...}\n)`) is read as one line.
  const block = (text.replace(/\r\n/g, '\n').split('CAPABILITY_ROLES')[1]?.split('\n}\n')[0] ?? '').replace(/\(\s*\n\s*/g, '(').replace(/\n\s*\)/g, ')')
  const result: Record<string, string[]> = {}
  for (const line of block.split('\n')) {
    const match = /Capability\.(\w+):\s*(.*)$/.exec(line)
    if (!match) continue
    const value = (match[2] ?? '').split('#')[0] ?? ''
    if (value.includes('Role.values')) result[match[1] as string] = ALL_ROLES
    else if (value.includes('_ADMIN')) result[match[1] as string] = ['ADMIN']
    else result[match[1] as string] = [...value.matchAll(/Role\.(\w+)/g)].map((m) => m[1] as string)
  }
  return result
}

describe('capabilities mirror', () => {
  it('matches CAPABILITY_ROLES in backend/apps/access/capabilities.py', () => {
    const text = Object.values(sources)[0]
    expect(text, 'backend capabilities.py must be readable').toBeTypeOf('string')
    const backend = parseBackend(text as string)
    // Slice 4.4a (deliberate change, plan section 12.2): VIEW_OWN_COINS, a participant's own balance and history.
    // Slice 4.4b (deliberate change, plan section 7 and 11.3): + VIEW_COIN_LEDGER, ADJUST_COINS, APPROVE_COIN_ADJUSTMENTS (15 -> 18).
    // Slice 4.12a (deliberate change, plan 4.12 section 9): + REDEEM_COINS, OPERATE_STALL, MANAGE_INVENTORY, MANAGE_VENDORS (18 -> 22).
    // Hostel accommodation (PR #4, deliberate change): + REQUEST_ACCOMMODATION, MANAGE_ACCOMMODATION (22 -> 24).
    // Slice 4.5 (plan section 12.2): + MAKE_PAYMENTS (24 -> 25).
    // Slice 4.10 (deliberate change, plan section 7 and 11.3): + MANAGE_PREDICTIONS, PLACE_PREDICTIONS (25 -> 27).
    // Slice 4.6a1 (plan section 10): + REGISTER_FOR_EVENTS, VIEW_OWN_REGISTRATIONS (27 -> 29).
    // Slice 4.13a (plan section 9): + APPLY_ACCOMMODATION (the participant booking), 29 -> 30.
    // Slice 4.7b1 (deliberate change, plan AN-17): + MANAGE_ANNOUNCEMENTS, MANAGE_OWN_NOTIFICATIONS, 30 -> 32.
    // Slice 4.6d1 (plan RL-16): + CANCEL_REGISTRATIONS (Admin only), 36 -> 37.
    // Slice 4.11b (deliberate change, FR-TOP-20): + MANAGE_COIN_EXPIRY (Admin only), 32 -> 33.
    // Slice 4.6e (plan CI-4): + CHECK_IN_PARTICIPANTS, RECORD_MANUAL_CHECKIN, VIEW_ATTENDANCE, 30 -> 33.
    // Slice 4.14a1 (plan AN-5): + VIEW_ANALYTICS. Merged total after 4.11b, 4.6e and 4.14a1: 37.
    // Slice 4.8a (deliberate change, plan A.12): + CONFIGURE_SIDEQUEST, APPROVE_SIDEQUEST_LIMITS, OPERATE_LAB,
    // RECORD_RETROSPECTIVE_ATTEMPT: 37 -> 41.
    // Slice 4.14b1 (deliberate change, plan RC-5): + MANAGE_RECONCILIATION, EXPORT_FESTIVAL_DATA: 41 -> 43.
    // Slice 4.6d1 (plan RL-16): + CANCEL_REGISTRATIONS: 43 -> 44.
    // Slice 4.8b (deliberate change, plan B.12): + UPLOAD_RESULTS, BIND_RESULT_ROWS, VIEW_RESULT_FILES: 44 -> 47.
    // Slice 4.6f (plan RF-15): + SUBMIT_EVENT_RESULTS, FINALISE_EVENTS, 47 -> 49.
    // Slice 4.6d2 (plan RL-16): + MANAGE_TEAM_ROSTERS (Admin only), 49 -> 50.
    // Slice 4.8c (plan C.12): + FLAG_ATTEMPT, REVIEW_ATTEMPTS, VIEW_ATTEMPTS, FORCE_SETTLE_FLAGS, VIEW_EVIDENCE, 50 -> 55.
    // Slice 4.12b2 (plan D.12): + OPERATE_ASSIGNED_STALL (VOLUNTEER), 55 -> 56.
    // Slice 4.8d (plan §1.3): + VIEW_SIDEQUEST_LEADERBOARD, VIEW_SIDEQUEST_BOARDS, CONFIGURE_LEADERBOARD_REWARDS, SETTLE_SIDEQUEST_DAY, 56 -> 60.
    // Slice 4.6c2 (plan §21): + VIEW_TEAM_ROSTERS (ADMIN, EVENT_COORDINATOR), 60 -> 61.
    // Slice 4.8e (plan §2.3): + AUTHOR_MYSTERY_QUEST, APPROVE_MYSTERY_QUEST, ACTIVATE_MYSTERY_QUEST, VERIFY_MYSTERY_COMPLETION, PLAY_MYSTERY_QUEST, 61 -> 66.
    // Slice 4.9a (SRS §2.4): + MANAGE_CHALLENGE_POOLS, APPROVE_CHALLENGE_POOLS, ACTIVATE_CHALLENGE_POOLS, 66 -> 69.
    // Slice 4.9b (FR-CHL-05): + TAKE_CHALLENGES (PARTICIPANT), 69 -> 70.
    // Slice 4.9c: + VIEW_CHALLENGE_ASSIGNMENTS, VERIFY_CHALLENGES, 70 -> 72.
    // Slice 4.15b: + PURGE_PERSONAL_DATA (ADMIN), 72 -> 73.
    // Slice 4.14d (C-1, C-2): + VIEW_SCOPED_DASHBOARD, EXPORT_EVENT_ROSTER, 73 -> 75.
    // ED-C4 (deliberate change): + RECOVER_PARTICIPANT_ACCOUNT (Admin only), 75 -> 76.
    // Slice 4.13d (owner decision D5): + DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET (Admin only), 76 -> 77.
    expect(Object.keys(backend).length).toBe(77)
    const mirror = Object.fromEntries(
      Object.entries(data.CAPABILITY_ROLES).map(([k, v]) => [k, [...v].sort()]),
    )
    const expected = Object.fromEntries(Object.entries(backend).map(([k, v]) => [k, [...v].sort()]))
    expect(mirror).toEqual(expected)
  })
})

describe('navItemsFor', () => {
  const home = ['Home', 'My activity']
  const cases: Array<[Role, string[]]> = [
    // Slice 4.13a (deliberate change): PR #4's 'Hostel requests' item becomes the one 'Accommodation' section item.
    // Slice 4.4b (deliberate change, plan 4.4b section 11.3): Admin gains 'Coins' and 'Coin requests' after 'External approvals'.
    // Slice 4.10 (deliberate change, plan 4.10 section 12): Admin gains 'Predictions' after 'Coin requests'; the Coin Manager does not (AT-PRD-13).
    // Slice 4.14b1 (deliberate change, plan B.8): Admin gains 'Reconciliation', 'Close-out' and 'Exports' after 'Settlement'.
    // Slice 4.6e (deliberate change, plan section 11): 'Check-in' follows 'Events' for Admin, Coordinator and Volunteer.
    // Slice 4.7b1 (deliberate change, plan section 14): Admin gains 'Announcements' after 'Content'; no other role does.
    // Slice 4.8a (deliberate change, plan A.8): 'SideQuest' follows 'Check-in' for every role holding OPERATE_LAB.
    // Slice 4.11b2 (deliberate change, FR-TOP-20): Admin gains 'Coin expiry' after 'Coin requests'.
    ['ADMIN', [...home, 'Events', 'Check-in', 'SideQuest', 'Content', 'Announcements', 'Staff accounts', 'External approvals', 'Accommodation', 'Coins', 'Coin requests', 'Coin expiry', 'Predictions', 'Inventory', 'Vendors', 'Settlement', 'Reconciliation', 'Close-out', 'Exports', 'Data retention', 'Permissions', 'Reports', 'Audit log', 'Settings']],
    // Deliberate change, ED-C16 (SD-122): a Coordinator no longer sees Staff accounts.
    // Deliberate change, ED-C17 (SD-123): no Permissions link below Admin.
    // Slice 4.6e (deliberate change): the check-in desk for Admin, Coordinator and Volunteer.
    ['EVENT_COORDINATOR', [...home, 'Events', 'Check-in', 'SideQuest']],
    ['SIDEQUEST_MANAGER', [...home, 'SideQuest']],
    // Slice 4.4b / 4.8e: Coin Manager gains Coins, Coin requests, and SideQuest (for Mystery Quest authoring).
    ['COIN_MANAGER', [...home, 'SideQuest', 'Coins', 'Coin requests', 'Inventory', 'Vendors', 'Settlement']],
    ['VOLUNTEER', [...home, 'Check-in', 'SideQuest', 'Stall']],
    ['VENDOR', [...home, 'Stall']], // slice 4.12a
  ]
  it.each(cases)('%s', (role, labels) => {
    expect(navItemsFor(role).map((i) => i.label)).toEqual(labels)
  })
})
