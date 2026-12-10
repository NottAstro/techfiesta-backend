import { listAccounts } from './accounts'
import { listExternal } from './approvals'
import { fetchOwnHistory, listAudit } from './audit'
import type { AuditRow, OwnAuditRow } from './audit'
import { listRequests } from './coins'
import { listFaq, listSpeakers, listSponsors } from './content'
import { EVENT_STATES, listEvents } from './events'
import type { EventState } from './events'
import { getFestivalConfig, getPublicFest } from './festival'

// Dashboard counts: every number is the `count` of a real list endpoint, asked with page_size=1 so little data moves.

export interface FestivalSummary {
  name: string | null
  edition: string | null
  start: string | null
  end: string | null
}

/** Admin: the admin config. Any other role: the public `GET /api/fest`, which publishes the name, edition and dates. */
export async function loadFestival(isAdmin: boolean): Promise<FestivalSummary> {
  if (isAdmin) {
    const { config } = await getFestivalConfig()
    return { name: config.festival_name, edition: config.edition, start: config.festival_start_date, end: config.festival_end_date }
  }
  const fest = await getPublicFest()
  const dates = fest.days.map((d) => d.date).sort()
  return {
    name: fest.name ?? null,
    edition: fest.edition ?? null,
    start: fest.start ?? dates[0] ?? null,
    end: fest.end ?? dates[dates.length - 1] ?? null,
  }
}

export interface EventsSummary {
  total: number
  byState: Array<{ state: EventState; count: number }>
}

export async function loadEvents(): Promise<EventsSummary> {
  const [total, ...states] = await Promise.all([
    listEvents({ page: 1, page_size: 1 }),
    ...EVENT_STATES.map((state) => listEvents({ state, page: 1, page_size: 1 })),
  ])
  return { total: total.count, byState: EVENT_STATES.map((state, i) => ({ state, count: states[i]?.count ?? 0 })) }
}

export interface ContentSummary {
  sponsors: number
  speakers: number
  faq: number
}

export async function loadContent(): Promise<ContentSummary> {
  const q = { page: 1, page_size: 1 }
  const [sponsors, speakers, faq] = await Promise.all([listSponsors(q), listSpeakers(q), listFaq(q)])
  return { sponsors: sponsors.count, speakers: speakers.count, faq: faq.count }
}

export interface PeopleSummary {
  /** Admin: every account minus the participants (the accounts list holds all roles). */
  staff: number | null
  participants: number | null
  /** Event Coordinator: the server narrows their accounts list to Volunteers (D-4), so it is counted as such. */
  volunteers: number | null
  awaitingApproval: number | null
}

/** `allAccounts` is true only for a role that sees every account (Admin); a Coordinator sees Volunteers only. */
export async function loadPeople(wantStaff: boolean, wantApprovals: boolean, allAccounts: boolean): Promise<PeopleSummary> {
  const [all, participants, approvals] = await Promise.all([
    wantStaff ? listAccounts({ page: 1, page_size: 1 }) : null,
    wantStaff && allAccounts ? listAccounts({ role: 'PARTICIPANT', page: 1, page_size: 1 }) : null,
    wantApprovals ? listExternal(1, 1) : null,
  ])
  return {
    staff: all === null || participants === null ? null : Math.max(0, all.count - participants.count),
    participants: participants?.count ?? null,
    volunteers: all !== null && !allAccounts ? all.count : null,
    awaitingApproval: approvals?.count ?? null,
  }
}

export interface CoinsSummary {
  adjustments: number
  reversals: number
}

export async function loadCoins(): Promise<CoinsSummary> {
  const [adjustments, reversals] = await Promise.all([
    listRequests('adjustments', 'PENDING_APPROVAL', 1, 1),
    listRequests('reversals', 'PENDING_APPROVAL', 1, 1),
  ])
  return { adjustments: adjustments.count, reversals: reversals.count }
}

export type ActivityRow = Pick<AuditRow | OwnAuditRow, 'audit_id' | 'created_at' | 'action' | 'module'>

/** Admin: the admin audit list. Every other role: their own history. The latest five. */
export async function loadActivity(fullAudit: boolean): Promise<ActivityRow[]> {
  const page = fullAudit ? await listAudit({}, 1, 5) : await fetchOwnHistory({ page: 1, page_size: 5 })
  return page.results.slice(0, 5)
}
