import { describe, expect, it } from 'vitest'
import { BACKEND_ERROR_CODES } from './errors'

// Reads backend/apps/core/errors.py as text (read only) to catch drift in the code list.
const sources = import.meta.glob('../../../backend/apps/core/errors.py', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

describe('ErrorCode mirror', () => {
  it('matches backend/apps/core/errors.py', () => {
    const text = Object.values(sources)[0]
    expect(text, 'backend errors.py must be readable').toBeTypeOf('string')
    const block = (text as string).split('class ErrorCode')[1]?.split('def values')[0] ?? ''
    const backend = [...block.matchAll(/^\s+([A-Z_]+)\s*=\s*"([A-Z_]+)"/gm)].map((m) => m[2])
    expect([...BACKEND_ERROR_CODES].sort()).toEqual([...backend].sort())
  })
})
