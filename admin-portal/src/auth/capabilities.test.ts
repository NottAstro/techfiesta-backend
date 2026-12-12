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
  const block = text.replace(/\r\n/g, '\n').split('CAPABILITY_ROLES')[1]?.split('\n}\n')[0] ?? ''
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
    // Merged total after 4.11b and 4.6e: 33 + 3 = 36.
    expect(Object.keys(backend).length).toBe(37)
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
    // Slice 4.6e (deliberate change, plan section 11): 'Check-in' follows 'Events' for Admin, Coordinator and Volunteer.
    // Slice 4.7b1 (deliberate change, plan section 14): Admin gains 'Announcements' after 'Content'; no other role does.
    ['ADMIN', [...home, 'Events', 'Check-in', 'Content', 'Announcements', 'Staff accounts', 'External approvals', 'Accommodation', 'Coins', 'Coin requests', 'Predictions', 'Inventory', 'Vendors', 'Settlement', 'Permissions', 'Audit log', 'Settings']],
    // Deliberate change, ED-C16 (SD-122): a Coordinator no longer sees Staff accounts.
    // Deliberate change, ED-C17 (SD-123): no Permissions link below Admin.
    // Slice 4.6e (deliberate change): the check-in desk for Admin, Coordinator and Volunteer.
    ['EVENT_COORDINATOR', [...home, 'Events', 'Check-in']],
    ['SIDEQUEST_MANAGER', [...home]],
    // Slice 4.4b (deliberate change, plan 4.4b section 11.3): the Coin Manager gains the two Coins links.
    ['COIN_MANAGER', [...home, 'Coins', 'Coin requests', 'Inventory', 'Vendors', 'Settlement']],
    ['VOLUNTEER', [...home, 'Check-in']],
    ['VENDOR', [...home, 'Stall']], // slice 4.12a
  ]
  it.each(cases)('%s', (role, labels) => {
    expect(navItemsFor(role).map((i) => i.label)).toEqual(labels)
  })
})
