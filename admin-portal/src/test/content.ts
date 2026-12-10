import type { ContentImage, FaqEntry, Speaker, Sponsor, SponsorTier } from '../api/content'
import type { Reply } from './fetchMock'

// Shape source: docs/phase-4/4.2a-CONTENT-CP0-PLAN.md section 6.1. All values are obviously fake.
const STAMP = { created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' }

export const IMAGE_NAME = '0123456789abcdef0123456789abcdef.png'
export const IMAGE_URL = `/api/admin/content/images/${IMAGE_NAME}`

export const fakeImage = (over: Partial<ContentImage> = {}): ContentImage => ({
  name: IMAGE_NAME,
  url: IMAGE_URL,
  content_type: 'image/png',
  byte_size: 2048,
  width: 120,
  height: 80,
  uploaded_at: '2026-12-02T00:00:00Z',
  ...over,
})

export const fakeTier = (id = 1, name = 'Gold', over: Partial<SponsorTier> = {}): SponsorTier => ({ id, name, description: 'Top tier', display_order: id, sponsor_count: 0, version: 4, ...STAMP, ...over })

export const fakeSponsor = (over: Partial<Sponsor> = {}): Sponsor => ({
  id: 5,
  name: 'Acme Labs',
  tier: { id: 1, name: 'Gold' },
  website_url: 'https://acme.example/',
  display_order: 2,
  is_active: false,
  logo: null,
  version: 3,
  ...STAMP,
  ...over,
})

export const fakeSpeaker = (over: Partial<Speaker> = {}): Speaker => ({
  id: 7,
  kind: 'SPEAKER',
  name: 'Ada Example',
  title: 'Engineer',
  organisation: 'Example Org',
  biography: 'Writes code.',
  event: null,
  session_title: '',
  session_time: null,
  display_order: 1,
  is_active: false,
  photo: null,
  version: 6,
  ...STAMP,
  ...over,
})

export const fakeFaq = (over: Partial<FaqEntry> = {}): FaqEntry => ({
  id: 9,
  question: 'Where is the venue?',
  answer: 'On campus.',
  keywords: ['venue', 'map'],
  category: 'General',
  display_order: 1,
  is_published: false,
  version: 2,
  ...STAMP,
  ...over,
})

export const page = <T,>(items: T[]): Reply => ({ json: { ok: true, count: items.length, next: null, previous: null, results: items } })
export const one = (key: string, record: unknown, status = 200): Reply => ({ status, json: { ok: true, [key]: record } })
