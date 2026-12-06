<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useCalendar } from './calendar'
import { language, t } from './i18n'

const calendar = useCalendar()
const { state, message, failure, busy } = storeToRefs(calendar)
const lifetime = new AbortController()
let timer = 0
const address = ref('')

const dateLocale = () => language.value === 'uk' ? 'uk-UA' : 'en-GB'

function range(start: string, end: string) {
  const locale = dateLocale()
  const clock = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' })
  const day = new Date(start).toLocaleDateString(locale, { weekday: 'short', day: 'numeric', month: 'short' })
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
  <h2 class="section-title">{{ t('calendar.title') }}</h2>
  <section class="panel calendar-panel" :aria-label="t('calendar.eventsLabel')">
    <p v-if="!state && !failure" role="status">{{ t('calendar.loading') }}</p>
    <p v-else-if="state && !state.connected" class="muted">{{ t('calendar.notConnected') }}</p>
    <template v-else-if="state?.connected">
      <p v-if="!state.unavailable && !state.meetings.length" role="status">{{ state.source === 'system' ? t('calendar.noMeetings.week') : t('calendar.noMeetings.day') }}</p>
      <ul v-if="state.meetings.length" class="meetings">
        <li v-for="meeting in state.meetings" :key="meeting.id" class="setting-row">
          <span><strong>{{ meeting.title }}</strong><time>{{ range(meeting.start, meeting.end) }}</time></span>
          <button v-if="meeting.joinable" class="refresh primary" :disabled="busy" @click="calendar.join(meeting.id, lifetime.signal)">{{ t('calendar.join') }}</button>
          <span v-else class="muted">{{ t('calendar.noLink') }}</span>
        </li>
      </ul>
    </template>
  </section>

  <h2 class="section-title">{{ t('calendar.settings') }}</h2>
  <section class="panel calendar-panel calendar-settings" :aria-label="t('calendar.settings')">
    <template v-if="state">
      <button class="refresh" :disabled="busy" @click="calendar.listSystem(lifetime.signal)">{{ state.source === 'system' ? t('calendar.addSystem') : t('calendar.chooseSystem') }}</button>
      <button v-for="source in calendar.sources" :key="source.uid" class="refresh" :disabled="busy" @click="calendar.connectSystem(source.uid, lifetime.signal)">{{ source.name }}</button>
      <template v-if="!state.connected">
        <p v-if="state.configured && state.unavailable" role="alert" class="notice">{{ state.unavailable }}</p>
        <template v-if="state.configured">
          <p v-if="state.pending" role="status">{{ t('calendar.waiting') }}</p>
          <button class="refresh" :disabled="busy" @click="calendar.connect(lifetime.signal)">
            {{ state.pending ? t('calendar.reopenSignIn') : t('calendar.googleSignIn') }}
          </button>
        </template>
      </template>
      <template v-else>
        <p v-if="state.unavailable" role="alert" class="notice">{{ state.unavailable }}</p>
        <p class="calendar-account">{{ t('calendar.connected', { account: state.account || t('calendar.primary') }) }}{{ state.source === 'ical' ? t('calendar.source.ical') : state.source === 'system' ? t('calendar.source.system') : '' }}</p>
        <button class="refresh" :disabled="busy" @click="calendar.disconnect(lifetime.signal)">{{ t('calendar.disconnect') }}</button>
      </template>
      <form class="calendar-feed" @submit.prevent="saveAddress">
        <label for="calendar-feed-url">{{ t('calendar.feedLabel') }}</label>
        <input id="calendar-feed-url" v-model="address" type="password" autocomplete="off" spellcheck="false" placeholder="https://calendar.google.com/calendar/ical/…/basic.ics" />
        <button class="refresh" type="submit" :disabled="busy || !address.trim()">{{ state.connected ? t('calendar.replaceFeed') : t('calendar.connect') }}</button>
      </form>
      <p class="muted">{{ t('calendar.help.before') }}<code>docs/calendar-google.md</code>{{ t('calendar.help.after') }}</p>
    </template>
    <p v-if="failure" role="alert" class="notice">{{ failure }}</p>
    <p v-else-if="message" role="status" class="action-result">{{ message }}</p>
  </section>
</template>
