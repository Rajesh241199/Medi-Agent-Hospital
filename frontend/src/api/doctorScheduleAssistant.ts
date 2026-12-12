export interface CalendarItem {
  id: number
  starts_at: string
  ends_at: string
  status: string
}

export interface DoctorAgenda {
  today: string
  timezone: string
  appointments: CalendarItem[]
  slots: CalendarItem[]
  blocks: unknown[]
}

type Command =
  | { kind: 'today' }
  | { kind: 'move'; id: number; date: string; time: string }

export function hospitalDateTime(iso: string) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit',
    day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(new Date(iso))
  const part = (type: string) => parts.find(value => value.type === type)?.value
  return {
    date: `${part('year')}-${part('month')}-${part('day')}`,
    time: `${part('hour')}:${part('minute')}`,
  }
}

export function parseDoctorCommand(input: string, today: string): Command | null {
  const text = input.trim().replace(/[?.!]$/, '')
  if (/^(?:(?:show|list)(?: me)?\s+)?(?:today['’]s appointments|(?:my )?appointments today|today['’]s schedule)$/i.test(text)) {
    return { kind: 'today' }
  }
  const move = /^(?:move|reschedule|change) appointment #?(\d+) to (?:(\d{4}-\d{2}-\d{2}) (?:at )?)?(\d{1,2}):(\d{2})(?:\s*(am|pm))?$/i.exec(text)
  if (!move) return null

  const [, rawId, date = today, rawHour, minute, period] = move
  const id = Number(rawId)
  let hour = Number(rawHour)
  if (!Number.isSafeInteger(id) || id < 1 || Number(minute) > 59) return null
  if (period) {
    if (hour < 1 || hour > 12) return null
    hour = hour % 12 + (period.toLowerCase() === 'pm' ? 12 : 0)
  } else if (hour > 23) {
    return null
  }
  const day = new Date(`${date}T00:00:00Z`)
  if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0, 10) !== date) return null
  return { kind: 'move', id, date, time: `${String(hour).padStart(2, '0')}:${minute}` }
}