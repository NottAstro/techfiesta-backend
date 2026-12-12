import type { RowOutcome } from '../../../api/sidequest'

// Slice 4.8b portal: text shared by the result screens. The wording of each check is the backend's own
// (backend/apps/sidequest/routing.py MESSAGES); this only labels the outcome and the failed check.

/** The exact SRS sentence of FR-SQ-34, shown with every report (a text-constant test pins it to the backend). */
export const LIMITATION_NOTICE =
  'Because results are produced by external software and arrive as a file, the platform cannot cryptographically verify that the file was not altered between the external platform and upload.'

export const OUTCOME_LABEL: Record<RowOutcome, string> = {
  APPLIED: 'Applied',
  REVIEW_REQUIRED: 'Needs review',
  REJECTED_ROW: 'Row rejected',
  UNMATCHED: 'Unmatched',
  DUPLICATE: 'Duplicate',
}

const CHECKS: Record<string, string> = {
  IDENTITY_MISMATCH: 'Identity differs',
  SESSION_MISMATCH: 'Event differs',
  DATE_MISMATCH: 'Day differs',
  ATTEMPT_NUMBER_MISMATCH: 'Attempt number differs',
  TIER_MISMATCH: 'Tier differs',
  LIMIT_EXCEEDED: 'Over an attempt limit',
  TERMINAL_MISMATCH: 'Terminal differs',
  LATE_UPLOAD: 'Late upload',
  RETROSPECTIVE: 'Retrospective attempt',
  MANUAL_BIND: 'Bound by hand',
  FLAGGED_ATTEMPT: 'Attempt is flagged',
  NO_MATCH: 'No matching attempt',
  AMBIGUOUS_HANDLE: 'More than one attempt has this handle',
  IDENTITY_NOT_FOUND: 'An identifier names no participant',
  ROW_INCOMPLETE: 'A required value is missing',
  ROW_IMPLAUSIBLE: 'A value is not plausible',
  ROW_CONTROL_CHARACTERS: 'A value has control characters',
  ATTEMPT_HAS_RESULT: 'The attempt already has a result',
}

/** A failed check as a short phrase; a threshold code names the field. */
export function checkLabel(code: string): string {
  if (code === '') return ''
  const [head, field] = code.split(':', 2)
  if (head === 'THRESHOLD_NOT_MET') return `Below the tier threshold (${field ?? ''})`
  if (head === 'THRESHOLD_UNCHECKABLE') return `Threshold cannot be judged (${field ?? ''})`
  return CHECKS[head ?? ''] ?? 'See the message'
}
