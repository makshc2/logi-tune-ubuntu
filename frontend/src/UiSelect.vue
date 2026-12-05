<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { Check, ChevronDown } from '@lucide/vue'

type Value = number | string
interface Option { value: Value; label: string }
const props = defineProps<{ id?: string; modelValue: Value; options: Option[]; disabled?: boolean; labelledby?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: Value]; change: [value: Value] }>()
const open = ref(false)
const root = ref<HTMLElement>()
const list = ref<HTMLElement>()
const active = ref(0)
const listId = (props.id ?? 'select-' + Math.random().toString(36).slice(2)) + '-list'
const current = computed(() => props.options.find(option => option.value === props.modelValue))

function close() {
  open.value = false
  document.removeEventListener('pointerdown', outside, true)
}
function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) close()
}
async function show() {
  if (props.disabled) return
  active.value = Math.max(0, props.options.findIndex(option => option.value === props.modelValue))
  open.value = true
  document.addEventListener('pointerdown', outside, true)
  await nextTick()
  list.value?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' })
}
function pick(option: Option) {
  close()
  if (option.value !== props.modelValue) {
    emit('update:modelValue', option.value)
    emit('change', option.value)
  }
  root.value?.querySelector('button')?.focus()
}
function move(step: number) {
  active.value = (active.value + step + props.options.length) % props.options.length
  void nextTick(() => list.value?.children[active.value]?.scrollIntoView({ block: 'nearest' }))
}
function key(event: KeyboardEvent) {
  if (!open.value) {
    if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) { event.preventDefault(); void show() }
    return
  }
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
  else if (event.key === 'ArrowDown') { event.preventDefault(); move(1) }
  else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1) }
  else if (event.key === 'Home') { event.preventDefault(); active.value = 0 }
  else if (event.key === 'End') { event.preventDefault(); active.value = props.options.length - 1 }
  else if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); const option = props.options[active.value]; if (option) pick(option) }
  else if (event.key === 'Tab') close()
}
onBeforeUnmount(close)
</script>

<template>
  <div ref="root" class="ui-select" :class="{ open }" @keydown="key" @focusout="event => { if (!root?.contains(event.relatedTarget as Node)) close() }">
    <button :id="id" type="button" class="ui-select-trigger" aria-haspopup="listbox" :aria-expanded="open"
      :aria-controls="listId" :aria-labelledby="labelledby" :disabled="disabled" @click="open ? close() : show()">
      <span>{{ current?.label ?? '—' }}</span>
      <ChevronDown :size="16" aria-hidden="true" />
    </button>
    <ul v-if="open" :id="listId" ref="list" class="ui-select-list" role="listbox" tabindex="-1">
      <li v-for="(option, index) in options" :key="option.value" role="option" :aria-selected="option.value === modelValue"
        :class="{ active: index === active }" @pointerenter="active = index" @pointerdown.prevent @click="pick(option)">
        <span>{{ option.label }}</span>
        <Check v-if="option.value === modelValue" :size="14" aria-hidden="true" />
      </li>
    </ul>
  </div>
</template>
