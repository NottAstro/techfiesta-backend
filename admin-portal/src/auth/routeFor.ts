import type { Account } from '../api/types'

export const ROUTES = {
  login: '/login',
  changePassword: '/change-password',
  forcedReset: '/forced-reset',
  notStaff: '/not-staff',
  home: '/',
} as const

/** Plan section 7. The portal is staff-only, so a participant goes to /not-staff first (participants never
 *  get temporary passwords or forced resets, I-6). Then the restricted security states; then any non-active
 *  or pending state; otherwise the app shell. `null` means anonymous (public pages only). */
export function routeFor(account: Account | null): string {
  if (account === null) return ROUTES.login
  if (account.role === 'PARTICIPANT') return ROUTES.notStaff
  if (account.security_state === 'MUST_CHANGE_PASSWORD') return ROUTES.changePassword
  if (account.security_state === 'FORCE_PASSWORD_RESET') return ROUTES.forcedReset
  if (account.state !== 'ACTIVE' || account.security_state === 'PENDING_PASSWORD_SETUP') {
    return ROUTES.notStaff
  }
  return ROUTES.home
}
