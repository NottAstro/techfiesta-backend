import { CODE_PATTERN } from '../../api/redemption'

/** RD-7: trim, upper case, and the look-alike letters of Crockford's alphabet (O becomes 0, I and L become 1). */
export function normaliseCode(raw: string): string {
  return raw.trim().toUpperCase().replace(/O/g, '0').replace(/[IL]/g, '1')
}

export const isCode = (code: string) => CODE_PATTERN.test(code)
export const CODE_ERROR = 'Enter the 6-character code shown on the participant\u2019s phone.'
