import {
  asRecord,
  getFields,
  prepareRequest,
} from './hospitalContract'

import type {
  HospitalContract,
  HospitalOperation,
  JsonRecord,
} from './hospitalContract'

import {
  contextFromRecord,
  identifier,
} from './scheduling'

import type {
  FieldChoice,
  WorkflowContext,
} from './scheduling'

export type SchedulingRecordKind =
  | 'case'
  | 'consultation'
  | 'proposal'
  | 'appointment'

export interface SchedulingRecord {
  key: string
  kind: SchedulingRecordKind
  context: WorkflowContext
  data: JsonRecord
}

export interface SchedulingResponse {
  records: SchedulingRecord[]
  recognized: boolean
  invalidRecords: number
}

const COLLECTIONS: Record<
  string,
  SchedulingRecordKind
> = {
  cases: 'case',
  scheduling_cases: 'case',

  consultations: 'consultation',
  consultation_requests: 'consultation',
  pending_consultations: 'consultation',
  pending_consultation_requests: 'consultation',

  proposals: 'proposal',
  appointment_proposals: 'proposal',
  pending_proposals: 'proposal',
  pending_appointment_proposals: 'proposal',
  doctor_proposals: 'proposal',

  appointments: 'appointment',
  booked_appointments: 'appointment',
}

const ID_FIELDS: Record<
  SchedulingRecordKind,
  string
> = {
  case: 'case_id',
  consultation: 'consultation_id',
  proposal: 'proposal_id',
  appointment: 'appointment_id',
}

function detectKind(
  row: JsonRecord,
): SchedulingRecordKind | undefined {
  // Prefer the most specific explicit record identifier.
  // A proposal may also contain its parent consultation
  // and scheduling case identifiers.

  if (
    identifier(row.case_id) &&
    !identifier(row.consultation_id) &&
    !identifier(row.proposal_id) &&
    (
      asRecord(row.consultation) !== null ||
      Array.isArray(row.proposals) ||
      asRecord(row.clinical_summary) !== null
    )
  ) {
    return 'case'
  }

  if (identifier(row.proposal_id)) {
    return 'proposal'
  }

  if (identifier(row.appointment_id)) {
    return 'appointment'
  }

  if (identifier(row.consultation_id)) {
    return 'consultation'
  }

  if (identifier(row.case_id)) {
    return 'case'
  }

  return undefined
}

// Verified stage-two proposal context
// The case snapshot exposes one current consultation and its proposals.
// Never use the case ID or proposal ID as a consultation ID.
function caseConsultationId(
  row: JsonRecord,
  caseId: string,
): string | null {
  const current = asRecord(row.consultation)
  if (!current) return null
  const id = identifier(current.id)
  const explicit = identifier(current.consultation_id)
  if (current.id != null && !id) return null
  if (current.consultation_id != null && !explicit) return null
  if (id && explicit && id !== explicit) return null
  const resolved = explicit ?? id
  if (!resolved) return null
  if (row.consultation_id != null &&
      identifier(row.consultation_id) !== resolved) return null
  if (current.case_id != null &&
      identifier(current.case_id) !== caseId) return null
  const alternate = asRecord(row.current_consultation)
  if (alternate &&
      (identifier(alternate.consultation_id) ?? identifier(alternate.id)) !== resolved) {
    return null
  }
  return resolved
}

// Resolve only an exact, unique proposal in the authorized case snapshot.
// For a sibling proposal without a foreign key, the case snapshot's
// current-consultation scope is required; conflicting IDs fail closed.
export function verifyCaseProposal(
  value: unknown,
  expected: WorkflowContext,
): SchedulingRecord | null {
  const root = asRecord(value)
  if (!root || !expected.case_id || !expected.proposal_id ||
      identifier(root.case_id) !== expected.case_id ||
      !Array.isArray(root.proposals)) return null
  const consultationId = caseConsultationId(root, expected.case_id)
  if (!consultationId ||
      (expected.consultation_id && expected.consultation_id !== consultationId)) {
    return null
  }
  const current = asRecord(root.consultation)
  if (expected.doctor_id &&
      identifier(current?.doctor_id) !== expected.doctor_id) return null
  const matches = root.proposals.map(asRecord).filter(row => row && (
    identifier(row.proposal_id) === expected.proposal_id ||
    identifier(row.id) === expected.proposal_id
  ))
  if (matches.length !== 1) return null
  const row = matches[0]
  if (!row) return null
  if (row.id != null && identifier(row.id) !== expected.proposal_id) return null
  if (row.proposal_id != null &&
      identifier(row.proposal_id) !== expected.proposal_id) return null
  if (row.case_id != null && identifier(row.case_id) !== expected.case_id) return null
  if (row.consultation_id != null &&
      identifier(row.consultation_id) !== consultationId) return null
  if (row.doctor_id != null &&
      identifier(row.doctor_id) !== identifier(current?.doctor_id)) return null
  const context = contextFromRecord(row, 'proposal')
  context.case_id = expected.case_id
  context.consultation_id = consultationId
  const summary = asRecord(root.clinical_summary)
  const visit = identifier(summary?.visit_code)
  if (expected.visit_code && visit !== expected.visit_code) return null
  if (row.visit_code != null && identifier(row.visit_code) !== visit) return null
  if (visit) context.visit_code = visit
  return { key: `proposal:${expected.proposal_id}`, kind: 'proposal', context, data: row }
}

function proposalParent(row: JsonRecord, parent: WorkflowContext): WorkflowContext {
  const id = parent.case_id ? caseConsultationId(row, parent.case_id) : null
  return id ? { ...parent, consultation_id: id } : parent
}

export function parseSchedulingResponse(
  value: unknown,
  expectedKind?: SchedulingRecordKind,
): SchedulingResponse {
  const records =
    new Map<string, SchedulingRecord>()

  let recognized = false
  let invalidRecords = 0

  function add(
    raw: unknown,
    kindHint?: SchedulingRecordKind,
    parent: WorkflowContext = {},
    depth = 0,
  ) {
    if (depth > 2) {
      invalidRecords += 1
      return
    }

    const row = asRecord(raw)

    if (!row) {
      invalidRecords += 1
      return
    }

    const kind =
      kindHint ?? detectKind(row)

    if (!kind) {
      invalidRecords += 1
      return
    }

    const context = contextFromRecord(
      row,
      kind === 'appointment'
        ? undefined
        : kind,
    )

    if (
      kind === 'appointment' &&
      kindHint === 'appointment' &&
      !context.appointment_id
    ) {
      const id = identifier(row.id)

      if (id) {
        context.appointment_id = id
      }
    }

    const summary =
      asRecord(row.clinical_summary)

    const summaryVisit =
      identifier(summary?.visit_code)

    if (
      summaryVisit &&
      context.visit_code &&
      context.visit_code !== summaryVisit
    ) {
      invalidRecords += 1
      return
    }

    if (
      summaryVisit &&
      !context.visit_code
    ) {
      context.visit_code = summaryVisit
    }

    for (
      const field of [
        'case_id',
        'visit_code',
        'consultation_id',
      ]
    ) {
      if (
        parent[field] &&
        context[field] &&
        parent[field] !== context[field]
      ) {
        invalidRecords += 1
        return
      }

      if (
        parent[field] &&
        !context[field]
      ) {
        context[field] = parent[field]
      }
    }

    const id = context[ID_FIELDS[kind]]

    if (!id) {
      invalidRecords += 1
      return
    }

    const key = `${kind}:${id}`

    records.set(key, {
      key,
      kind,
      context,
      data: row,
    })

    // Handle explicitly named child records.
    // Do not interpret unrelated nested objects.

    if (
      kind === 'case' ||
      kind === 'consultation'
    ) {
      const children: Array<
        [string, SchedulingRecordKind]
      > = [
        ['consultation', 'consultation'],
        ['current_consultation', 'consultation'],
        ['proposal', 'proposal'],
        ['current_proposal', 'proposal'],
        ['appointment_proposal', 'proposal'],
        ['appointment', 'appointment'],
      ]

      const childCollections: Array<
        [string, SchedulingRecordKind]
      > = [
        ['consultations', 'consultation'],
        ['proposals', 'proposal'],
        ['appointment_proposals', 'proposal'],
        ['appointments', 'appointment'],
      ]

      for (
        const [name, childKind]
        of childCollections
      ) {
        const rows = row[name]

        if (
          Array.isArray(rows) &&
          childKind !== kind
        ) {
          for (const child of rows) {
            add(
              child,
              childKind,
              kind === 'case' && childKind === 'proposal' && name === 'proposals'
                ? proposalParent(row, context)
                : context,
              depth + 1,
            )
          }
        }
      }

      for (const [name, childKind] of children) {
        if (
          row[name] != null &&
          childKind !== kind
        ) {
          add(
            row[name],
            childKind,
            context,
            depth + 1,
          )
        }
      }
    }
  }

  if (Array.isArray(value)) {
    recognized = true

    for (const row of value) {
      add(row, expectedKind)
    }
  } else {
    const root = asRecord(value)

    if (
      root &&
      (
        (
          expectedKind === 'case' &&
          Boolean(
            identifier(root.case_id) ||
            identifier(root.id),
          )
        ) ||
        (
          !expectedKind &&
          detectKind(root) === 'case'
        )
      )
    ) {
      recognized = true
      add(root, 'case')
    } else if (root) {
      for (
        const [name, kind] of
        Object.entries(COLLECTIONS)
      ) {
        if (Array.isArray(root[name])) {
          recognized = true

          for (const row of root[name]) {
            add(row, kind)
          }
        }
      }

      for (
        const name of [
          'items',
          'results',
          'pending',
          'records',
          'requests',
        ]
      ) {
        const rows = root[name]

        if (Array.isArray(rows)) {
          recognized = true

          for (const row of rows) {
            add(row, expectedKind)
          }
        }
      }

      if (!recognized) {
        const kind =
          expectedKind ?? detectKind(root)

        if (kind && (
          identifier(root[ID_FIELDS[kind]]) ||
          (
            expectedKind &&
            identifier(root.id)
          )
        )) {
          recognized = true
          add(root, kind)
        }
      }
    }
  }

  return {
    records: Array.from(records.values()),
    recognized,
    invalidRecords,
  }
}

export function parseDepartmentOptions(
  value: unknown,
): FieldChoice[] {
  const root = asRecord(value)

  const rows = Array.isArray(value)
    ? value
    : root?.departments

  if (!Array.isArray(rows)) {
    return []
  }

  const result =
    new Map<string, FieldChoice>()

  for (const value of rows) {
    const row = asRecord(value)

    if (!row) {
      continue
    }

    const id =
      identifier(row.department_id) ??
      identifier(row.id)

    const name =
      row.department_name ??
      row.name

    if (
      !id ||
      typeof name !== 'string' ||
      !name.trim() ||
      row.is_active === false
    ) {
      continue
    }

    result.set(id, {
      value: id,
      label: name.trim(),
    })
  }

  return Array.from(result.values()).sort(
    (a, b) => a.label.localeCompare(b.label),
  )
}

export function recordState(
  row: JsonRecord,
): string | null {
  const value =
    row.state ?? row.status

  return typeof value === 'string'
    ? value.trim().toLowerCase()
    : null
}

export function appointmentStart(
  row: JsonRecord,
): string | null {
  const slot = asRecord(row.slot)

  const candidates = [
    row.starts_at,
    row.start_at,
    row.start_time,
    row.slot_start,
    row.start,
    row.appointment_time,
    slot?.starts_at,
    slot?.start_at,
    slot?.start_time,
  ]

  for (const value of candidates) {
    if (
      typeof value === 'string' &&
      value.trim()
    ) {
      return value.trim()
    }
  }

  return null
}

export function appointmentEnd(
  row: JsonRecord,
): string | null {
  const slot = asRecord(row.slot)

  const candidates = [
    row.ends_at,
    row.end_at,
    row.end_time,
    row.slot_end,
    row.end,
    slot?.ends_at,
    slot?.end_at,
    slot?.end_time,
  ]

  for (const value of candidates) {
    if (
      typeof value === 'string' &&
      value.trim()
    ) {
      return value.trim()
    }
  }

  return null
}

export function hasExplicitTimezone(
  timestamp: string | null,
): boolean {
  return Boolean(
    timestamp &&
    /(Z|[+-]\d{2}:\d{2})$/i.test(timestamp) &&
    !Number.isNaN(Date.parse(timestamp)),
  )
}

export interface PreparedRead {
  path: string | null
  missing: string[]
  error: string | null
}

export function prepareSchedulingRead(
  contract: HospitalContract,
  operation: HospitalOperation,
  context: WorkflowContext = {},
): PreparedRead {
  if (operation.method !== 'GET') {
    return {
      path: null,
      missing: [],
      error: 'Only read operations are supported.',
    }
  }

  try {
    const fields = getFields(
      contract,
      operation,
    )

    const missing: string[] = []

    const values: Record<string, string> = {}

    for (const field of fields) {
      const value = context[field.name]

      if (
        field.scope === 'path' &&
        !value
      ) {
        missing.push(field.name)
        continue
      }

      if (
        field.required &&
        !value
      ) {
        missing.push(field.name)
        continue
      }

      values[field.key] = value ?? ''
    }

    if (missing.length > 0) {
      return {
        path: null,
        missing,
        error: null,
      }
    }

    const request = prepareRequest(
      contract,
      operation,
      values,
    )

    if (request.method !== 'GET') {
      throw new Error('Unexpected request method.')
    }

    return {
      path: request.path,
      missing: [],
      error: null,
    }
  } catch (error) {
    return {
      path: null,
      missing: [],
      error:
        error instanceof Error
          ? error.message
          : 'Invalid read operation.',
    }
  }
}

export interface CalendarEntry {
  key: string
  start: string
  end: string | null
  state: string | null
  label: string
}

export function parseCalendar(
  value: unknown,
): {
  entries: CalendarEntry[]
  recognized: boolean
  invalidRecords: number
} {
  const root = asRecord(value)

  let recognized = Array.isArray(value)

  const rows: unknown[] =
    Array.isArray(value)
      ? [...value]
      : []

  if (root) {
    for (
      const field of [
        'slots',
        'available_slots',
        'appointments',
        'events',
        'blocks',
        'entries',
        'items',
        'calendar',
      ]
    ) {
      const collection = root[field]

      if (Array.isArray(collection)) {
        recognized = true
        rows.push(...collection)
      }
    }
  }

  const entries: CalendarEntry[] = []

  let invalidRecords = 0

  for (const value of rows) {
    const row = asRecord(value)

    if (!row) {
      invalidRecords += 1
      continue
    }

    const start = appointmentStart(row)
    const end = appointmentEnd(row)

    if (
      !start ||
      !hasExplicitTimezone(start)
    ) {
      invalidRecords += 1
      continue
    }

    const name =
      row.title ??
      row.patient_name ??
      row.doctor_name

    entries.push({
      key: `${identifier(row.id) ?? 'event'}:${start}:${entries.length}`,
      start,
      end,
      state: recordState(row),
      label:
        typeof name === 'string'
          ? name
          : 'Calendar entry',
    })
  }

  entries.sort(
    (a, b) =>
      Date.parse(a.start) -
      Date.parse(b.start),
  )

  return {
    entries,
    recognized,
    invalidRecords,
  }
}
// Recovery rules for the actual negotiation_service.view() response.
// Booking state and current negotiation state are intentionally distinct.
export function consultationStartMode(
  value: unknown,
  caseId: string,
): 'new' | 'restart' | null {
  const root = asRecord(value)
  if (!root || identifier(root.case_id) !== caseId ||
      root.booking_state !== 'reviewed' ||
      root.pending_approval_id !== null || root.appointment_id !== null) return null
  const summary = asRecord(root.clinical_summary)
  if (summary?.intake_status !== 'awaiting_review' ||
      summary.patient_confirmed !== true) return null
  if (root.state === 'reviewed' && root.consultation === null) return 'new'
  if ((root.state === 'manual_intervention_required' || root.state === 'expired') &&
      caseConsultationId(root, caseId)) return 'restart'
  return null
}

function timestampMs(value: unknown): number | null {
  return typeof value === 'string' && hasExplicitTimezone(value)
    ? Date.parse(value) : null
}

export function expiredConsultationContext(
  value: unknown,
  caseId: string,
  now = Date.now(),
): WorkflowContext | null {
  const root = asRecord(value)
  if (!root || identifier(root.case_id) !== caseId ||
      !['awaiting_doctor_acceptance', 'awaiting_slot_approval',
        'awaiting_patient_confirmation'].includes(String(root.state))) return null
  const consultationId = caseConsultationId(root, caseId)
  const deadline = timestampMs(asRecord(root.consultation)?.deadline)
  if (!consultationId || deadline === null || deadline > now) return null
  return { case_id: caseId, consultation_id: consultationId }
}

export function patientConfirmationEligible(
  value: unknown,
  expected: WorkflowContext,
  now = Date.now(),
): boolean {
  const root = asRecord(value)
  if (!root || root.state !== 'awaiting_patient_confirmation' ||
      asRecord(root.consultation)?.decision !== 'accepted' ||
      !expected.consultation_id || !Array.isArray(root.proposals)) return false
  const verified = verifyCaseProposal(value, expected)
  if (!verified || verified.data.state !== 'doctor_accepted') return false
  // Backend orders proposals by sequence and only accepts the latest one.
  const last = asRecord(root.proposals[root.proposals.length - 1])
  if (identifier(last?.id) !== expected.proposal_id) return false
  const expiry = timestampMs(verified.data.expires_at)
  const deadline = timestampMs(asRecord(root.consultation)?.deadline)
  const start = timestampMs(verified.data.starts_at)
  const end = timestampMs(verified.data.ends_at)
  return expiry !== null && deadline !== null && start !== null && end !== null &&
    expiry > now && deadline > now && start > now && end > start
}
