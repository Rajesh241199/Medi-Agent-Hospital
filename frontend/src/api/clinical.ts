// ==========================================================
// MEDIAGENT HOSPITAL AI
// Clinical API Adapter
// Phase 8.3 - Clinical Coordination
// ==========================================================

import type { RequestOptions } from './client'

import {
  asRecord,
  recordList,
  readable,
} from './hospitalContract'

import type {
  JsonRecord,
} from './hospitalContract'

// ==========================================================
// AUTHORIZED REQUEST FUNCTION
// ==========================================================

export type AuthorizedRequest = <T>(
  path: string,
  options?: Omit<RequestOptions, 'token'>,
) => Promise<T>

// ==========================================================
// PATIENT IDENTITY
// ==========================================================

export interface PatientIdentity {
  patient_name: string | null
  patient_code: string | null
}

// ==========================================================
// CLINICAL WORKLIST RECORD
// ==========================================================

export interface ClinicalVisit extends PatientIdentity {
  visit_code: string

  status: string | null

  clinical_priority: string | null
}

// ==========================================================
// STAFF NOTIFICATION
// ==========================================================

export interface StaffNotification {
  id: number

  visit_id: number | null

  notification_type: string

  message: string

  created_at: string | null

  acknowledged_at: string | null
}

// ==========================================================
// MEDICAL INFORMATION
// ==========================================================

export interface MedicalInformation {
  status: string

  items: string[]
}

// ==========================================================
// PATIENT MEDICAL DETAIL
// ==========================================================

export interface PatientDetail extends PatientIdentity {
  visit_code: string

  date_of_birth: string | null

  status: string | null

  complaint: string | null

  symptom_duration: string | null

  medical_history: MedicalInformation

  medications: MedicalInformation

  allergies: MedicalInformation

  clinical_verification: string | null

  patient_confirmed: boolean | null

  reported_handoff_message: string | null
}

// ==========================================================
// VERIFIED CLINICAL ENDPOINTS
// ==========================================================

export const clinicalEndpoints = {
  worklist:
    '/api/v1/clinical/worklist',

  intakeQueue:
    '/api/v1/staff/intake-queue',

  notifications:
    '/api/v1/staff/notifications',

  options:
    '/api/v1/clinical/options',

  patientDetail: (visitCode: string) =>
    `/api/v1/staff/visits/${encodeURIComponent(visitCode)}`,

  acknowledge: (id: number) =>
    `/api/v1/staff/notifications/${id}/ack`,
}

// ==========================================================
// STRING VALIDATION
// ==========================================================

export function textValue(
  value: unknown,
): string | null {
  if (typeof value !== 'string') {
    return null
  }

  const normalized = value.trim()

  return normalized !== ''
    ? normalized
    : null
}

// ==========================================================
// RESPONSE STRUCTURE VALIDATION
// ==========================================================

export function validRows(
  value: unknown,
  keys: string[],
): boolean {
  if (Array.isArray(value)) {
    return value.every(
      item => asRecord(item) != null,
    )
  }

  const record = asRecord(value)

  if (!record) {
    return false
  }

  return keys.some(key => {
    const rows = record[key]

    return (
      Array.isArray(rows) &&
      rows.every(
        item => asRecord(item) != null,
      )
    )
  })
}

// ==========================================================
// SUPPORTED CLINICAL WORKLIST COLLECTIONS
// ==========================================================

export const clinicalListKeys = [
  'visits',
  'worklist',
  'items',
  'patients',
  'cases',
]

// ==========================================================
// MERGE CLINICAL WORKLIST AND STAFF INTAKE QUEUE
// ==========================================================

export function mergeClinicalVisits(
  clinicalResponse: unknown,
  intakeResponse: unknown,
): ClinicalVisit[] {
  const clinicalRows = recordList(
    clinicalResponse,
    clinicalListKeys,
  )

  const intakeRows = recordList(
    intakeResponse,
    ['visits'],
  )

  // Match intake records using the backend-generated visit code.

  const intakeMap =
    new Map<string, JsonRecord>()

  for (const row of intakeRows) {
    const code = textValue(
      row.visit_code,
    )

    if (code) {
      intakeMap.set(
        code,
        row,
      )
    }
  }

  const visits: ClinicalVisit[] = []

  const seen = new Set<string>()

  // The clinical worklist determines which visits
  // are included in the review dashboard.

  for (const row of clinicalRows) {
    const code = textValue(
      row.visit_code,
    )

    if (!code || seen.has(code)) {
      continue
    }

    seen.add(code)

    const intake = intakeMap.get(code)

    visits.push({
      visit_code: code,

      patient_name:
        textValue(intake?.patient_name) ??
        textValue(row.patient_name),

      patient_code:
        textValue(intake?.patient_code) ??
        textValue(row.patient_code),

      // The staff intake queue provides the actual
      // patient visit status.

      status:
        textValue(intake?.status),

      // Do not fabricate a clinical priority
      // when the backend has not supplied one.

      clinical_priority:
        textValue(intake?.clinical_priority) ??
        textValue(intake?.priority) ??
        textValue(row.clinical_priority) ??
        textValue(row.priority),
    })
  }

  return visits
}

// ==========================================================
// MEDICAL INFORMATION NORMALIZATION
// ==========================================================

function medicalInformation(
  value: unknown,
): MedicalInformation {
  const record = asRecord(value)

  if (!record) {
    return {
      status: 'unknown',
      items: [],
    }
  }

  const status =
    textValue(record.status) ??
    'unknown'

  const items = Array.isArray(record.items)
    ? record.items
        .filter(
          (item): item is string =>
            typeof item === 'string',
        )
        .map(item => item.trim())
        .filter(item => item !== '')
    : []

  return {
    status,
    items,
  }
}

// ==========================================================
// PATIENT MEDICAL DETAIL VALIDATION
// ==========================================================

export function parsePatientDetail(
  response: unknown,
  expectedVisitCode: string,
): PatientDetail {
  const record = asRecord(response)

  // Prevent information belonging to a different visit
  // from being displayed for the selected patient.

  if (
    !record ||
    record.visit_code !== expectedVisitCode
  ) {
    throw new Error(
      'Patient details could not be matched to the selected visit.',
    )
  }

  return {
    visit_code:
      expectedVisitCode,

    patient_name:
      textValue(record.patient_name),

    patient_code:
      textValue(record.patient_code),

    date_of_birth:
      textValue(record.date_of_birth),

    status:
      textValue(record.status),

    complaint:
      textValue(record.complaint),

    symptom_duration:
      textValue(record.symptom_duration),

    medical_history:
      medicalInformation(
        record.medical_history,
      ),

    medications:
      medicalInformation(
        record.medications,
      ),

    allergies:
      medicalInformation(
        record.allergies,
      ),

    clinical_verification:
      textValue(
        record.clinical_verification,
      ),

    patient_confirmed:
      typeof record.patient_confirmed === 'boolean'
        ? record.patient_confirmed
        : null,

    reported_handoff_message:
      textValue(
        record.reported_handoff_message,
      ),
  }
}

// ==========================================================
// HUMAN-READABLE MEDICAL INFORMATION
// ==========================================================

export function medicalLabel(
  value: MedicalInformation,
): string {
  const status = readable(
    value.status,
  )

  if (value.items.length === 0) {
    return status
  }

  return `${status}: ${value.items.join(', ')}`
}

// ==========================================================
// STAFF NOTIFICATION RESPONSE VALIDATION
// ==========================================================

export function parseNotifications(
  response: unknown,
): {
  notifications: StaffNotification[]
  complete: boolean
} {
  const keys = [
    'notifications',
    'items',
    'results',
    'records',
  ]

  const rows = recordList(
    response,
    keys,
  )

  const notifications:
    StaffNotification[] = []

  let complete = validRows(
    response,
    keys,
  )

  // Supports both the database field name
  // and the existing staff API field name.

  for (const row of rows) {
    const type =
      textValue(row.notification_type) ??
      textValue(row.type)

    const acknowledgementValid =
      row.acknowledged_at === null ||
      (
        typeof row.acknowledged_at === 'string' &&
        row.acknowledged_at.trim() !== ''
      )

    // A missing acknowledgement field must not
    // automatically be interpreted as pending.

    if (
      typeof row.id !== 'number' ||
      !Number.isSafeInteger(row.id) ||
      row.id <= 0 ||
      !type ||
      !acknowledgementValid
    ) {
      complete = false
      continue
    }

    notifications.push({
      id: row.id,

      visit_id:
        typeof row.visit_id === 'number'
          ? row.visit_id
          : null,

      notification_type:
        type.toLowerCase(),

      message:
        textValue(row.message) ??
        'Notification message unavailable.',

      created_at:
        textValue(row.created_at),

      acknowledged_at:
        textValue(row.acknowledged_at),
    })
  }

  return {
    notifications,
    complete,
  }
}

// ==========================================================
// HOSPITAL TIMESTAMP FORMATTING
// ==========================================================

export function formatHospitalTime(
  value: unknown,
): string {
  const timestamp = textValue(value)

  if (!timestamp) {
    return 'Timestamp unavailable'
  }

  // Accept explicit ISO timezone offsets only.
  // Do not silently assign a timezone to naive timestamps.

  if (
    !/(Z|[+-]\d{2}:\d{2})$/i.test(timestamp)
  ) {
    return timestamp + ' (timezone unspecified)'
  }

  const date = new Date(timestamp)

  if (Number.isNaN(date.getTime())) {
    return 'Invalid timestamp'
  }

  return (
    date.toLocaleString(
      'en-IN',
      {
        dateStyle: 'medium',
        timeStyle: 'short',
        timeZone: 'Asia/Kolkata',
      },
    ) + ' IST'
  )
}

// ==========================================================
// FETCH AUTHORIZED PATIENT IDENTITY
// ==========================================================

export async function fetchPatientIdentity(
  request: AuthorizedRequest,
  visitCode: string,
  signal?: AbortSignal,
): Promise<PatientIdentity> {
  const normalizedCode = textValue(
    visitCode,
  )

  if (!normalizedCode) {
    throw new Error(
      'A valid patient visit reference is required.',
    )
  }

  const response = await request<unknown>(
    clinicalEndpoints.patientDetail(
      normalizedCode,
    ),
    {
      signal,
      timeoutMs: 15000,
    },
  )

  const record = asRecord(response)

  if (
    !record ||
    record.visit_code !== normalizedCode
  ) {
    throw new Error(
      'Patient identity could not be verified.',
    )
  }

  // Retain only the identity fields needed to display
  // the clinical worklist.
  //
  // This is a temporary local POC enrichment approach.
  // Other medical fields are not retained here.

  return {
    patient_name:
      textValue(record.patient_name),

    patient_code:
      textValue(record.patient_code),
  }
}