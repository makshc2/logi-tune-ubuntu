<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useCalendar } from './calendar'

const calendar = useCalendar()
const { state, message, failure, busy } = storeToRefs(calendar)
const lifetime = new AbortController()
let timer = 0
const address = ref('')

const clock = new Intl.DateTimeFormat('uk-UA', { hour: '2-digit', minute: '2-digit' })

function range(start: string, end: string) {
  const day = new Date(start).toLocaleDateString('uk-UA', { weekday: 'short', day: 'numeric', month: 'short' })
  return day + ', ' + clock.format(new Date(start)) + '–' + clock.format(new Date(end))
}

function schedule() {
  window.clearTimeout(timer)
  if (lifetime.signal.aborted) return
  timer = window.setTimeout(async () => {
    await calendar.load(lifetime.signal)
    schedule()
  }, state.value?.pending ? 3000 : 60000)
}

async function saveAddress() {
  const value = address.value.trim()
  address.value = ''
  if (value) await calendar.connectFeed(value, lifetime.signal)
}

onMounted(async () => {
  await calendar.load(lifetime.signal)
  schedule()
})
watch(() => state.value?.pending, schedule)
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  lifetime.abort()
})
</script>

<template>
  <h2 class="section-title">Календар</h2>
  <section class="panel calendar-panel" aria-label="Події календаря">
    <p v-if="!state && !failure" role="status">Зчитування календаря…</p>
    <p v-else-if="state && !state.connected" class="muted">Календар не підключено.</p>
    <template v-else-if="state?.connected">
      <p v-if="!state.unavailable && !state.meetings.length" role="status">Зустрічей {{ state.source === 'system' ? 'на найближчі сім днів' : 'у найближчі 24 години' }} немає.</p>
      <ul v-if="state.meetings.length" class="meetings">
        <li v-for="meeting in state.meetings" :key="meeting.id" class="setting-row">
          <span><strong>{{ meeting.title }}</strong><time>{{ range(meeting.start, meeting.end) }}</time></span>
          <button v-if="meeting.joinable" class="refresh primary" :disabled="busy" @click="calendar.join(meeting.id, lifetime.signal)">Приєднатися</button>
          <span v-else class="muted">без посилання</span>
        </li>
      </ul>
    </template>
  </section>

  <h2 class="section-title">Налаштування календаря</h2>
  <section class="panel calendar-panel calendar-settings" aria-label="Налаштування календаря">
    <template v-if="state">
      <button class="refresh" :disabled="busy" @click="calendar.listSystem(lifetime.signal)">{{ state.source === 'system' ? 'Додати ще один системний календар' : 'Вибрати системний календар' }}</button>
      <button v-for="source in calendar.sources" :key="source.uid" class="refresh" :disabled="busy" @click="calendar.connectSystem(source.uid, lifetime.signal)">{{ source.name }}</button>
      <template v-if="!state.connected">
        <p v-if="state.configured && state.unavailable" role="alert" class="notice">{{ state.unavailable }}</p>
        <template v-if="state.configured">
          <p v-if="state.pending" role="status">Очікування входу в браузері…</p>
          <button class="refresh" :disabled="busy" @click="calendar.connect(lifetime.signal)">
            {{ state.pending ? 'Відкрити вхід знову' : 'Або підключити через вхід Google' }}
          </button>
        </template>
      </template>
      <template v-else>
        <p v-if="state.unavailable" role="alert" class="notice">{{ state.unavailable }}</p>
        <p class="calendar-account">Підключено: {{ state.account || 'основний календар' }}{{ state.source === 'ical' ? ' (адреса iCal)' : state.source === 'system' ? ' (системний календар)' : '' }}</p>
        <button class="refresh" :disabled="busy" @click="calendar.disconnect(lifetime.signal)">Відключити календар</button>
      </template>
      <form class="calendar-feed" @submit.prevent="saveAddress">
        <label for="calendar-feed-url">Секретна адреса у форматі iCal</label>
        <input id="calendar-feed-url" v-model="address" type="password" autocomplete="off" spellcheck="false" placeholder="https://calendar.google.com/calendar/ical/…/basic.ics" />
        <button class="refresh" type="submit" :disabled="busy || !address.trim()">{{ state.connected ? 'Замінити календар адресою iCal' : 'Підключити календар' }}</button>
      </form>
      <p class="muted">Google Календар → Налаштування календаря → «Інтеграція календаря» → «Секретна адреса у форматі iCal». Панель лише читає події, а адресу зберігає у сховищі секретів GNOME. Покрокова інструкція — у <code>docs/calendar-google.md</code>.</p>
    </template>
    <p v-if="failure" role="alert" class="notice">{{ failure }}</p>
    <p v-else-if="message" role="status" class="action-result">{{ message }}</p>
  </section>
</template>
