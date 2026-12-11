import type {
  AuthorizedOptions,
} from '../auth/AuthProvider'


export type PatientMode =
  | 'new'
  | 'returning'


export type IntakeStatus =
  | 'in_progress'
  | 'awaiting_review'
  | 'urgent_handoff'


export type MedicalStatus =
  | 'unknown'
  | 'present'


export interface MedicalInformation {
  status: MedicalStatus
  items: string[]
}


export interface PatientRegistration {
  mode: PatientMode
  synthetic: true
  date_of_birth: string
  language: 'en'
  patient_code?: string
}


export interface IntakeSession {
  session_code: string
  intake_token: string
  patient_code: string
  visit_code: string
  status: IntakeStatus
  version: number
}


export interface IntakeSuggestion {
  complaint?: string | null
  symptom_duration?: string | null
  medical_history?: unknown
  medications?: unknown
  allergies?: unknown
}


export interface IntakeResponse {
  status?: IntakeStatus
  version?: number
  next_question?: string | null
  suggested?: IntakeSuggestion | null
  visit_code?: string
  patient_confirmed?: boolean
  staff_notification_records?: number
}


export interface ConfirmationPayload {
  version: number
  confirmed: true
  complaint: string
  symptom_duration: string
  medical_history: MedicalInformation
  medications: MedicalInformation
  allergies: MedicalInformation
}


export interface MedicalDraft {
  status: '' | MedicalStatus
  text: string
}


export interface IntakeDraft {
  complaint: string
  symptomDuration: string
  medicalHistory: MedicalDraft
  medications: MedicalDraft
  allergies: MedicalDraft
}


type AuthorizedRequest = <T>(
  path: string,
  options?: AuthorizedOptions,
) => Promise<T>


const API = '/api/v1/intake'


export function emptyDraft(): IntakeDraft {

  return {
    complaint: '',
    symptomDuration: '',

    medicalHistory: {
      status: '',
      text: '',
    },

    medications: {
      status: '',
      text: '',
    },

    allergies: {
      status: '',
      text: '',
    },
  }
}


export function cleanItems(value: string): string[] {

  return Array.from(
    new Set(
      value
        .split(/[\n;]+/)
        .map(item => item.trim())
        .filter(Boolean),
    ),
  )
}


function suggestionItems(value: unknown): string[] {

  if (Array.isArray(value)) {

    return value
      .filter(
        (item): item is string =>
          typeof item === 'string',
      )
      .map(item => item.trim())
      .filter(Boolean)
  }

  if (
    value &&
    typeof value === 'object'
  ) {

    const record =
      value as Record<string, unknown>

    if (record.status === 'present') {
      return suggestionItems(record.items)
    }
  }

  return []
}


function medicalSuggestion(
  value: unknown,
): MedicalDraft {

  const items = suggestionItems(value)

  // Do not infer that an empty list or null means
  // the patient has no medical history or allergies.

  return {
    status: items.length ? 'present' : '',
    text: items.join('\n'),
  }
}


export function suggestionToDraft(
  suggested?: IntakeSuggestion | null,
): IntakeDraft {

  if (!suggested) {
    return emptyDraft()
  }

  return {
    complaint:
      typeof suggested.complaint === 'string'
        ? suggested.complaint
        : '',

    symptomDuration:
      typeof suggested.symptom_duration === 'string'
        ? suggested.symptom_duration
        : '',

    medicalHistory:
      medicalSuggestion(suggested.medical_history),

    medications:
      medicalSuggestion(suggested.medications),

    allergies:
      medicalSuggestion(suggested.allergies),
  }
}


export function validateMedicalDraft(
  value: MedicalDraft,
): boolean {

  if (value.status === 'unknown') {
    return true
  }

  if (value.status === 'present') {
    return cleanItems(value.text).length > 0
  }

  return false
}


export function validDraft(
  draft: IntakeDraft,
): boolean {

  return Boolean(

    draft.complaint.trim() &&

    draft.symptomDuration.trim() &&

    validateMedicalDraft(draft.medicalHistory) &&

    validateMedicalDraft(draft.medications) &&

    validateMedicalDraft(draft.allergies),
  )
}


function medicalPayload(
  value: MedicalDraft,
): MedicalInformation {

  if (!validateMedicalDraft(value)) {

    throw new Error(
      'Every medical information field must be reviewed.',
    )
  }

  if (value.status === 'present') {

    return {
      status: 'present',
      items: cleanItems(value.text),
    }
  }

  return {
    status: 'unknown',
    items: [],
  }
}


export function confirmationPayload(
  version: number,
  draft: IntakeDraft,
): ConfirmationPayload {

  if (
    !Number.isInteger(version) ||
    version < 0 ||
    !validDraft(draft)
  ) {
    throw new Error(
      'Patient information is incomplete.',
    )
  }

  return {
    version,
    confirmed: true,

    complaint: draft.complaint.trim(),

    symptom_duration:
      draft.symptomDuration.trim(),

    medical_history:
      medicalPayload(draft.medicalHistory),

    medications:
      medicalPayload(draft.medications),

    allergies:
      medicalPayload(draft.allergies),
  }
}


function sessionPath(
  session: IntakeSession,
): string {

  return (
    API +
    '/' +
    encodeURIComponent(session.session_code)
  )
}


export function validateSession(
  value: IntakeSession,
): IntakeSession {

  if (
    !value ||

    typeof value.session_code !== 'string' ||
    !value.session_code ||

    typeof value.intake_token !== 'string' ||
    !value.intake_token ||

    typeof value.patient_code !== 'string' ||
    !value.patient_code ||

    typeof value.visit_code !== 'string' ||
    !value.visit_code ||

    !Number.isInteger(value.version) ||
    value.version !== 0 ||

    value.status !== 'in_progress'
  ) {
    throw new Error(
      'The backend returned an invalid intake session.',
    )
  }

  return value
}


export function validateActiveResponse(
  response: IntakeResponse,
): number {

  if (
    response.status !== undefined &&
    response.status !== 'in_progress'
  ) {
    throw new Error(
      'The intake is no longer active.',
    )
  }

  if (
    typeof response.version !== 'number' ||
    !Number.isInteger(response.version) ||
    response.version < 0
  ) {
    throw new Error(
      'The backend did not return a valid intake version.',
    )
  }

  return response.version
}


export function createIntakeApi(
  authorized: AuthorizedRequest,
) {

  return {

    async start(
      registration: PatientRegistration,
    ): Promise<IntakeSession> {

      const response =
        await authorized<IntakeSession>(
          `${API}/start`,
          {
            method: 'POST',
            body: registration,
          },
        )

      return validateSession(response)
    },


    get(session: IntakeSession) {

      return authorized<IntakeResponse>(
        sessionPath(session),
        {
          intakeToken: session.intake_token,
        },
      )
    },


    message(
      session: IntakeSession,
      message: string,
    ) {

      return authorized<IntakeResponse>(
        `${sessionPath(session)}/message`,
        {
          method: 'POST',

          intakeToken: session.intake_token,

          timeoutMs: 180000,

          body: {
            version: session.version,
            message: message.trim(),
          },
        },
      )
    },


    confirm(
      session: IntakeSession,
      draft: IntakeDraft,
    ) {

      return authorized<IntakeResponse>(
        `${sessionPath(session)}/confirm`,
        {
          method: 'POST',

          intakeToken: session.intake_token,

          body: confirmationPayload(
            session.version,
            draft,
          ),
        },
      )
    },


    staffHelp(session: IntakeSession) {

      return authorized<IntakeResponse>(
        `${sessionPath(session)}/staff-help`,
        {
          method: 'POST',

          intakeToken: session.intake_token,

          timeoutMs: 15000,
        },
      )
    },
  }
}