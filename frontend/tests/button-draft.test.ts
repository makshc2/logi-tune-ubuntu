import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  applyRead, applyWrite, closeControl, createDraftState, openControl, startRead, startWrite,
  type DraftState, type Page
} from '../src/button-draft.ts'

const page = (over: Partial<Page> = {}): Page => ({
  controls: [
    { cid: '0052', label: 'Середня кнопка', action: { kind: 'default' } },
    { cid: '0053', label: 'Назад', action: { kind: 'keys', codes: [29, 46] } },
    { cid: '0056', label: 'Вперед', action: { kind: 'command', argv: ['/usr/bin/foo', 'a'] } }
  ],
  serial: 'AAA',
  injection: 'ready',
  unavailable: null,
  warning: 'Solaar і logid можуть перехоплювати кнопки.',
  ...over
})

function loaded(data = page()): DraftState {
  const state = createDraftState()
  const revision = startRead(state)
  assert.notEqual(revision, null)
  applyRead(state, revision!, data)
  return state
}

const refusal = (over: Partial<Page> = {}) =>
  page({ controls: [], unavailable: 'Пристрій зайнятий.', injection: 'denied', warning: 'Нове попередження.', ...over })

test('test_open_switches_draft', () => {
  const state = loaded()
  assert.equal(state.openCid, '', 'перше читання не відкриває рядок')
  openControl(state, '0053')
  assert.deepEqual(state.draft, { kind: 'keys', codes: [29, 46] })
  if (state.draft?.kind === 'keys') state.draft.codes.push(30)
  assert.deepEqual(state.page!.controls[1].action, { kind: 'keys', codes: [29, 46] }, 'чернетка — клон')
  openControl(state, '0056')
  assert.equal(state.openCid, '0056')
  assert.deepEqual(state.draft, { kind: 'command', argv: ['/usr/bin/foo', 'a'] })
  openControl(state, 'FFFF')
  assert.equal(state.openCid, '0056')
})

test('test_same_cid_keeps_draft', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 164 }
  openControl(state, '0053')
  assert.deepEqual(state.draft, { kind: 'media', code: 164 })
})

test('test_busy_blocks_open', () => {
  const state = loaded()
  openControl(state, '0053')
  const ticket = startWrite(state)
  assert.ok(ticket)
  assert.equal(state.busy, true)
  assert.equal(startWrite(state), null)
  assert.equal(startRead(state), null)
  assert.equal(state.revision, ticket.token, 'startRead під час busy не змінює revision')
  openControl(state, '0056')
  assert.equal(state.openCid, '0053')
  closeControl(state)
  assert.equal(state.openCid, '0053')
})

test('test_close_discards_draft', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'default' }
  closeControl(state)
  assert.equal(state.openCid, '')
  assert.equal(state.draft, undefined)
  assert.equal(startWrite(state), null)
})

test('test_read_keeps_unsaved_draft', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  applyRead(state, startRead(state)!, page())
  assert.equal(state.openCid, '0053')
  assert.deepEqual(state.draft, { kind: 'media', code: 113 })
})

test('test_read_replaces_changed_action', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  const changed = page()
  changed.controls[1] = { ...changed.controls[1], action: { kind: 'desktop', id: 'firefox.desktop' } }
  applyRead(state, startRead(state)!, changed)
  assert.deepEqual(state.draft, { kind: 'desktop', id: 'firefox.desktop' })
  const gone = page({ controls: page().controls.filter(item => item.cid !== '0053') })
  applyRead(state, startRead(state)!, gone)
  assert.equal(state.openCid, '', 'зниклий відкритий CID згортається')
  assert.equal(state.draft, undefined)
})

test('test_read_other_serial_drops_draft', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  const other = page({ serial: 'BBB' })
  applyRead(state, startRead(state)!, other)
  assert.equal(state.page, other)
  assert.equal(state.openCid, '')
  assert.equal(state.draft, undefined)
})

test('test_stale_read_ignored', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  const before = state.page
  const stale = startRead(state)!
  const fresh = startRead(state)!
  applyRead(state, stale, page({ serial: 'BBB' }))
  assert.equal(state.page, before)
  applyRead(state, fresh, page({ serial: 'BBB' }), true)
  assert.equal(state.page, before)
  assert.deepEqual(state.draft, { kind: 'media', code: 113 })
  assert.equal(state.openCid, '0053')
})

test('test_aborted_write_ignored', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  const before = state.page
  const ticket = startWrite(state)!
  applyWrite(state, { ...ticket, token: ticket.token - 1 }, page({ controls: [] }))
  assert.equal(state.busy, true, 'чужий token — повний no-op')
  assert.equal(state.page, before)
  applyWrite(state, ticket, page({ controls: [] }), true)
  assert.equal(state.busy, false)
  assert.equal(state.page, before)
  assert.deepEqual(state.draft, { kind: 'media', code: 113 })
  assert.equal(state.openCid, '0053')
  const retry = startWrite(state)!
  applyWrite(state, retry, null)
  assert.equal(state.busy, false)
  assert.deepEqual(state.draft, { kind: 'media', code: 113 }, 'помилка мережі лишає чернетку для повтору')
})

test('test_write_other_serial_ignored', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  const before = state.page
  const ticket = startWrite(state)!
  applyWrite(state, ticket, page({ serial: 'BBB', controls: [] }))
  assert.equal(state.busy, false)
  assert.equal(state.page, before)
  assert.equal(state.openCid, '0053')
  assert.deepEqual(state.draft, { kind: 'media', code: 113 })
  assert.deepEqual(state.page!.controls[1].action, { kind: 'keys', codes: [29, 46] })
  const saved = page()
  saved.controls[1] = { ...saved.controls[1], action: { kind: 'media', code: 113 } }
  const next = startWrite(state)!
  applyWrite(state, next, saved)
  assert.equal(state.page, saved, 'той самий serial застосовує тіло')
  assert.deepEqual(state.draft, { kind: 'media', code: 113 })
  assert.equal(state.busy, false)
})

test('test_unavailable_keeps_saved_action', () => {
  const state = loaded()
  openControl(state, '0053')
  state.draft = { kind: 'media', code: 113 }
  applyRead(state, startRead(state)!, refusal())
  assert.equal(state.page!.controls.length, 3)
  assert.equal(state.page!.unavailable, 'Пристрій зайнятий.')
  assert.deepEqual(state.draft, { kind: 'media', code: 113 }, 'читання-відмова не чіпає чернетку')
  assert.equal(startWrite(state), null)
  applyRead(state, startRead(state)!, page())
  const ticket = startWrite(state)!
  applyWrite(state, ticket, refusal({ unavailable: 'Відмова.' }))
  assert.equal(state.page!.controls.length, 3)
  assert.equal(state.page!.unavailable, 'Відмова.')
  assert.equal(state.page!.injection, 'denied')
  assert.equal(state.page!.warning, 'Нове попередження.')
  assert.deepEqual(state.page!.controls[1].action, { kind: 'keys', codes: [29, 46] })
  assert.deepEqual(state.draft, { kind: 'keys', codes: [29, 46] })
  assert.equal(state.openCid, '0053')
  assert.equal(state.busy, false)
})

test('test_write_missing_serial_keeps_saved_action', () => {
  for (const serial of [null, '']) {
    const state = loaded()
    openControl(state, '0053')
    state.draft = { kind: 'media', code: 113 }
    const rows = state.page!.controls
    const ticket = startWrite(state)!
    assert.equal(ticket.serial, 'AAA')
    applyWrite(state, ticket, refusal({ serial }))
    assert.equal(state.page!.controls, rows, 'показані рядки лишаються')
    assert.equal(state.page!.serial, 'AAA')
    assert.equal(state.page!.unavailable, 'Пристрій зайнятий.')
    assert.equal(state.page!.injection, 'denied')
    assert.equal(state.page!.warning, 'Нове попередження.')
    assert.equal(state.openCid, '0053', 'рядок не згортається')
    assert.deepEqual(state.draft, { kind: 'keys', codes: [29, 46] })
    assert.notEqual(state.draft, rows[1].action)
    assert.equal(state.busy, false)
    assert.equal(startWrite(state), null)
    applyRead(state, startRead(state)!, page({ controls: rows }))
    const other = startWrite(state)!
    applyWrite(state, other, page({ serial, controls: [] }))
    assert.equal(state.page!.controls, rows, 'без serial і без пари відмови тіло ігнорується')
    assert.equal(state.busy, false)
    const nonEmpty = startWrite(state)!
    applyWrite(state, nonEmpty, page({ serial, controls: [page().controls[0]] }))
    assert.equal(state.page!.controls, rows)
    assert.equal(state.openCid, '0053')
  }
})

test('explicit write snapshots its action and invalidates an older GET without an editor', () => {
  const state = loaded()
  const stale = startRead(state)!
  const action = { kind: 'keys' as const, codes: [29, 17] }
  const ticket = startWrite(state, '0052', action)!
  action.codes.reverse()
  assert.deepEqual(ticket.action, { kind: 'keys', codes: [29, 17] })
  assert.equal(startWrite(state, '0052', action), null)
  const updated = page()
  updated.controls[0].action = { codes: [29, 17], kind: 'keys' }
  assert.equal(applyWrite(state, ticket, updated), 'saved')
  applyRead(state, stale, page())
  assert.equal(state.page, updated)
})

test('explicit writes require a readable page, serial and listed CID', () => {
  const action = { kind: 'default' as const }
  assert.equal(startWrite(createDraftState(), '0052', action), null)
  assert.equal(startWrite(loaded(page({ serial: '' })), '0052', action), null)
  assert.equal(startWrite(loaded(), 'FFFF', action), null)
  const stale = loaded()
  stale.readable = false
  assert.equal(startWrite(stale, '0052', action), null)
})

test('PUT requires confirmation in the response, including CID and ordered parameters', () => {
  for (const data of [page({ controls: [] }), page({ serial: null }), page({ serial: 'BBB' }),
    page({ controls: [{ cid: '0053', label: 'Назад', action: { kind: 'keys', codes: [46, 29] } }] })]) {
    const state = loaded()
    const before = state.page
    const ticket = startWrite(state, '0053', { kind: 'keys', codes: [29, 46] })!
    assert.equal(applyWrite(state, ticket, data), 'unconfirmed')
    assert.equal(state.page, before)
    assert.equal(state.busy, false)
  }
})

test('PUT refusal with controls updates only banners and blocks further writes', () => {
  const state = loaded()
  const before = state.page!.controls
  const ticket = startWrite(state, '0052', { kind: 'default' })!
  const refused = refusal({ controls: [page().controls[0]] })
  assert.equal(applyWrite(state, ticket, refused), 'refused')
  assert.equal(state.page!.controls, before)
  assert.equal(state.page!.unavailable, refused.unavailable)
  assert.equal(startWrite(state, '0052', { kind: 'default' }), null)
})
