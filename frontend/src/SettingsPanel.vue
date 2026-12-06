<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Mic, RotateCcw, Volume2 } from '@lucide/vue'
import CalendarPanel from './CalendarPanel.vue'
import EqSlider from './EqSlider.vue'
import UiSelect from './UiSelect.vue'
import { api } from './devices'
import { closeHintState, hintKey, openHintState } from './camera-hints'
import { language, t } from './i18n'
import type { DeviceId } from './devices'

interface Setting {
  key: string
  label: string
  kind: 'choice' | 'switch' | 'range' | 'action'
  value: number
  minimum: number
  maximum: number
  step: number
  unit: string
  options: { value: number; label: string }[]
  disabled: boolean
}
interface Page { controls: Setting[]; unavailable: string | null }

const props = defineProps<{ device: DeviceId; updated: Date | null; dockName?: string }>()
const emit = defineEmits<{ changed: [] }>()
const controls = ref<Setting[]>([])
const drafts = ref<Record<string, number>>({})
const rowMessages = ref<Record<string, { text: string; error: boolean }>>({})
const readFailure = ref('')
const hasRead = ref(false)
const working = ref(false)
const statusKey = ref('')
const nameDraft = ref('')
const failedDefaults = ref<string[]>([])
const activeDefault = ref('')
const queue = new Map<string, number>()
const lifetime = new AbortController()
let timer = 0
let version = 0
let reading = false

const mouseKeys = ['dpi', 'ratchet', 'threshold', 'wheel_reverse', 'wheel_high', 'thumb_reverse']
const keyboardKeys = ['fn_swap', 'backlight', 'light_level', 'backlight_hands_out', 'backlight_hands_in', 'backlight_power']
const openHint = ref('')
function hintEscape(event: KeyboardEvent, key: string) {
  if (openHint.value !== key) return
  // Close only the hint: the window-level Escape handler would hide the whole panel.
  event.preventDefault()
  event.stopPropagation()
  openHint.value = closeHintState(openHint.value, key)
}
const cameraKeys = ['v4l2_00980900', 'v4l2_00980901', 'v4l2_00980902', 'v4l2_0098091b', 'v4l2_009a090c', 'v4l2_00980918']
const audioKeys = ['volume_sink', 'mute_sink', 'volume_source', 'mute_source']
const eqKeys = ['eq_band_1', 'eq_band_2', 'eq_band_3', 'eq_band_4', 'eq_band_5']
const defaultKeys = ['default_sink', 'default_source']
const headsetKeys = ['capture_level', 'capture_mute']
const locale = computed(() => language.value === 'uk' ? 'uk-UA' : 'en-GB')
const format = computed(() => new Intl.NumberFormat(locale.value))

function ordered(keys: string[]) {
  return keys.flatMap(key => controls.value.find(item => item.key === key) ?? [])
}
function remaining(keys: string[]) {
  return controls.value.filter(item => !keys.includes(item.key))
}

const defaults = computed(() => ordered(defaultKeys))
const bands = computed(() => ordered(eqKeys))
const manualConfirmed = computed(() => controls.value.find(item => item.key === 'backlight')?.value === 3)
const delaysAvailable = computed(() => controls.value.find(item => item.key === 'backlight')?.value !== 255)
const delayKeys = ['backlight_hands_out', 'backlight_hands_in', 'backlight_power']
const groups = computed(() => {
  if (props.device === 'dock') return [
    { id: 'audio', title: t('settings.audio'), items: ordered(audioKeys) },
    { id: 'equalizer', title: t('settings.equalizer'), items: ordered(['eq_preset']) },
    { id: 'calendar', title: '', items: [] },
    { id: 'pcm', title: '', items: [] },
    { id: 'name', title: '', items: [] },
    { id: 'profile', title: '', items: ordered(['profile']) },
    { id: 'headset', title: 'Headset', items: ordered(headsetKeys) },
    { id: 'sound-test', title: '', items: [] },
    { id: 'extra', title: '', items: remaining([...audioKeys, ...defaultKeys, 'eq_preset', ...eqKeys, 'profile', ...headsetKeys]) }
  ]
  if (props.device === 'camera') return [
    { id: 'camera-main', title: '', items: ordered(cameraKeys) },
    { id: 'camera-extra', title: '', items: remaining(cameraKeys) },
    { id: 'camera-reset', title: '', items: [] }
  ]
  const keys = props.device === 'mouse' ? mouseKeys : keyboardKeys
  return [{ id: 'daily', title: t('settings.now'), items: [...ordered(keys), ...remaining(keys)] }]
})

function value(item: Setting) {
  return drafts.value[item.key] ?? item.value
}
function percent(item: Setting) {
  return item.maximum === item.minimum ? '0%' : (100 * (value(item) - item.minimum) / (item.maximum - item.minimum)) + '%'
}
function displayValue(item: Setting) {
  return format.value.format(value(item)) + (item.unit === '%' ? '%' : item.unit ? ' ' + item.unit : '')
}
function direction(key: string) {
  return t(key === 'default_sink' ? 'settings.output' : 'settings.input')
}
function outcome(key: string, text: string, error = false) {
  statusKey.value = key
  rowMessages.value[key] = { text, error }
}

async function read() {
  if (working.value || reading || queue.size || lifetime.signal.aborted) return
  const started = version
  reading = true
  try {
    const { data } = await api.get<Page>(props.device + '/settings', { signal: lifetime.signal })
    if (started !== version || lifetime.signal.aborted) return
    if (!data.unavailable) controls.value = data.controls
    readFailure.value = data.unavailable ?? ''
  } catch {
    if (!lifetime.signal.aborted && started === version) readFailure.value = t('settings.readFailed')
  } finally {
    if (!lifetime.signal.aborted) hasRead.value = true
    reading = false
  }
}

function edit(setting: Setting, next: number) {
  if (setting.disabled || (setting.key === 'light_level' && !manualConfirmed.value) || (delayKeys.includes(setting.key) && !delaysAvailable.value)) return
  statusKey.value = setting.key
  version++
  queue.set(setting.key, next)
  drafts.value[setting.key] = next
  delete rowMessages.value[setting.key]
  window.clearTimeout(timer)
  timer = window.setTimeout(flush, setting.kind === 'range' ? 150 : 0)
}

async function write(key: string, next: number) {
  const { data } = await api.put<Page>(props.device, { key, value: next }, { signal: lifetime.signal })
  if (data.unavailable) throw new Error(data.unavailable)
  controls.value = data.controls
  readFailure.value = ''
  return data.controls.find(control => control.key === key)
}

async function flush() {
  if (working.value || lifetime.signal.aborted) return
  working.value = true
  let failed = false
  try {
    while (queue.size && !lifetime.signal.aborted) {
      const [key, next] = queue.entries().next().value!
      queue.delete(key)
      statusKey.value = key
      try {
        const actual = await write(key, next)
        if (!lifetime.signal.aborted && !queue.has(key)) {
          delete drafts.value[key]
          const label = actual?.options.find(option => option.value === actual.value)?.label
            ?? (actual?.kind === 'switch' ? t(actual.value ? 'settings.on' : 'settings.off') : actual && displayValue(actual))
          outcome(key, actual && actual.kind !== 'action' && label ? actual.label + ' — ' + label : t('settings.changeConfirmed'))
        }
      } catch (error) {
        failed = true
        if (!lifetime.signal.aborted && !queue.has(key)) {
          delete drafts.value[key]
          outcome(key, error instanceof Error ? error.message : t('settings.writeUnconfirmed'), true)
        }
      }
    }
    if (!lifetime.signal.aborted) emit('changed')
  } finally {
    working.value = false
    if (failed) void read()
  }
}

async function setDefaults() {
  if (working.value) return
  const keys = failedDefaults.value.length ? [...failedDefaults.value] : defaults.value.filter(item => !item.disabled).map(item => item.key)
  working.value = true
  version++
  const failures: string[] = []
  try {
    for (const key of keys) {
      if (lifetime.signal.aborted) return
      activeDefault.value = key
      try {
        await write(key, 1)
        outcome(key, t('settings.defaults.confirmed', { direction: direction(key) }))
      } catch (error) {
        if (lifetime.signal.aborted) return
        failures.push(key)
        outcome(key, direction(key) + ' · ' + (error instanceof Error ? error.message : t('settings.actionUnconfirmed')), true)
      }
    }
    failedDefaults.value = failures
    emit('changed')
  } finally {
    activeDefault.value = ''
    working.value = false
    if (queue.size) void flush()
  }
}

async function dockAction(key: 'dock-name' | 'sound' | 'microphone') {
  if (working.value) return
  statusKey.value = key
  working.value = true
  version++
  const config = { signal: lifetime.signal }
  try {
    const { data } = key === 'dock-name'
      ? await api.put<{ unavailable: string | null; message: string }>('dock/name', { name: nameDraft.value.trim() }, config)
      : await api.post<{ unavailable: string | null; message: string }>(key === 'sound' ? 'dock/test-sound' : 'dock/test-microphone', {}, config)
    if (data.unavailable) throw new Error(data.unavailable)
    outcome(key, data.message)
    emit('changed')
  } catch (error) {
    if (!lifetime.signal.aborted) outcome(key, error instanceof Error ? error.message : t('settings.actionUnconfirmed'), true)
  } finally {
    working.value = false
    if (queue.size) void flush()
  }
}

async function resetCamera() {
  if (working.value) return
  statusKey.value = 'camera-reset'
  working.value = true
  version++
  queue.clear()
  drafts.value = {}
  try {
    const { data } = await api.post<Page>('camera/reset', {}, { signal: lifetime.signal })
    if (data.unavailable) throw new Error(data.unavailable)
    controls.value = data.controls
    outcome('camera-reset', t('settings.camera.resetDone'))
    emit('changed')
  } catch (error) {
    if (!lifetime.signal.aborted) outcome('camera-reset', error instanceof Error ? error.message : t('settings.camera.resetUnconfirmed'), true)
  } finally {
    working.value = false
  }
}

function rowStatus(key: string) {
  if (statusKey.value === key && working.value) return t(key === 'microphone' ? 'settings.mic.recording' : 'app.applying')
  return rowMessages.value[key]?.text
}

watch(() => props.dockName, value => { if (value !== undefined) nameDraft.value = value }, { immediate: true })
onMounted(read)
watch(() => props.updated, read)
onBeforeUnmount(() => { window.clearTimeout(timer); lifetime.abort() })
</script>

<template>
  <div v-if="!hasRead" class="panel skeletons" role="status">
    <span class="sr-only">{{ t('settings.reading') }}</span>
    <div v-for="n in 4" :key="n" class="skeleton"></div>
  </div>
  <div v-if="readFailure" role="alert" class="notice">{{ readFailure }}
    <button class="refresh" type="button" :disabled="working" @click="read">{{ t('app.retry') }}</button>
  </div>

  <template v-for="group in groups" :key="group.id">
    <CalendarPanel v-if="group.id === 'calendar'" />
    <section v-else-if="group.id === 'pcm' && $slots.pcm" class="panel pcm-card"><slot name="pcm" /></section>
    <section v-else-if="group.id === 'name' && dockName !== undefined" class="panel">
      <form class="setting-row rename" @submit.prevent="dockAction('dock-name')">
        <label for="edit-dock-name">{{ t('settings.dockName') }}</label>
        <input id="edit-dock-name" v-model="nameDraft" type="text" maxlength="31" autocomplete="off" spellcheck="false">
        <button class="refresh" type="submit" :disabled="working || !nameDraft.trim() || nameDraft.trim() === dockName">{{ t('settings.rename') }}</button>
        <span v-if="rowStatus('dock-name')" class="row-status" role="status">{{ rowStatus('dock-name') }}</span>
      </form>
    </section>
    <section v-else-if="group.id === 'sound-test'" class="panel">
      <div class="setting-row">
        <button class="refresh" type="button" :disabled="working" @click="dockAction('sound')">
          <Volume2 :size="16" aria-hidden="true" /> {{ t('settings.testSound') }}
        </button>
        <button class="refresh" type="button" :disabled="working" @click="dockAction('microphone')">
          <Mic :size="16" aria-hidden="true" /> {{ t('settings.testMic') }}
        </button>
        <span v-if="rowStatus('sound')" class="row-status" :class="{ 'row-error': rowMessages.sound?.error }" role="status">{{ rowStatus('sound') }}</span>
        <span v-if="rowStatus('microphone')" class="row-status" :class="{ 'row-error': rowMessages.microphone?.error }" role="status">{{ rowStatus('microphone') }}</span>
      </div>
    </section>
    <section v-else-if="group.id === 'camera-reset' && controls.length" class="panel">
      <div class="setting-row">
        <button class="refresh" type="button" :disabled="working" @click="resetCamera">
          <RotateCcw :size="16" aria-hidden="true" /> {{ t('settings.camera.reset') }}
        </button>
        <span v-if="rowStatus('camera-reset')" class="row-status" :class="{ 'row-error': rowMessages['camera-reset']?.error }" role="status">{{ rowStatus('camera-reset') }}</span>
      </div>
    </section>
    <template v-else-if="group.items.length || group.id === 'audio' && defaults.length || group.id === 'equalizer' && bands.length">
      <h2 v-if="group.title" class="section-title">{{ group.title }}</h2>
      <div class="panel">
        <div v-for="item in group.items" :key="item.key" class="setting-row"
          :class="{ stack: item.kind === 'range' && !(item.key === 'light_level' && !manualConfirmed) && !(delayKeys.includes(item.key) && !delaysAvailable) || item.key === 'ratchet' || item.key === 'backlight' }">
          <template v-if="item.key === 'light_level' && !manualConfirmed">
            <span>{{ item.label }}</span><small class="muted">{{ t('settings.manualOnly') }}</small>
          </template>
          <template v-else-if="delayKeys.includes(item.key) && !delaysAvailable">
            <span>{{ item.label }}</span><small class="muted">{{ t('settings.backlightOnly') }}</small>
          </template>
          <template v-else-if="item.kind === 'range'">
            <div class="setting-value">
              <label :for="'edit-' + item.key">{{ item.label }}</label>
              <button v-if="hintKey(item.key)" type="button" class="hint-info" :aria-label="t('camera.hint.label', { name: item.label })"
              :aria-expanded="openHint === item.key" :aria-describedby="openHint === item.key ? 'hint-' + item.key : undefined"
              @mouseenter="openHint = openHintState(openHint, item.key)" @focus="openHint = openHintState(openHint, item.key)"
              @click="openHint = openHintState(openHint, item.key)" @mouseleave="openHint = closeHintState(openHint, item.key)"
              @blur="openHint = closeHintState(openHint, item.key)" @keydown.esc="hintEscape($event, item.key)">i</button>
              <output :for="'edit-' + item.key" class="value">{{ displayValue(item) }}</output>
            </div>
            <input :id="'edit-' + item.key" type="range" :min="item.minimum" :max="item.maximum" :step="item.step"
              :disabled="item.disabled" :value="value(item)" :style="{ '--fill': percent(item) }"
              @input="edit(item, ($event.target as HTMLInputElement).valueAsNumber)">
          </template>
          <template v-else-if="item.key === 'ratchet' || item.key === 'backlight'">
            <span :id="'label-' + item.key">{{ item.label }}</span>
            <div class="segments" role="group" :aria-labelledby="'label-' + item.key">
              <button v-for="option in item.options" :key="option.value" type="button"
                :aria-pressed="value(item) === option.value" :disabled="item.disabled"
                @click="edit(item, option.value)">{{ option.label }}</button>
            </div>
          </template>
          <template v-else-if="item.kind === 'choice'">
            <label :for="'edit-' + item.key">{{ item.label }}</label>
            <button v-if="hintKey(item.key)" type="button" class="hint-info" :aria-label="t('camera.hint.label', { name: item.label })"
              :aria-expanded="openHint === item.key" :aria-describedby="openHint === item.key ? 'hint-' + item.key : undefined"
              @mouseenter="openHint = openHintState(openHint, item.key)" @focus="openHint = openHintState(openHint, item.key)"
              @click="openHint = openHintState(openHint, item.key)" @mouseleave="openHint = closeHintState(openHint, item.key)"
              @blur="openHint = closeHintState(openHint, item.key)" @keydown.esc="hintEscape($event, item.key)">i</button>
            <UiSelect :id="'edit-' + item.key" :model-value="value(item)" :options="item.options" :disabled="item.disabled"
              @change="edit(item, $event as number)" />
          </template>
          <template v-else-if="item.kind === 'switch'">
            <span :id="'label-' + item.key">{{ item.label }}</span>
            <button v-if="hintKey(item.key)" type="button" class="hint-info" :aria-label="t('camera.hint.label', { name: item.label })"
              :aria-expanded="openHint === item.key" :aria-describedby="openHint === item.key ? 'hint-' + item.key : undefined"
              @mouseenter="openHint = openHintState(openHint, item.key)" @focus="openHint = openHintState(openHint, item.key)"
              @click="openHint = openHintState(openHint, item.key)" @mouseleave="openHint = closeHintState(openHint, item.key)"
              @blur="openHint = closeHintState(openHint, item.key)" @keydown.esc="hintEscape($event, item.key)">i</button>
            <button type="button" class="switch" :aria-labelledby="'label-' + item.key" :aria-pressed="Boolean(value(item))"
              :disabled="item.disabled" @click="edit(item, Number(!value(item)))"></button>
          </template>
          <button v-else class="refresh" type="button" :disabled="working || item.disabled" @click="edit(item, 1)">{{ item.label }}</button>
          <span v-if="openHint === item.key && hintKey(item.key)" :id="'hint-' + item.key" role="tooltip" class="hint-tip">{{ t(hintKey(item.key)!) }}</span>
          <span v-if="rowStatus(item.key)" class="row-status" :class="{ 'row-error': rowMessages[item.key]?.error }" role="status">{{ rowStatus(item.key) }}</span>
        </div>
        <div v-if="group.id === 'audio' && defaults.length" class="setting-row">
          <span>{{ defaults.length === 2 ? t('settings.defaults.both') : defaults[0]?.key === 'default_sink' ? t('settings.defaults.output') : t('settings.defaults.input') }}</span>
          <button class="refresh" type="button" :disabled="working || (!failedDefaults.length && defaults.every(item => item.disabled))" @click="setDefaults">
            {{ failedDefaults.length === 1 ? t('settings.defaults.retryDirection', { direction: direction(failedDefaults[0]!).toLocaleLowerCase(locale) })
              : failedDefaults.length ? t('settings.defaults.retry') : defaults.length === 2 ? t('settings.defaults.makeDefault') : defaults[0]?.label }}
          </button>
          <template v-for="key in defaultKeys" :key="key">
            <span v-if="activeDefault === key || rowMessages[key]" class="row-status" :class="{ 'row-error': activeDefault !== key && rowMessages[key]?.error }" role="status">
              {{ activeDefault === key ? direction(key) + ' · ' + t('app.applying') : rowMessages[key]?.text }}
            </span>
          </template>
        </div>
        <div v-if="group.id === 'equalizer' && bands.length" class="setting-row equalizer">
          <div v-for="item in bands" :key="item.key" class="eq-band">
            <EqSlider :model-value="value(item)" :min="item.minimum" :max="item.maximum" :step="item.step"
              :label="item.label" :disabled="item.disabled" @update:model-value="edit(item, $event)" />
            <output class="eq-value">{{ value(item) > 0 ? '+' : '' }}{{ value(item) }}</output>
            <span class="eq-name">{{ item.label.replace(/^[^:]+:\s*/, '') }}</span>
          </div>
          <template v-for="item in bands" :key="item.key">
            <span v-if="rowStatus(item.key)" class="row-status" :class="{ 'row-error': rowMessages[item.key]?.error }" role="status">{{ rowStatus(item.key) }}</span>
          </template>
        </div>
      </div>
    </template>
  </template>
</template>
