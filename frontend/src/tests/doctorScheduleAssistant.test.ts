import { describe, expect, it } from 'vitest'
import { hospitalDateTime, parseDoctorCommand } from '../api/doctorScheduleAssistant'

describe('Doctor scheduling assistant commands', () => {
  const today = '2026-12-11'

  it('recognizes a read-only agenda request', () => {
    expect(parseDoctorCommand('Show today’s appointments?', today)).toEqual({ kind: 'today' })
  })

  it('uses the hospital date and normalizes PM', () => {
    expect(parseDoctorCommand('Move appointment #42 to 3:30 PM', today)).toEqual({
      kind: 'move', id: 42, date: today, time: '15:30',
    })
  })

  it('accepts an explicit date and handles noon and midnight', () => {
    expect(parseDoctorCommand('reschedule appointment 42 to 2026-12-12 at 12:00 AM', today)).toMatchObject({
      date: '2026-12-12', time: '00:00',
    })
    expect(parseDoctorCommand('move appointment 42 to 12:00 PM', today)).toMatchObject({ time: '12:00' })
  })

  it('does not infer missing or ambiguous appointment/time data', () => {
    expect(parseDoctorCommand('Move it to 3:30 PM', today)).toBeNull()
    expect(parseDoctorCommand('Move appointment 42 to 25:30', today)).toBeNull()
    expect(parseDoctorCommand('Move appointment 42 to 2026-02-31 at 15:30', today)).toBeNull()
    expect(parseDoctorCommand('Move appointment 42 to 3:30 PM and approve it', today)).toBeNull()
  })

  it('uses the hospital date across the UTC midnight boundary', () => {
    expect(hospitalDateTime('2026-12-10T18:30:00Z')).toEqual({ date: today, time: '00:00' })
  })
})