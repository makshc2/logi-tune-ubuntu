import type { Action } from './control-catalog.ts'

export interface Control { cid: string; label: string; action: Action }
export interface Page {
  controls: Control[]
  serial: string | null
  injection: 'ready' | 'denied'
  unavailable: string | null
  warning: string
}
export interface DraftState {
  page?: Page
  openCid: string
  draft?: Action
  readable: boolean
  busy: boolean
  revision: number
}
export interface WriteTicket { token: number; serial: string; cid: string; action: Action }

export const createDraftState = (): DraftState => ({ openCid: '', readable: false, busy: false, revision: 0 })

export function cloneAction(action: Action): Action {
  if (action.kind === 'keys') return { kind: 'keys', codes: [...action.codes] }
  if (action.kind === 'command') return { kind: 'command', argv: [...action.argv] }
  return { ...action }
}

export function sameAction(a?: Action, b?: Action): boolean {
  if (!a || !b) return false
  switch (a.kind) {
    case 'default': return b.kind === 'default'
    case 'media': return b.kind === 'media' && a.code === b.code
    case 'desktop': return b.kind === 'desktop' && a.id === b.id
    case 'keys': return b.kind === 'keys' && JSON.stringify(a.codes) === JSON.stringify(b.codes)
    case 'command': return b.kind === 'command' && JSON.stringify(a.argv) === JSON.stringify(b.argv)
  }
}
const find = (state: DraftState, cid: string) => state.page?.controls.find(item => item.cid === cid)
const isRefusal = (data: Page) => !!data.unavailable

function updateBanners(page: Page, data: Page) {
  page.injection = data.injection
  page.warning = data.warning
  page.unavailable = data.unavailable
}

function collapse(state: DraftState) {
  state.openCid = ''
  state.draft = undefined
}

function restoreSaved(state: DraftState) {
  const saved = state.openCid ? find(state, state.openCid) : undefined
  if (saved) state.draft = cloneAction(saved.action)
}

// Тіло відповіді того самого пристрою: відмова оновлює лише банери, інакше список замінюється.
function replaceSameDevice(state: DraftState, data: Page) {
  const previous = state.openCid ? find(state, state.openCid)?.action : undefined
  state.page = data
  if (!state.openCid) return
  const current = find(state, state.openCid)
  if (!current) collapse(state)
  else if (!sameAction(previous, current.action)) state.draft = cloneAction(current.action)
}

export function startRead(state: DraftState): number | null {
  if (state.busy) return null
  return ++state.revision
}

export function applyRead(state: DraftState, revision: number, data: Page, aborted = false) {
  if (aborted || revision !== state.revision) return
  state.readable = true
  if (state.page && isRefusal(data) && (!data.serial || data.serial === state.page.serial)) {
    updateBanners(state.page, data)
    return
  }
  if (data.serial && data.serial !== state.page?.serial) {
    state.page = data
    collapse(state)
    return
  }
  replaceSameDevice(state, data)
}

export function openControl(state: DraftState, cid: string) {
  if (state.busy) return
  const control = find(state, cid)
  if (!control || state.openCid === cid) return
  state.openCid = cid
  state.draft = cloneAction(control.action)
}

export function closeControl(state: DraftState) {
  if (state.busy) return
  collapse(state)
}

export function canWrite(state: DraftState, cid: string) {
  return state.readable && !state.busy && !!state.page?.serial && !state.page.unavailable && !!find(state, cid)
}

export function startWrite(state: DraftState, cid = state.openCid, action = state.draft): WriteTicket | null {
  if (!action || !state.page?.serial || !canWrite(state, cid)) return null
  state.busy = true
  return { token: ++state.revision, serial: state.page.serial, cid, action: cloneAction(action) }
}

export function applyWrite(state: DraftState, ticket: WriteTicket, data: Page | null, aborted = false) {
  if (ticket.token !== state.revision) return 'ignored'
  state.busy = false
  if (aborted) return 'ignored'
  if (!data) return 'write'
  if (data.serial && data.serial !== ticket.serial) return 'unconfirmed'
  if (data.unavailable && state.page) {
    updateBanners(state.page, data)
    restoreSaved(state)
    return 'refused'
  }
  const action = data.controls.find(item => item.cid === ticket.cid)?.action
  if (!data.serial || !sameAction(ticket.action, action)) return 'unconfirmed'
  replaceSameDevice(state, data)
  restoreSaved(state)
  return 'saved'
}
