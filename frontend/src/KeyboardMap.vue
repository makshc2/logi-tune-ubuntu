<script setup lang="ts">
import { computed } from 'vue'
import { t } from './i18n'

const props = defineProps<{ keyId: string }>()

type Cell = [label: string, id: string | null, width?: number]
const g = (label = '', width = 1): Cell => [label, null, width]
const k = (label: string, id: string, width = 1): Cell => [label, id, width]
const letter = (c: string): Cell => k(c, 'Key' + c)
const digit = (c: string): Cell => k(c, 'Digit' + c)
const fn = (n: number): Cell => k('F' + n, 'F' + n)
const gap = (width: number): Cell => ['', '', width]

const rows: Cell[][] = [
  [k('Esc', 'Escape'), gap(1), fn(1), fn(2), fn(3), fn(4), gap(.5), fn(5), fn(6), fn(7), fn(8), gap(.5),
    fn(9), fn(10), fn(11), fn(12), gap(.5), k('PrtSc', 'PrintScreen'), g('Scr'), g('Pau')],
  [g('`'), ...'1234567890'.split('').map(digit), g('-'), g('='), k('Backspace', 'Backspace', 2),
    gap(.5), g('Ins'), k('Home', 'Home'), k('PgUp', 'PageUp')],
  [k('Tab', 'Tab', 1.5), ...'QWERTYUIOP'.split('').map(letter), g('['), g(']'), g('\\', 1.5),
    gap(.5), k('Del', 'Delete'), k('End', 'End'), k('PgDn', 'PageDown')],
  [g('Caps', 1.75), ...'ASDFGHJKL'.split('').map(letter), g(';'), g('\''), k('Enter', 'Enter', 2.25)],
  [k('Shift', 'ShiftLeft', 2.25), ...'ZXCVBNM'.split('').map(letter), g(','), g('.'), g('/'),
    k('Shift', 'ShiftRight', 2.75), gap(1.5), k('↑', 'ArrowUp')],
  [k('Ctrl', 'ControlLeft', 1.25), k('Super', 'MetaLeft', 1.25), k('Alt', 'AltLeft', 1.25),
    k('', 'Space', 6.25), k('Alt', 'AltRight', 1.25), k('Super', 'MetaRight', 1.25), g('Menu', 1.25),
    k('Ctrl', 'ControlRight', 1.25), gap(.5), k('←', 'ArrowLeft'), k('↓', 'ArrowDown'), k('→', 'ArrowRight')]
]
const rowY = [0, 1.5, 2.5, 3.5, 4.5, 5.5]
const u = 22

const keys = computed(() => rows.flatMap((row, r) => {
  let x = 0
  const out: { x: number; y: number; w: number; label: string; id: string | null; on: boolean }[] = []
  for (const [label, id, width = 1] of row) {
    if (id !== '') out.push({ x: x * u, y: rowY[r]! * u, w: width * u - 2, label, id, on: id === props.keyId })
    x += width
  }
  return out
}))
</script>

<template>
  <svg class="keyboard-map" viewBox="0 0 407 144" role="img" :aria-label="t('keys.map.label', { key: keyId })">
    <g v-for="(key, i) in keys" :key="i" :class="{ on: key.on, dim: !key.id }">
      <rect :x="key.x" :y="key.y" :width="key.w" height="20" rx="3" />
      <text :x="key.x + key.w / 2" :y="key.y + 13" text-anchor="middle">{{ key.label }}</text>
    </g>
  </svg>
</template>

<style scoped>
.keyboard-map { display: block; width: 100%; height: auto; }
rect { fill: #262626; stroke: #3a3a3a; }
text { font: 600 7px Inter, 'Ubuntu Sans', sans-serif; fill: #bdbdbd; pointer-events: none; }
.dim rect { fill: #202020; stroke: #2e2e2e; }
.dim text { fill: #6b6b6b; }
.on rect { fill: #c9edaa; stroke: #c9edaa; }
.on text { fill: #173831; }
</style>
