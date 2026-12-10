import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError } from '../../api/errors'
import { presentError } from '../../api/messages'
import { createFaqEntry, deleteFaqEntry, getFaqEntry, listFaq, patchFaqEntry } from '../../api/content'
import type { FaqEntry } from '../../api/content'
import { DataTable } from '../../components/DataTable'
import { Field, SelectField } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { Pagination } from '../../components/Pagination'
import { Empty } from '../../components/states/States'
import { Toast } from '../../components/Toast'
import { ContentPageShell, DeleteDialog, EditorFooter, ListStates, MARKDOWN_NOTE, RecordLoader, useNavNotice, useRecordEditor, useRemoteList, WHOLE } from './contentShared'

// Slice 4.2a plan section 13: FAQ. The answer is Markdown source shown in a textarea and never rendered. Keywords are
// chips; a published entry needs at least one (CS-15). The list saves a changed display order row by row.

const PAGE_SIZE = 25
const MAX_KEYWORDS = 30
const MAX_KEYWORD_LENGTH = 50
const LABELS: Record<string, string> = { question: 'Question', answer: 'Answer', keywords: 'Keywords', category: 'Category', display_order: 'Display order', is_published: 'Published' }
const INPUTS = [...Object.keys(LABELS), ...Array.from({ length: MAX_KEYWORDS }, (_, i) => `keywords[${i}]`)]

export function FaqList() {
  return (
    <ContentPageShell title="FAQ">
      <Listing />
    </ContentPageShell>
  )
}

function Listing() {
  const [page, setPage] = useState(1)
  const [published, setPublished] = useState<'' | 'true' | 'false'>('')
  const [category, setCategory] = useState('')
  const [appliedCategory, setAppliedCategory] = useState('')
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const [orders, setOrders] = useState<Record<number, string>>({})
  const [orderError, setOrderError] = useState<string | null>(null)
  const [savingOrder, setSavingOrder] = useState(false)
  const [toast, setToast] = useState('')
  const navNotice = useNavNotice()
  const list = useRemoteList(() => listFaq({ published, category: appliedCategory, q: appliedQ, page, page_size: PAGE_SIZE }), [published, appliedCategory, appliedQ, page], page, setPage)

  function notify(text: string) {
    setToast('')
    window.setTimeout(() => setToast(text), 50)
  }

  function onSearch(event: FormEvent) {
    event.preventDefault()
    setPage(1)
    setAppliedQ(q.trim())
    setAppliedCategory(category.trim())
  }

  /** Save every changed order, one request per row, each with that row's own version. The first failure stops. */
  async function saveOrders(rows: FaqEntry[]) {
    setOrderError(null)
    const changed = rows.filter((r) => orders[r.id] !== undefined && orders[r.id] !== String(r.display_order))
    for (const row of changed) {
      if (!WHOLE.test((orders[row.id] ?? '').trim())) return setOrderError(`Display order for "${row.question}" must be a whole number of 0 or more.`)
    }
    if (changed.length === 0) return setOrderError('Change at least one display order.')
    setSavingOrder(true)
    let saved = 0
    try {
      for (const row of changed) {
        await patchFaqEntry(row.id, { version: row.version, display_order: Number((orders[row.id] ?? '').trim()) })
        saved += 1
      }
      setOrders({})
      notify(`Saved ${saved} display ${saved === 1 ? 'order' : 'orders'}.`)
    } catch (error) {
      if (saved > 0) notify(`Saved ${saved} of ${changed.length} display orders.`)
      if (error instanceof ApiError) {
        const shown = presentError(error)
        setOrderError(error.status === 409 ? 'Changed by someone else. The list was reloaded; check the orders and save again.' : shown.action === 'no-access' || error.code === 'VALIDATION_FAILED' ? Object.values(error.errors).join(' ') || error.message : shown.message)
      } else setOrderError('Something went wrong. Try again.')
      // Rows saved so far no longer differ; the rest stay as typed.
    } finally {
      setSavingOrder(false)
      list.reload()
    }
  }

  return (
    <>
      <p>
        <Link to="/content/faq/new" className="tap-link">
          Add FAQ entry
        </Link>
      </p>
      <SelectField
        id="faq-filter-published"
        label="Show"
        value={published}
        onChange={(v) => {
          setPage(1)
          setPublished(v as '' | 'true' | 'false')
        }}
        options={[
          { value: '', label: 'All' },
          { value: 'true', label: 'Published only' },
          { value: 'false', label: 'Drafts only' },
        ]}
      />
      <form onSubmit={onSearch} role="search" aria-label="Search the FAQ">
        <Field id="faq-filter-category" label="Category" value={category} onChange={setCategory} autoComplete="off" />
        <Field id="faq-search" label="Search" value={q} onChange={setQ} autoComplete="off" />
        <p>
          <button type="submit">Search</button>
        </p>
      </form>
      <ListStates list={list}>
        {(rows, count) => (
          <>
            {rows.length === 0 ? (
              <Empty>No FAQ entries match.</Empty>
            ) : (
              <>
                <DataTable
                  caption="FAQ entries"
                  rows={rows}
                  rowKey={(r) => r.id}
                  busy={list.pending}
                  columns={[
                    {
                      header: 'Question',
                      cell: (r) => (
                        <Link to={`/content/faq/${r.id}`} aria-label={`Edit ${r.question}`}>
                          {r.question}
                        </Link>
                      ),
                    },
                    { header: 'Category', cell: (r) => r.category || '—' },
                    { header: 'Published', cell: (r) => (r.is_published ? 'Yes' : 'No') },
                    {
                      header: 'Order',
                      cell: (r) => (
                        <input
                          id={`faq-order-${r.id}`}
                          aria-label={`Display order for ${r.question}`}
                          inputMode="numeric"
                          autoComplete="off"
                          value={orders[r.id] ?? String(r.display_order)}
                          onChange={(e) => setOrders((o) => ({ ...o, [r.id]: e.target.value }))}
                        />
                      ),
                    },
                  ]}
                />
                <FormError message={orderError} />
                <p>
                  <button type="button" disabled={savingOrder} onClick={() => void saveOrders(rows)}>
                    Save display order
                  </button>
                </p>
              </>
            )}
            <Pagination page={page} pageSize={PAGE_SIZE} count={count} busy={list.pending} onPage={setPage} />
          </>
        )}
      </ListStates>
      <Toast message={toast || navNotice} />
    </>
  )
}

export function FaqEditor() {
  const { id } = useParams()
  return (
    <ContentPageShell title={id === 'new' ? 'Add FAQ entry' : 'FAQ entry'}>
      <RecordLoader key={id} idParam={id} noun="FAQ entry" backTo="/content/faq" backLabel="Back to the FAQ" get={getFaqEntry}>
        {(record) => <FaqForm key={record?.id ?? 'new'} initial={record} />}
      </RecordLoader>
    </ContentPageShell>
  )
}

interface FaqValues extends Record<string, string | boolean | string[]> {
  question: string
  answer: string
  keywords: string[]
  category: string
  display_order: string
  is_published: boolean
}

const toForm = (e: FaqEntry | null): FaqValues => ({
  question: e?.question ?? '',
  answer: e?.answer ?? '',
  keywords: e?.keywords ?? [],
  category: e?.category ?? '',
  display_order: String(e?.display_order ?? 0),
  is_published: e?.is_published ?? false,
})

/** The categories already in use, for the datalist. A failure only leaves the list empty. */
function useCategories(): string[] {
  const [categories, setCategories] = useState<string[]>([])
  useEffect(() => {
    let cancelled = false
    listFaq({ page_size: 200 })
      .then((r) => {
        if (!cancelled) setCategories([...new Set(r.results.map((e) => e.category).filter((c) => c !== ''))].sort())
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [])
  return categories
}

const collapse = (s: string) => s.trim().replace(/\s+/g, ' ')

function FaqForm({ initial }: { initial: FaqEntry | null }) {
  const navigate = useNavigate()
  const categories = useCategories()
  const notice = useNavNotice()
  const [deleting, setDeleting] = useState(false)
  const [draft, setDraft] = useState('')
  const [draftError, setDraftError] = useState<string | null>(null)
  const editor = useRecordEditor<FaqEntry, FaqValues>({
    record: initial,
    noun: 'FAQ entry',
    toForm,
    inputs: INPUTS,
    labels: LABELS,
    get: getFaqEntry,
    create: createFaqEntry,
    patch: patchFaqEntry,
    toBody: (f, base) => {
      const errors: Record<string, string> = {}
      const body: Record<string, unknown> = {}
      const question = f.question.trim()
      if (question === '') errors.question = 'Enter a question.'
      if (f.answer.trim() === '') errors.answer = 'Enter an answer.'
      if (!WHOLE.test(f.display_order.trim())) errors.display_order = 'Enter a whole number of 0 or more.'
      if (f.is_published && f.keywords.length === 0) errors.is_published = 'Add at least one keyword before publishing.'
      const category = collapse(f.category)
      const changed = (k: keyof FaqValues) => base === null || JSON.stringify(f[k]) !== JSON.stringify(base[k])
      if (changed('question')) body.question = question
      if (changed('answer')) body.answer = f.answer
      if (changed('keywords')) body.keywords = f.keywords
      if (changed('category') && (base !== null || category !== '')) body.category = category
      if (changed('display_order')) body.display_order = Number(f.display_order.trim())
      if (changed('is_published')) body.is_published = f.is_published
      return { body, errors }
    },
    onCreated: (e) => navigate(`/content/faq/${e.id}`, { state: { notice: 'FAQ entry added.' } }),
  })
  const { form, f, set, errorOf, record } = editor

  function addKeyword() {
    const word = collapse(draft)
    if (word === '') return setDraftError('Enter a keyword.')
    if (word.length > MAX_KEYWORD_LENGTH) return setDraftError(`A keyword is at most ${MAX_KEYWORD_LENGTH} characters.`)
    if (f.keywords.length >= MAX_KEYWORDS) return setDraftError(`An entry has at most ${MAX_KEYWORDS} keywords.`)
    if (f.keywords.some((k) => k.toLowerCase() === word.toLowerCase())) return setDraftError('That keyword is already added.')
    setDraftError(null)
    set('keywords', [...f.keywords, word])
    setDraft('')
  }

  function removeKeyword(index: number) {
    const next = f.keywords.filter((_, i) => i !== index)
    set('keywords', next)
    if (next.length === 0) set('is_published', false)
  }

  const keywordsError = errorOf('keywords')
  const draftId = 'faq-keyword'
  const draftMessage = draftError ?? keywordsError
  return (
    <>
      <Toast message={notice} />
      <form ref={form.formRef} onSubmit={editor.submit} noValidate>
        <Field id="faq-question" label="Question" value={f.question} onChange={(v) => set('question', v)} error={errorOf('question')} autoComplete="off" hint="1 to 300 characters, one line." />
        <Field id="faq-answer" label="Answer" multiline rows={8} value={f.answer} onChange={(v) => set('answer', v)} error={errorOf('answer')} hint={`Up to 5,000 characters. ${MARKDOWN_NOTE}`} />
        <fieldset>
          <legend>Keywords</legend>
          <ul className="chip-list" aria-label="Keywords added">
            {f.keywords.map((word, i) => (
              <li key={`${i}-${word}`}>
                <span>{word}</span>{' '}
                <button type="button" className="button-secondary" aria-label={`Remove keyword ${word}`} onClick={() => removeKeyword(i)}>
                  Remove
                </button>
                {errorOf(`keywords[${i}]`) && (
                  <p id={`faq-keyword-error-${i}`} className="field-error">
                    {errorOf(`keywords[${i}]`)}
                  </p>
                )}
              </li>
            ))}
          </ul>
          {f.keywords.length === 0 && <p className="hint">No keywords yet. A published entry needs at least one.</p>}
          <div className="field">
            <label htmlFor={draftId}>Add a keyword</label>
            <input
              id={draftId}
              value={draft}
              autoComplete="off"
              aria-invalid={draftMessage ? true : undefined}
              aria-describedby={`${draftId}-hint${draftMessage ? ` ${draftId}-error` : ''}`}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  addKeyword()
                }
              }}
            />
            <p id={`${draftId}-hint`} className="hint">
              Up to 30 keywords of 1 to 50 characters, one line each, different ignoring case.
            </p>
            {draftMessage && (
              <p id={`${draftId}-error`} className="field-error">
                {draftMessage}
              </p>
            )}
          </div>
          <p>
            <button type="button" className="button-secondary" onClick={addKeyword}>
              Add keyword
            </button>
          </p>
        </fieldset>
        <div className="field">
          <label htmlFor="faq-category">Category</label>
          <input id="faq-category" name="faq-category" list="faq-categories" value={f.category} autoComplete="off" aria-invalid={errorOf('category') ? true : undefined} aria-describedby={`faq-category-hint${errorOf('category') ? ' faq-category-error' : ''}`} onChange={(e) => set('category', e.target.value)} />
          <datalist id="faq-categories">
            {categories.map((c) => (
              <option key={c} value={c} />
            ))}
          </datalist>
          <p id="faq-category-hint" className="hint">
            Optional, up to 60 characters.
          </p>
          {errorOf('category') && (
            <p id="faq-category-error" className="field-error">
              {errorOf('category')}
            </p>
          )}
        </div>
        <Field id="faq-order" label="Display order" value={f.display_order} onChange={(v) => set('display_order', v)} error={errorOf('display_order')} autoComplete="off" inputMode="numeric" hint="0 to 100000. Lower numbers come first." />
        <div className="field">
          <label htmlFor="faq-published">
            <input id="faq-published" type="checkbox" checked={f.is_published} disabled={f.keywords.length === 0} onChange={(e) => set('is_published', e.target.checked)} aria-invalid={errorOf('is_published') ? true : undefined} aria-describedby={errorOf('is_published') ? 'faq-published-error' : undefined} /> Published (shown on the public site)
          </label>
          {f.keywords.length === 0 && <p className="hint">Add a keyword to enable publishing.</p>}
          {errorOf('is_published') && (
            <p id="faq-published-error" className="field-error">
              {errorOf('is_published')}
            </p>
          )}
        </div>
        <EditorFooter editor={editor} labels={LABELS} reasonId="faq-reason" />
        <p>
          <button type="submit" disabled={form.disabled}>
            {record === null ? 'Add entry' : 'Save entry'}
          </button>
          {record !== null && (
            <>
              {' '}
              <button type="button" className="button-secondary" onClick={() => setDeleting(true)}>
                Delete entry
              </button>
            </>
          )}
        </p>
      </form>
      {record !== null && (
        <DeleteDialog
          open={deleting}
          title="Delete FAQ entry"
          intro={<p>The entry &ldquo;{record.question}&rdquo; will be deleted. This cannot be undone.</p>}
          onClose={() => setDeleting(false)}
          onDelete={(reason) => deleteFaqEntry(record.id, { version: record.version, reason })}
          onDone={() => navigate('/content/faq', { state: { notice: 'Deleted the FAQ entry.' } })}
          onStale={() => {
            setDeleting(false)
            void editor.reloadAfterConflict().catch(() => undefined)
          }}
        />
      )}
    </>
  )
}
