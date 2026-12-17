import { useState } from 'react'
import type { FormEvent } from 'react'
import * as sq from '../../api/sidequest'
import { Field } from '../../components/Field'
import { FormError } from '../../components/FormError'
import { nullableWhole, useAction, whole } from './shared'

// Admin edit of one tier. Only the changed fields are sent, with the version that was read. The server applies
// the new reward and thresholds to attempts made after the save; attempts that already exist keep their terms.

const text = (value: number | string | null) => (value === null ? '' : String(value))
const decimal = (value: string) => (value.trim() === '' ? null : value.trim())

export function TierEditForm({ tier, onSaved, onCancel }: { tier: sq.Tier; onSaved: () => void; onCancel: () => void }) {
  const [label, setLabel] = useState(tier.label)
  const [sort, setSort] = useState(text(tier.sort))
  const [reward, setReward] = useState(text(tier.reward_coins))
  const [limit, setLimit] = useState(text(tier.daily_limit))
  const [score, setScore] = useState(text(tier.min_score))
  const [speed, setSpeed] = useState(text(tier.min_speed))
  const [accuracy, setAccuracy] = useState(text(tier.min_accuracy))
  const [active, setActive] = useState(tier.active)
  const act = useAction()

  function changes(): Record<string, unknown> {
    const body: Record<string, unknown> = {}
    if (label !== tier.label) body.label = label
    if (sort !== text(tier.sort)) body.sort = whole(sort)
    if (reward !== text(tier.reward_coins)) body.reward_coins = whole(reward)
    if (limit !== text(tier.daily_limit)) body.daily_limit = nullableWhole(limit)
    if (score !== text(tier.min_score)) body.min_score = decimal(score)
    if (speed !== text(tier.min_speed)) body.min_speed = decimal(speed)
    if (accuracy !== text(tier.min_accuracy)) body.min_accuracy = decimal(accuracy)
    if (active !== tier.active) body.active = active
    return body
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    void act.run(async () => {
      await sq.patchTier(tier.id, { version: tier.version, ...changes() })
      onSaved()
    })
  }

  return (
    <form aria-label={`Edit tier ${tier.code}`} onSubmit={submit}>
      <p className="hint">
        The code {tier.code} cannot change. A new reward or threshold applies to attempts made after saving. Attempts already made keep the earlier
        terms.
      </p>
      <Field id="sq-edit-label" label="Label" value={label} onChange={setLabel} />
      <Field id="sq-edit-reward" label="Reward coins" value={reward} onChange={setReward} inputMode="numeric" />
      <Field id="sq-edit-sort" label="Sort order" value={sort} onChange={setSort} inputMode="numeric" />
      <Field id="sq-edit-limit" label="Daily limit (blank for none)" value={limit} onChange={setLimit} inputMode="numeric" />
      <Field id="sq-edit-score" label="Minimum score (blank for none)" value={score} onChange={setScore} />
      <Field id="sq-edit-speed" label="Minimum speed (blank for none)" value={speed} onChange={setSpeed} />
      <Field id="sq-edit-accuracy" label="Minimum accuracy (blank for none)" value={accuracy} onChange={setAccuracy} />
      <div className="field">
        <label htmlFor="sq-edit-active">
          <input id="sq-edit-active" type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active
        </label>
      </div>
      <FormError message={act.error} />
      <button type="submit" disabled={act.busy || label.trim() === '' || Object.keys(changes()).length === 0}>
        Save tier
      </button>
      <button type="button" className="button-secondary" disabled={act.busy} onClick={onCancel}>
        Cancel
      </button>
    </form>
  )
}
