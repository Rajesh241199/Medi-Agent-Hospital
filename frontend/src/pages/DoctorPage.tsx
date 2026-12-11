import { useState } from 'react'

import { useHospitalData } from '../hooks/useHospitalData'

import {
  parsePatientDetail,
  medicalLabel,
  formatHospitalTime,
} from '../api/clinical'

import type {
  PatientDetail,
} from '../api/clinical'

import {
  resolveBusinessAction,
  schedulingReads,
  schedulingEndpoints,
} from '../api/scheduling'

import type {
  WorkflowContext,
} from '../api/scheduling'

import {
  parseSchedulingResponse,
  verifyCaseProposal,
  appointmentStart,
  appointmentEnd,
  hasExplicitTimezone,
  recordState,
} from '../api/staffScheduling'

import type {
  SchedulingRecord,
  SchedulingRecordKind,
} from '../api/staffScheduling'

import type {
  HospitalContract,
  HospitalOperation,
} from '../api/hospitalContract'

import {
  ActionCard,
  ErrorNotice,
  MetricCard,
  useStaffContract,
  WorkspaceHeader,
} from '../components/StaffWorkflow'

import {
  SchedulingReadPanel,
  SchedulingRecordCards,
  DoctorCalendar,
} from '../components/StaffScheduling'

import './HospitalDashboards.css'
import './StaffWorkspace.css'

function DoctorPatientSummary({
  patient,
}: {
  patient: PatientDetail
}) {
  return (
    <div className="panel">
      <h3>Assigned patient information</h3>

      <div className="clinical-summary-grid">
        {[
          ['Patient name',
            patient.patient_name ??
              'Not exposed by scheduling API'],
          ['Patient code',
            patient.patient_code ??
              'Not exposed by scheduling API'],
          ['Visit reference', patient.visit_code],
          ['Reported complaint', patient.complaint],
          ['Symptom duration', patient.symptom_duration],
          ['Medical history', medicalLabel(patient.medical_history)],
          ['Medications', medicalLabel(patient.medications)],
          ['Allergies', medicalLabel(patient.allergies)],
        ].map(([label, value]) => (
          <div key={label}>
            <small>{label}</small>
            <strong>{value ?? 'Not reported'}</strong>
          </div>
        ))}
      </div>

      {patient.status === 'urgent_handoff' && (
        <div className="alert alert-error">
          This visit requires immediate human
          assistance. Routine scheduling must
          not proceed.
        </div>
      )}
    </div>
  )
}

// Verified doctor case detail integration

function doctorRecord(
  value: unknown,
): Record<string, unknown> | null {
  return value !== null &&
    typeof value === 'object' &&
    !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
}

function doctorIdentifier(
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
    /^[1-9][0-9]*$/.test(value)
  ) {
    return value
  }

  return null
}

function DoctorDecision({
  contract,
  record,
  disabled,
  onSuccess,
}: {
  contract: HospitalContract
  record: SchedulingRecord
  disabled: boolean
  onSuccess: () => void
}) {
  const isConsultation =
    record.kind === 'consultation'

  const isProposal =
    record.kind === 'proposal'

  const caseId =
    doctorIdentifier(record.context.case_id)

  const inboxConsultationId =
    doctorIdentifier(record.context.consultation_id)

  const caseOperation =
    contract.operations.find(operation =>
      operation.method === 'GET' &&
      operation.path ===
        '/api/v1/scheduling/cases/{case_id}' &&
      operation.roles.includes('doctor'),
    )

  const casePath =
    caseOperation && caseId
      ? caseOperation.path.replace(
          '{case_id}',
          encodeURIComponent(caseId),
        )
      : null

  const detail = useHospitalData<unknown>(
    casePath,
    10000,
  )

  const caseData = doctorRecord(detail.data)

  const consultation =
    doctorRecord(caseData?.consultation)

  const summary =
    doctorRecord(caseData?.clinical_summary)

  // Verified stage-two proposal context
  const verifiedProposalRecord = isProposal
    ? verifyCaseProposal(detail.data, record.context)
    : null

  const consultationId = isProposal
    ? doctorIdentifier(verifiedProposalRecord?.context.consultation_id)
    : inboxConsultationId

  const caseVerified =
    caseId !== null &&
    doctorIdentifier(caseData?.case_id) === caseId

  const consultationVerified =
    consultationId !== null &&
    doctorIdentifier(consultation?.id) ===
      consultationId

  const returnedVisitCode =
    typeof summary?.visit_code === 'string'
      ? summary.visit_code.trim()
      : ''

  const visitCode =
    caseVerified &&
    consultationVerified &&
    returnedVisitCode &&
    (
      !record.context.visit_code ||
      record.context.visit_code === returnedVisitCode
    )
      ? returnedVisitCode
      : ''

  let patient: PatientDetail | null = null

  let detailError: string | null = null

  if (!caseOperation) {
    detailError =
      'Authorized scheduling case operation unavailable.'
  }

  if (detail.data != null) {

    if (!caseVerified || !consultationVerified) {

      detailError =
        'Scheduling case or consultation identity mismatch.'

    } else if (
      !summary ||
      !visitCode ||
      typeof summary.intake_status !== 'string' ||
      summary.patient_confirmed !== true
    ) {

      detailError =
        'Confirmed patient clinical summary is unavailable.'

    } else {

      try {

        patient = parsePatientDetail(
          {
            ...summary,
            status: summary.intake_status,
          },
          visitCode,
        )

        if (
          patient.visit_code !== visitCode ||
          patient.patient_confirmed !== true ||
          patient.status !== summary.intake_status
        ) {
          patient = null

          detailError =
            'Patient clinical summary verification failed.'
        }

      } catch (error) {

        detailError =
          error instanceof Error
            ? error.message
            : 'Patient detail validation failed.'

      }
    }
  }

  const verifiedProposal =
    caseVerified && consultationVerified
      ? verifiedProposalRecord?.data ?? null
      : null

  const start =
    verifiedProposal
      ? appointmentStart(verifiedProposal)
      : null

  const end =
    verifiedProposal
      ? appointmentEnd(verifiedProposal)
      : null

  const state =
    isConsultation
      ? typeof consultation?.decision === 'string'
        ? consultation.decision
        : null
      : verifiedProposal
        ? recordState(verifiedProposal)
        : null

  const completedStates = [
    'accepted',
    'approved',
    'doctor_approved',
    'patient_confirmed',
    'booked',
    'rejected',
    'cancelled',
    'canceled',
    'expired',
    'completed',
  ]

  const completed =
    state !== null &&
    completedStates.includes(state)

  const rawDeadline =
    isConsultation
      ? consultation?.deadline
      : verifiedProposal?.deadline ??
        verifiedProposal?.expires_at

  const deadline =
    typeof rawDeadline === 'string'
      ? rawDeadline
      : null

  const deadlineVerified =
    hasExplicitTimezone(deadline)

  const expired =
    deadline !== null &&
    deadlineVerified &&
    Date.parse(deadline) <= Date.now()

  const patientBlocked =
    !patient ||
    !visitCode ||
    detail.loading ||
    Boolean(detail.error) ||
    Boolean(detailError) ||
    patient.status === 'urgent_handoff' ||
    Boolean(summary?.reported_handoff_message)

  const consultationBlocked =
    isConsultation &&
    (
      !caseVerified ||
      !consultationVerified ||
      state !== 'pending' ||
      caseData?.state !==
        'awaiting_doctor_acceptance' ||
      !deadlineVerified ||
      patientBlocked
    )

  const proposalBlocked =
    isProposal &&
    (
      !verifiedProposal ||
      state !== 'pending' ||
      consultation?.decision !== 'accepted' ||
      !start || !end ||
      !hasExplicitTimezone(start) ||
      !hasExplicitTimezone(end) ||
      Date.parse(end) <= Date.parse(start) ||
      Date.parse(start) <= Date.now() ||
      (appointmentStart(record.data) !== null &&
        Date.parse(appointmentStart(record.data)!) !== Date.parse(start)) ||
      (appointmentEnd(record.data) !== null &&
        Date.parse(appointmentEnd(record.data)!) !== Date.parse(end)) ||
      !deadlineVerified ||
      patientBlocked
    )

  const action = isConsultation
    ? resolveBusinessAction(
        contract,
        'consultationDecision',
        'doctor',
      )
    : resolveBusinessAction(
        contract,
        'proposalDecision',
        'doctor',
      )

  return (
    <div className="staff-section-stack">

      <ErrorNotice message={detail.error} />
      <ErrorNotice message={detailError} />

      {detail.loading && (
        <p className="muted">
          Verifying assigned patient information...
        </p>
      )}

      {state && (
        <p className="muted">
          Current decision status: {state}
        </p>
      )}

      {deadline && deadlineVerified && (
        <p className="muted">
          Decision deadline: {formatHospitalTime(deadline)}
        </p>
      )}

      {patient && (
        <DoctorPatientSummary patient={patient} />
      )}

      {consultationBlocked && (
        <div className="hospital-notice">
          Consultation authorization requires a
          verified patient summary, a matching pending
          consultation and a valid decision deadline.
        </div>
      )}

      {isProposal && (
        <section className="staff-agent-proposal">
          <span className="eyebrow">
            SCHEDULING AGENT
          </span>

          <h3>Proposed appointment time</h3>

          <div className="staff-proposed-time">
            {start
              ? formatHospitalTime(start)
              : 'Time unavailable'}
          </div>

          {end && (
            <p className="muted">
              Ends: {formatHospitalTime(end)}
            </p>
          )}

          <p>
            Review the proposed time. If it does not
            suit your availability, reject the proposal
            and provide an alternative timing preference
            using the supported decision form.
          </p>

          <div className="hospital-notice">
            Example preference:
            Find another available appointment
            after 3:30 PM.
          </div>

          {proposalBlocked && (
            <div className="alert alert-error">
              The exact proposed appointment time
              could not be verified. Approval is disabled.
            </div>
          )}
        </section>
      )}

      {(completed || expired) && (
        <div className="hospital-notice">
          This record is no longer eligible for
          the selected approval action.
        </div>
      )}

      <ActionCard
        title={
          isConsultation
            ? 'Submit consultation decision'
            : 'Submit appointment-time decision'
        }
        description={
          isConsultation
            ? 'Accept or reject the clinical consultation. Acceptance does not approve an appointment time.'
            : 'Approve the exact proposed time or reject it and request another suitable time.'
        }
        contract={contract}
        operation={action}
        context={{
          ...record.context,
          ...(verifiedProposalRecord?.context ?? {}),
          ...(visitCode
            ? { visit_code: visitCode }
            : {}),
        }}
        disabled={
          disabled ||
          completed ||
          expired ||
          patientBlocked ||
          consultationBlocked ||
          proposalBlocked
        }
        onSuccess={onSuccess}
      />

    </div>
  )
}

function DoctorInbox({
  data,
  contract,
  expectedKind,
  disabled,
  onSuccess,
  onContext,
}: {
  data: unknown
  contract: HospitalContract
  expectedKind?: SchedulingRecordKind
  disabled: boolean
  onSuccess: () => void
  onContext: (
    context: WorkflowContext,
  ) => void
}) {
  const [selectedKey, setSelectedKey] =
    useState('')

  const response = parseSchedulingResponse(
    data,
    expectedKind,
  )

  const consultations =
    response.records.filter(
      record => record.kind === 'consultation',
    )

  const proposals =
    response.records.filter(
      record => record.kind === 'proposal',
    )

  const selected =
    response.records.find(
      record => record.key === selectedKey,
    )

  const choose = (
    record: SchedulingRecord,
  ) => {
    setSelectedKey(record.key)
    onContext(record.context)
  }

  return (
    <div className="staff-section-stack">

      <div className="hospital-kpi-grid">
        <MetricCard
          title="Returned consultation requests"
          value={
            response.recognized
              ? consultations.length
              : '—'
          }
        />

        <MetricCard
          title="Returned appointment proposals"
          value={
            response.recognized
              ? proposals.length
              : '—'
          }
        />

        <MetricCard
          title="Approval stages"
          value="2"
          description="Consultation and timing"
        />
      </div>

      {response.records.some(
        record =>
          record.kind === 'case' ||
          record.kind === 'appointment',
      ) &&
        consultations.length === 0 &&
        proposals.length === 0 && (
          <div className="hospital-notice">
            Scheduling records were returned, but
            no actionable consultation or proposal
            identifiers were recognized.
          </div>
        )}

      {expectedKind !== 'proposal' && (
        <section className="panel">
          <h3>Stage 1 — Consultation requests</h3>

          <SchedulingRecordCards
            response={response}
            records={consultations}
            selectedKey={selectedKey}
            onSelect={choose}
            disabled={disabled}
            emptyMessage="No assigned consultation requests were returned."
          />
        </section>
      )}

      {expectedKind !== 'consultation' && (
        <section className="panel">
          <h3>Stage 2 — Appointment proposals</h3>

          <SchedulingRecordCards
            response={response}
            records={proposals}
            selectedKey={selectedKey}
            onSelect={choose}
            disabled={disabled}
            emptyMessage="No appointment proposals were returned."
          />
        </section>
      )}

      {selected && (
        selected.kind === 'consultation' ||
        selected.kind === 'proposal'
      ) && (
        <DoctorDecision
          key={selected.key}
          contract={contract}
          record={selected}
          disabled={disabled}
          onSuccess={() => {
            setSelectedKey('')
            onSuccess()
          }}
        />
      )}

      {selectedKey && !selected && (
        <div className="hospital-notice">
          The selected request is no longer present
          in the returned inbox. Select a current record.
        </div>
      )}

    </div>
  )
}

function inboxKind(
  operation: HospitalOperation,
): SchedulingRecordKind | undefined {
  if (
    operation.path ===
      schedulingEndpoints.doctorPending
  ) {
    // Combined inbox: infer record kind from explicit
    // collection names and record identifiers only.
    return undefined
  }

  const segments = operation.path.split('/')

  if (
    segments.includes('proposals') ||
    segments.includes('appointment-proposals')
  ) {
    return 'proposal'
  }

  if (
    segments.includes('consultations') ||
    segments.includes('consultation-requests')
  ) {
    return 'consultation'
  }

  return undefined
}

export default function DoctorPage() {
  const { contract, error } =
    useStaffContract()

  const [revision, setRevision] =
    useState(0)

  const [context, setContext] =
    useState<WorkflowContext>({})

  const inboxOperations = schedulingReads(
    contract,
    'doctor',
    [
      'doctor_inbox',
      'consultation',
      'proposal',
    ],
  )

  const calendarOperations = schedulingReads(
    contract,
    'doctor',
    ['calendar'],
  )

  function refreshAll() {
    setRevision(value => value + 1)
  }

  return (
    <div className="hospital-dashboard staff-workspace">

      <WorkspaceHeader
        eyebrow="SPECIALIST DOCTOR"
        title="Consultations and appointment calendar"
        description="Review consultation requests, inspect authorized calendar availability and negotiate appointment times."
        onRefresh={refreshAll}
      />

      <ErrorNotice message={error} />

      <div className="hospital-stage-grid">
        {[
          [
            '01',
            'Consultation acceptance',
            'Accept or reject the consultation request.',
          ],
          [
            '02',
            'Calendar availability',
            'The scheduling agent checks available slots.',
          ],
          [
            '03',
            'Appointment-time approval',
            'Approve the proposed time or request an alternative.',
          ],
        ].map(([number, title, description]) => (
          <article
            className="panel staff-stage"
            key={number}
          >
            <span>{number}</span>
            <h3>{title}</h3>
            <p>{description}</p>
          </article>
        ))}
      </div>

      <section className="staff-section-heading">
        <h2>Doctor request inbox</h2>
        <p>
          Consultation acceptance and appointment
          approval remain separate decisions.
        </p>
      </section>

      {!contract && !error && (
        <p className="muted">
          Loading hospital API contract...
        </p>
      )}

      {contract &&
        inboxOperations.length === 0 && (
          <div className="hospital-notice">
            No authorized doctor inbox operation
            was found in the installed API contract.
          </div>
        )}

      {contract && inboxOperations.map(operation => (
        <SchedulingReadPanel
          key={`${operation.id}-${revision}`}
          title={operation.title}
          contract={contract}
          operation={operation}
          context={context}
        >
          {({ data, disabled }) => (
            <DoctorInbox
              data={data}
              contract={contract}
              expectedKind={inboxKind(operation)}
              disabled={disabled}
              onSuccess={refreshAll}
              onContext={setContext}
            />
          )}
        </SchedulingReadPanel>
      ))}

      <section className="staff-section-heading">
        <h2>Doctor calendar</h2>

        <p>
          Calendar events and availability are
          retrieved from authorized backend operations.
        </p>
      </section>

      {contract &&
        calendarOperations.length === 0 && (
          <div className="hospital-notice">
            A dedicated doctor calendar read operation
            is not exposed in the installed contract.

            The scheduling agent may still use internal
            calendar availability when proposing
            appointments. Full calendar display requires
            a supported doctor-authorized read endpoint.
          </div>
        )}

      {contract && calendarOperations.map(operation => (
        <SchedulingReadPanel
          key={`${operation.id}-${revision}`}
          title={operation.title}
          contract={contract}
          operation={operation}
          context={context}
        >
          {({ data }) => (
            <DoctorCalendar data={data} />
          )}
        </SchedulingReadPanel>
      ))}

      <section className="panel">
        <h3>Appointment negotiation policy</h3>

        <div className="hospital-notice">
          Consultation acceptance authorizes only
          the consultation. The backend scheduling
          agent must identify a valid time.

          Rejection of a proposed time does not create
          an appointment. Any alternative proposal
          requires its own doctor decision and applicable
          patient confirmation.
        </div>
      </section>

    </div>
  )
}