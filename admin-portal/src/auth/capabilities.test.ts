import { describe, expect, it } from 'vitest'
import data from './capabilities.json'
import { navItemsFor } from './capabilities'
import type { Role } from '../api/types'

const sources = import.meta.glob('../../../backend/apps/access/capabilities.py', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

// Slice 4.13a (deliberate change): the portal is built ahead of the backend's MANAGE_ACCOMMODATION capability
// (plan 4.13 section 9). While backend/apps/access/capabilities.py lacks it, the mirror may carry it; once the
// backend has it the two must agree exactly, and this allowance can be deleted.
const PORTAL_AHEAD: Record<string, string[]> = { MANAGE_ACCOMMODATION: ['ADMIN'] }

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
    expect(Object.keys(backend).length).toBe(18)
    const mirror = Object.fromEntries(
      Object.entries(data.CAPABILITY_ROLES).map(([k, v]) => [k, [...v].sort()]),
    )
    const ahead = Object.entries(PORTAL_AHEAD).filter(([k]) => !(k in backend))
    const expected = Object.fromEntries([...Object.entries(backend), ...ahead].map(([k, v]) => [k, [...v].sort()]))
    expect(mirror).toEqual(expected)
  })
})

describe('navItemsFor', () => {
  const home = ['Home', 'My activity']
  const cases: Array<[Role, string[]]> = [
    // Slice 4.13a (deliberate change): Admin gains 'Accommodation' after 'Coin requests'.
    // Slice 4.4b (deliberate change, plan 4.4b section 11.3): Admin gains 'Coins' and 'Coin requests' after 'External approvals'.
    ['ADMIN', [...home, 'Events', 'Content', 'Staff accounts', 'External approvals', 'Coins', 'Coin requests', 'Accommodation', 'Permissions', 'Audit log', 'Settings']],
    ['EVENT_COORDINATOR', [...home, 'Events', 'Staff accounts', 'Permissions']],
    ['SIDEQUEST_MANAGER', [...home, 'Permissions']],
    // Slice 4.4b (deliberate change, plan 4.4b section 11.3): the Coin Manager gains the two Coins links.
    ['COIN_MANAGER', [...home, 'Coins', 'Coin requests']],
    ['VOLUNTEER', home],
    ['VENDOR', home],
  ]
  it.each(cases)('%s', (role, labels) => {
    expect(navItemsFor(role).map((i) => i.label)).toEqual(labels)
  })
})
