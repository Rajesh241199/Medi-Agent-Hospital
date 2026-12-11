import {
  describe,
  expect,
  it,
} from 'vitest'

import {
  schedulingReads,
  schedulingReadGroups,
  resolveBusinessAction,
} from '../api/scheduling'

import {
  parseSchedulingResponse,
  verifyCaseProposal,
  consultationStartMode,
  expiredConsultationContext,
  patientConfirmationEligible,
  parseDepartmentOptions,
  parseCalendar,
  appointmentStart,
  hasExplicitTimezone,
} from '../api/staffScheduling'

import type {
  HospitalContract,
  HospitalOperation,
} from '../api/hospitalContract'

const doctorPending: HospitalOperation = {
  id: 'doctor-pending',
  title: 'Doctor Pending',
  method: 'GET',
  path: '/api/v1/scheduling/doctor/pending',
  group: 'consultation',
  roles: ['doctor'],
  parameters: [],
}

const departmentQueue: HospitalOperation = {
  id: 'department-queue',
  title: 'Department Queue',
  method: 'GET',
  path: '/api/v1/scheduling/departments/{department_id}/queue',
  group: 'other',
  roles: ['receptionist'],
  parameters: [],
}

const testContract: HospitalContract = {
  version: 1,
  synthetic_only: true,
  operations: [
    doctorPending,
    departmentQueue,
  ],
  schemas: {},
}

describe('Scheduling read operation discovery', () => {
  it('recognizes a combined doctor inbox', () => {
    expect(
      schedulingReadGroups(doctorPending),
    ).toContain('consultation')

    expect(
      schedulingReadGroups(doctorPending),
    ).toContain('proposal')
  })

  it('finds the doctor inbox for proposal reads', () => {
    expect(
      schedulingReads(
        testContract,
        'doctor',
        ['proposal'],
      ),
    ).toEqual([doctorPending])
  })

  it('does not expose the doctor inbox to reception', () => {
    expect(
      schedulingReads(
        testContract,
        'receptionist',
        ['consultation', 'proposal'],
      ),
    ).toEqual([])
  })

  it('finds queue operations independently of group names', () => {
    expect(
      schedulingReads(
        testContract,
        'receptionist',
        ['queue'],
      ),
    ).toEqual([departmentQueue])
  })

  it('does not duplicate combined inbox operations', () => {
    expect(
      schedulingReads(
        testContract,
        'doctor',
        ['consultation', 'proposal'],
      ),
    ).toHaveLength(1)
  })

  it('does not invent an unsupported calendar endpoint', () => {
    expect(
      schedulingReads(
        testContract,
        'doctor',
        ['calendar'],
      ),
    ).toEqual([])
  })

  it('does not use a legacy single-stage approval operation', () => {
    const contract: HospitalContract = {
      ...testContract,
      operations: [
        {
          id: 'old-approval',
          method: 'POST',
          title: 'Legacy approval',
          path: '/api/v1/scheduling/cases/{case_id}/approvals/{approval_id}/decision',
          group: 'legacy_approval',
          roles: ['doctor'],
          parameters: [],
          body: {
            $ref: '#/components/schemas/ProposalDecision',
          },
        },
      ],
    }

    expect(
      resolveBusinessAction(
        contract,
        'proposalDecision',
        'doctor',
      ),
    ).toBeNull()
  })
})

describe('Combined doctor scheduling inbox', () => {
  it('separates consultations and proposals', () => {
    const result = parseSchedulingResponse({
      consultations: [
        {
          id: 11,
          case_id: 20,
          visit_code: 'VIS-DEMO-1',
          state: 'pending',
        },
      ],

      appointment_proposals: [
        {
          id: 12,
          consultation_id: 11,
          case_id: 20,
          state: 'pending',
        },
      ],
    })

    expect(result.recognized).toBe(true)

    expect(result.records).toHaveLength(2)

    expect(
      result.records[0].context.consultation_id,
    ).toBe('11')

    expect(
      result.records[1].context.proposal_id,
    ).toBe('12')
  })

  it('recognizes pending proposal collection aliases', () => {
    const result = parseSchedulingResponse({
      pending_proposals: [
        {
          id: 33,
          case_id: 45,
        },
      ],
    })

    expect(result.records[0].kind)
      .toBe('proposal')

    expect(result.records[0].context.proposal_id)
      .toBe('33')
  })

  it('preserves an empty inbox as a valid response', () => {
    const result = parseSchedulingResponse({
      consultations: [],
      proposals: [],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(0)
  })

  it('detects unsupported response structures', () => {
    const result = parseSchedulingResponse({
      unrecognized_collection: [],
    })

    expect(result.recognized).toBe(false)
  })

  it('does not infer the meaning of an unidentified id', () => {
    const result = parseSchedulingResponse([
      { id: 41 },
    ])

    expect(result.records).toHaveLength(0)
    expect(result.invalidRecords).toBe(1)
  })

  it('extracts explicit proposal identifiers', () => {
    const result = parseSchedulingResponse([
      {
        proposal_id: 21,
        consultation_id: 12,
        case_id: 40,
      },
    ])

    expect(result.records[0].kind)
      .toBe('proposal')
  })

  it('preserves parent case context for nested proposals', () => {
    const result = parseSchedulingResponse({
      cases: [
        {
          id: 40,
          visit_code: 'VIS-DEMO-40',
          current_proposal: {
            id: 21,
          },
        },
      ],
    })

    const proposal = result.records.find(
      record => record.kind === 'proposal',
    )

    expect(proposal?.context.case_id)
      .toBe('40')

    expect(proposal?.context.visit_code)
      .toBe('VIS-DEMO-40')
  })

  it('rejects conflicting parent and child case references', () => {
    const result = parseSchedulingResponse({
      cases: [
        {
          id: 40,
          current_proposal: {
            id: 21,
            case_id: 99,
          },
        },
      ],
    })

    expect(
      result.records.some(
        record => record.kind === 'proposal',
      ),
    ).toBe(false)
  })
})

describe('Reception department selection', () => {
  it('extracts department choices', () => {
    const result = parseDepartmentOptions({
      departments: [
        {
          id: 1,
          name: 'Orthopedics',
        },
        {
          id: 2,
          name: 'Cardiology',
        },
      ],
    })

    expect(result).toHaveLength(2)

    expect(result[0]).toEqual({
      value: '2',
      label: 'Cardiology',
    })
  })

  it('excludes explicitly inactive departments', () => {
    const result = parseDepartmentOptions({
      departments: [
        {
          id: 1,
          name: 'Inactive department',
          is_active: false,
        },
      ],
    })

    expect(result).toEqual([])
  })

  it('does not invent department options', () => {
    expect(
      parseDepartmentOptions({
        error: 'Access not permitted',
      }),
    ).toEqual([])
  })
})

describe('Doctor calendar and appointment time', () => {
  it('extracts a nested appointment slot timestamp', () => {
    expect(
      appointmentStart({
        slot: {
          starts_at: '2026-12-07T10:30:00+05:30',
        },
      }),
    ).toBe('2026-12-07T10:30:00+05:30')
  })

  it('requires an explicitly valid timezone', () => {
    expect(
      hasExplicitTimezone(
        '2026-12-07T10:30:00+05:30',
      ),
    ).toBe(true)

    expect(
      hasExplicitTimezone(
        '2026-12-07T10:30:00',
      ),
    ).toBe(false)
  })

  it('preserves backend-reported calendar state', () => {
    const result = parseCalendar({
      slots: [
        {
          id: 1,
          starts_at: '2026-12-07T10:00:00+05:30',
          state: 'booked',
        },
      ],
    })

    expect(result.recognized).toBe(true)

    expect(result.entries[0].state)
      .toBe('booked')
  })

  it('does not infer availability from a missing state', () => {
    const result = parseCalendar({
      slots: [
        {
          id: 1,
          starts_at: '2026-12-07T10:00:00+05:30',
        },
      ],
    })

    expect(result.entries[0].state)
      .toBeNull()
  })

  it('excludes invalid calendar timestamps', () => {
    const result = parseCalendar({
      slots: [
        {
          id: 1,
          starts_at: 'invalid time',
        },
      ],
    })

    expect(result.entries).toHaveLength(0)
    expect(result.invalidRecords).toBe(1)
  })
})


describe('Verified scheduling integration regression', () => {

  it('recognizes the actual empty doctor inbox', () => {
    const result = parseSchedulingResponse({
      requests: [],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(0)
    expect(result.invalidRecords).toBe(0)
  })

  it('recognizes explicit consultation IDs in requests', () => {
    const result = parseSchedulingResponse({
      requests: [
        {
          case_id: 37,
          consultation_id: 101,
          visit_code: 'VIS-DEMO-37',
          state: 'pending',
        },
      ],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(1)

    expect(result.records[0].kind)
      .toBe('consultation')

    expect(result.records[0].context.consultation_id)
      .toBe('101')
  })

  it('does not invent consultation identifiers', () => {
    const result = parseSchedulingResponse({
      requests: [
        {
          id: 101,
          state: 'pending',
        },
      ],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(0)
    expect(result.invalidRecords).toBe(1)
  })

  it('recognizes mixed explicitly identified requests', () => {
    const result = parseSchedulingResponse({
      requests: [
        {
          case_id: 37,
          consultation_id: 101,
        },
        {
          case_id: 38,
          consultation_id: 102,
          proposal_id: 201,
        },
      ],
    })

    expect(
      result.records.map(record => record.kind),
    ).toEqual([
      'consultation',
      'proposal',
    ])
  })

  it('preserves parent case and patient context', () => {
    const result = parseSchedulingResponse(
      {
        case_id: 37,

        clinical_summary: {
          visit_code: 'VIS-DEMO-37',
        },

        consultation: {
          id: 101,
        },

        proposals: [
          {
            id: 201,
            consultation_id: 101,
            state: 'doctor_approved',
          },
        ],
      },
      'case',
    )

    const proposal = result.records.find(
      record => record.kind === 'proposal',
    )

    expect(result.recognized).toBe(true)

    expect(proposal?.context).toMatchObject({
      case_id: '37',
      consultation_id: '101',
      proposal_id: '201',
      visit_code: 'VIS-DEMO-37',
    })
  })

  it('rejects conflicting nested case references', () => {
    const result = parseSchedulingResponse(
      {
        case_id: 37,

        proposals: [
          {
            id: 201,
            case_id: 99,
            consultation_id: 101,
          },
        ],
      },
      'case',
    )

    expect(
      result.records.some(
        record => record.kind === 'proposal',
      ),
    ).toBe(false)

    expect(result.invalidRecords).toBe(1)
  })

  it('resolves only the verified consultation route', () => {
    const operation: HospitalOperation = {
      id: 'consultation-start',
      method: 'POST',
      title: 'Start Consultation',
      path: '/api/v1/scheduling/cases/{case_id}/consultations',
      group: 'consultation',
      roles: ['clinical_assistant'],
      parameters: [],
      body: {
        $ref: '#/components/schemas/ConsultationStart',
      },
    }

    const contract: HospitalContract = {
      ...testContract,
      operations: [operation],
    }

    expect(
      resolveBusinessAction(
        contract,
        'requestConsultation',
        'clinical_assistant',
      ),
    ).toEqual(operation)

    expect(
      resolveBusinessAction(
        contract,
        'requestConsultation',
        'doctor',
      ),
    ).toBeNull()
  })

  it('rejects consultation operations with incorrect schemas', () => {
    const operation: HospitalOperation = {
      id: 'incorrect-consultation-start',
      method: 'POST',
      title: 'Start Consultation',
      path: '/api/v1/scheduling/cases/{case_id}/consultations',
      group: 'consultation',
      roles: ['clinical_assistant'],
      parameters: [],
      body: {
        $ref: '#/components/schemas/ProposalDecision',
      },
    }

    const contract: HospitalContract = {
      ...testContract,
      operations: [operation],
    }

    expect(
      resolveBusinessAction(
        contract,
        'requestConsultation',
        'clinical_assistant',
      ),
    ).toBeNull()
  })

})


describe('Verified stage-two proposal context', () => {
  const snapshot = {
    case_id: 38,
    consultation: { id: 39, doctor_id: 5, decision: 'accepted' },
    clinical_summary: { visit_code: 'VIS-SYNTHETIC-38' },
    proposals: [{
      id: 38,
      state: 'pending',
      starts_at: '2026-12-08T03:30:00Z',
      ends_at: '2026-12-08T03:45:00Z',
      expires_at: '2026-12-07T12:37:00Z',
    }],
  }
  const expected = { case_id: '38', proposal_id: '38' }

  it('preserves distinct case, consultation and proposal IDs in the inbox', () => {
    const parsed = parseSchedulingResponse({ requests: [snapshot] })
    const proposal = parsed.records.find(row => row.kind === 'proposal')
    expect(proposal?.context).toMatchObject({
      case_id: '38', consultation_id: '39', proposal_id: '38',
    })
  })

  it('resolves a missing inbox consultation ID from exact case detail', () => {
    const proposal = verifyCaseProposal(snapshot, expected)
    expect(proposal?.context).toMatchObject({
      case_id: '38', consultation_id: '39', proposal_id: '38',
      visit_code: 'VIS-SYNTHETIC-38',
    })
    expect(appointmentStart(proposal!.data)).toBe('2026-12-08T03:30:00Z')
  })

  it('rejects stale consultation, wrong case, wrong proposal and wrong visit', () => {
    for (const context of [
      { ...expected, consultation_id: '37' },
      { ...expected, case_id: '37' },
      { ...expected, proposal_id: '99' },
      { ...expected, visit_code: 'VIS-OTHER' },
      { ...expected, doctor_id: '6' },
    ]) expect(verifyCaseProposal(snapshot, context)).toBeNull()
  })

  it('rejects an explicit conflicting proposal foreign key', () => {
    const bad = { ...snapshot, proposals: [{ ...snapshot.proposals[0], consultation_id: 37 }] }
    expect(verifyCaseProposal(bad, expected)).toBeNull()
    expect(parseSchedulingResponse({ requests: [bad] }).records.some(
      row => row.kind === 'proposal',
    )).toBe(false)
  })

  it('rejects missing or ambiguous consultation and duplicate proposal identities', () => {
    expect(verifyCaseProposal({ ...snapshot, consultation: null }, expected)).toBeNull()
    expect(verifyCaseProposal({ ...snapshot, consultation: { id: 39, consultation_id: 40 } }, expected)).toBeNull()
    expect(verifyCaseProposal({ ...snapshot, proposals: [...snapshot.proposals, ...snapshot.proposals] }, expected)).toBeNull()
  })

  it('preserves verified context for subsequent patient confirmation', () => {
    const detail = { ...snapshot, proposals: [{ ...snapshot.proposals[0], state: 'doctor_approved' }] }
    const proposal = parseSchedulingResponse(detail, 'case').records.find(row => row.kind === 'proposal')
    expect(proposal?.context).toMatchObject({ ...expected, consultation_id: '39' })
  })
})

// Recovery and patient confirmation guards use the exact backend states.
describe('Scheduling recovery and patient confirmation', () => {
  const now = Date.parse('2026-12-07T12:00:00Z')
  const base = {
    case_id: 38, booking_state: 'reviewed', state: 'reviewed',
    pending_approval_id: null, appointment_id: null, consultation: null,
    clinical_summary: { intake_status: 'awaiting_review', patient_confirmed: true },
    proposals: [],
  }
  const consultation = { id: 39, doctor_id: 5, decision: 'accepted',
    deadline: '2026-12-07T12:15:00Z' }
  const proposal = { id: 38, state: 'doctor_accepted',
    expires_at: '2026-12-07T12:15:00Z', starts_at: '2026-12-08T03:30:00Z',
    ends_at: '2026-12-08T03:45:00Z' }
  const active = { ...base, state: 'awaiting_patient_confirmation', consultation,
    proposals: [proposal] }
  const expected = { case_id: '38', consultation_id: '39', proposal_id: '38' }
  it('allows a new reviewed case', () => {
    expect(consultationStartMode(base, '38')).toBe('new')
  })
  it('restarts a manual case without resetting the booking state', () => {
    expect(consultationStartMode({ ...active, state: 'manual_intervention_required' }, '38')).toBe('restart')
    expect(consultationStartMode({ ...active, state: 'expired' }, '38')).toBe('restart')
  })
  it('blocks open negotiations, mismatches, bookings and pending approvals', () => {
    expect(consultationStartMode(active, '38')).toBeNull()
    expect(consultationStartMode(base, '39')).toBeNull()
    expect(consultationStartMode({ ...base, booking_state: 'booked' }, '38')).toBeNull()
    expect(consultationStartMode({ ...base, pending_approval_id: 4 }, '38')).toBeNull()
    expect(consultationStartMode({ ...base, clinical_summary: { intake_status: 'urgent_handoff', patient_confirmed: true } }, '38')).toBeNull()
  })
  it('exposes expiry only for an overdue active request with verified IDs', () => {
    expect(expiredConsultationContext(active, '38', now)).toBeNull()
    expect(expiredConsultationContext(active, '38', now + 15 * 60 * 1000)).toEqual({ case_id: '38', consultation_id: '39' })
    expect(expiredConsultationContext({ ...active, state: 'manual_intervention_required' }, '38', now + 9999999)).toBeNull()
    expect(expiredConsultationContext(active, '99', now + 9999999)).toBeNull()
  })
  it('allows the actual doctor_accepted state with a valid deadline', () => {
    expect(patientConfirmationEligible(active, expected, now)).toBe(true)
  })
  it('blocks pending, expired, superseded and missing-deadline proposals', () => {
    for (const state of ['pending', 'expired', 'doctor_rejected', 'booked']) {
      expect(patientConfirmationEligible({ ...active, proposals: [{ ...proposal, state }] }, expected, now)).toBe(false)
    }
    expect(patientConfirmationEligible(active, expected, now + 15 * 60 * 1000)).toBe(false)
    expect(patientConfirmationEligible({ ...active, proposals: [proposal, { ...proposal, id: 40 }] }, expected, now)).toBe(false)
    expect(patientConfirmationEligible({ ...active, proposals: [{ ...proposal, expires_at: null }] }, expected, now)).toBe(false)
    expect(patientConfirmationEligible(active, { ...expected, consultation_id: '38' }, now)).toBe(false)
    expect(patientConfirmationEligible({ ...active, state: 'manual_intervention_required' }, expected, now)).toBe(false)
  })
  it('maps expiry only to the exact authorized clinical assistant operation', () => {
    const expire: HospitalOperation = { ...doctorPending, method: 'POST',
      path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/expire',
      roles: ['clinical_assistant'] }
    const contract = { ...testContract, operations: [expire] }
    expect(resolveBusinessAction(contract, 'expireConsultation', 'clinical_assistant')).toEqual(expire)
    expect(resolveBusinessAction(contract, 'expireConsultation', 'doctor')).toBeNull()
    expect(resolveBusinessAction({ ...contract, operations: [expire, expire] }, 'expireConsultation', 'clinical_assistant')).toBeNull()
  })
})
