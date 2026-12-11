import {
  asRecord,
  getFields,
  recordList,
} from './hospitalContract'

import type {
  HospitalContract,
  HospitalOperation,
  JsonRecord,
} from './hospitalContract'

import type { Role } from '../auth/roles'

export type BusinessAction =
  | 'suggestSpecialty'
  | 'clinicalReview'
  | 'requestConsultation'
  | 'expireConsultation'
  | 'consultationDecision'
  | 'proposalDecision'
  | 'patientConfirmation'
  | 'cancelAppointment'

export interface FieldChoice {
  value: string
  label: string
}

export type WorkflowContext = Record<string, string>

export const schedulingEndpoints = {
  cases: '/api/v1/scheduling/cases',

  operations: '/api/v1/scheduling/operations',

  doctorPending: '/api/v1/scheduling/doctor/pending',

  availability: (caseId: string) =>
    `/api/v1/scheduling/cases/${encodeURIComponent(caseId)}/doctors`,

  departmentQueue: (departmentId: string) =>
    `/api/v1/scheduling/departments/${encodeURIComponent(departmentId)}/queue`,
}

interface ActionDefinition {
  roles: Role[]
  path?: string
  schemas?: string[]
}

const ACTIONS: Record<BusinessAction, ActionDefinition> = {
  suggestSpecialty: {
    roles: ['clinical_assistant'],
    path: '/api/v1/clinical/visits/{visit_code}/suggest-specialty',
  },

  clinicalReview: {
    roles: ['clinical_assistant'],
    path: '/api/v1/clinical/visits/{visit_code}/review',
  },

  requestConsultation: {
    path: '/api/v1/scheduling/cases/{case_id}/consultations',
    roles: ['clinical_assistant'],
    schemas: [
      'ConsultationStart',
      'ConsultationStartRequest',
      'ConsultationStartInput',
      'ConsultationRequest',
      'ConsultationRequestInput',
    ],
  },

  expireConsultation: {
    roles: ['clinical_assistant'],
    path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/expire',
  },

  consultationDecision: {
    path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/decision',
    roles: ['doctor'],
    schemas: [
      'ConsultationDecision',
      'ConsultationDecisionRequest',
      'ConsultationDecisionInput',
    ],
  },

  proposalDecision: {
    path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/proposals/{proposal_id}/doctor-decision',
    roles: ['doctor'],
    schemas: [
      'ProposalDecision',
      'ProposalDecisionRequest',
      'ProposalDecisionInput',
      'AppointmentProposalDecision',
      'AppointmentProposalDecisionRequest',
    ],
  },

  patientConfirmation: {
    path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/proposals/{proposal_id}/patient-decision',
    roles: [
      'clinical_assistant',
      'receptionist',
    ],
    schemas: [
      'PatientDecision',
      'PatientDecisionRequest',
      'PatientDecisionInput',
      'PatientConfirmation',
      'PatientConfirmationRequest',
    ],
  },

  cancelAppointment: {
    roles: [
      'clinical_assistant',
      'receptionist',
    ],
    path: '/api/v1/scheduling/cases/{case_id}/cancel',
  },
}

export function isLegacyOperation(
  operation: HospitalOperation,
): boolean {
  return (
    operation.group === 'legacy_approval' ||
    operation.path.endsWith('/request-approval') ||
    /\/approvals\/\{[^}]+\}\/decision$/.test(
      operation.path,
    )
  )
}

export function resolveBusinessAction(
  contract: HospitalContract | null,
  action: BusinessAction,
  role: Role,
): HospitalOperation | null {
  if (!contract) {
    return null
  }

  const definition = ACTIONS[action]

  if (!definition.roles.includes(role)) {
    return null
  }

  const matches = contract.operations.filter(operation => {
    if (
      operation.method !== 'POST' ||
      !operation.roles.includes(role) ||
      isLegacyOperation(operation)
    ) {
      return false
    }

    if (definition.path) {
      if (operation.path !== definition.path) {
        return false
      }

      if (definition.schemas) {
        const schemaName =
          operation.body?.$ref?.split('/').pop()

        return Boolean(
          schemaName &&
          definition.schemas.includes(schemaName),
        )
      }

      return true
    }

    if (
      !operation.path.startsWith('/api/v1/scheduling/')
    ) {
      return false
    }

    const schemaName =
      operation.body?.$ref?.split('/').pop()

    return Boolean(
      schemaName &&
      definition.schemas?.includes(schemaName),
    )
  })

  // Ambiguous write operations must never be selected
  // automatically.

  return matches.length === 1
    ? matches[0]
    : null
}

export function schedulingReadGroups(
  operation: HospitalOperation,
): string[] {
  const groups = new Set<string>()

  const path = operation.path.toLowerCase()

  const group = String(operation.group ?? '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_')

  if (group) {
    groups.add(group)
  }

  const segments = path.split('/')

  const contains = (...names: string[]) =>
    names.some(name => segments.includes(name))

  // Some implementations return consultations
  // and proposals through the same doctor inbox.

  if (
    path === schedulingEndpoints.doctorPending
  ) {
    groups.add('doctor_inbox')
    groups.add('consultation')
    groups.add('proposal')
  }

  if (
    contains(
      'consultations',
      'consultation',
      'consultation-requests',
    )
  ) {
    groups.add('consultation')
  }

  if (
    contains(
      'proposals',
      'proposal',
      'appointment-proposals',
    )
  ) {
    groups.add('proposal')
  }

  if (
    contains(
      'calendar',
      'doctor-calendar',
      'schedule',
      'schedules',
    )
  ) {
    groups.add('calendar')
  }

  if (
    contains(
      'patient-confirmation',
      'patient-confirmations',
      'patient-pending',
    )
  ) {
    groups.add('patient_confirmation')
  }

  if (contains('appointments')) {
    groups.add('appointment')
  }

  if (
    path === schedulingEndpoints.cases
  ) {
    groups.add('scheduling')
    groups.add('cases')
  }

  if (contains('queue')) {
    groups.add('queue')
  }

  if (contains('availability')) {
    groups.add('availability')
  }

  return Array.from(groups)
}

export function schedulingReads(
  contract: HospitalContract | null,
  role: Role,
  groups: string[],
): HospitalOperation[] {
  if (!contract) {
    return []
  }

  const seen = new Set<string>()

  return contract.operations.filter(operation => {
    if (
      operation.method !== 'GET' ||
      !operation.roles.includes(role) ||
      !operation.path.startsWith('/api/v1/scheduling/') ||
      isLegacyOperation(operation)
    ) {
      return false
    }

    const availableGroups =
      schedulingReadGroups(operation)

    if (
      !groups.some(group =>
        availableGroups.includes(group),
      )
    ) {
      return false
    }

    const key =
      `${operation.method}:${operation.path}`

    if (seen.has(key)) {
      return false
    }

    seen.add(key)

    return true
  })
}

export function identifier(
  value: unknown,
): string | null {
  if (
    typeof value === 'number' &&
    Number.isSafeInteger(value) &&
    value > 0
  ) {
    return String(value)
  }

  if (
    typeof value === 'string' &&
    /^[a-zA-Z0-9_-]{1,100}$/.test(value)
  ) {
    return value
  }

  return null
}

export function contextFromRecord(
  record: JsonRecord,
  kind?: 'case' | 'consultation' | 'proposal',
): WorkflowContext {
  const context: WorkflowContext = {}

  const fields = [
    'case_id',
    'consultation_id',
    'proposal_id',
    'appointment_id',
    'visit_code',
    'doctor_id',
    'department_id',
    'slot_id',
    'version',
  ]

  for (const field of fields) {
    const raw = record[field]

    const value =
      field === 'version' &&
      typeof raw === 'number' &&
      Number.isSafeInteger(raw) &&
      raw >= 0
        ? String(raw)
        : identifier(raw)

    if (value !== null) {
      context[field] = value
    }
  }

  // Only interpret a generic id when the record
  // collection has an established meaning.

  if (kind) {
    const id = identifier(record.id)

    if (
      id !== null &&
      !context[`${kind}_id`]
    ) {
      context[`${kind}_id`] = id
    }
  }

  return context
}

export function schedulingCases(
  value: unknown,
): JsonRecord[] {
  return recordList(value, [
    'cases',
    'scheduling_cases',
    'items',
    'results',
  ])
}

export function availableDoctors(
  value: unknown,
): FieldChoice[] {
  const record = asRecord(value)

  const doctors =
    new Map<string, FieldChoice>()

  const directDoctors = recordList(
    record?.doctors,
    [],
  )

  const slots = recordList(value, [
    'slots',
    'available_slots',
    'availability',
    'items',
  ])

  for (const row of [
    ...directDoctors,
    ...slots,
  ]) {
    const doctor = asRecord(row.doctor)

    const isDirectDoctor =
      directDoctors.includes(row)

    const id =
      identifier(row.doctor_id) ??
      identifier(doctor?.id) ??
      (
        isDirectDoctor
          ? identifier(row.id)
          : null
      )

    if (id === null) {
      continue
    }

    const name =
      row.doctor_name ??
      doctor?.name ??
      doctor?.full_name ??
      (
        isDirectDoctor
          ? row.name
          : undefined
      )

    doctors.set(id, {
      value: id,

      label:
        typeof name === 'string'
          ? name
          : `Eligible doctor ${id}`,
    })
  }

  return Array.from(doctors.values())
}

export function actionHasRequiredContext(
  contract: HospitalContract,
  operation: HospitalOperation,
  context: WorkflowContext,
): boolean {
  return getFields(contract, operation)
    .filter(field => field.scope === 'path')
    .every(field =>
      Boolean(context[field.name]),
    )
}

export function bookingMetrics(
  value: unknown,
) {
  const data = asRecord(value)

  const counts = asRecord(
    data?.case_counts,
  )

  if (!data || !counts) {
    return null
  }

  const entries: [string, number][] = []

  for (
    const [state, count] of
    Object.entries(counts)
  ) {
    if (
      typeof count !== 'number' ||
      !Number.isSafeInteger(count) ||
      count < 0
    ) {
      return null
    }

    entries.push([state, count])
  }

  const total = entries.reduce(
    (sum, [, count]) => sum + count,
    0,
  )

  const sample =
    data.active_booking_sample_size

  const mean =
    data.mean_registration_to_current_booking_minutes

  return {
    total,

    booked:
      entries.find(
        ([state]) => state === 'booked',
      )?.[1] ?? 0,

    sample:
      typeof sample === 'number' &&
      Number.isSafeInteger(sample) &&
      sample >= 0
        ? sample
        : null,

    mean:
      typeof mean === 'number' &&
      Number.isFinite(mean) &&
      mean >= 0
        ? mean
        : null,

    entries,

    database:
      typeof data.database === 'string'
        ? data.database
        : null,
  }
}