<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { X } from '@lucide/vue'
import mouseTop from './assets/schemes/mx-master-3s-top.svg?raw'
import mouseLeft from './assets/schemes/mx-master-3s-left.svg?raw'
import keyboardTop from './assets/schemes/mx-keys-s-top.svg?raw'
import { explain, located, viewFor } from './control-catalog'
import { t } from './i18n'
import { localizeScheme } from './scheme-i18n'

const props = defineProps<{ device: 'mouse' | 'keyboard'; cid: string | null; label: string; pinned: boolean; modal: boolean }>()
const emit = defineEmits<{ close: []; select: [cid: string] }>()

const root = ref<HTMLElement>()
const figure = ref<HTMLElement>()
const closeButton = ref<HTMLButtonElement>()
const view = ref<'top' | 'left'>('top')
const cidPattern = /^[0-9A-F]{4}$/

const startView = () => (props.device === 'mouse' && props.cid && viewFor(props.device, props.cid) === 'left' ? 'left' : 'top')
const markup = computed(() => localizeScheme(props.device === 'keyboard' ? keyboardTop : view.value === 'left' ? mouseLeft : mouseTop))
const known = computed(() => !!props.cid && located(props.device, props.cid))
const title = computed(() => t(props.device === 'mouse' ? 'scheme.title.mouse' : 'scheme.title.keyboard'))

// Після кожної вставки SVG: виділити лише відомий CID поточного вигляду.
function highlight() {
  const svg = figure.value?.querySelector('svg')
  if (!svg) return
  svg.setAttribute('role', 'group')
  for (const part of svg.querySelectorAll('[data-cid]')) part.classList.remove('is-active')
  const cid = props.cid ?? ''
  if (!cidPattern.test(cid) || !located(props.device, cid)) return
  const part = svg.querySelector(`[data-cid="${cid}"]`)
  if (!part) return
  part.classList.add('is-active')
  const canvas = figure.value
  if (props.device === 'keyboard' && canvas && canvas.scrollWidth > canvas.clientWidth) {
    const bounds = part.getBoundingClientRect()
    const frame = canvas.getBoundingClientRect()
    canvas.scrollLeft += bounds.left - frame.left + (bounds.width - canvas.clientWidth) / 2
  }
}

function parts() {
  return [...(figure.value?.querySelectorAll<SVGGElement>('.part') ?? [])]
}

function partKeydown(event: KeyboardEvent) {
  const part = (event.target as Element).closest<SVGGElement>('.part')
  if (!part) return
  if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
    event.preventDefault()
    const list = parts()
    const step = event.key === 'ArrowRight' ? 1 : -1
    list[(list.indexOf(part) + step + list.length) % list.length]?.focus()
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const cid = part.dataset.cid
    if (cid) emit('select', cid)
  }
}

function partClick(event: MouseEvent) {
  const cid = (event.target as Element).closest<SVGGElement>('.part')?.dataset.cid
  if (cid) emit('select', cid)
}

function tabKeydown(event: KeyboardEvent) {
  if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
  event.preventDefault()
  view.value = view.value === 'top' ? 'left' : 'top'
  void nextTick(() => root.value?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.focus())
}

function trap(event: KeyboardEvent) {
  if (event.key !== 'Tab' || !props.pinned || !props.modal || !root.value) return
  const focusable = [...root.value.querySelectorAll<HTMLElement | SVGElement>('button:not([disabled]), [tabindex="0"]')]
  if (!focusable.length) return
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  const active = document.activeElement
  if (event.shiftKey && (active === first || !root.value.contains(active))) {
    event.preventDefault()
    last?.focus()
  } else if (!event.shiftKey && (active === last || !root.value.contains(active))) {
    event.preventDefault()
    first?.focus()
  }
}

// Escape у фазі перехоплення: схема закривається раніше за редактор рядка.
function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  event.preventDefault()
  event.stopPropagation()
  emit('close')
}

function outside(event: PointerEvent) {
  if (!props.pinned || props.modal || !root.value) return
  const target = event.target as Element | null
  if (!target || root.value.contains(target) || target.closest('[data-scheme-trigger]')) return
  emit('close')
}

function focusDialog() {
  if (props.modal) void nextTick(() => closeButton.value?.focus())
}

watch([() => props.device, () => props.cid], () => { view.value = startView() }, { immediate: true })
watch([markup, () => props.cid], highlight, { flush: 'post' })
watch(() => props.pinned, focusDialog)

onMounted(() => {
  highlight()
  focusDialog()
  document.addEventListener('keydown', escape, true)
  document.addEventListener('pointerdown', outside, true)
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', escape, true)
  document.removeEventListener('pointerdown', outside, true)
})
</script>

<template>
  <div ref="root" class="scheme" :class="{ pinned, sheet: modal }" :data-device="device"
    role="dialog" :aria-modal="modal ? 'true' : undefined"
    :aria-label="title" @keydown="trap">
    <div class="scheme-head">
      <strong>{{ title }}</strong>
      <button v-if="pinned" ref="closeButton" class="refresh scheme-close" type="button" @click="emit('close')">
        <X :size="16" /> {{ t('scheme.close') }}
      </button>
    </div>
    <div v-if="device === 'mouse'" class="scheme-views" role="tablist" :aria-label="t('scheme.views')">
      <button id="scheme-tab-top" type="button" role="tab" :aria-selected="view === 'top'"
        :tabindex="view === 'top' ? 0 : -1" aria-controls="scheme-figure" @click="view = 'top'"
        @keydown="tabKeydown">{{ t('scheme.top') }}</button>
      <button id="scheme-tab-left" type="button" role="tab" :aria-selected="view === 'left'"
        :tabindex="view === 'left' ? 0 : -1" aria-controls="scheme-figure" @click="view = 'left'"
        @keydown="tabKeydown">{{ t('scheme.left') }}</button>
    </div>
    <div id="scheme-figure" ref="figure" class="scheme-figure"
      :role="device === 'mouse' ? 'tabpanel' : undefined"
      :aria-labelledby="device === 'mouse' ? (view === 'top' ? 'scheme-tab-top' : 'scheme-tab-left') : undefined"
      @keydown="partKeydown" @click="partClick" v-html="markup"></div>
    <p v-if="cid" class="scheme-caption" aria-live="polite">
      <template v-if="known"><strong>{{ label }}</strong> <code class="cid">{{ cid }}</code></template>
      <template v-else>{{ explain(device, cid) }}</template>
    </p>
  </div>
</template>

<style scoped>
.scheme {
  position: absolute; z-index: 3; top: calc(100% + 6px); right: 0;
  width: min(380px, 100%); padding: 14px 16px 16px;
  background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
  box-shadow: 0 8px 24px #0008;
}
.scheme[data-device=keyboard] { width: min(760px, 100%); }
.scheme:not(.pinned) { pointer-events: none; }
.scheme-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 36px; font-size: 14px; }
.scheme-close { padding: 6px 10px; }
.scheme-views { display: inline-flex; gap: 4px; margin-top: 10px; padding: 3px; border: 1px solid var(--line); border-radius: 9px; }
.scheme-views button { border: 0; border-radius: 6px; padding: 5px 12px; background: transparent; font-size: 13px; font-weight: 550; }
.scheme-views button[aria-selected=true] { background: var(--tint); color: var(--accent); box-shadow: inset 0 0 0 1px var(--selected-border); }
.scheme-figure { margin-top: 10px; border-radius: 8px; background: #f4f7f4; }
.scheme-figure :deep(svg) { display: block; width: 100%; height: auto; }
.scheme-figure :deep(.part:focus) { outline: none; }
.scheme-figure :deep(.part:focus-visible) { outline: 3px solid #1a6851; outline-offset: 2px; }
.scheme-caption { margin-top: 10px; font-size: 13px; color: var(--ink); display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px; }
.cid { font-family: ui-monospace, monospace; font-size: 12px; color: var(--muted); }
.scheme.sheet {
  position: relative; inset: auto; width: 100%; max-height: min(70vh, 100%);
  overflow: auto; border-radius: 14px 14px 0 0;
}
.scheme[data-device=keyboard] .scheme-figure { overflow-x: auto; }
.scheme[data-device=keyboard] .scheme-figure :deep(svg) { min-width: 640px; }
</style>
