<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { actionCards, modelNames, modelNotes, recipeCatalog } from './action-guide-catalog'
import { sameAction } from './button-draft'
import type { GuideRecipe } from './action-guide-catalog'
import type { Action, Device } from './control-catalog'
import { actionSummary } from './control-catalog'
import { useDevices } from './devices'
import { assignmentErrors, useButtonAssignments } from './useButtonAssignments'

const props = defineProps<{ query: string }>()
const params = new URLSearchParams(props.query)
const requestedDevice = params.get('device')
const kind = params.get('kind')
const context = (requestedDevice === 'mouse' || requestedDevice === 'keyboard') &&
  kind && Object.hasOwn(actionCards, kind) ? requestedDevice : null
const inventory = useDevices()
const labels = { mouse: 'Миша', keyboard: 'Клавіатура' }
const filters = ['all', 'mouse', 'keyboard'] as const
const filterLabels = { all: 'Усі', ...labels }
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
  if (!action) return 'Немає даних'
  if (action.kind === 'command') {
    const [path, ...args] = action.argv
    return [path, ...args.map((arg, i) => `Аргумент ${i + 1}: ${arg}`)].join(' · ')
  }
  return actionSummary(action)
}
const recipes = computed(() => {
  const needle = search.value.trim().toLocaleLowerCase('uk-UA')
  return Object.fromEntries(sections.map(({ device }) => [
    device,
    filter.value !== 'all' && filter.value !== device ? [] : Object.entries(recipeCatalog[device]).flatMap(([cid, list]) =>
      list.filter(recipe => !needle || [recipe.title, recipe.description, describe(recipe.action), cid]
        .some(text => text.toLocaleLowerCase('uk-UA').includes(needle)))
        .map(recipe => ({ cid, recipe }))
    )
  ])) as Record<Device, { cid: string; recipe: GuideRecipe }[]>
})
const noResults = computed(() => sections.every(({ device }) => !recipes.value[device].length))
onMounted(() => {
  if (context) document.getElementById('action-card-' + kind)?.focus()
})
</script>

<template>
  <header class="screen-title guide-title">
    <div><h1>Довідник дій</h1><p class="muted">Рецепти для кнопок, що вже є</p></div>
  </header>
  <div class="guide-search">
    <input ref="searchField" v-model="search" type="search" aria-label="Пошук рецептів"
      placeholder="Пошук: вкладка, звук, знімок…" />
  </div>
  <div class="guide-filters" role="group" aria-label="Пристрій">
    <button v-for="item in filters" :key="item" type="button" :aria-pressed="filter === item" @click="filter = item">
      {{ filterLabels[item] }}
    </button>
  </div>
  <div v-if="noResults" class="panel guide-empty" role="status">
    Рецептів не знайдено
    <button class="refresh" type="button" @click="clearSearch">Очистити пошук</button>
  </div>
  <section v-for="section in sections" :key="section.device" :data-device="section.device" class="model">
    <h2 class="section-title">
      <button v-if="filter === 'all' || filter === section.device" type="button" class="model-toggle"
        :aria-expanded="expanded[section.device]" :aria-controls="'recipes-' + section.device" @click="toggle(section.device)">
        {{ labels[section.device] }} · {{ modelNames[section.device] }}
        <span aria-hidden="true">{{ expanded[section.device] ? '−' : '+' }}</span>
      </button>
      <span v-else>{{ labels[section.device] }} · {{ modelNames[section.device] }}</span>
    </h2>
    <div v-show="expanded[section.device] && (filter === 'all' || filter === section.device)" :id="'recipes-' + section.device" class="recipe-list">
      <p class="model-note">{{ modelNotes[section.device] }}</p>
      <p v-if="section.state.page?.warning" class="notice">{{ section.state.page.warning }}</p>
      <p v-if="section.state.page?.injection === 'denied'" class="notice">Введення клавіш недоступне.
        Комбінації клавіш і медіаклавіші можна зберегти. Стандартна дія, файл стільниці й команда працюють незалежно від віртуальної клавіатури.</p>
      <p v-else-if="section.state.page?.injection === 'ready'">Введення клавіш доступне.</p>
      <p v-if="section.state.page?.unavailable" role="status" class="notice">{{ section.state.page.unavailable }}</p>
      <div v-if="section.error" role="alert" class="notice">{{ assignmentErrors[section.error] }}
        <button v-if="section.error === 'read'" type="button" class="refresh" @click="section.read">Спробувати ще</button>
      </div>
      <p v-if="section.savedCid" role="status" class="action-result">Збережено</p>
        <article v-for="{ cid, recipe } in recipes[section.device]" :key="cid + recipe.title" :data-cid="cid" class="recipe">
          <header><h3>{{ recipe.title }}</h3><span>{{ labels[section.device] }} · <code>{{ cid }}</code></span></header>
          <p class="proposal"><span class="sr-only">Запропонована дія: </span>{{ describe(recipe.action) }}</p>
          <p>{{ recipe.description }}</p>
          <p v-if="recipe.note" class="caution">{{ recipe.note }}</p>
          <p v-if="section.current(cid)">Поточна дія: {{ describe(section.current(cid)) }}</p>
          <template v-if="sameAction(section.current(cid), recipe.action)">
            <p>Уже призначено</p>
            <template v-if="section.mayReset(cid, recipe.action)">
              <p>Скидання поверне штатну поведінку кнопки.</p>
              <button type="button" class="refresh" @click="section.reset(cid, recipe.action)">Повернути стандартну дію</button>
            </template>
          </template>
          <template v-else>
            <p v-if="section.current(cid) && section.current(cid)?.kind !== 'default'">Рецепт замінить поточну власну дію цієї кнопки.</p>
            <button type="button" class="refresh" :disabled="!section.available(cid)"
              @click="section.apply(cid, recipe.action)">Застосувати</button>
          </template>
        </article>
    </div>
  </section>
  <h2 class="section-title">Види дій</h2>
  <section class="action-types">
    <div class="card-grid">
      <article v-for="(card, type) in actionCards" :key="type" class="guide-card">
        <h3 :id="'action-card-' + type" tabindex="-1">{{ card.title }}</h3>
        <p>{{ card.result }}</p>
        <p>{{ card.useCase }}</p>
        <p><strong>Приклад.</strong> {{ card.example }}</p>
        <p class="caution">{{ card.caution }}</p>
      </article>
    </div>
  </section>
</template>

<style scoped>
.guide-title { margin-bottom: 8px; }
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
.recipe header span { color: var(--muted); font-size: 11px; }
.recipe h3, .guide-card h3 { font-size: 14px; overflow-wrap: anywhere; }
.recipe p, .guide-card p, .model-note { font-size: 12.5px; color: var(--muted); line-height: 1.4; margin-block: 4px; overflow-wrap: anywhere; }
.recipe .proposal { color: var(--accent); font-size: 13px; font-weight: 650; }
.recipe button { margin-top: 5px; }
.caution { font-style: italic; }
</style>
