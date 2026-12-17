import type { AccommodationSettings, ApplicationDetail, ApplicationPerson, ApplicationRow, GenderOption } from '../../api/accommodation'

// Test builders only; used by the accommodation tests.

export const fakeSettings = (over: Partial<AccommodationSettings> = {}): AccommodationSettings => ({
  intake_mode: 'CLOSED',
  privacy_approval_ref: 'MEMO-2027-14',
  welfare_retention_days: 180,
  first_night: '2027-02-05',
  last_night: '2027-02-08',
  opens_at: null,
  closes_at: null,
  nmims_eligible: false,
  eligible_campus_ids: [2],
  campuses: [{ id: 1, name: 'Host campus', is_active: true }, { id: 2, name: 'Other campus', is_active: true }],
  capacity_summary: { capacity: 100, booked: 10, held: 2, free: 88 },
  instructions: 'Bring your ID.',
  review_required: false,
  version: 3,
  places_held: 12,
  active_gender_options: 2,
  booking_blockers: [],
  requests_blockers: [],
  ...over,
})

export const fakeOption = (code: string, label: string, over: Partial<GenderOption> = {}): GenderOption => ({
  code,
  label,
  display_order: 0,
  active: true,
  version: 1,
  capacity: 50,
  held: 6,
  free: 44,
  ...over,
})

export const fakeRow = (ref: string, over: Partial<ApplicationRow> = {}): ApplicationRow => ({
  ref,
  state: 'PAID',
  applicant: { id: 7, full_name: 'Asha Rao', unique_user_id: 'TF26-ASHA-0001' },
  occupant_count: 2,
  total_paise: 300000,
  arrival_date: '2027-02-05',
  departure_date: '2027-02-08',
  created_at: '2027-01-20T10:00:00+05:30',
  paid_at: '2027-01-20T10:05:00+05:30',
  confirmed_at: null,
  hold_expires_at: null,
  ...over,
})

export const fakePerson = (over: Partial<ApplicationPerson> = {}): ApplicationPerson => ({
  account_id: 7,
  full_name: 'Asha Rao',
  unique_user_id: 'TF26-ASHA-0001',
  sap_id: null,
  participant_type: 'EXTERNAL',
  college: 'Example College',
  mobile: '9000000001',
  email: 'asha@example.invalid',
  is_applicant: true,
  identity_kind: 'SELF',
  recorded_gender_source: 'SELF',
  id_document: { available: true },
  ...over,
})

export const fakeDetail = (ref: string, over: Partial<ApplicationDetail> = {}): ApplicationDetail => ({
  ...fakeRow(ref),
  gender: { code: 'TEST_G1', label: 'Test group one' },
  people: [
    fakePerson(),
    fakePerson({
      account_id: 8,
      full_name: 'Bela Nair',
      unique_user_id: null,
      sap_id: '70012345678',
      participant_type: 'NMIMS_STUDENT',
      college: 'Example Campus',
      is_applicant: false,
      identity_kind: 'SAP',
      recorded_gender_source: 'DECLARED',
      mobile: null,
      email: null,
    }),
  ].map((p) => (p.account_id === 8 ? { ...p, id_document: undefined } : p)),
  charge_per_person_paise: 150000,
  nights: 3,
  covered: { first_night: '2027-02-05', last_night: '2027-02-08' },
  settings_version: 3,
  consent: { notice_version: 1, consented_at: '2027-01-20T10:00:00+05:30' },
  payments: [{ ref: 'PY-AAAA1111', state: 'SUCCESS', amount_paise: 300000, terminal_reason: null, applied_outcome: 'APPLIED', created_at: '2027-01-20T10:01:00+05:30' }],
  confirmed_by: null,
  rejection: null,
  review_required: true,
  ...over,
})
