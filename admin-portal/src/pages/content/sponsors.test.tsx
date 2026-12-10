import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
vi.mock('../dashboard/Cards', async () => (await import('../dashboard/cardsStub')).stubCards)
import type { Role } from '../../api/types'
import { installBlobSpies } from '../../test/blobs'
import { fakeImage, fakeSponsor, fakeTier, IMAGE_URL, one, page } from '../../test/content'
import { envelope, installFetch, setCsrfCookie } from '../../test/fetchMock'
import type { Handler, RecordedCall, Reply } from '../../test/fetchMock'
import { fakeAccount } from '../../test/fixtures'
import { renderApp } from '../../test/render'

const meAs = (role: Role): Handler => ({ json: { ok: true, account: fakeAccount({ role }) } })
const TIERS_ALL = 'GET /api/admin/sponsor-tiers?page_size=200'

async function open(path: string, routes: Record<string, Handler>, heading: string) {
  setCsrfCookie('tok')
  const fetch = installFetch({ 'GET /api/auth/me': meAs('ADMIN'), ...routes })
  const user = userEvent.setup()
  renderApp(path)
  await screen.findByRole('heading', { name: heading })
  return { ...fetch, user }
}
const writes = (calls: RecordedCall[]) => calls.filter((c) => c.method !== 'GET')

describe('access (CS-19: Admin only)', () => {
  const PATHS = ['/content', '/content/sponsor-tiers', '/content/sponsors', '/content/sponsors/5', '/content/sponsors/new', '/content/speakers', '/content/speakers/7', '/content/faq', '/content/faq/9']
  it.each(['EVENT_COORDINATOR', 'SIDEQUEST_MANAGER', 'COIN_MANAGER', 'VOLUNTEER', 'VENDOR'] as Role[])('%s sees "No access" on every Content page and no request is made', async (role) => {
    for (const path of PATHS) {
      const { calls } = installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp(path)
      expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
      expect(calls.filter((c) => c.path !== '/api/auth/me')).toEqual([])
      view.unmount()
    }
  })

  it('only the Admin sees the Content navigation item', async () => {
    for (const [role, shown] of [['ADMIN', true], ['EVENT_COORDINATOR', false]] as Array<[Role, boolean]>) {
      installFetch({ 'GET /api/auth/me': meAs(role) })
      const view = renderApp('/')
      const nav = await screen.findByRole('navigation', { name: 'Main' })
      expect(within(nav).queryByRole('link', { name: 'Content' }) !== null).toBe(shown)
      view.unmount()
    }
  })

  it('shows the server 403 without a retry', async () => {
    setCsrfCookie('tok')
    installFetch({ 'GET /api/auth/me': meAs('ADMIN'), 'GET /api/admin/sponsors?page=1&page_size=25': { status: 403, json: envelope('FORBIDDEN', 'Only an Admin may do this.') }, [TIERS_ALL]: page([]) })
    renderApp('/content/sponsors')
    expect(await screen.findByRole('alert')).toHaveTextContent('Only an Admin may do this.')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })
})

describe('Sponsor tiers', () => {
  const URL = 'GET /api/admin/sponsor-tiers?page=1&page_size=25'
  const rows = [fakeTier(1, 'Gold', { sponsor_count: 3 }), fakeTier(2, 'Silver')]

  it('lists tiers with the sponsor count and disables delete while sponsors remain, with the reason why', async () => {
    await open('/content/sponsor-tiers', { [URL]: page(rows) }, 'Sponsor tiers')
    const table = await screen.findByRole('table', { name: 'Sponsor tiers' })
    expect(within(table).getByText('Gold')).toBeInTheDocument()
    const gold = screen.getByRole('button', { name: 'Delete Gold' })
    expect(gold).toBeDisabled()
    expect(gold).toHaveAccessibleDescription('Move or delete its 3 sponsors first.')
    expect(screen.getByRole('button', { name: 'Delete Silver' })).toBeEnabled()
  })

  it('creates with the exact body: the reason is optional', async () => {
    let posted = false
    const { user, calls } = await open(
      '/content/sponsor-tiers',
      { [URL]: (): Reply => page(posted ? [...rows, fakeTier(3, 'Bronze')] : rows), 'POST /api/admin/sponsor-tiers': (): Reply => { posted = true; return one('tier', fakeTier(3, 'Bronze'), 201) } },
      'Sponsor tiers',
    )
    await user.click(await screen.findByRole('button', { name: 'Add sponsor tier' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'Bronze')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    expect(await screen.findByText('Added Bronze.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ name: 'Bronze', description: '', display_order: 0 })
    expect(within(await screen.findByRole('table')).getByText('Bronze')).toBeInTheDocument()
  })

  it('maps a duplicate-name error onto the name input', async () => {
    const { user } = await open('/content/sponsor-tiers', { [URL]: page(rows), 'POST /api/admin/sponsor-tiers': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { name: 'A tier with this name already exists.' }) } }, 'Sponsor tiers')
    await user.click(await screen.findByRole('button', { name: 'Add sponsor tier' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'gold')
    await user.click(within(dialog).getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Name')).toHaveAccessibleDescription(/already exists/))
    await waitFor(() => expect(within(dialog).getByLabelText('Name')).toHaveFocus())
  })

  it('edit sends only the changed field with the version and the optional reason', async () => {
    const { user, calls } = await open('/content/sponsor-tiers', { [URL]: page(rows), 'PATCH /api/admin/sponsor-tiers/2': one('tier', fakeTier(2, 'Platinum', { version: 5 })) }, 'Sponsor tiers')
    await user.click(await screen.findByRole('button', { name: 'Edit Silver' }))
    const dialog = await screen.findByRole('dialog')
    await user.clear(within(dialog).getByLabelText('Name'))
    await user.type(within(dialog).getByLabelText('Name'), 'Platinum')
    await user.type(within(dialog).getByLabelText('Reason'), 'rename')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved Platinum.')
    expect(writes(calls)[0]?.body).toEqual({ name: 'Platinum', version: 4, reason: 'rename' })
  })

  it('on 409 reloads the tier, keeps the typed edits and shows the conflict notice', async () => {
    let patches = 0
    const { user, calls } = await open(
      '/content/sponsor-tiers',
      {
        [URL]: page(rows),
        'GET /api/admin/sponsor-tiers/2': one('tier', fakeTier(2, 'Silver', { version: 9, description: 'Changed elsewhere' })),
        'PATCH /api/admin/sponsor-tiers/2': (): Reply => {
          patches += 1
          return patches === 1 ? { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) } : one('tier', fakeTier(2, 'Platinum', { version: 10 }))
        },
      },
      'Sponsor tiers',
    )
    await user.click(await screen.findByRole('button', { name: 'Edit Silver' }))
    const dialog = await screen.findByRole('dialog')
    await user.clear(within(dialog).getByLabelText('Name'))
    await user.type(within(dialog).getByLabelText('Name'), 'Platinum')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByText(/Changed by someone else/)).toHaveTextContent('Fields that differ: Description')
    expect(within(dialog).getByLabelText('Name')).toHaveValue('Platinum')
    expect(within(dialog).getByLabelText('Description')).toHaveValue('Changed elsewhere')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await screen.findByText('Saved Platinum.')
    expect(writes(calls).map((c) => c.body)).toEqual([{ name: 'Platinum', version: 4 }, { name: 'Platinum', version: 9 }])
  })

  it('a delete needs a reason, then sends {version, reason}', async () => {
    const { user, calls } = await open('/content/sponsor-tiers', { [URL]: page(rows), 'DELETE /api/admin/sponsor-tiers/2': { json: { ok: true } } }, 'Sponsor tiers')
    await user.click(await screen.findByRole('button', { name: 'Delete Silver' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(writes(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'unused')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('Deleted Silver.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ version: 4, reason: 'unused' })
  })
})

describe('Sponsor list', () => {
  it('filters by tier, active and search, in the documented parameter order', async () => {
    const base = 'GET /api/admin/sponsors?page=1&page_size=25'
    const { user, calls } = await open(
      '/content/sponsors',
      {
        [TIERS_ALL]: page([fakeTier(1, 'Gold'), fakeTier(2, 'Silver')]),
        [base]: page([fakeSponsor()]),
        'GET /api/admin/sponsors?tier=2&page=1&page_size=25': page([]),
        'GET /api/admin/sponsors?tier=2&active=true&page=1&page_size=25': page([]),
        'GET /api/admin/sponsors?tier=2&active=true&q=Acme&page=1&page_size=25': page([fakeSponsor()]),
      },
      'Sponsors',
    )
    expect(await screen.findByRole('link', { name: 'Edit Acme Labs' })).toHaveAttribute('href', '/content/sponsors/5')
    await screen.findByRole('option', { name: 'Silver' })
    await user.selectOptions(screen.getByLabelText('Tier'), '2')
    await screen.findByText('No sponsors match.')
    await user.selectOptions(screen.getByLabelText('Show'), 'true')
    await user.type(screen.getByLabelText('Search by name'), 'Acme')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByRole('link', { name: 'Edit Acme Labs' })).toBeInTheDocument()
    expect(calls.at(-1)?.path).toBe('/api/admin/sponsors?tier=2&active=true&q=Acme&page=1&page_size=25')
  })
})

describe('Sponsor editor', () => {
  const GET5 = 'GET /api/admin/sponsors/5'
  const tiers = { [TIERS_ALL]: page([fakeTier(1, 'Gold'), fakeTier(2, 'Silver')]) }
  let spies: ReturnType<typeof installBlobSpies>
  beforeEach(() => {
    spies = installBlobSpies()
  })
  afterEach(() => spies.restore())

  it('creates with the exact body, omitting an empty website and the reason, then opens the editor', async () => {
    const { user, calls } = await open(
      '/content/sponsors/new',
      { ...tiers, 'POST /api/admin/sponsors': one('sponsor', fakeSponsor(), 201), [GET5]: one('sponsor', fakeSponsor()) },
      'Add sponsor',
    )
    await screen.findByRole('option', { name: 'Silver' })
    expect(screen.getByText('Save the sponsor first to add a logo.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Name'), 'Acme Labs')
    await user.selectOptions(screen.getByLabelText('Tier'), '1')
    await user.click(screen.getByRole('button', { name: 'Add sponsor' }))
    expect(await screen.findByRole('heading', { name: 'Sponsor' })).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ name: 'Acme Labs', tier_id: 1, display_order: 0, is_active: false })
    expect(await screen.findByText('Added Acme Labs. You can now add a logo.')).toBeInTheDocument()
  })

  it('requires a name and a tier, and refuses a non-https website, with no request', async () => {
    const { user, calls } = await open('/content/sponsors/new', tiers, 'Add sponsor')
    await screen.findByRole('option', { name: 'Silver' })
    await user.type(screen.getByLabelText('Website'), 'http://acme.example')
    await user.click(screen.getByRole('button', { name: 'Add sponsor' }))
    expect(screen.getByLabelText('Name')).toHaveAccessibleDescription(/Enter a name\./)
    expect(screen.getByLabelText('Tier')).toHaveAccessibleDescription('Choose a tier.')
    expect(screen.getByLabelText('Website')).toHaveAccessibleDescription(/Enter an https:\/\/ address\./)
    expect(writes(calls)).toHaveLength(0)
  })

  it('maps server field errors onto name, tier and website and focuses the first', async () => {
    const errors = { name: 'Already exists.', tier_id: 'That tier no longer exists.', website_url: 'Use an https URL.' }
    const { user } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor()), 'PATCH /api/admin/sponsors/5': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', errors) } }, 'Sponsor')
    await user.type(await screen.findByLabelText('Name'), 'x')
    await user.click(screen.getByRole('button', { name: 'Save sponsor' }))
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveAccessibleDescription(/Already exists\./))
    expect(screen.getByLabelText('Tier')).toHaveAccessibleDescription('That tier no longer exists.')
    expect(screen.getByLabelText('Website')).toHaveAccessibleDescription(/Use an https URL\./)
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveFocus())
  })

  it('PATCH sends only the changed fields with the version, and "Change at least one field." without a change', async () => {
    const { user, calls } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor()), 'PATCH /api/admin/sponsors/5': one('sponsor', fakeSponsor({ is_active: true, website_url: null, version: 4 })) }, 'Sponsor')
    await screen.findByLabelText('Name')
    await user.click(screen.getByRole('button', { name: 'Save sponsor' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Change at least one field.')
    expect(writes(calls)).toHaveLength(0)
    await user.click(screen.getByLabelText(/Active/))
    await user.clear(screen.getByLabelText('Website'))
    await user.type(screen.getByLabelText('Reason'), 'go live')
    await user.click(screen.getByRole('button', { name: 'Save sponsor' }))
    expect(await screen.findByText('Saved. Now at version 4.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ website_url: null, is_active: true, version: 3, reason: 'go live' })
  })

  it('on 409 reloads, keeps the edits, names the fields that differ and uses the new version next', async () => {
    let gets = 0
    let patches = 0
    const { user, calls } = await open(
      '/content/sponsors/5',
      {
        ...tiers,
        [GET5]: (): Reply => {
          gets += 1
          return one('sponsor', gets === 1 ? fakeSponsor() : fakeSponsor({ website_url: 'https://other.example/', version: 9 }))
        },
        'PATCH /api/admin/sponsors/5': (): Reply => {
          patches += 1
          return patches === 1 ? { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) } : one('sponsor', fakeSponsor({ name: 'Acme Two', version: 10 }))
        },
      },
      'Sponsor',
    )
    await user.type(await screen.findByLabelText('Name'), ' Two')
    await user.click(screen.getByRole('button', { name: 'Save sponsor' }))
    const notice = await screen.findByText(/Changed by someone else/)
    expect(notice).toHaveTextContent('Fields that differ: Website')
    await waitFor(() => expect(notice).toHaveFocus())
    expect(screen.getByLabelText('Name')).toHaveValue('Acme Labs Two')
    expect(screen.getByLabelText('Website')).toHaveValue('https://other.example/')
    await user.click(screen.getByRole('button', { name: 'Save sponsor' }))
    await screen.findByText('Saved. Now at version 10.')
    expect(writes(calls).map((c) => c.body)).toEqual([{ name: 'Acme Labs Two', version: 3 }, { name: 'Acme Labs Two', version: 9 }])
  })

  it('shows the stored logo from the admin route through <img> with alt text from the name', async () => {
    await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor({ logo: fakeImage() })), [`GET ${IMAGE_URL}`]: { text: 'fake-bytes', headers: { 'Content-Type': 'image/png' } } }, 'Sponsor')
    const img = await screen.findByRole('img', { name: 'Acme Labs logo' })
    expect(img).toHaveAttribute('src', 'blob:fake-1')
    expect(spies.created[0]?.blob.type).toBe('image/png')
    expect(screen.getByText(/image\/png, 120 × 80 pixels/)).toBeInTheDocument()
  })

  it('does not preview a type outside the allowlist', async () => {
    await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor({ logo: fakeImage() })), [`GET ${IMAGE_URL}`]: { text: '<svg/>', headers: { 'Content-Type': 'image/svg+xml' } } }, 'Sponsor')
    expect(await screen.findByText('The logo could not be displayed.')).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(spies.create).not.toHaveBeenCalled()
  })

  it('uploads as multipart with the file, the version and the reason, and shows the stored image', async () => {
    const stored = fakeSponsor({ logo: fakeImage(), version: 4 })
    const { user, calls } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor()), 'PUT /api/admin/sponsors/5/logo': one('sponsor', stored), [`GET ${IMAGE_URL}`]: { text: 'fake-bytes', headers: { 'Content-Type': 'image/png' } } }, 'Sponsor')
    const input = await screen.findByLabelText('Upload logo')
    expect(input).toHaveAttribute('accept', 'image/png,image/jpeg')
    expect(input).toHaveAccessibleDescription(/PNG or JPEG, at most 1 MB and 4,096 × 4,096 pixels; SVG is not accepted; photo metadata is removed\./)
    const file = new File(['png-bytes'], 'logo.png', { type: 'image/png' })
    await user.upload(input, file)
    await user.type(screen.getByLabelText('Reason for the logo change'), 'new brand')
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    expect(await screen.findByRole('img', { name: 'Acme Labs logo' })).toBeInTheDocument()
    const put = writes(calls)[0]
    expect(put?.method).toBe('PUT')
    expect(put?.headers.get('X-CSRFToken')).toBe('tok')
    expect(put?.headers.has('Content-Type')).toBe(false) // the browser sets the multipart boundary
    const form = put?.body as FormData
    expect(form).toBeInstanceOf(FormData)
    expect([...form.keys()].sort()).toEqual(['logo', 'reason', 'version'])
    expect(form.get('version')).toBe('3')
    expect(form.get('reason')).toBe('new brand')
    expect((form.get('logo') as File).name).toBe('logo.png')
  })

  it('refuses a wrong file type or an oversize file on the client, with no request', async () => {
    const { calls } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor()) }, 'Sponsor')
    const input = await screen.findByLabelText('Upload logo')
    fireEvent.change(input, { target: { files: [new File(['<svg/>'], 'logo.svg', { type: 'image/svg+xml' })] } })
    expect(input).toHaveAccessibleDescription(/Choose a PNG or JPEG image\. SVG, GIF, WebP and PDF are not accepted\./)
    expect(input).toHaveAttribute('aria-invalid', 'true')
    const big = new File(['x'], 'big.png', { type: 'image/png' })
    Object.defineProperty(big, 'size', { value: 1_048_577 })
    fireEvent.change(input, { target: { files: [big] } })
    expect(input).toHaveAccessibleDescription(/The image is larger than 1 MB\./)
    const exact = new File(['x'], 'ok.jpg', { type: 'image/jpeg' })
    Object.defineProperty(exact, 'size', { value: 1_048_576 })
    fireEvent.change(input, { target: { files: [exact] } })
    expect(input).not.toHaveAttribute('aria-invalid')
    fireEvent.change(input, { target: { files: [new File(['x'], 'x.gif', { type: 'image/gif' })] } })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Upload' }))
    expect(screen.getByLabelText('Upload logo')).toHaveAccessibleDescription(/Choose a PNG or JPEG image/)
    expect(writes(calls)).toHaveLength(0)
  })

  it('maps the server\'s logo error onto the file input', async () => {
    const { user } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor()), 'PUT /api/admin/sponsors/5/logo': { status: 400, json: envelope('VALIDATION_FAILED', 'Invalid.', { logo: 'The image file is damaged or not supported.' }) } }, 'Sponsor')
    await user.upload(await screen.findByLabelText('Upload logo'), new File(['x'], 'logo.png', { type: 'image/png' }))
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    await waitFor(() => expect(screen.getByLabelText('Upload logo')).toHaveAccessibleDescription(/The image file is damaged or not supported\./))
  })

  it('removes the logo with {version} and the optional reason', async () => {
    const { user, calls } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor({ logo: fakeImage() })), [`GET ${IMAGE_URL}`]: { text: 'x', headers: { 'Content-Type': 'image/png' } }, 'DELETE /api/admin/sponsors/5/logo': one('sponsor', fakeSponsor({ version: 4 })) }, 'Sponsor')
    await user.click(await screen.findByRole('button', { name: 'Remove logo' }))
    expect(await screen.findByText('Logo removed.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ version: 3 })
    expect(screen.getByText('No logo yet.')).toBeInTheDocument()
  })

  it('a 409 on upload reloads the sponsor and keeps the typed edits', async () => {
    let gets = 0
    const { user } = await open(
      '/content/sponsors/5',
      {
        ...tiers,
        [GET5]: (): Reply => {
          gets += 1
          return one('sponsor', gets === 1 ? fakeSponsor() : fakeSponsor({ is_active: true, version: 8 }))
        },
        'PUT /api/admin/sponsors/5/logo': { status: 409, json: envelope('VALIDATION_FAILED', 'Stale.', { version: 'Changed elsewhere.' }) },
      },
      'Sponsor',
    )
    await user.type(await screen.findByLabelText('Name'), ' Two')
    await user.upload(screen.getByLabelText('Upload logo'), new File(['x'], 'logo.png', { type: 'image/png' }))
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    expect(await screen.findByText(/Changed by someone else/)).toHaveTextContent('Fields that differ: Active')
    expect(screen.getByLabelText('Name')).toHaveValue('Acme Labs Two')
  })

  it('a delete needs a reason, then sends {version, reason} and returns to the list', async () => {
    const { user, calls } = await open('/content/sponsors/5', { ...tiers, [GET5]: one('sponsor', fakeSponsor()), 'DELETE /api/admin/sponsors/5': { json: { ok: true } }, 'GET /api/admin/sponsors?page=1&page_size=25': page([]) }, 'Sponsor')
    await user.click(await screen.findByRole('button', { name: 'Delete sponsor' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(within(dialog).getByLabelText('Reason')).toHaveAccessibleDescription(/A reason is required\./)
    expect(writes(calls)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'withdrawn')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByRole('heading', { name: 'Sponsors' })).toBeInTheDocument()
    expect(await screen.findByText('Deleted Acme Labs.')).toBeInTheDocument()
    expect(writes(calls)[0]?.body).toEqual({ version: 3, reason: 'withdrawn' })
  })
})
