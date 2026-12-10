import { describe, expect, it } from 'vitest'
import type { Account } from '../api/types'
import { fakeAccount } from '../test/fixtures'
import { routeFor } from './routeFor'

const cases: Array<[string, Account | null, string]> = [
  ['anonymous', null, '/login'],
  ['MUST_CHANGE_PASSWORD', fakeAccount({ security_state: 'MUST_CHANGE_PASSWORD' }), '/change-password'],
  ['FORCE_PASSWORD_RESET', fakeAccount({ security_state: 'FORCE_PASSWORD_RESET' }), '/forced-reset'],
  ['participant', fakeAccount({ role: 'PARTICIPANT' }), '/not-staff'],
  ['PENDING_OTP', fakeAccount({ state: 'PENDING_OTP' }), '/not-staff'],
  ['PENDING_APPROVAL', fakeAccount({ state: 'PENDING_APPROVAL' }), '/not-staff'],
  ['REJECTED', fakeAccount({ state: 'REJECTED' }), '/not-staff'],
  ['SUSPENDED', fakeAccount({ state: 'SUSPENDED' }), '/not-staff'],
  ['PENDING_PASSWORD_SETUP', fakeAccount({ security_state: 'PENDING_PASSWORD_SETUP' }), '/not-staff'],
  ['active admin', fakeAccount(), '/'],
  ['active volunteer', fakeAccount({ role: 'VOLUNTEER' }), '/'],
  ['participant is never restricted-routed (staff-only portal)', fakeAccount({ role: 'PARTICIPANT', security_state: 'MUST_CHANGE_PASSWORD' }), '/not-staff'],
]

describe('routeFor', () => {
  it.each(cases)('%s', (_name, account, expected) => {
    expect(routeFor(account)).toBe(expected)
  })
})
