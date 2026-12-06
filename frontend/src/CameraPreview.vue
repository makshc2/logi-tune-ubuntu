<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from './devices'
import { t } from './i18n'

class StreamError extends Error {}

const active = ref(false)
const mirror = ref(false)
const url = ref('')
let latestFrame: Blob | undefined
const error = ref('')
const decoder = new TextDecoder()
let operation: AbortController | undefined

function stop() {
  operation?.abort()
  operation = undefined
  active.value = false
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  latestFrame = undefined
}

function consume(bytes: Uint8Array<ArrayBuffer>) {
  let start = 0
  while (start + 4 <= bytes.length) {
    let end = start
    while (end + 3 < bytes.length && !(bytes[end] === 13 && bytes[end+1] === 10 && bytes[end+2] === 13 && bytes[end+3] === 10)) end++
    if (end + 3 >= bytes.length) break
    const size = Number(/Content-Length:\s*(\d+)/i.exec(decoder.decode(bytes.subarray(start,end)))?.[1])
    if (!Number.isInteger(size) || size < 1 || size > 2000000) throw new StreamError(t('camera.error.frameSize'))
    const first = end + 4
    if (first + size > bytes.length) break
    const old = url.value
    latestFrame = new Blob([bytes.subarray(first,first+size)], {type:'image/jpeg'})
    url.value = URL.createObjectURL(latestFrame)
    if (old) URL.revokeObjectURL(old)
    start = first + size
  }
  if (bytes.length - start > 2100000) throw new StreamError(t('camera.error.corrupt'))
  return bytes.slice(start)
}

async function start() {
  stop()
  const current = new AbortController()
  operation = current
  active.value = true
  error.value = ''
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
  try {
    const {data,headers} = await api.get<ReadableStream<Uint8Array>>('camera/stream',
      {adapter:'fetch',responseType:'stream',signal:current.signal,timeout:0,headers:{Accept:'application/octet-stream'}})
    if (current.signal.aborted) {
      await data.cancel().catch(() => {})
      return
    }
    if (String(headers['content-type']).includes('application/json')) {
      const status = await new Response(data).json()
      throw new StreamError(status.unavailable)
    }
    reader = data.getReader()
    let remaining = new Uint8Array(0)
    while (!current.signal.aborted) {
      const part = await reader.read()
      if (current.signal.aborted) break
      if (part.done) throw new StreamError(t('camera.error.ended'))
      const bytes = new Uint8Array(remaining.length + part.value.length)
      bytes.set(remaining)
      bytes.set(part.value,remaining.length)
      remaining = consume(bytes)
    }
  } catch (reason) {
    if (!current.signal.aborted) error.value = reason instanceof StreamError && reason.message ? reason.message : t('camera.error.open')
  } finally {
    if (operation === current) stop()
    await reader?.cancel().catch(() => {})
    reader?.releaseLock()
  }
}

async function save() {
  const frame = latestFrame
  const current = operation
  const mirrored = mirror.value
  if (!frame || !current) return
  const canvas = document.createElement('canvas')
  try {
    const bitmap = await createImageBitmap(frame)
    if (current.signal.aborted) { bitmap.close(); return }
    canvas.width = bitmap.width
    canvas.height = bitmap.height
    const ctx = canvas.getContext('2d')
    if (!ctx) { bitmap.close(); throw new Error() }
    if (mirrored) { ctx.translate(canvas.width,0); ctx.scale(-1,1) }
    ctx.drawImage(bitmap,0,0)
    bitmap.close()
    const native = (window as Window & { webkit?: { messageHandlers?: { saveFrame?: { postMessage: (value: string) => void } } } }).webkit?.messageHandlers?.saveFrame
    if (native) {
      native.postMessage(canvas.toDataURL('image/png').split(',')[1])
      return
    }
    canvas.toBlob(blob => {
      if (!blob || current.signal.aborted) return
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = 'C920-' + new Date().toISOString().replace(/[:.]/g,'-') + '.png'
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(link.href),60000)
    })
  } catch {
    if (!current.signal.aborted) error.value = t('camera.error.save')
  }
}

function hidden() { if (document.hidden) stop() }
function panelVisibility(event: Event) {
  if ((event as CustomEvent<{ visible: boolean }>).detail?.visible === false) stop()
}
onMounted(() => {
  window.addEventListener('blur',stop)
  window.addEventListener('pagehide',stop)
  window.addEventListener('logi-panel-visibility', panelVisibility)
  document.addEventListener('visibilitychange',hidden)
})
onBeforeUnmount(() => {
  stop()
  window.removeEventListener('blur',stop)
  window.removeEventListener('pagehide',stop)
  window.removeEventListener('logi-panel-visibility', panelVisibility)
  document.removeEventListener('visibilitychange',hidden)
})
</script>

<template>
  <section class="camera-preview" :aria-label="t('camera.label')">
    <div class="viewfinder">
      <img v-if="url" :src="url" :class="{ mirror }" :alt="t('camera.alt')">
      <div class="preview-actions">
        <span v-if="active && !url" role="status">{{ t('camera.connecting') }}</span>
        <button class="refresh" type="button" @click="active ? stop() : start()">{{ active ? t('camera.stop') : t('camera.start') }}</button>
        <button class="refresh" type="button" :aria-pressed="mirror" :disabled="!active" @click="mirror = !mirror">{{ t('camera.mirror') }}</button>
        <button class="refresh" type="button" :disabled="!url" @click="save">{{ t('camera.save') }}</button>
      </div>
    </div>
    <p v-if="error" class="notice" role="alert">{{ error }}</p>
  </section>
</template>
