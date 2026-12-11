import {
  describe,
  expect,
  it,
} from 'vitest'

import {
  mergeClinicalVisits,
  parsePatientDetail,
  parseNotifications,
  medicalLabel,
  validRows,
} from '../api/clinical'

import {
  resolveBusinessAction,
  isLegacyOperation,
  contextFromRecord,
  availableDoctors,
  bookingMetrics,
} from '../api/scheduling'

import type {
  HospitalContract,
  HospitalOperation,
} from '../api/hospitalContract'

describe('Clinical worklist mapping', () => {
  it('merges the actual intake queue status', () => {
    const result = mergeClinicalVisits(
      {
        visits: [
          { visit_code: 'VIS-DEMO-01' },
          { visit_code: 'VIS-DEMO-02' },
        ],
      },
      {
        visits: [
          {
            visit_code: 'VIS-DEMO-01',
            status: 'awaiting_review',
          },
          {
            visit_code: 'VIS-DEMO-02',
            status: 'urgent_handoff',
          },
        ],
      },
    )

    expect(result.map(visit => visit.status)).toEqual([
      'awaiting_review',
      'urgent_handoff',
    ])
  })

  it('does not add unrelated intake records', () => {
    const result = mergeClinicalVisits(
      {
        visits: [
          { visit_code: 'VIS-DEMO-01' },
        ],
      },
      {
        visits: [
          {
            visit_code: 'VIS-DEMO-01',
            status: 'awaiting_review',
          },
          {
            visit_code: 'VIS-DEMO-02',
            status: 'completed',
          },
        ],
      },
    )

    expect(result).toHaveLength(1)

    expect(result[0].visit_code).toBe('VIS-DEMO-01')
  })

  it('preserves unavailable patient identities', () => {
    const result = mergeClinicalVisits(
      [{ visit_code: 'VIS-DEMO-01' }],
      [],
    )

    expect(result[0].patient_name).toBeNull()
    expect(result[0].patient_code).toBeNull()
    expect(result[0].status).toBeNull()
  })

  it('removes duplicate visit references', () => {
    const result = mergeClinicalVisits(
      [
        { visit_code: 'VIS-DEMO-01' },
        { visit_code: 'VIS-DEMO-01' },
      ],
      [],
    )

    expect(result).toHaveLength(1)
  })

  it('distinguishes an empty worklist from an invalid response', () => {
    expect(validRows({ visits: [] }, ['visits'])).toBe(true)

    expect(validRows({ error: 'Unavailable' }, ['visits']))
      .toBe(false)
  })
})

describe('Clinical patient information', () => {
  it('preserves explicitly unknown allergy information', () => {
    const detail = parsePatientDetail(
      {
        visit_code: 'VIS-DEMO-01',
        allergies: {
          status: 'unknown',
          items: [],
        },
      },
      'VIS-DEMO-01',
    )

    expect(detail.allergies.status).toBe('unknown')

    expect(medicalLabel(detail.allergies)).toBe('Unknown')
  })

  it('preserves incomplete urgent intake', () => {
    const detail = parsePatientDetail(
      {
        visit_code: 'VIS-DEMO-01',
        status: 'urgent_handoff',
        complaint: null,
        patient_confirmed: false,
      },
      'VIS-DEMO-01',
    )

    expect(detail.complaint).toBeNull()
    expect(detail.patient_confirmed).toBe(false)
    expect(detail.status).toBe('urgent_handoff')
  })

  it('rejects medical details belonging to another visit', () => {
    expect(() => parsePatientDetail(
      {
        visit_code: 'VIS-DEMO-02',
      },
      'VIS-DEMO-01',
    )).toThrow()
  })
})

describe('Staff notification parsing', () => {
  it('supports the type field used by the staff API', () => {
    const result = parseNotifications({
      notifications: [
        {
          id: 1,
          visit_id: 10,
          type: 'urgent_handoff',
          message: 'Assistance requested',
          acknowledged_at: null,
        },
      ],
    })

    expect(result.complete).toBe(true)

    expect(
      result.notifications[0].notification_type,
    ).toBe('urgent_handoff')

    expect(
      result.notifications[0].created_at,
    ).toBeNull()
  })

  it('supports notification_type', () => {
    const result = parseNotifications([
      {
        id: 1,
        notification_type: 'urgent_handoff',
        acknowledged_at: null,
      },
    ])

    expect(result.complete).toBe(true)
  })

  it('does not interpret a missing acknowledgement field as pending', () => {
    const result = parseNotifications([
      {
        id: 1,
        type: 'urgent_handoff',
      },
    ])

    expect(result.complete).toBe(false)
    expect(result.notifications).toHaveLength(0)
  })
})

const doctorProposal: HospitalOperation = {
  id: 'test-proposal',
  method: 'POST',

  // Synthetic fixture using the verified FastAPI route.
  path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/proposals/{proposal_id}/doctor-decision',

  title: 'Proposal decision',
  group: 'proposal',
  roles: ['doctor'],

  parameters: [],

  body: {
    $ref: '#/components/schemas/ProposalDecision',
  },
}

const contract: HospitalContract = {
  version: 1,
  synthetic_only: true,
  operations: [doctorProposal],
  schemas: {},
}

describe('Revised scheduling contract', () => {
  it('resolves the doctor proposal decision', () => {
    expect(resolveBusinessAction(
      contract,
      'proposalDecision',
      'doctor',
    )).toEqual(doctorProposal)
  })

  it('does not expose doctor approval to reception', () => {
    expect(resolveBusinessAction(
      contract,
      'proposalDecision',
      'receptionist',
    )).toBeNull()
  })

  it('does not confuse consultation acceptance with proposal approval', () => {
    expect(resolveBusinessAction(
      contract,
      'consultationDecision',
      'doctor',
    )).toBeNull()
  })

  it('rejects ambiguous mutation mappings', () => {
    const ambiguous = {
      ...contract,
      operations: [
        doctorProposal,
        {
          ...doctorProposal,
          id: 'test-proposal-two',
        },
      ],
    }

    expect(resolveBusinessAction(
      ambiguous,
      'proposalDecision',
      'doctor',
    )).toBeNull()
  })

  it('identifies the obsolete single-stage approval route', () => {
    expect(isLegacyOperation({
      ...doctorProposal,
      path: '/api/v1/scheduling/cases/{case_id}/request-approval',
    })).toBe(true)
  })

  it('does not infer a generic identifier without record context', () => {
    expect(contextFromRecord({
      id: 42,
    })).toEqual({})
  })

  it('extracts a case identifier from a known case record', () => {
    expect(contextFromRecord(
      {
        id: 42,
        visit_code: 'VIS-DEMO-01',
      },
      'case',
    )).toEqual({
      visit_code: 'VIS-DEMO-01',
      case_id: '42',
    })
  })

  it('preserves a zero record version', () => {
    expect(contextFromRecord({
      version: 0,
    })).toEqual({
      version: '0',
    })
  })

  it('deduplicates eligible doctors', () => {
    const result = availableDoctors({
      slots: [
        {
          doctor_id: 1,
          doctor_name: 'Demo doctor',
        },
        {
          doctor_id: 1,
          doctor_name: 'Demo doctor',
        },
      ],
    })

    expect(result).toEqual([
      {
        value: '1',
        label: 'Demo doctor',
      },
    ])
  })
})

describe('Management analytics', () => {
  it('calculates metrics from actual case counts', () => {
    const result = bookingMetrics({
      database: 'mediagent_hospital',
      case_counts: {
        reviewed: 4,
        booked: 2,
      },
      active_booking_sample_size: 2,
      mean_registration_to_current_booking_minutes: 5.2,
    })

    expect(result?.total).toBe(6)
    expect(result?.booked).toBe(2)
    expect(result?.sample).toBe(2)
    expect(result?.mean).toBe(5.2)
  })

  it('rejects invalid negative case counts', () => {
    expect(bookingMetrics({
      case_counts: {
        booked: -1,
      },
    })).toBeNull()
  })

  it('preserves the absence of a booking duration sample', () => {
    const result = bookingMetrics({
      case_counts: {
        reviewed: 4,
      },
      active_booking_sample_size: 0,
      mean_registration_to_current_booking_minutes: null,
    })

    expect(result?.mean).toBeNull()
    expect(result?.sample).toBe(0)
  })
})