<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from './i18n'
import { localizeScheme } from './scheme-i18n'
import mouseTop from './assets/schemes/mx-master-3s-top.svg?raw'
import mouseLeft from './assets/schemes/mx-master-3s-left.svg?raw'
import keyboardTop from './assets/schemes/mx-keys-s-top.svg?raw'

const props = defineProps<{ device: 'mouse' | 'keyboard'; cid: string; owner: string }>()
const sources = props.device === 'keyboard' ? [keyboardTop] : [mouseTop, mouseLeft]
const open = ref(false)
const uid = `locator-${props.device}-${props.cid}-${Math.random().toString(36).slice(2, 7)}`

const found = computed(() => {
  const marker = `data-cid="${props.cid}"`
  const svg = sources.map(source => localizeScheme(source)).find(source => source.includes(marker))
  const label = svg?.match(new RegExp(`${marker}[^>]*aria-label="([^"]*)"`))?.[1]
  if (!svg || !label) return null
  const markup = svg
    .replace(/ aria-labelledby="[^"]*"/, '')
    .replace(/ id="[^"]*"/g, '')
    .replace(/ tabindex="0"/g, '')
    .replace(/ role="button"/g, '')
    .replace(new RegExp(`class="part"( tabindex="0")? ${marker}`), `class="part is-active" ${marker}`)
  return { label, name: label.split(' (')[0]!, markup }
})
</script>

<template>
  <span class="locator" @mouseenter="open = true" @mouseleave="open = false">
    {{ owner }} · <template v-if="found">{{ found.name }}</template><code v-else>{{ cid }}</code>
    <button v-if="found" type="button" class="locator-info" :aria-label="t('locator.label', { name: found.name })"
      :aria-expanded="open" :aria-describedby="uid" @click="open = true" @focus="open = true" @blur="open = false"
      @keydown.esc="open = false">i</button>
    <span v-if="open && found" :id="uid" role="tooltip" class="locator-tip">
      <span class="locator-figure" v-html="found.markup" />
      <span class="locator-caption">{{ found.label }} · <code>{{ cid }}</code></span>
    </span>
  </span>
</template>

<style scoped>
.locator { position: relative; }
.locator-info { margin: 0 0 0 4px; width: 18px; height: 18px; min-height: 0; padding: 0; border-radius: 50%; border: 1px solid var(--muted); background: transparent; color: var(--muted); font: italic 700 11px serif; line-height: 1; vertical-align: middle; }
.locator-tip { position: absolute; z-index: 10; top: calc(100% + 6px); right: 0; width: min(320px, 78vw); padding: 8px; border: 1px solid var(--line); border-radius: 10px; background: #141414; box-shadow: 0 6px 20px #000a; text-align: left; }
.locator-figure { display: block; pointer-events: none; }
.locator-figure :deep(svg) { display: block; width: 100%; height: auto; }
.locator-caption { display: block; margin-top: 6px; font-size: 12px; color: var(--muted); }
</style>
