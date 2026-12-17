import { describe, expect, it } from 'vitest'
import { EXPORT_TOO_MANY } from '../api/audit'
import { COIN_SETTING_KEYS, SETTING_KEYS } from '../api/config'
import { grantableBy, HOLDER_ROLES, inAuthority } from './grantRules'
import type { Role } from '../api/types'

// A-8: the backend is read as text; nothing is imported from it. Each glob names one file, and the same
// directory is allowed in vite.config.ts (DRIFT_TEST_DIRS, test mode only).
const read = (files: Record<string, string>, what: string): string => {
  const text = Object.values(files)[0]
  expect(text, `${what} must be readable`).toBeTypeOf('string')
  return (text as string).replace(/\r\n/g, '\n')
}
const capabilities = read(
  import.meta.glob('../../../backend/apps/access/capabilities.py', { query: '?raw', import: 'default', eager: true }) as Record<string, string>,
  'capabilities.py',
)
const models = read(
  import.meta.glob('../../../backend/apps/festival/models.py', { query: '?raw', import: 'default', eager: true }) as Record<string, string>,
  'festival/models.py',
)
const exportPy = read(
  import.meta.glob('../../../backend/apps/audit/export.py', { query: '?raw', import: 'default', eager: true }) as Record<string, string>,
  'audit/export.py',
)

/** The HOLDER_ROLES block of capabilities.py as {PERMISSION: [ROLE, ...]}. */
export function parseHolderRoles(text: string): Record<string, string[]> {
  const block = text.split('HOLDER_ROLES:')[1]?.split('\n}\n')[0] ?? ''
  const result: Record<string, string[]> = {}
  for (const line of block.split('\n')) {
    const match = /GrantablePermission\.(\w+):\s*frozenset\(\{([^}]*)\}\)/.exec(line.split('#')[0] ?? '')
    if (match) result[match[1] as string] = [...(match[2] as string).matchAll(/Role\.(\w+)/g)].map((m) => m[1] as string).sort()
  }
  return result
}

describe('HOLDER_ROLES drift (capabilities.py)', () => {
  it('the frontend copy equals the backend table', () => {
    const backend = parseHolderRoles(capabilities)
    expect(Object.keys(backend).length).toBe(3)
    const frontend = Object.fromEntries(Object.entries(HOLDER_ROLES).map(([k, v]) => [k, [...v].sort()]))
    expect(frontend).toEqual(backend)
  })

  it('in_authority still limits an Event Coordinator to Volunteers', () => {
    const inAuthorityBody = capabilities.split('def in_authority')[1]?.split('\ndef ')[0] ?? ''
    expect(inAuthorityBody).toContain('target_role == Role.VOLUNTEER')
    expect(inAuthority('EVENT_COORDINATOR', 'VOLUNTEER')).toBe(true)
    for (const role of ['ADMIN', 'COIN_MANAGER', 'SIDEQUEST_MANAGER', 'EVENT_COORDINATOR', 'VENDOR'] as Role[]) {
      expect(inAuthority('EVENT_COORDINATOR', role)).toBe(false)
    }
  })

  it('grantableBy follows the capability table: GRANT_ANY all, nobody else', () => {
    expect(grantableBy('ADMIN')).toEqual(['PROCTOR', 'SIDEQUEST_MANAGE', 'SIDEQUEST_REVIEW'])
    // Deliberate change, ED-C17 (SD-123): GRANT_PROCTOR is Admin only, so no other role grants anything.
    for (const role of ['EVENT_COORDINATOR', 'SIDEQUEST_MANAGER', 'COIN_MANAGER', 'VOLUNTEER', 'VENDOR', 'PARTICIPANT'] as Role[]) expect(grantableBy(role)).toEqual([])
  })
})

describe('SETTING_KEYS drift (festival/models.py)', () => {
  it('lists exactly the backend SETTING_FIELDS, in order', () => {
    const block = models.split('SETTING_FIELDS: tuple[str, ...] = (')[1]?.split('\n)\n')[0] ?? ''
    const backend = [...block.matchAll(/"(\w+)"/g)].map((m) => m[1])
    // Slice 4.4a: redemption_hold_expiry_minutes joins SETTING_FIELDS, 22 -> 23 (plan 4.4 LG-13).
    // Slice 4.12a: the four redemption limits join, 23 -> 27.
    // Slice 4.5: + payment_pending_timeout_minutes, 27 -> 28 (plan PY-18).
    // Slice 4.6a1: + registration_hold_minutes, 28 -> 29 (plan CK-13).
    // Slice 4.13a (plan AC-16): + accommodation_submissions_per_account, accommodation_submission_window_minutes, 29 -> 31.
    // Slice 4.11a1a (plan TU-15): + topup_initiations_per_participant, topup_initiation_window_minutes, 31 -> 33.
    // Slice 4.7b1: + announcement_emails_per_minute, 33 -> 34 (plan AN-9).
    // Slice 4.6c1 (plan TM-9): + team_lookups_per_account, team_lookup_window_minutes, 34 -> 36.
    // Slice 4.9b: + the three challenge settings, 36 -> 39.
    expect(backend.length).toBe(39)
    expect([...SETTING_KEYS]).toEqual(backend)
  })

  it('lists exactly the backend COIN_SETTING_FIELDS (slice 4.4a)', () => {
    const block = models.split('COIN_SETTING_FIELDS: tuple[str, ...] = (')[1]?.split(')')[0] ?? ''
    const backend = [...block.matchAll(/"(\w+)"/g)].map((m) => m[1])
    // Slice 4.11a: + topup_coins_per_rupee, topup_min_amount_paise and topup_max_total_paise, 2 -> 5 (plan TU-4, TU-6).
    // Slice 4.11b2: + topup_closed, 5 -> 6 (FR-TOP-6c).
    // Slice 4.11b2: + topup_stock_guard_margin_coins, 6 -> 7 (FR-TOP-6b).
    expect(backend.length).toBe(7)
    expect(backend).toEqual([...COIN_SETTING_KEYS])
  })
})

describe('export cap text drift (audit/export.py)', () => {
  it('EXPORT_TOO_MANY equals TOO_MANY', () => {
    const match = /^TOO_MANY = "(.*)"$/m.exec(exportPy)
    expect(match?.[1]).toBe(EXPORT_TOO_MANY)
  })
})
