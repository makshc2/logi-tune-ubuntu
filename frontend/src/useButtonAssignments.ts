import { onScopeDispose, reactive, ref, watch } from 'vue'
import { api } from './devices'
import { applyRead, applyWrite, canWrite, createDraftState, startRead, startWrite } from './button-draft'
import type { Page } from './button-draft'
import type { Action, Device } from './control-catalog'
// @ts-expect-error TS5097: node --test needs the .ts extension
import { t } from './i18n/index.ts'

const writes = new Map<Device, Promise<void>>()
export const assignmentErrors = {
  get read() { return t('assignments.error.read') },
  get write() { return t('assignments.error.write') },
  get unconfirmed() { return t('assignments.error.unconfirmed') }
}

export function useButtonAssignments(device: Device, ready: () => boolean, updated: () => Date | null) {
  const state = reactive(createDraftState())
  const error = ref<keyof typeof assignmentErrors | ''>('')
  const savedCid = ref('')
  let lifetime = new AbortController()

  async function read() {
    const signal = lifetime.signal
    if (!ready() || signal.aborted || state.busy) return
    const revision = startRead(state)!
    const pending = writes.get(device)
    if (pending) await pending
    const current = () => !signal.aborted && revision === state.revision
    if (!current()) return
    try {
      const { data } = await api.get<Page>(device + '/buttons', { signal })
      if (!current()) return
      if (data.serial && data.serial !== state.page?.serial) {
        savedCid.value = ''
        error.value = ''
      }
      applyRead(state, revision, data)
      if (error.value === 'read') error.value = ''
    } catch {
      if (current()) {
        state.readable = false
        error.value = 'read'
        savedCid.value = ''
      }
    }
  }

  async function write(cid: string, action: Action) {
    const signal = lifetime.signal
    if (!ready() || signal.aborted || writes.has(device)) return false
    const ticket = startWrite(state, cid, action)
    if (!ticket) return false
    error.value = ''
    savedCid.value = ''
    let saved = false
    const request = async () => {
      let page: Page | null = null
      try {
        const response = await api.put<Page>(device + '/buttons', { cid, action: ticket.action }, { signal })
        page = response.data
      } catch { /* Network and HTTP failures retain the last confirmed page. */ }
      if (signal.aborted) return
      const result = applyWrite(state, ticket, page)
      if (result === 'saved') {
        saved = true
        savedCid.value = cid
      } else if (result === 'write' || result === 'unconfirmed') error.value = result
    }
    const pending = request().finally(() => writes.delete(device))
    writes.set(device, pending)
    await pending
    return saved && !signal.aborted
  }

  function invalidate() {
    lifetime.abort()
    Object.assign(state, createDraftState(), { page: undefined, draft: undefined })
    savedCid.value = ''
    error.value = ''
  }
  watch([ready, updated], ([active], previous) => {
    if (active !== previous?.[0]) {
      invalidate()
      lifetime = new AbortController()
    }
    if (active) void read()
  }, { immediate: true })
  onScopeDispose(invalidate)
  return { state, error, savedCid, read, write, available: (cid: string) => ready() && canWrite(state, cid) }
}
