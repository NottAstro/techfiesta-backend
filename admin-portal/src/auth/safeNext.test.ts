import { describe, expect, it } from 'vitest'
import { safeNext } from './safeNext'

function encodeTimes(value: string, times: number): string {
  let out = value
  for (let i = 0; i < times; i += 1) out = out.replace(/[a-z]|%/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`)
  return out
}

const accepted = ['/', '/accounts', '/accounts?role=ADMIN&page=2', '/audit#top', '/a/b/c', '/accounts%20list']
const refused: Array<[string, string | null | undefined]> = [
  ['null', null],
  ['undefined', undefined],
  ['empty', ''],
  ['relative', 'accounts'],
  ['protocol-relative //', '//evil.example'],
  ['slash backslash', '/\\evil.example'],
  ['backslash later', '/a\\b'],
  ['https scheme', 'https://evil.example'],
  ['javascript scheme', 'javascript:alert(1)'],
  ['data scheme', 'data:text/html,x'],
  ['encoded //', '/%2F/evil.example'],
  ['encoded //  lower', '/%2f/evil.example'],
  ['encoded backslash', '/%5Cevil.example'],
  ['double encoded //', '/%252F/evil.example'],
  ['encoded scheme slash', '%2F%2Fevil.example'],
  ['encoded leading slash scheme', '/%68ttps://evil.example'],
  ['control char', '/a\u0000b'],
  ['newline', '/a\nb'],
  ['encoded newline', '/a%0Ab'],
  ['malformed escape', '/a%E0%A4%A'],
  ['dot segment login', '/./login'],
  ['dotdot login', '/x/../login'],
  ['encoded dot login', '/%2e/login'],
  ['dot empty evil', '/.//evil'],
  ['dotdot empty evil', '/..//evil'],
  ['encoded dotdot empty evil', '/%2e%2e//evil'],
  ['dotdot reset with token', '/x/../reset-password?token=X'],
  ['login page', '/login'],
  ['login with query', '/login?next=/x'],
  ['login trailing slash', '/login/'],
  ['login mixed case', '/LOGIN'],
  ['encoded login', '/%6Cogin'],
  ['setup page', '/setup-password?token=x'],
  ['reset page', '/reset-password'],
  ['change password', '/change-password'],
  ['forced reset', '/forced-reset'],
  ['too many decode passes', '/' + encodeTimes('a', 6)],
]

describe('safeNext (A-2)', () => {
  it.each(accepted)('accepts %s', (value) => {
    expect(safeNext(value)).toBe(value)
  })
  it.each(refused)('refuses %s', (_name, value) => {
    expect(safeNext(value)).toBeNull()
  })
})
