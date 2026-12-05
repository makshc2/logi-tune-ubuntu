<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Info } from '@lucide/vue'
import { assignmentErrors, useButtonAssignments } from './useButtonAssignments'
import { actionCards } from './action-guide-catalog'
import { chordLabel, evdevCodes } from './evdev-codes'
import { actionSummary, buttonCountLabel, explain, mediaNames, side } from './control-catalog'
import type { Action } from './control-catalog'
import { closeControl, openControl } from './button-draft'
import type { Control } from './button-draft'
import ControlScheme from './ControlScheme.vue'

const props = defineProps<{ device: 'mouse' | 'keyboard'; updated: Date | null; model: string; available: boolean }>()
const emit = defineEmits<{ modal: [open: boolean] }>()
const assignments = useButtonAssignments(props.device, () => props.available, () => props.updated)
const { state, error, savedCid, read } = assignments
const mediaKeys = Object.entries(mediaNames).map(([code, name]) => [Number(code), name] as const)
const invalid = ref('')
const recording = ref(false)
const chord = ref<number[]>([])
let savedTimer: number | undefined

// Схема: якір (рядок або заголовок), показаний CID і кнопка, яка її відкрила.
const header = Symbol('header')
const scheme = reactive({ open: false, pinned: false, anchor: '' as string | symbol, cid: '', label: '' })
let opener: HTMLElement | null = null
let previewTimer: number | undefined
let restoring = false
const wide = window.matchMedia('(min-width: 751px)')
const compact = ref(!wide.matches)
const panel = ref<HTMLElement>()
let observer: ResizeObserver | undefined
const modal = computed(() => scheme.pinned && compact.value)
watch(modal, value => emit('modal', value), { flush: 'sync' })
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

const controls = computed(() => state.page?.controls ?? [])
async function write() {
  if (!state.draft) return
  invalid.value = ''
  if (await assignments.write(state.openCid, state.draft)) {
    window.clearTimeout(savedTimer)
    savedTimer = window.setTimeout(() => { savedCid.value = '' }, 2000)
  }
}

function retry() {
  if (error.value === 'read') void read()
  else if (error.value === 'write') void write()
}

function toggle(cid: string) {
  if (state.openCid === cid) closeControl(state)
  else {
    openControl(state, cid)
    if (state.openCid !== cid) return
  }
  recording.value = false
  invalid.value = ''
  if (error.value === 'write') error.value = ''
}

function chooseKind(kind: Action['kind']) {
  recording.value = false
  invalid.value = ''
  switch (kind) {
    case 'keys': state.draft = { kind, codes: [] }; break
    case 'desktop': state.draft = { kind, id: '' }; break
    case 'command': state.draft = { kind, argv: [''] }; break
    case 'media': state.draft = { kind, code: 164 }; void write(); break
    case 'default': state.draft = { kind }; void write(); break
  }
}

function startRecording() {
  chord.value = []
  recording.value = true
}
function record(event: KeyboardEvent) {
  if (!recording.value || event.key === 'Escape') return
  event.preventDefault()
  const code = evdevCodes[event.code]
  if (code && !chord.value.includes(code) && chord.value.length < 4) chord.value.push(code)
}
function finishRecording(event: KeyboardEvent) {
  if (!recording.value || !chord.value.includes(evdevCodes[event.code] ?? -1)) return
  event.preventDefault()
  recording.value = false
  state.draft = { kind: 'keys', codes: [...chord.value] }
  void write()
}
function saveCommand() {
  if (state.draft?.kind !== 'command') return
  const [path = '', ...args] = state.draft.argv
  if (!path.startsWith('/') || args.some(arg => !arg)) {
    invalid.value = 'Вкажіть абсолютний шлях і заповніть або вилучіть порожні аргументи.'
    return
  }
  void write()
}
function removeArg(index: number) {
  if (state.draft?.kind !== 'command') return
  state.draft.argv.splice(index, 1)
  saveCommand()
}

function chip(control: Control) {
  if (state.busy && state.openCid === control.cid) return 'Застосування…'
  if (savedCid.value === control.cid) return 'Збережено'
  return actionSummary(control.action)
}

function showScheme(anchor: string | symbol, cid: string, label: string, pinned: boolean, button: HTMLElement) {
  window.clearTimeout(previewTimer)
  Object.assign(scheme, { open: true, pinned, anchor, cid, label })
  opener = button
}

function closeScheme(returnFocus = true) {
  window.clearTimeout(previewTimer)
  const button = opener
  Object.assign(scheme, { open: false, pinned: false, anchor: '', cid: '', label: '' })
  opener = null
  if (returnFocus && button?.isConnected) void nextTick(() => {
    restoring = true
    button.focus({ preventScroll: true })
    restoring = false
  })
}

function toggleOverview(event: MouseEvent) {
  const button = event.currentTarget as HTMLElement
  if (scheme.pinned && opener === button) closeScheme()
  else showScheme(header, '', '', true, button)
}

function previewLater(control: Control, button: HTMLElement) {
  if (scheme.pinned || compact.value) return
  window.clearTimeout(previewTimer)
  previewTimer = window.setTimeout(() => showScheme(control.cid, control.cid, control.label, false, button), 150)
}

function hidePreview() {
  window.clearTimeout(previewTimer)
  if (scheme.open && !scheme.pinned) closeScheme(false)
}

function infoFocus(control: Control, event: FocusEvent) {
  if (restoring) return
  const button = event.currentTarget as HTMLElement
  if (!compact.value) previewLater(control, button)
}

function infoClick(control: Control, event: MouseEvent) {
  const button = event.currentTarget as HTMLElement
  if (scheme.pinned && opener === button) closeScheme()
  else showScheme(control.cid, control.cid, control.label, true, button)
}

function rowFocus(control: Control, event: FocusEvent) {
  if (!scheme.open || (event.target as Element).closest('.scheme')) return
  scheme.cid = control.cid
  scheme.label = control.label
}

function selectFromScheme(cid: string) {
  const row = document.getElementById(`button-row-${cid}`)
  if (!row) return
  if (compact.value) closeScheme(false)
  void nextTick(() => {
    row.scrollIntoView({ block: 'nearest', behavior: reducedMotion.matches ? 'auto' : 'smooth' })
    row.querySelector<HTMLElement>('.edit-button')?.focus({ preventScroll: true })
  })
}

function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented || !state.openCid) return
  event.preventDefault()
  if (recording.value) {
    recording.value = false
    return
  }
  const cid = state.openCid
  toggle(cid)
  void nextTick(() => document.getElementById(`button-row-${cid}`)?.querySelector<HTMLElement>('.edit-button')?.focus())
}

function updateCompact() {
  const container = panel.value?.closest('.panel-body')
  compact.value = container ? container.clientWidth <= 750 : !wide.matches
  if (compact.value) hidePreview()
}

onMounted(() => {
  const container = panel.value?.closest('.panel-body')
  if (container) {
    observer = new ResizeObserver(updateCompact)
    observer.observe(container)
  }
  updateCompact()
  wide.addEventListener('change', updateCompact)
  document.addEventListener('keydown', escape)
})

watch(() => state.page?.serial, () => {
  recording.value = false
  invalid.value = ''
})
onBeforeUnmount(() => {
  window.clearTimeout(savedTimer)
  window.clearTimeout(previewTimer)
  observer?.disconnect()
  wide.removeEventListener('change', updateCompact)
  document.removeEventListener('keydown', escape)
  emit('modal', false)
})
</script>

<template>
  <div ref="panel">
    <header class="screen-title buttons-heading">
      <div>
        <a class="back-link" :href="'#' + device">← {{ model }}</a>
        <h1>Кнопки</h1>
        <p class="muted">{{ model }}<template v-if="state.page"> · {{ buttonCountLabel(controls.length) }}</template></p>
      </div>
      <button class="refresh info-overview" type="button" data-scheme-trigger
        :aria-expanded="scheme.pinned && scheme.anchor === header" @click="toggleOverview">
        <Info :size="16" aria-hidden="true" /> Де розташовані кнопки
      </button>
      <ControlScheme v-if="!modal && scheme.open && scheme.anchor === header" :device="device" :cid="scheme.cid"
        :label="scheme.label" :pinned="scheme.pinned" :modal="false" @close="closeScheme()" @select="selectFromScheme" />
    </header>
    <section class="panel settings-panel buttons-panel">
      <p v-if="!available" class="buttons-empty" role="status">Пристрій недоступний.</p>
      <p v-if="state.page?.warning" class="buttons-warning">{{ state.page.warning }}</p>
      <p v-if="state.page?.injection === 'denied'" class="notice" role="status">Введення клавіш недоступне.</p>
      <p v-if="state.page?.unavailable" class="notice" role="status">{{ state.page.unavailable }}</p>
      <div v-if="error" class="notice" role="alert">
        {{ assignmentErrors[error] }}
        <button v-if="error === 'read' || error === 'write'" class="refresh" type="button" :disabled="state.busy" @click="retry">Спробувати ще</button>
      </div>
      <div v-if="available && !state.page && !error" class="skeletons" role="status">
        <span class="sr-only">Зчитування кнопок…</span>
        <div v-for="n in 4" :key="n" class="skeleton"></div>
      </div>
      <p v-else-if="state.page && !controls.length && !state.page.unavailable" class="buttons-empty">Немає кнопок для призначення.</p>
      <ul v-if="controls.length" class="button-list">
        <li v-for="control in controls" :id="`button-row-${control.cid}`" :key="control.cid" class="button-row"
          :aria-busy="state.busy && state.openCid === control.cid" @focusin="rowFocus(control, $event)">
          <div class="button-line">
            <div class="button-copy">
              <div class="button-title">
                <strong>{{ control.label }}</strong>
                <span v-if="side(device, control.cid)" class="side-tag">на лівому боці</span>
              </div>
              <p class="button-explain">{{ explain(device, control.cid) }} <code class="cid">{{ control.cid }}</code></p>
            </div>
            <div class="button-actions">
              <span class="action-chip" :data-kind="control.action.kind"
                :class="{ saved: savedCid === control.cid, busy: state.busy && state.openCid === control.cid }"
                aria-live="polite">{{ chip(control) }}</span>
              <div class="button-tools">
                <button class="icon-button" type="button" data-scheme-trigger
                  :aria-label="`Показати на схемі: ${control.label}`" :aria-expanded="scheme.pinned && scheme.anchor === control.cid"
                  @mouseenter="previewLater(control, $event.currentTarget as HTMLElement)" @mouseleave="hidePreview"
                  @focus="infoFocus(control, $event)" @blur="hidePreview" @click="infoClick(control, $event)">
                  <Info :size="17" />
                </button>
                <ControlScheme v-if="!modal && scheme.open && scheme.anchor === control.cid" :device="device" :cid="scheme.cid"
                  :label="scheme.label" :pinned="scheme.pinned" :modal="false" @close="closeScheme()" @select="selectFromScheme" />
                <button class="refresh edit-button" type="button" :aria-expanded="state.openCid === control.cid"
                  :aria-controls="`button-editor-${control.cid}`" @click="toggle(control.cid)">{{ state.openCid === control.cid ? 'Згорнути' : 'Змінити' }}</button>
              </div>
            </div>
          </div>
          <fieldset v-if="state.openCid === control.cid && state.draft" :id="`button-editor-${control.cid}`"
            class="button-editor" :disabled="!assignments.available(control.cid)"
            :aria-label="`Призначення: ${control.label}`">
            <div class="setting-row">
              <label for="button-action">Дія</label>
              <select id="button-action" :value="state.draft.kind"
                @change="chooseKind(($event.target as HTMLSelectElement).value as Action['kind'])">
                <option value="default">Стандартна дія</option>
                <option value="keys">Комбінація клавіш</option>
                <option value="media">Медіаклавіша</option>
                <option value="desktop">Файл стільниці</option>
                <option value="command">Команда</option>
              </select>
            </div>
            <p class="button-explain">{{ actionCards[state.draft.kind].short }}
              <a :href="`#action-guide?device=${device}&kind=${state.draft.kind}`">Довідник дій</a>
            </p>
            <div v-if="state.draft.kind === 'keys'" class="setting-row">
              <output aria-live="polite">{{ recording ? chordLabel(chord) || 'Натисніть комбінацію…' : chordLabel(state.draft.codes) }}</output>
              <button class="refresh" type="button" :aria-pressed="recording" @click="startRecording"
                @keydown="record" @keyup="finishRecording" @blur="recording = false">Записати</button>
            </div>
            <div v-if="state.draft.kind === 'media'" class="setting-row">
              <label for="button-media">Медіаклавіша</label>
              <select id="button-media" v-model.number="state.draft.code" @change="write">
                <option v-for="[code, name] in mediaKeys" :key="code" :value="code">{{ name }}</option>
              </select>
            </div>
            <div v-if="state.draft.kind === 'desktop'" class="setting-row rename">
              <label for="button-desktop">Ідентифікатор .desktop</label>
              <input id="button-desktop" v-model="state.draft.id" maxlength="128" placeholder="firefox.desktop" @change="write">
            </div>
            <template v-if="state.draft.kind === 'command'">
              <div class="setting-row rename">
                <label for="button-command">Шлях до програми</label>
                <input id="button-command" v-model="state.draft.argv[0]" maxlength="256" placeholder="/usr/bin/…" @change="saveCommand">
              </div>
              <div v-for="(_, i) in state.draft.argv.slice(1)" :key="i" class="setting-row rename">
                <label :for="'button-arg-' + i">Аргумент {{ i + 1 }}</label>
                <input :id="'button-arg-' + i" v-model="state.draft.argv[i + 1]" maxlength="256" @change="saveCommand">
                <button class="refresh" type="button" :aria-label="'Вилучити аргумент ' + (i + 1)" @click="removeArg(i + 1)">Вилучити</button>
              </div>
              <button class="refresh add-arg" type="button" :disabled="state.draft.argv.length >= 8"
                @click="state.draft.argv.push('')">Додати аргумент</button>
            </template>
            <p v-if="invalid" class="notice" role="alert">{{ invalid }}</p>
          </fieldset>
        </li>
      </ul>
    </section>
    <Teleport v-if="modal" defer to="#scheme-layer">
      <div class="scheme-scrim" @click.self="closeScheme()">
        <ControlScheme :device="device" :cid="scheme.cid" :label="scheme.label" pinned modal
          @close="closeScheme()" @select="selectFromScheme" />
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.buttons-heading { position: relative; flex-wrap: wrap; margin-bottom: 8px; }
.buttons-heading p { font-size: 12px; }
.back-link { display: inline-block; margin-bottom: 6px; font-size: 12px; }
.info-overview { gap: 5px; }
.buttons-warning, .buttons-empty { font-size: 13px; color: var(--muted); padding: 10px 0; }
.skeletons { padding-block: 8px; }
.button-list { list-style: none; margin: 0; padding: 0; }
.button-row + .button-row { border-top: 1px solid var(--line); }
.button-row[aria-busy=true] { cursor: progress; }
.button-line { position: relative; display: flex; align-items: start; justify-content: space-between; gap: 12px; padding: 10px 0; }
.button-copy { min-width: 0; }
.button-title { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 6px; font-size: 14px; }
.button-title strong { font-weight: 650; overflow-wrap: anywhere; }
.cid { font-family: ui-monospace, monospace; font-size: 11px; color: var(--muted); }
.side-tag { font-size: 10px; text-transform: uppercase; letter-spacing: .04em; padding: 1px 6px; border-radius: 99px; border: 1px solid var(--selected-border); color: var(--accent); }
.button-explain { margin-top: 3px; font-size: 12px; color: var(--muted); line-height: 1.35; }
.button-actions { display: grid; justify-items: end; gap: 6px; flex: 0 1 min(146px, 42%); min-width: min(112px, 40%); }
.action-chip { overflow-wrap: break-word; text-align: right; font-size: 12px; font-weight: 650; padding: 3px 8px; border-radius: 99px; color: var(--accent); background: var(--tint); }
.action-chip[data-kind=default] { color: #ddd; background: #262626; font-weight: 500; }
.button-tools { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 2px 6px; }
.icon-button, .edit-button { border: 0; border-radius: 6px; background: transparent; color: #ddd; min-height: 24px; }
.icon-button { display: grid; place-items: center; width: 28px; padding: 0; }
.edit-button { font-size: 12px; padding: 0 4px; }
.edit-button[aria-expanded=true] { color: var(--accent); }
.button-editor { min-width: 0; margin: 0 0 10px; padding: 8px 10px 10px; border: 0; border-radius: 10px; background: #181818; }
.button-editor .setting-row { min-height: 40px; }
.button-editor .button-explain { margin: 4px 0 8px; }
.add-arg { margin-top: 4px; }
</style>
