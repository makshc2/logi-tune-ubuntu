<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { actionCards, modelNames, modelNotes, recipeCatalog } from './action-guide-catalog'
import { sameAction } from './button-draft'
import type { GuideRecipe } from './action-guide-catalog'
import type { Action, Device } from './control-catalog'
import { actionSummary, explain } from './control-catalog'
import { useDevices } from './devices'
import ButtonLocator from './ButtonLocator.vue'
import KeyboardMap from './KeyboardMap.vue'
import { keyHint, keyId, keyName } from './key-names'
import { language, t } from './i18n'
import { assignmentErrors, useButtonAssignments } from './useButtonAssignments'

const props = defineProps<{ query: string }>()
const params = new URLSearchParams(props.query)
const requestedDevice = params.get('device')
const kind = params.get('kind')
const context = (requestedDevice === 'mouse' || requestedDevice === 'keyboard') &&
  kind && Object.hasOwn(actionCards, kind) ? requestedDevice : null
const requestedCid = params.get('cid')
const focusCid = ref(context && requestedCid && Object.hasOwn(recipeCatalog[context], requestedCid) ? requestedCid : null)
const inventory = useDevices()
const labels = {
  get mouse() { return t('guide.device.mouse') },
  get keyboard() { return t('guide.device.keyboard') }
}
const filters = ['all', 'mouse', 'keyboard'] as const
const filterLabels = {
  get all() { return t('guide.filter.all') },
  get mouse() { return labels.mouse },
  get keyboard() { return labels.keyboard }
}
const filter = ref<typeof filters[number]>(context ?? 'all')
const search = ref('')
const searchField = ref<HTMLInputElement>()
const expanded = reactive({ mouse: true, keyboard: true })

function modelGuide(device: Device) {
  const ready = () => expanded[device] && !inventory.error &&
    inventory.devices.some(item => item.id === device && item.status === 'ready')
  const assignments = useButtonAssignments(device, ready, () => inventory.updated)
  const { state, available } = assignments
  const rights = reactive(new Map<string, { serial: string; action: Action }>())
  const current = (cid: string) => state.page?.controls.find(control => control.cid === cid)?.action
  watch(() => state.page, page => {
    for (const [cid, right] of rights) {
      if (!page || (page.serial && page.serial !== right.serial) ||
          (!page.unavailable && !sameAction(current(cid), right.action))) rights.delete(cid)
    }
  }, { flush: 'sync' })

  async function apply(cid: string, action: Action) {
    const serial = state.page?.serial
    if (!serial || sameAction(current(cid), action)) return
    if (await assignments.write(cid, action)) rights.set(cid, { serial, action })
  }
  function mayReset(cid: string, recipe: Action) {
    const right = rights.get(cid)
    return available(cid) && right?.serial === state.page?.serial &&
      sameAction(right?.action, recipe) && sameAction(current(cid), recipe)
  }
  function reset(cid: string, recipe: Action) {
    if (mayReset(cid, recipe)) void assignments.write(cid, { kind: 'default' })
  }

  return reactive({ device, ...assignments, current, apply, mayReset, reset })
}

const sections = [modelGuide('mouse'), modelGuide('keyboard')]
function toggle(device: Device) {
  expanded[device] = !expanded[device]
}
function clearSearch() {
  search.value = ''
  searchField.value?.focus()
}
function describe(action?: Action) {
  if (!action) return t('guide.noData')
  if (action.kind === 'command') {
    const [path, ...args] = action.argv
    return [path, ...args.map((arg, i) => t('guide.argument', { n: i + 1, value: arg }))].join(' · ')
  }
  return actionSummary(action)
}
const openTip = ref<string | null>(null)
function chordKeys(action: Action) {
  if (action.kind !== 'keys') return []
  return action.codes.flatMap(code => {
    const id = keyId(code)
    return id ? [{ id, name: keyName(id), hint: keyHint(id) }] : []
  })
}
function setTip(id: string, open: boolean) {
  if (open) openTip.value = id
  else if (openTip.value === id) openTip.value = null
}
const recipes = computed(() => {
  const locale = language.value === 'uk' ? 'uk-UA' : 'en-GB'
  const needle = search.value.trim().toLocaleLowerCase(locale)
  return Object.fromEntries(sections.map(({ device }) => [
    device,
    filter.value !== 'all' && filter.value !== device ? [] : Object.entries(recipeCatalog[device])
      .filter(([cid]) => !focusCid.value || cid === focusCid.value)
      .map(([cid, list]) => ({
        cid,
        items: list.filter(recipe => !needle || [recipe.title, recipe.description, describe(recipe.action), cid]
          .some(text => text.toLocaleLowerCase(locale).includes(needle)))
      }))
      .filter(group => group.items.length)
  ])) as Record<Device, { cid: string; items: GuideRecipe[] }[]>
})
const noResults = computed(() => sections.every(({ device }) => !recipes.value[device].length))
onMounted(() => {
  if (context) document.getElementById('action-card-' + kind)?.focus()
})
</script>

<template>
  <header class="screen-title guide-title">
    <div>
      <a v-if="focusCid && context" class="nav-button back" :href="'#' + context + '/buttons'">{{ t('guide.backToButtons') }}</a>
      <h1>{{ t('app.nav.guide') }}</h1><p class="muted">{{ t('guide.subtitle') }}</p></div>
  </header>
  <div v-if="!focusCid" class="guide-search">
    <input ref="searchField" v-model="search" type="search" :aria-label="t('guide.search.label')"
      :placeholder="t('guide.search.placeholder')" />
  </div>
  <p v-if="focusCid" class="focus-note" role="status">
    {{ t('guide.focus.note') }}
    <button type="button" class="refresh" @click="focusCid = null">{{ t('guide.focus.showAll') }}</button>
  </p>
  <div v-if="!focusCid" class="guide-filters" role="group" :aria-label="t('guide.device.group')">
    <button v-for="item in filters" :key="item" type="button" :aria-pressed="filter === item" @click="filter = item">
      {{ filterLabels[item] }}
    </button>
  </div>
  <div v-if="noResults" class="panel guide-empty" role="status">
    {{ t('guide.empty') }}
    <button class="refresh" type="button" @click="clearSearch">{{ t('guide.search.clear') }}</button>
  </div>
  <section v-for="section in sections" v-show="!focusCid || section.device === context" :key="section.device" :data-device="section.device" class="model">
    <h2 class="section-title">
      <button v-if="filter === 'all' || filter === section.device" type="button" class="model-toggle"
        :aria-expanded="expanded[section.device]" :aria-controls="'recipes-' + section.device" @click="toggle(section.device)">
        {{ labels[section.device] }} · {{ modelNames[section.device] }}
        <span aria-hidden="true">{{ expanded[section.device] ? '−' : '+' }}</span>
      </button>
      <span v-else>{{ labels[section.device] }} · {{ modelNames[section.device] }}</span>
    </h2>
    <div v-show="expanded[section.device] && (filter === 'all' || filter === section.device)" :id="'recipes-' + section.device" class="recipe-list">
      <p v-if="!focusCid" class="model-note">{{ modelNotes[section.device] }}</p>
      <p v-if="section.state.page?.warning" class="notice">{{ section.state.page.warning }}</p>
      <p v-if="section.state.page?.injection === 'denied'" class="notice">{{ t('guide.injection.denied') }}</p>
      <p v-else-if="section.state.page?.injection === 'ready'">{{ t('guide.injection.ready') }}</p>
      <p v-if="section.state.page?.unavailable" role="status" class="notice">{{ section.state.page.unavailable }}</p>
      <div v-if="section.error" role="alert" class="notice">{{ assignmentErrors[section.error] }}
        <button v-if="section.error === 'read'" type="button" class="refresh" @click="section.read">{{ t('app.retry') }}</button>
      </div>
      <p v-if="section.savedCid" role="status" class="action-result">{{ t('guide.saved') }}</p>
      <section v-for="group in recipes[section.device]" :key="group.cid" :data-cid-group="group.cid" class="button-group">
        <h3 class="group-title"><ButtonLocator :device="section.device" :cid="group.cid" :owner="labels[section.device]" /></h3>
        <p class="group-explain">{{ explain(section.device, group.cid) }}</p>
        <template v-for="recipe in group.items" :key="group.cid + recipe.title">
        <article :data-cid="group.cid" class="recipe">
          <header><h4>{{ recipe.title }}</h4></header>
          <p class="proposal"><span class="sr-only">{{ t('guide.proposed') }}</span>{{ describe(recipe.action) }}</p>
          <ul v-if="chordKeys(recipe.action).length" class="key-names" :aria-label="t('guide.chordKeys')">
            <li v-for="key in chordKeys(recipe.action)" :key="key.id"
              @mouseenter="setTip(group.cid + recipe.title + key.id, true)" @mouseleave="setTip(group.cid + recipe.title + key.id, false)">
              <kbd>{{ key.name }}</kbd>
              <button type="button" class="key-info" :aria-label="t('guide.keyWhere', { name: key.name })"
                :aria-expanded="openTip === group.cid + recipe.title + key.id" :aria-describedby="'tip-' + group.cid + recipe.title + key.id"
                @click="setTip(group.cid + recipe.title + key.id, true)"
                @focus="setTip(group.cid + recipe.title + key.id, true)" @blur="setTip(group.cid + recipe.title + key.id, false)"
                @keydown.esc="setTip(group.cid + recipe.title + key.id, false)">i</button>
              <div v-if="openTip === group.cid + recipe.title + key.id" :id="'tip-' + group.cid + recipe.title + key.id" role="tooltip" class="key-tip">
                <KeyboardMap :key-id="key.id" />
                <span>{{ key.name }}<template v-if="key.hint"> — {{ key.hint }}</template></span>
              </div>
            </li>
          </ul>
          <p>{{ recipe.description }}</p>
          <p v-if="recipe.note" class="caution">{{ recipe.note }}</p>
          <p v-if="section.current(group.cid)">{{ t('guide.current', { action: describe(section.current(group.cid)) }) }}</p>
          <template v-if="sameAction(section.current(group.cid), recipe.action)">
            <p>{{ t('guide.assigned') }}</p>
            <template v-if="section.mayReset(group.cid, recipe.action)">
              <p>{{ t('guide.resetNote') }}</p>
              <button type="button" class="refresh" @click="section.reset(group.cid, recipe.action)">{{ t('guide.reset') }}</button>
            </template>
          </template>
          <template v-else>
            <p v-if="section.current(group.cid) && section.current(group.cid)?.kind !== 'default'">{{ t('guide.replaces') }}</p>
            <button type="button" class="refresh" :disabled="!section.available(group.cid)"
              @click="section.apply(group.cid, recipe.action)">{{ t('guide.apply') }}</button>
          </template>
        </article>
        </template>
      </section>
    </div>
  </section>
  <h2 class="section-title">{{ focusCid ? t('guide.types.focused') : t('guide.types.all') }}</h2>
  <section class="action-types">
    <div class="card-grid">
      <article v-for="(card, type) in actionCards" v-show="!focusCid || type === kind" :key="type" class="guide-card">
        <h3 :id="'action-card-' + type" tabindex="-1">{{ card.title }}</h3>
        <p>{{ card.result }}</p>
        <p>{{ card.useCase }}</p>
        <p><strong>{{ t('guide.example') }}</strong> {{ card.example }}</p>
        <p class="caution">{{ card.caution }}</p>
      </article>
    </div>
  </section>
</template>

<style scoped>
.guide-title { margin-bottom: 8px; }
.back { margin-bottom: 8px; }
.guide-title p { font-size: 12px; }
.guide-search { margin: 0 12px 8px; }
.guide-search input { width: 100%; height: 36px; border-color: var(--line); border-radius: 10px; padding: 0 12px; background: var(--surface); }
.guide-filters { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 12px 8px; }
.guide-filters button { border: 1px solid var(--line); border-radius: 99px; min-height: 28px; padding: 0 10px; background: transparent; font-size: 12px; color: var(--muted); }
.guide-filters button[aria-pressed=true] { border-color: var(--selected-border); background: var(--tint); color: var(--accent); }
.guide-empty { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; padding-block: 8px; font-size: 13px; }
.model-toggle { width: 100%; min-height: 24px; display: flex; justify-content: space-between; align-items: center; padding: 0; border: 0; color: inherit; background: transparent; font: inherit; text-align: left; text-transform: inherit; letter-spacing: inherit; }
.recipe-list, .action-types { margin: 0 12px; }
.recipe, .guide-card { background: var(--surface); border-radius: 12px; padding: 10px 12px; margin-bottom: 8px; }
.recipe header { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 4px 8px; }
.recipe header > span { color: var(--muted); font-size: 11px; }
.recipe h4, .guide-card h3 { margin: 0; font-size: 14px; overflow-wrap: anywhere; }
.recipe p, .guide-card p, .model-note { font-size: 12.5px; color: var(--muted); line-height: 1.4; margin-block: 4px; overflow-wrap: anywhere; }
.recipe .proposal { color: var(--accent); font-size: 13px; font-weight: 650; }
.recipe button { margin-top: 5px; }
.caution { font-style: italic; }
.button-group { margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--line); }
.button-group:first-of-type { margin-top: 4px; }
.group-title { font-size: 13px; letter-spacing: .02em; margin: 0; }
.group-explain { font-size: 12px; color: var(--muted); margin: 2px 0 8px; }
.focus-note { margin: 0 12px 8px; font-size: 12.5px; color: var(--muted); display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.key-names { display: flex; flex-wrap: wrap; gap: 6px; list-style: none; margin: 6px 0 2px; padding: 0; }
.key-names li { position: relative; display: flex; align-items: center; gap: 4px; }
.key-names kbd { border: 1px solid var(--line); border-radius: 6px; padding: 1px 7px; font: 600 12px inherit; color: var(--text, #eee); background: #262626; }
.recipe .key-info { margin: 0; width: 18px; height: 18px; min-height: 0; padding: 0; border-radius: 50%; border: 1px solid var(--muted); background: transparent; color: var(--muted); font: italic 700 11px serif; line-height: 1; }
.key-tip { position: absolute; z-index: 10; top: calc(100% + 6px); left: 0; width: min(380px, 80vw); padding: 8px; border: 1px solid var(--line); border-radius: 10px; background: #141414; box-shadow: 0 6px 20px #000a; }
.key-tip span { display: block; margin-top: 6px; font-size: 12px; color: var(--muted); }
</style>
