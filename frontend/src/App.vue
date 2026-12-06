<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RefreshCw, Unplug } from '@lucide/vue'
import SettingsPanel from './SettingsPanel.vue'
import ActionGuide from './ActionGuide.vue'
import ButtonsPanel from './ButtonsPanel.vue'
import CameraPreview from './CameraPreview.vue'
import { batteryReading } from './battery'
import panelIcons from './assets/panel-icons.svg?url&no-inline'
import UiSelect from './UiSelect.vue'
import { useDevices } from './devices'
import { language, loadLanguage, preference, savePreference, t } from './i18n'
import type { Preference } from './i18n'
import type { Device, DeviceId, Reading } from './devices'

const inventory = useDevices()
const order = ['mouse', 'keyboard', 'dock', 'camera'] as const
const catalog = {
  mouse: { type: () => t('app.type.mouse'), name: 'MX Master 3S' },
  keyboard: { type: () => t('app.type.keyboard'), name: 'MX Keys S' },
  dock: { type: () => t('app.type.dock'), name: 'Logi Dock' },
  camera: { type: () => t('app.type.camera'), name: 'C920 PRO' }
}
const statusKeys = {
  ready: 'app.status.ready', offline: 'app.status.offline', busy: 'app.status.busy',
  denied: 'app.status.denied', error: 'app.status.error', reading: 'app.status.reading'
} as const
const statuses = (key: keyof typeof statusKeys) => t(statusKeys[key])
const hash = ref(window.location.hash.slice(1))
const guide = computed(() => hash.value.split('?')[0] === 'action-guide')
const buttons = computed(() => hash.value === 'mouse/buttons' || hash.value === 'keyboard/buttons')
const inputDevice = (id: DeviceId | undefined): id is 'mouse' | 'keyboard' => id === 'mouse' || id === 'keyboard'
const chips = computed(() => order.map(id => {
  const device = inventory.devices.find(item => item.id === id)
  const status = inventory.error ? t('app.status.lost') : device ? statuses(device.status)
    : inventory.loading && !inventory.updated ? statuses('reading') : t('app.status.absent')
  return {
    id,
    device,
    status,
    name: device?.name || catalog[id].name,
    battery: inputDevice(id) ? batteryReading(device, status, !!inventory.error) : null
  }
}))
const selected = computed(() => {
  const page = buttons.value ? hash.value.split('/')[0] : hash.value
  return chips.value.find(chip => chip.id === page)
    ?? chips.value.find(chip => chip.device?.status === 'ready')
    ?? chips.value.find(chip => chip.device && chip.device.status !== 'offline')
})
const ready = computed(() => !inventory.error && selected.value?.device?.status === 'ready')
const clock = computed(() => new Intl.DateTimeFormat(language.value === 'uk' ? 'uk-UA' : 'en-GB', { hour: '2-digit', minute: '2-digit' }))
const timestamp = computed(() => inventory.updated && clock.value.format(inventory.updated))
const hosts = computed(() => inputDevice(selected.value?.id)
  ? selected.value?.device?.fields.filter(field => field.group === 'Easy-Switch' || field.key === 'current_host') ?? []
  : [])
const details = computed(() => {
  const groups = new Map<string, Reading[]>()
  if (inventory.error) return groups
  for (const field of selected.value?.device?.fields ?? []) {
    if (hosts.value.includes(field) || field.key === 'battery' || field.key === 'battery_state') continue
    const rows = groups.get(field.group)
    if (rows) rows.push(field)
    else groups.set(field.group, [field])
  }
  return groups
})
const pcm = computed(() => selected.value?.device?.fields.find(field => field.key === 'pcm'))
const titleStatus = computed(() => {
  const detail = selected.value?.id === 'dock' && pcm.value ? 'PCM ' + pcm.value.value
    : selected.value?.device?.fields.find(field => field.key === 'capture_node')?.value
  return [
    selected.value?.status,
    !inventory.error && detail,
    !inventory.error && timestamp.value && t('app.updated', { time: timestamp.value })
  ].filter(Boolean).join(' · ')
})

const viewport = ref<HTMLElement>()
const openButton = ref<HTMLButtonElement>()
const closeButton = ref<HTMLButtonElement>()
const browserPanel = ref(true)
const nativeVisible = ref(true)
const schemeModal = ref(false)
const repairing = ref(false)
const repairMessage = ref('')
const languageError = ref('')
const languageOptions = computed(() => (['auto', 'uk', 'en'] as const).map(value => ({ value, label: t('language.' + value) })))
const controller = new AbortController()
let timer: number | undefined

function defaultName(chip: { id: DeviceId; name: string }) {
  return catalog[chip.id].type() + ' · ' + chip.name
}

function batteryLabel(chip: typeof chips.value[number]) {
  const battery = chip.battery
  if (!battery) return chip.status
  if (battery.percent === null) return battery.state
  return battery.percent + '% · ' + battery.state
}

function hostName(host: Reading) {
  const number = /\d+$/.exec(host.label)?.[0]
  return number && !host.value.startsWith('№ ') ? '№ ' + number + ' · ' + host.value : host.value
}

function getHash() {
  hash.value = window.location.hash.slice(1)
  if (viewport.value) viewport.value.scrollTop = 0
}

async function refresh() {
  if (inventory.loading || controller.signal.aborted) return
  window.clearTimeout(timer)
  await inventory.refresh(controller.signal)
  if (controller.signal.aborted || document.hidden || !nativeVisible.value || !browserPanel.value) return
  const pending = inventory.devices.some((device: Device) => device.status === 'reading')
  timer = window.setTimeout(refresh, pending ? 1200 : 8000)
}

async function changeLanguage(value: string | number) {
  languageError.value = ''
  try {
    await savePreference(value as Preference)
    await refresh()
  } catch {
    languageError.value = t('language.saveFailed')
  }
}

async function repair() {
  if (repairing.value || pcm.value?.numeric_value == null || pcm.value.numeric_value === 99) return
  repairing.value = true
  try {
    repairMessage.value = await inventory.repairPcm(controller.signal)
  } catch {
    repairMessage.value = t('app.pcm.repairFailed')
  } finally {
    repairing.value = false
    void refresh()
  }
}

function nativeVisibility(event: Event) {
  const { visible } = (event as CustomEvent<{ visible: boolean }>).detail ?? {}
  if (typeof visible !== 'boolean') return
  nativeVisible.value = visible
  visibilityChanged()
}

function visibilityChanged() {
  if (document.hidden || !nativeVisible.value || !browserPanel.value) window.clearTimeout(timer)
  else void refresh()
}

function closePanel() {
  const native = window as Window & {
    logiPanel?: { closePanel?: () => void }
    webkit?: { messageHandlers?: { closePanel?: { postMessage: (value: null) => void } } }
  }
  const bridge = native.webkit?.messageHandlers?.closePanel
  if (native.logiPanel?.closePanel) native.logiPanel.closePanel()
  else if (bridge) bridge.postMessage(null)
  else {
    browserPanel.value = false
    window.clearTimeout(timer)
    void nextTick(() => openButton.value?.focus())
  }
}

function showPanel() {
  browserPanel.value = true
  void refresh()
  void nextTick(() => closeButton.value?.focus())
}

function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented || !browserPanel.value || event.isComposing) return
  event.preventDefault()
  closePanel()
}

watch(hash, () => { repairMessage.value = '' })
onMounted(() => {
  void loadLanguage()
  void refresh()
  window.addEventListener('hashchange', getHash)
  window.addEventListener('keydown', escape)
  window.addEventListener('logi-panel-visibility', nativeVisibility)
  document.addEventListener('visibilitychange', visibilityChanged)
})
onBeforeUnmount(() => {
  controller.abort()
  window.clearTimeout(timer)
  window.removeEventListener('hashchange', getHash)
  window.removeEventListener('keydown', escape)
  window.removeEventListener('logi-panel-visibility', nativeVisibility)
  document.removeEventListener('visibilitychange', visibilityChanged)
})
</script>

<template>
  <div class="logi-panel">
    <button v-if="!browserPanel" ref="openButton" class="refresh open-panel" type="button" @click="showPanel">{{ t('app.showPanel') }}</button>
    <template v-else>
      <div class="panel-navigation" :inert="schemeModal">
        <a class="skip" href="#content" @click.prevent="viewport?.focus()">{{ t('app.skip') }}</a>
        <header class="app-header">
          <span class="brand">{{ t('app.brand') }}</span>
          <div class="language-picker">
            <span id="language-label">{{ t('language.label') }}</span>
            <UiSelect id="language-select" :model-value="preference" :options="languageOptions"
              labelledby="language-label" @change="changeLanguage" />
          </div>
          <button ref="closeButton" class="close-panel" type="button" :aria-label="t('app.close')" @click="closePanel">×</button>
        </header>
        <div v-if="languageError" class="notice" role="alert">{{ languageError }}</div>
        <nav :aria-label="t('app.nav.label')">
          <div class="device-grid">
            <a v-for="chip in chips" :key="chip.id" :href="'#' + chip.id"
              class="device-chip" :data-state="!inventory.error && chip.device?.status"
              :aria-current="!guide && selected?.id === chip.id ? 'page' : undefined"
              :aria-label="[defaultName(chip), chip.status, chip.battery && batteryLabel(chip) !== chip.status && batteryLabel(chip)].filter(Boolean).join(' · ')">
              <svg class="nav-icon" aria-hidden="true"><use :href="panelIcons + '#ico-' + chip.id" /></svg>
              <span class="device-copy"><strong>{{ catalog[chip.id].type() }}</strong><small>{{ chip.name }}</small></span>
              <span v-if="chip.battery" class="chip-meter" :data-tone="chip.battery.tone" aria-hidden="true">
                <span>{{ chip.battery.percent === null ? '—' : chip.battery.percent + '%' }}</span>
                <svg class="mini-battery" viewBox="0 0 26 12">
                  <use :href="panelIcons + '#battery-outline'" />
                  <rect v-if="chip.battery.percent" x="2" y="2" :width="19 * chip.battery.percent / 100" height="8" rx="1" fill="currentColor" />
                </svg>
                <svg v-if="chip.battery.charging" class="battery-bolt" aria-hidden="true"><use :href="panelIcons + '#bolt'" /></svg>
              </span>
              <span v-else class="chip-state"><i class="dot" aria-hidden="true"></i>{{ chip.status }}</span>
              <small v-if="chip.battery && (chip.device?.status !== 'ready' || inventory.error)" class="chip-unavailable">{{ chip.status }}</small>
            </a>
          </div>
          <a class="guide-link" href="#action-guide" :aria-current="guide ? 'page' : undefined">
            <svg class="nav-icon" aria-hidden="true"><use :href="panelIcons + '#ico-book'" /></svg> {{ t('app.nav.guide') }}
          </a>
        </nav>
      </div>

      <div class="panel-body">
        <main id="content" ref="viewport" class="panel-scroll" tabindex="-1" :inert="schemeModal">
          <div v-if="inventory.error" class="notice" role="alert">{{ inventory.error }}
            <button class="refresh" type="button" :disabled="inventory.loading" @click="refresh">{{ t('app.retry') }}</button>
          </div>

          <ActionGuide v-if="guide" :key="hash" :query="hash.slice('action-guide'.length)" />

          <template v-else-if="selected && buttons && inputDevice(selected.id)">
            <ButtonsPanel :key="hash" :device="selected.id" :updated="inventory.updated" :model="selected.name"
              :available="ready" @modal="schemeModal = $event" />
          </template>

          <template v-else-if="selected">
            <header class="screen-title">
              <div>
                <h1>{{ selected.name }}</h1>
                <div class="device-status">
                  <span>{{ titleStatus }}</span>
                  <button class="icon-refresh" type="button" :aria-label="t('app.refresh')" :aria-busy="inventory.loading"
                    :disabled="inventory.loading" @click="refresh">
                    <RefreshCw :size="14" :class="{ spin: inventory.loading }" aria-hidden="true" />
                  </button>
                </div>
              </div>
              <div v-if="selected.battery" class="title-meter" :data-tone="selected.battery.tone">
                <strong>{{ selected.battery.percent === null ? '—' : selected.battery.percent + '%' }}</strong>
                <small>{{ selected.battery.state }}</small>
              </div>
            </header>
            <div v-if="!inventory.error && selected.device?.unavailable" class="notice" role="status">{{ selected.device.unavailable }}</div>
            <template v-if="ready">
              <CameraPreview v-if="selected.id === 'camera'" />
              <SettingsPanel :key="selected.id" :device="selected.id" :updated="inventory.updated"
                :dock-name="selected.device?.fields.find(field => field.key === 'dock_name')?.value" @changed="refresh">
                <template v-if="pcm" #pcm>
                  <div class="setting-row pcm-row">
                    <span>{{ t('app.pcm.label') }}</span>
                    <strong class="value">{{ pcm.value }}</strong>
                    <button v-if="pcm.numeric_value != null && pcm.numeric_value !== 99"
                      class="refresh" type="button" :disabled="repairing" @click="repair">{{ t('app.pcm.repair') }}</button>
                    <span v-if="repairing || repairMessage" class="row-status" role="status">{{ repairing ? t('app.applying') : repairMessage }}</span>
                  </div>
                </template>
              </SettingsPanel>
            </template>
            <div v-else-if="selected.status === statuses('reading')" class="panel skeletons" role="status">
              <span class="sr-only">{{ t('app.reading') }}</span>
              <div v-for="n in 4" :key="n" class="skeleton"></div>
            </div>
            <template v-if="inputDevice(selected.id)">
              <template v-if="hosts.length && !inventory.error">
                <h2 class="section-title">Easy-Switch</h2>
                <ul class="panel hosts">
                  <li v-for="host in hosts" :key="host.label" class="host-row">
                    {{ hostName(host) }} <span :class="{ current: host.key === 'current_host' }">{{ host.key === 'current_host' ? t('app.host.current') : t('app.host.viewOnly') }}</span>
                  </li>
                </ul>
              </template>
              <a class="peek" :href="'#' + selected.id + '/buttons'"><strong>{{ t('app.buttons.title') }}</strong>
                <span>{{ selected.id === 'mouse' ? t('app.buttons.mouse') : t('app.buttons.keyboard') }}</span>
              </a>
            </template>
            <details v-if="details.size" class="diagnostics">
              <summary>{{ t('app.details') }}</summary>
              <section v-for="[group, fields] in details" :key="group" class="panel">
                <h2>{{ group }}</h2>
                <dl class="readings">
                  <div v-for="(field, index) in fields" :key="field.label + index">
                    <dt>{{ field.label }}</dt><dd>{{ field.value }}</dd>
                  </div>
                </dl>
              </section>
            </details>
            <details v-if="selected.id === 'dock'" class="diagnostics dock-capabilities">
              <summary>{{ t('app.dock.unsupported') }}</summary>
              <div class="panel">
                <p>{{ t('app.dock.intro') }}</p>
                <ul>
                  <li>{{ t('app.dock.ambient') }}</li>
                  <li>{{ t('app.dock.buttons') }}</li>
                  <li>{{ t('app.dock.audio') }}</li>
                </ul>
                <a href="/docs/dock-protocol.md">{{ t('app.dock.protocol') }}</a>
              </div>
            </details>
          </template>

          <section v-else class="panel empty" role="status">
            <Unplug :size="24" aria-hidden="true" />
            <h2>{{ inventory.error ? t('app.empty.unavailable') : inventory.loading ? t('app.empty.loading') : t('app.empty.none') }}</h2>
            <div v-if="inventory.loading" class="skeletons" aria-hidden="true">
              <div v-for="n in 4" :key="n" class="skeleton"></div>
            </div>
            <p v-if="!inventory.error && !inventory.loading">{{ t('app.empty.hint') }}</p>
            <button class="refresh" type="button" :aria-busy="inventory.loading" :disabled="inventory.loading" @click="refresh">{{ t('app.refresh') }}</button>
          </section>
        </main>
        <div id="scheme-layer" class="scheme-layer"></div>
      </div>
    </template>
  </div>
</template>
