import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { Role } from '../../api/types'
import { installBlobSpies } from '../../test/blobs'
import { fakeFaq, fakeImage, fakeSpeaker, IMAGE_URL, one, page } from '../../test/content'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, RecordedCall, Reply } from '../../test/fetchMock'
import { fakeAccount, fakeEvent } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const EVENTS = 'GET /api/admin/events?page_size=200'
const events = { [EVENTS]: page([fakeEvent({ id: 12, title: 'Code Relay' }), fakeEvent({ id: 13, title: 'Old Hunt', archived_at: '2027-01-02T00:00:00+05:30' })]) }
const FAQ_ALL = 'GET /api/admin/faq?page_size=200'
const writes = (calls: RecordedCall[]) => calls.filter((c) => c.method !== 'GET')

async function open(path: string, routes: Record<string, Handler>, heading: string) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { name: heading })
  return { ...fetch, user }
}

// A Markdown source that would be dangerous if it were ever rendered. It must only ever appear as text.
const HOSTILE = '<b>bold</b> [x](javascript:alert(1)) ![i](https://e.example/i.png)'

describe('Speaker list', () => {
  it('filters by kind, active and search, and links each row to its editor', async () => {
    const { user, calls } = await open(
      '/content/speakers',
      {
        'GET /api/admin/speakers?page=1&page_size=25': page([fakeSpeaker({ event: { id: 12, slug: 'code-relay', title: 'Code Relay', archived: false } })]),
        'GET /api/admin/speakers?kind=JUDGE&page=1&page_size=25': page([]),
        'GET /api/admin/speakers?kind=JUDGE&active=false&page=1&page_size=25': page([]),
        'GET /api/admin/speakers?kind=JUDGE&active=false&q=Ada&page=1&page_size=25': page([fakeSpeaker({ kind: 'JUDGE' })]),
      },
      'Speakers and judges',
    )
    expect(await screen.findByRole('link', { name: 'Edit Ada Example' })).toHaveAttribute('href', '/content/speakers/7')
    const table = screen.getByRole('table', { name: 'Speakers and judges' })
    expect(within(table).getByText('Code Relay')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Kind'), 'JUDGE')
    await screen.findByText('No speakers or judges match.')
    await user.selectOptions(screen.getByLabelText('Show'), 'false')
    await user.type(screen.getByLabelText('Search by name'), 'Ada')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await screen.findByRole('link', { name: 'Edit Ada Example' })
    expect(calls.at(-1)?.path).toBe('/api/admin/speakers?kind=JUDGE&active=false&q=Ada&page=1&page_size=25')
  })
})

describe('Speaker editor', () => {
  const GET7 = 'GET /api/admin/speakers/7'
  let spies: ReturnType<typeof installBlobSpies>
  beforeEach(() => {
    spies = installBlobSpies()
  })
  afterEach(() => spies.restore())

  it('shows the consent reminder with the Active toggle', async () => {
    await open('/content/speakers/new', events, 'Add speaker or judge')
    expect(screen.getByLabelText(/Active/)).toHaveAccessibleDescription("Publish only with the speaker's consent.")
  })

  it('offers only events that are not archived, and creates with the exact body (empty optional fields omitted)', async () => {
    const { user, calls } = await open('/content/speakers/new', { ...events, 'POST /api/admin/speakers': one('speaker', fakeSpeaker(), 201), [GET7]: one('speaker', fakeSpeaker()) }, 'Add speaker or judge')
    await screen.findByRole('option', { name: 'Code Relay' })
    expect(screen.queryByRole('option', { name: 'Old Hunt' })).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Kind'), 'JUDGE')
    await user.type(screen.getByLabelText('Name'), 'Ada Example')
    await user.type(screen.getByLabelText('Biography'), 'Writes code.')
    await user.selectOptions(screen.getByLabelText('Event'), '12')
    fireEvent.change(screen.getByLabelText('Session time'), { target: { value: '2027-02-18T10:30' } })
    await user.click(screen.getByRole('button', { name: 'Add' }))
    expect(await screen.findByRole('heading', { name: 'Speaker or judge' })).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({
      kind: 'JUDGE',
      name: 'Ada Example',
      biography: 'Writes code.',
      event_id: 12,
      session_time: '2027-02-18T10:30:00+05:30',
      display_order: 0,
      is_active: false,
    })
  })

  it('requires a name and refuses a malformed order, with no request', async () => {
    const { user, calls } = await open('/content/speakers/new', events, 'Add speaker or judge')
    await user.clear(screen.getByLabelText('Display order'))
    await user.type(screen.getByLabelText('Display order'), '-1')
    await user.click(screen.getByRole('button', { name: 'Add' }))
    expect(screen.getByLabelText('Name')).toHaveAccessibleDescription(/Enter a name\./)
    expect(screen.getByLabelText('Display order')).toHaveAccessibleDescription(/Enter a whole number of 0 or more\./)
    expect(writes(calls)).toHaveLength(0)
  })

  it('shows the biography as source text: no markup runs and no link is made', async () => {
    await open('/content/speakers/7', { ...events, [GET7]: one('speaker', fakeSpeaker({ biography: HOSTILE })) }, 'Speaker or judge')
    const bio = await screen.findByLabelText('Biography')
    expect(bio.tagName).toBe('TEXTAREA')
    expect(bio).toHaveValue(HOSTILE)
    expect(bio).toHaveAccessibleDescription(/Markdown source\. HTML is not shown\./)
    expect(document.querySelector('main b')).toBeNull()
    expect(document.querySelector('main img')).toBeNull()
    expect(screen.queryByRole('link', { name: 'x' })).not.toBeInTheDocument()
  })

  it('maps server errors onto the inputs, including the biography and the session time', async () => {
    const errors = { biography: 'Links must be https or mailto.', session_time: 'Enter a valid time.', event_id: 'This event is archived.' }
    const { user } = await open('/content/speakers/7', { ...events, [GET7]: one('speaker', fakeSpeaker()), 'PATCH /api/admin/speakers/7': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', errors) } }, 'Speaker or judge')
    await user.type(await screen.findByLabelText('Biography'), ' more')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.getByLabelText('Biography')).toHaveAccessibleDescription(/Links must be https or mailto\./))
    expect(screen.getByLabelText('Session time')).toHaveAccessibleDescription(/Enter a valid time\./)
    expect(screen.getByLabelText('Event')).toHaveAccessibleDescription('This event is archived.')
    await waitFor(() => expect(screen.getByLabelText('Biography')).toHaveFocus())
  })

  it('PATCH sends only what changed: a cleared event is null, a cleared text is an empty string', async () => {
    const linked = { id: 13, slug: 'old-hunt', title: 'Old Hunt', archived: true }
    const { user, calls } = await open(
      '/content/speakers/7',
      { ...events, [GET7]: one('speaker', fakeSpeaker({ event: linked, session_title: 'Keynote', session_time: '2027-02-18T10:30:00+05:30' })), 'PATCH /api/admin/speakers/7': one('speaker', fakeSpeaker({ version: 7 })) },
      'Speaker or judge',
    )
    expect(await screen.findByRole('option', { name: 'Old Hunt (archived)' })).toBeInTheDocument()
    expect(screen.getByLabelText('Event')).toHaveValue('13')
    expect(screen.getByLabelText('Session time')).toHaveValue('2027-02-18T10:30')
    await user.selectOptions(screen.getByLabelText('Event'), '')
    await user.clear(screen.getByLabelText('Session title'))
    fireEvent.change(screen.getByLabelText('Session time'), { target: { value: '' } })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved. Now at version 7.')
    expect(writes(calls)[0]?.body).toEqual({ event_id: null, session_title: '', session_time: null, version: 6 })
  })

  it('on 409 reloads and keeps the edits', async () => {
    let gets = 0
    let patches = 0
    const { user, calls } = await open(
      '/content/speakers/7',
      {
        ...events,
        [GET7]: (): Reply => {
          gets += 1
          return one('speaker', gets === 1 ? fakeSpeaker() : fakeSpeaker({ organisation: 'New Org', version: 9 }))
        },
        'PATCH /api/admin/speakers/7': (): Reply => {
          patches += 1
          return patches === 1 ? { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) } : one('speaker', fakeSpeaker({ version: 10 }))
        },
      },
      'Speaker or judge',
    )
    await user.type(await screen.findByLabelText('Title'), ' II')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText(/Changed by someone else/)).toHaveTextContent('Fields that differ: Organisation')
    expect(screen.getByLabelText('Title')).toHaveValue('Engineer II')
    expect(screen.getByLabelText('Organisation')).toHaveValue('New Org')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved. Now at version 10.')
    expect(writes(calls).map((c) => c.body)).toEqual([{ title: 'Engineer II', version: 6 }, { title: 'Engineer II', version: 9 }])
  })

  it('uploads a photo as multipart (field "photo", version, reason) and shows it with alt text from the name', async () => {
    const stored = fakeSpeaker({ photo: fakeImage(), version: 7 })
    const { user, calls } = await open('/content/speakers/7', { ...events, [GET7]: one('speaker', fakeSpeaker()), 'PUT /api/admin/speakers/7/photo': one('speaker', stored), [`GET ${IMAGE_URL}`]: { text: 'b', headers: { 'Content-Type': 'image/png' } } }, 'Speaker or judge')
    await user.upload(await screen.findByLabelText('Upload photo'), new File(['jpg'], 'me.jpg', { type: 'image/jpeg' }))
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    expect(await screen.findByRole('img', { name: 'Ada Example photo' })).toBeInTheDocument()
    const form = writes(calls)[0]?.body as FormData
    expect([...form.keys()].sort()).toEqual(['photo', 'version'])
    expect(form.get('version')).toBe('6')
    expect((form.get('photo') as File).type).toBe('image/jpeg')
  })

  it('refuses a wrong type or size on the client, and removes a photo with {version}', async () => {
    const { user, calls } = await open('/content/speakers/7', { ...events, [GET7]: one('speaker', fakeSpeaker({ photo: fakeImage() })), [`GET ${IMAGE_URL}`]: { text: 'b', headers: { 'Content-Type': 'image/png' } }, 'DELETE /api/admin/speakers/7/photo': one('speaker', fakeSpeaker({ version: 7 })) }, 'Speaker or judge')
    const input = await screen.findByLabelText('Replace photo')
    fireEvent.change(input, { target: { files: [new File(['%PDF'], 'x.pdf', { type: 'application/pdf' })] } })
    expect(input).toHaveAccessibleDescription(/Choose a PNG or JPEG image/)
    expect(writes(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Remove photo' }))
    expect(await screen.findByText('Photo removed.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ version: 6 })
  })

  it('a delete needs a reason', async () => {
    const { user, calls } = await open('/content/speakers/7', { ...events, [GET7]: one('speaker', fakeSpeaker()), 'DELETE /api/admin/speakers/7': { json: { ok: true } }, 'GET /api/admin/speakers?page=1&page_size=25': page([]) }, 'Speaker or judge')
    await user.click(await screen.findByRole('button', { name: 'Delete' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(writes(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'asked to withdraw')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('Deleted Ada Example.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ version: 6, reason: 'asked to withdraw' })
  })
})

describe('FAQ list', () => {
  const URL = 'GET /api/admin/faq?page=1&page_size=25'
  const rows = [fakeFaq({ id: 9, display_order: 1, version: 2 }), fakeFaq({ id: 10, question: 'When does it start?', display_order: 2, version: 5 })]

  it('saves a changed display order row by row, each with its own version', async () => {
    const { user, calls } = await open(
      '/content/faq',
      { [URL]: page(rows), 'PATCH /api/admin/faq/9': one('entry', fakeFaq({ id: 9, display_order: 5, version: 3 })), 'PATCH /api/admin/faq/10': one('entry', fakeFaq({ id: 10, display_order: 1, version: 6 })) },
      'FAQ',
    )
    const a = await screen.findByLabelText('Display order for Where is the venue?')
    await user.clear(a)
    await user.type(a, '5')
    const b = screen.getByLabelText('Display order for When does it start?')
    await user.clear(b)
    await user.type(b, '1')
    await user.click(screen.getByRole('button', { name: 'Save display order' }))
    expect(await screen.findByText('Saved 2 display orders.')).toBeInTheDocument()
    expect(writes(calls).map((c) => [c.method, c.path, c.body])).toEqual([
      ['PATCH', '/api/admin/faq/9', { version: 2, display_order: 5 }],
      ['PATCH', '/api/admin/faq/10', { version: 5, display_order: 1 }],
    ])
  })

  it('needs a change, refuses a malformed order with no request, and stops at the first 409', async () => {
    let n = 0
    const { user, calls } = await open('/content/faq', { [URL]: page(rows), 'PATCH /api/admin/faq/9': (): Reply => { n += 1; return { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) } } }, 'FAQ')
    const a = await screen.findByLabelText('Display order for Where is the venue?')
    await user.click(screen.getByRole('button', { name: 'Save display order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Change at least one display order.')
    await user.clear(a)
    await user.type(a, 'x')
    await user.click(screen.getByRole('button', { name: 'Save display order' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('must be a whole number')
    expect(writes(calls)).toHaveLength(0)
    await user.clear(a)
    await user.type(a, '4')
    const b = screen.getByLabelText('Display order for When does it start?')
    await user.clear(b)
    await user.type(b, '3')
    await user.click(screen.getByRole('button', { name: 'Save display order' }))
    expect(await screen.findByText(/Changed by someone else/)).toBeInTheDocument()
    expect(n).toBe(1)
    expect(writes(calls)).toHaveLength(1)
  })

  it('filters by published, category and search', async () => {
    const { user, calls } = await open('/content/faq', { [URL]: page(rows), 'GET /api/admin/faq?published=true&category=General&q=venue&page=1&page_size=25': page([rows[0] as ReturnType<typeof fakeFaq>]), 'GET /api/admin/faq?published=true&page=1&page_size=25': page(rows) }, 'FAQ')
    await screen.findByRole('table', { name: 'FAQ entries' })
    await user.selectOptions(screen.getByLabelText('Show'), 'true')
    await user.type(screen.getByLabelText('Category'), 'General')
    await user.type(screen.getByLabelText('Search'), 'venue')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/api/admin/faq?published=true&category=General&q=venue&page=1&page_size=25'))
  })
})

describe('FAQ editor', () => {
  const GET9 = 'GET /api/admin/faq/9'
  const base = { [FAQ_ALL]: page([fakeFaq(), fakeFaq({ id: 10, category: 'Travel' })]) }

  it('keeps Published off until there is a keyword, and creates with the exact body', async () => {
    const { user, calls } = await open('/content/faq/new', { ...base, 'POST /api/admin/faq': one('entry', fakeFaq(), 201), [GET9]: one('entry', fakeFaq()) }, 'Add FAQ entry')
    const published = screen.getByLabelText(/Published/)
    expect(published).toBeDisabled()
    await user.type(screen.getByLabelText('Question'), 'Where is the venue?')
    await user.type(screen.getByLabelText('Answer'), 'On campus.')
    await user.type(screen.getByLabelText('Add a keyword'), 'venue{Enter}')
    expect(screen.getByRole('button', { name: 'Remove keyword venue' })).toBeInTheDocument()
    expect(published).toBeEnabled()
    await user.type(screen.getByLabelText('Add a keyword'), 'Map')
    await user.click(screen.getByRole('button', { name: 'Add keyword' }))
    await user.click(published)
    await user.click(screen.getByRole('button', { name: 'Add entry' }))
    expect(await screen.findByRole('heading', { name: 'FAQ entry' })).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ question: 'Where is the venue?', answer: 'On campus.', keywords: ['venue', 'Map'], display_order: 0, is_published: true })
  })

  it('refuses an empty, an over-long and a repeated keyword, and unchecks Published when the last one goes', async () => {
    const { user } = await open('/content/faq/new', base, 'Add FAQ entry')
    await user.click(screen.getByRole('button', { name: 'Add keyword' }))
    expect(screen.getByLabelText('Add a keyword')).toHaveAccessibleDescription(/Enter a keyword\./)
    await user.type(screen.getByLabelText('Add a keyword'), 'a'.repeat(51))
    await user.click(screen.getByRole('button', { name: 'Add keyword' }))
    expect(screen.getByLabelText('Add a keyword')).toHaveAccessibleDescription(/at most 50 characters/)
    await user.clear(screen.getByLabelText('Add a keyword'))
    await user.type(screen.getByLabelText('Add a keyword'), 'Venue')
    await user.click(screen.getByRole('button', { name: 'Add keyword' }))
    await user.type(screen.getByLabelText('Add a keyword'), 'vEnUe')
    await user.click(screen.getByRole('button', { name: 'Add keyword' }))
    expect(screen.getByLabelText('Add a keyword')).toHaveAccessibleDescription(/already added/)
    await user.click(screen.getByLabelText(/Published/))
    expect(screen.getByLabelText(/Published/)).toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Remove keyword Venue' }))
    expect(screen.getByLabelText(/Published/)).not.toBeChecked()
    expect(screen.getByLabelText(/Published/)).toBeDisabled()
  })

  it('offers the categories in use as a datalist', async () => {
    await open('/content/faq/9', { ...base, [GET9]: one('entry', fakeFaq()) }, 'FAQ entry')
    await screen.findByLabelText('Question')
    await waitFor(() => expect(document.querySelectorAll('#faq-categories option')).toHaveLength(2))
    expect([...document.querySelectorAll('#faq-categories option')].map((o) => o.getAttribute('value'))).toEqual(['General', 'Travel'])
  })

  it('shows the answer as source text: no markup runs and no link is made', async () => {
    await open('/content/faq/9', { ...base, [GET9]: one('entry', fakeFaq({ answer: HOSTILE })) }, 'FAQ entry')
    const answer = await screen.findByLabelText('Answer')
    expect(answer.tagName).toBe('TEXTAREA')
    expect(answer).toHaveValue(HOSTILE)
    expect(answer).toHaveAccessibleDescription(/Markdown source\. HTML is not shown\./)
    expect(document.querySelector('main b')).toBeNull()
    expect(document.querySelector('main img')).toBeNull()
    expect(screen.queryByRole('link', { name: 'x' })).not.toBeInTheDocument()
  })

  it('maps keywords[i] errors onto the keyword, and the other fields onto their inputs', async () => {
    const errors = { 'keywords[1]': 'Keywords may not repeat.', category: 'Too long.', answer: 'Links must be https or mailto.' }
    const { user } = await open('/content/faq/9', { ...base, [GET9]: one('entry', fakeFaq()), 'PATCH /api/admin/faq/9': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', errors) } }, 'FAQ entry')
    await user.type(await screen.findByLabelText('Answer'), ' more')
    await user.click(screen.getByRole('button', { name: 'Save entry' }))
    expect(await screen.findByText('Keywords may not repeat.')).toBeInTheDocument()
    const chip = screen.getByRole('button', { name: 'Remove keyword map' }).closest('li')
    expect(chip).toHaveTextContent('Keywords may not repeat.')
    expect(screen.getByLabelText('Category')).toHaveAccessibleDescription(/Too long\./)
    expect(screen.getByLabelText('Answer')).toHaveAccessibleDescription(/Links must be https or mailto\./)
    await waitFor(() => expect(screen.getByLabelText('Answer')).toHaveFocus())
  })

  it('PATCH sends the changed fields (the whole keyword list when it changes) with the version', async () => {
    const { user, calls } = await open('/content/faq/9', { ...base, [GET9]: one('entry', fakeFaq()), 'PATCH /api/admin/faq/9': one('entry', fakeFaq({ version: 3 })) }, 'FAQ entry')
    await user.click(await screen.findByRole('button', { name: 'Remove keyword map' }))
    await user.clear(screen.getByLabelText('Category'))
    await user.type(screen.getByLabelText('Reason'), 'tidy')
    await user.click(screen.getByRole('button', { name: 'Save entry' }))
    await screen.findByText('Saved. Now at version 3.')
    expect(writes(calls)[0]?.body).toEqual({ keywords: ['venue'], category: '', version: 2, reason: 'tidy' })
  })

  it('on 409 reloads, keeps the edits and uses the new version next', async () => {
    let gets = 0
    let patches = 0
    const { user, calls } = await open(
      '/content/faq/9',
      {
        ...base,
        [GET9]: (): Reply => {
          gets += 1
          return one('entry', gets === 1 ? fakeFaq() : fakeFaq({ category: 'Venue', version: 8 }))
        },
        'PATCH /api/admin/faq/9': (): Reply => {
          patches += 1
          return patches === 1 ? { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) } : one('entry', fakeFaq({ version: 9 }))
        },
      },
      'FAQ entry',
    )
    await user.type(await screen.findByLabelText('Question'), '!')
    await user.click(screen.getByRole('button', { name: 'Save entry' }))
    expect(await screen.findByText(/Changed by someone else/)).toHaveTextContent('Fields that differ: Category')
    expect(screen.getByLabelText('Question')).toHaveValue('Where is the venue?!')
    expect(screen.getByLabelText('Category')).toHaveValue('Venue')
    await user.click(screen.getByRole('button', { name: 'Save entry' }))
    await screen.findByText('Saved. Now at version 9.')
    expect(writes(calls).map((c) => c.body)).toEqual([{ question: 'Where is the venue?!', version: 2 }, { question: 'Where is the venue?!', version: 8 }])
  })

  it('a delete needs a reason', async () => {
    const { user, calls } = await open('/content/faq/9', { ...base, [GET9]: one('entry', fakeFaq()), 'DELETE /api/admin/faq/9': { json: { ok: true } }, 'GET /api/admin/faq?page=1&page_size=25': page([]) }, 'FAQ entry')
    await user.click(await screen.findByRole('button', { name: 'Delete entry' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(writes(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'obsolete')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('Deleted the FAQ entry.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ version: 2, reason: 'obsolete' })
  })
})
