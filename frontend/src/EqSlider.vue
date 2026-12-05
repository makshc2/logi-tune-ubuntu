<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{ modelValue: number; min: number; max: number; step: number; label: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: number] }>()
const track = ref<HTMLElement>()
const dragging = ref(false)
const ratio = computed(() => (props.modelValue - props.min) / (props.max - props.min))
const middle = computed(() => (0 - props.min) / (props.max - props.min))

function clamp(value: number) {
  const snapped = props.min + Math.round((value - props.min) / props.step) * props.step
  return Math.min(props.max, Math.max(props.min, snapped))
}
function set(value: number) {
  const next = clamp(value)
  if (next !== props.modelValue) emit('update:modelValue', next)
}
function fromPointer(event: PointerEvent) {
  const rect = track.value!.getBoundingClientRect()
  const fraction = 1 - (event.clientY - rect.top) / rect.height
  set(props.min + Math.min(1, Math.max(0, fraction)) * (props.max - props.min))
}
function down(event: PointerEvent) {
  if (props.disabled || event.button !== 0) return
  dragging.value = true
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  fromPointer(event)
}
function move(event: PointerEvent) {
  if (dragging.value) fromPointer(event)
}
function up() { dragging.value = false }
function key(event: KeyboardEvent) {
  if (props.disabled) return
  const big = (props.max - props.min) / 8
  const moves: Record<string, number> = { ArrowUp: props.step, ArrowRight: props.step, ArrowDown: -props.step, ArrowLeft: -props.step, PageUp: big, PageDown: -big }
  if (event.key in moves) { event.preventDefault(); set(props.modelValue + moves[event.key]!) }
  else if (event.key === 'Home') { event.preventDefault(); set(props.min) }
  else if (event.key === 'End') { event.preventDefault(); set(props.max) }
}
</script>

<template>
  <div class="eq-slider" :class="{ dragging, disabled }" role="slider" :tabindex="disabled ? -1 : 0" aria-orientation="vertical"
    :aria-label="label" :aria-valuemin="min" :aria-valuemax="max" :aria-valuenow="modelValue"
    @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="up" @keydown="key" @dblclick="set(0)">
    <div ref="track" class="eq-track">
      <div class="eq-fill" :style="{ bottom: Math.min(ratio, middle) * 100 + '%', height: Math.abs(ratio - middle) * 100 + '%' }"></div>
      <div class="eq-mid" :style="{ bottom: middle * 100 + '%' }"></div>
      <div class="eq-thumb" :style="{ bottom: ratio * 100 + '%' }"></div>
    </div>
  </div>
</template>
