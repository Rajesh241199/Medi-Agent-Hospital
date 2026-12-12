import { useState } from 'react'
import { useAuth } from '../auth/AuthProvider'
import { useHospitalData } from '../hooks/useHospitalData'
import { formatHospitalTime } from '../api/clinical'
import { hospitalDateTime, parseDoctorCommand } from '../api/doctorScheduleAssistant'
import type { CalendarItem, DoctorAgenda } from '../api/doctorScheduleAssistant'
import { DoctorCalendar } from './StaffScheduling'

export function DoctorScheduleAssistant({ onRequested }: { onRequested: () => void }) {
  const { authorized } = useAuth()
  const agenda = useHospitalData<DoctorAgenda>('/api/v1/calendar/me', 60_000)
  const [input, setInput] = useState('')
  const [feedback, setFeedback] = useState('')
  const [draft, setDraft] = useState<{ appointment: CalendarItem; slot: CalendarItem } | null>(null)
  const [saving, setSaving] = useState(false)
  const data = agenda.data
  const today = data?.appointments.filter(item => hospitalDateTime(item.starts_at).date === data.today) ?? []

  function prepare() {
    if (!data || saving) return
    setDraft(null)
    const request = parseDoctorCommand(input, data.today)
    if (!request) {
      setFeedback('Try “Show today’s appointments” or “Move appointment #42 to 3:30 PM”. Add YYYY-MM-DD before the time for another day.')
      return
    }
    if (request.kind === 'today') {
      agenda.refresh()
      setFeedback('Today’s appointments are listed below in hospital time (IST).')
      return
    }
    const appointment = data.appointments.find(item => item.id === request.id && item.status === 'booked')
    if (!appointment) {
      setFeedback('That appointment is not a booked appointment on your calendar.')
      return
    }
    const slots = data.slots.filter(slot => {
      const local = hospitalDateTime(slot.starts_at)
      return slot.status === 'available' && local.date === request.date && local.time === request.time
    })
    if (slots.length !== 1) {
      setFeedback(slots.length > 1 ? 'More than one slot starts at that time. Choose a different time.' : 'No available slot at that time. Pick a time marked available in your calendar.')
      return
    }
    setFeedback('')
    setDraft({ appointment, slot: slots[0] })
  }

  async function requestChange() {
    if (!draft || saving) return
    setSaving(true)
    setFeedback('')
    try {
      await authorized(
        `/api/v1/calendar/me/appointments/${draft.appointment.id}/reschedule`,
        { method: 'POST', body: { slot_id: draft.slot.id } },
      )
      setDraft(null)
      setInput('')
      setFeedback('Timing change requested. Approve the proposed slot in the Doctor request inbox. The original booking stays in place until the patient confirms the replacement.')
      onRequested()
      agenda.refresh()
    } catch (error) {
      setDraft(null)
      setFeedback(error instanceof Error ? error.message : 'Could not request the timing change.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="panel">
      <h2>Doctor scheduling assistant</h2>
      <p>Ask for today’s agenda or request a change to a booked appointment. All times are IST.</p>
      <form onSubmit={event => { event.preventDefault(); prepare() }}>
        <label className="form-group">
          Scheduling request
          <input value={input} placeholder="Move appointment #42 to 3:30 PM"
            onChange={event => { setInput(event.target.value); setDraft(null) }} disabled={saving} />
        </label>
        <button type="submit" className="secondary-button" disabled={!data || saving}>Ask assistant</button>
      </form>
      {feedback && <p role="status">{feedback}</p>}
      {draft && (
        <div className="hospital-notice">
          <p>Appointment #{draft.appointment.id}: {formatHospitalTime(draft.appointment.starts_at)} → {formatHospitalTime(draft.slot.starts_at)}.</p>
          <p>This requests a change. It does not move the booking yet.</p>
          <button type="button" className="secondary-button" onClick={() => void requestChange()} disabled={saving}>
            {saving ? 'Requesting…' : 'Request timing change'}
          </button>
        </div>
      )}
      <h3>Today’s appointments</h3>
      {agenda.error && <p role="alert">{agenda.error}</p>}
      {agenda.loading && <p>Loading your appointments…</p>}
      {data && today.length === 0 && <p>No appointments today.</p>}
      {today.length > 0 && (
        <ul>
          {today.map(item => (
            <li key={item.id}>#{item.id}: {hospitalDateTime(item.starts_at).time}–{hospitalDateTime(item.ends_at).time} • {item.status.replace('_', ' ')}</li>
          ))}
        </ul>
      )}
      {data && <DoctorCalendar data={{ slots: data.slots, blocks: data.blocks }} />}
    </section>
  )
}