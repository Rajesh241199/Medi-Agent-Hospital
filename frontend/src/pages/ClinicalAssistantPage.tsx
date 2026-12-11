import {
  useEffect,
  useState,
  useRef,
} from 'react'

import { useAuth } from '../auth/AuthProvider'
import { useHospitalData } from '../hooks/useHospitalData'

import type { ClinicalOptionsResponse } from '../api/client'

import {
  clinicalEndpoints,
  clinicalListKeys,
  mergeClinicalVisits,
  fetchPatientIdentity,
  parsePatientDetail,
  parseNotifications,
  medicalLabel,
  validRows,
  formatHospitalTime,
} from '../api/clinical'

import type {
  PatientIdentity,
  PatientDetail,
} from '../api/clinical'

import {
  schedulingEndpoints,
  resolveBusinessAction,
  schedulingCases,
  contextFromRecord,
  availableDoctors,
} from '../api/scheduling'

import type { WorkflowContext } from '../api/scheduling'

import {
  parseSchedulingResponse,
  verifyCaseProposal,
  appointmentStart,
  recordState,
  consultationStartMode,
  expiredConsultationContext,
  patientConfirmationEligible,
} from '../api/staffScheduling'

import {
  readable,
} from '../api/hospitalContract'

import {
  ActionCard,
  ErrorNotice,
  MetricCard,
  useStaffContract,
  WorkspaceHeader,
  WorkflowRecords,
} from '../components/StaffWorkflow'

import './HospitalDashboards.css'
import './StaffWorkspace.css'

function PatientSummary({
  patient,
}: {
  patient: PatientDetail
}) {
  const fields = [
    ['Patient name', patient.patient_name],
    ['Patient code', patient.patient_code],
    ['Date of birth', patient.date_of_birth],
    ['Visit status', patient.status ? readable(patient.status) : null],
    ['Reported complaint', patient.complaint],
    ['Symptom duration', patient.symptom_duration],
    ['Medical history', medicalLabel(patient.medical_history)],
    ['Medications', medicalLabel(patient.medications)],
    ['Allergies', medicalLabel(patient.allergies)],
    ['Clinical verification', patient.clinical_verification],
    [
      'Patient confirmation',
      patient.patient_confirmed === true
        ? 'Confirmed'
        : patient.patient_confirmed === false
          ? 'Not confirmed'
          : 'Unknown',
    ],
  ]

  return (
    <section className="panel">
      <div className="staff-patient-header">
        <div>
          <span className="eyebrow">SELECTED PATIENT</span>

          <h2>
            {patient.patient_name ?? patient.visit_code}
          </h2>

          <p className="muted">{patient.visit_code}</p>
        </div>

        <span className={
          patient.status === 'urgent_handoff'
            ? 'hospital-status status-urgent'
            : 'hospital-status'
        }>
          {patient.status
            ? readable(patient.status)
            : 'Status unavailable'}
        </span>
      </div>

      {patient.status === 'urgent_handoff' && (
        <div className="alert alert-error">
          Immediate human assistance is required.
          Do not proceed with routine scheduling while
          the urgent handoff remains unresolved.
        </div>
      )}

      {patient.reported_handoff_message && (
        <div className="urgent-notification">
          <div>
            <strong>Patient-reported handoff message</strong>
            <p>{patient.reported_handoff_message}</p>
          </div>
        </div>
      )}

      <div className="clinical-summary-grid">
        {fields.map(([label, value]) => (
          <div
            key={label}
            className={
              label === 'Allergies'
                ? 'allergy-summary'
                : undefined
            }
          >
            <small>{label}</small>
            <strong>{value ?? 'Not provided'}</strong>
          </div>
        ))}
      </div>

      <div className="hospital-notice">
        Patient-reported information requires independent
        clinical verification. Unknown or unreported
        information must not be interpreted as confirmed
        absence.
      </div>
    </section>
  )
}

export default function ClinicalAssistantPage() {
  const { authorized } = useAuth()

  const { contract, error: contractError } =
    useStaffContract()

  const [selectedVisit, setSelectedVisit] = useState('')
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')

  const [selectedCase, setSelectedCase] =
    useState<WorkflowContext>({})

  const [selectedDoctor, setSelectedDoctor] =
    useState('')

  const [selectedProposal, setSelectedProposal] =
    useState<WorkflowContext>({})

  const [identities, setIdentities] =
    useState<Record<string, PatientIdentity>>({})

  const [identityLoading, setIdentityLoading] =
    useState(false)

  const [identityWarning, setIdentityWarning] =
    useState<string | null>(null)


  const [actionError, setActionError] =
    useState<string | null>(null)

  const [notice, setNotice] =
    useState<string | null>(null)

  const [acknowledging, setAcknowledging] =
    useState<number | null>(null)

  const ackBusy = useRef(false)

  const worklist = useHospitalData<unknown>(
    clinicalEndpoints.worklist,
    15000,
  )

  const queue = useHospitalData<unknown>(
    clinicalEndpoints.intakeQueue,
    15000,
  )

  const notifications = useHospitalData<unknown>(
    clinicalEndpoints.notifications,
    10000,
  )

  const options =
    useHospitalData<ClinicalOptionsResponse>(
      clinicalEndpoints.options,
    )

  const cases = useHospitalData<unknown>(
    schedulingEndpoints.cases,
    15000,
  )

  const detail = useHospitalData<unknown>(
    selectedVisit
      ? clinicalEndpoints.patientDetail(selectedVisit)
      : null,
  )

  const visits = mergeClinicalVisits(
    worklist.data,
    queue.data,
  )

  const missingCodes = visits
    .filter(visit =>
      !visit.patient_name ||
      !visit.patient_code,
    )
    .map(visit => visit.visit_code)
    .sort()

  // Bounded identity enrichment for this local POC.
  const identityRequestKey = JSON.stringify(
    missingCodes.slice(0, 25),
  )

  useEffect(() => {
    const controller = new AbortController()

    const codes = JSON.parse(
      identityRequestKey,
    ) as string[]

    setIdentities({})
    setIdentityWarning(null)

    if (!codes.length) {
      setIdentityLoading(false)
      return () => controller.abort()
    }

    setIdentityLoading(true)

    let cursor = 0
    let failures = 0

    const results: Record<string, PatientIdentity> = {}

    async function worker() {
      while (
        !controller.signal.aborted &&
        cursor < codes.length
      ) {
        const code = codes[cursor++]

        try {
          results[code] = await fetchPatientIdentity(
            authorized,
            code,
            controller.signal,
          )
        } catch {
          if (!controller.signal.aborted) {
            failures += 1
          }
        }
      }
    }

    void Promise.all([
      worker(),
      worker(),
      worker(),
    ]).then(() => {
      if (!controller.signal.aborted) {
        setIdentities(results)
        setIdentityLoading(false)

        if (failures > 0) {
          setIdentityWarning(
            `${failures} patient identities could not be retrieved.`,
          )
        }
      }
    })

    return () => controller.abort()
  }, [authorized, identityRequestKey])

  const enrichedVisits = visits.map(visit => ({
    ...visit,

    patient_name:
      visit.patient_name ??
      identities[visit.visit_code]?.patient_name ??
      null,

    patient_code:
      visit.patient_code ??
      identities[visit.visit_code]?.patient_code ??
      null,
  }))

  const countsAvailable =
    validRows(worklist.data, clinicalListKeys) &&
    validRows(queue.data, ['visits']) &&
    !worklist.error &&
    !queue.error &&
    !worklist.loading &&
    !queue.loading &&
    visits.every(visit => visit.status !== null)

  const reviewCount = visits.filter(
    visit => visit.status === 'awaiting_review',
  ).length

  const handoffCount = visits.filter(
    visit => visit.status === 'urgent_handoff',
  ).length

  const parsedNotices =
    parseNotifications(notifications.data)

  const urgentAlerts =
    parsedNotices.notifications.filter(item =>
      item.notification_type === 'urgent_handoff' &&
      item.acknowledged_at === null,
    )

  const filtered = enrichedVisits.filter(visit => {
    const term = search.trim().toLowerCase()

    const matchesSearch = [
      visit.visit_code,
      visit.patient_code,
      visit.patient_name,
    ].some(value =>
      value?.toLowerCase().includes(term),
    )

    return (
      matchesSearch &&
      (
        filter === 'all' ||
        visit.status === filter
      )
    )
  })

  let patient: PatientDetail | null = null
  let patientError: string | null = null

  if (detail.data != null && selectedVisit) {
    try {
      patient = parsePatientDetail(
        detail.data,
        selectedVisit,
      )
    } catch (error) {
      patientError =
        error instanceof Error
          ? error.message
          : 'Patient details unavailable.'
    }
  }

  const patientInWorklist = visits.some(
    visit => visit.visit_code === selectedVisit,
  )

  const urgentPatient =
    patient?.status === 'urgent_handoff'

  const clinicalContext = {
    visit_code: selectedVisit,
  }

  const departments =
    options.data?.departments?.map(department => ({
      value: String(department.id),
      label: department.name,
    })) ?? []

  const appointmentPriorities =
    options.data?.appointment_priorities ?? []

  const handoffPriorities =
    options.data?.handoff_priorities ?? []

  const reviewChoices = {
    department_id: urgentPatient
      ? [{ value: 'null', label: 'Not applicable â€” handoff' }]
      : departments,

    priority: (
      urgentPatient
        ? handoffPriorities
        : Array.from(new Set([
            ...appointmentPriorities,
            ...handoffPriorities,
          ]))
    ).map(priority => ({
      value: priority,
      label: readable(priority),
    })),

    ...(urgentPatient
      ? {
          disposition: [
            {
              value: 'urgent_handoff',
              label: 'Human clinical handoff',
            },
          ],
        }
      : {}),
  }

  const caseRows = schedulingCases(cases.data)

  const caseStillAvailable =
    Boolean(selectedCase.case_id) &&
    caseRows.some(row =>
      contextFromRecord(row, 'case').case_id ===
        selectedCase.case_id,
    )

  const availabilityOperation =
    contract?.operations.find(operation =>
      operation.method === 'GET' &&
      operation.path ===
        '/api/v1/scheduling/cases/{case_id}/doctors' &&
      operation.roles.includes('clinical_assistant'),
    )

  const availabilityPath =
    availabilityOperation &&
    selectedCase.case_id &&
    caseStillAvailable
      ? availabilityOperation.path.replace(
          '{case_id}',
          encodeURIComponent(selectedCase.case_id),
        )
      : null

  const availability = useHospitalData<unknown>(
    availabilityPath,
    15000,
  )

  const doctors = availableDoctors(
    availability.data,
  )

  const selectedDoctorEligible =
    doctors.some(
      doctor => doctor.value === selectedDoctor,
    )

  const currentCaseRow = caseRows.find(
    row =>
      contextFromRecord(row, 'case').case_id ===
      selectedCase.case_id,
  )

  const caseDetailOperation =
    contract?.operations.find(operation =>
      operation.method === 'GET' &&
      operation.path ===
        '/api/v1/scheduling/cases/{case_id}' &&
      operation.roles.includes(
        'clinical_assistant',
      ),
    )

  const caseDetailPath =
    caseDetailOperation &&
    selectedCase.case_id &&
    caseStillAvailable
      ? caseDetailOperation.path.replace(
          '{case_id}',
          encodeURIComponent(
            selectedCase.case_id,
          ),
        )
      : null

  const caseDetail =
    useHospitalData<unknown>(
      caseDetailPath,
      15000,
    )

  const parsedCaseDetail =
    parseSchedulingResponse(
      caseDetail.data,
      'case',
    )

  const caseDetailVerified =
    parsedCaseDetail.records.some(
      record =>
        record.kind === 'case' &&
        record.context.case_id ===
          selectedCase.case_id,
    )

  // Re-evaluate deadline guards even between network refreshes.
  const [clock, setClock] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])

  const caseSnapshotReady = caseDetailVerified && caseStillAvailable &&
    currentCaseRow !== undefined && !caseDetail.loading && !caseDetail.error &&
    !cases.loading && !cases.error

  const startMode = caseSnapshotReady
    ? consultationStartMode(caseDetail.data, selectedCase.case_id)
    : null
  const caseReadyForConsultation = startMode !== null
  const expiryContext = caseSnapshotReady
    ? expiredConsultationContext(caseDetail.data, selectedCase.case_id, clock)
    : null

  const proposalRecords =
    caseDetailVerified
      ? parsedCaseDetail.records.filter(
          record =>
            record.kind === 'proposal' &&
            record.context.case_id ===
              selectedCase.case_id &&
            Boolean(
              record.context.consultation_id &&
              record.context.proposal_id,
            ),
        )
      : []

  // Verified stage-two proposal context
  const selectedProposalRecord = caseDetailVerified &&
    selectedProposal.case_id === selectedCase.case_id &&
    selectedProposal.consultation_id &&
    proposalRecords.some(record =>
      record.context.proposal_id === selectedProposal.proposal_id &&
      record.context.consultation_id === selectedProposal.consultation_id &&
      record.context.case_id === selectedProposal.case_id,
    )
      ? verifyCaseProposal(caseDetail.data, selectedProposal) ?? undefined
      : undefined

  const proposalStart =
    selectedProposalRecord
      ? appointmentStart(
          selectedProposalRecord.data,
        )
      : null

  const proposalState =
    selectedProposalRecord
      ? recordState(
          selectedProposalRecord.data,
        )
      : null

  const canConfirmPatient = Boolean(
    caseSnapshotReady && selectedProposalRecord &&
    patientConfirmationEligible(caseDetail.data, selectedProposalRecord.context, clock),
  )

  function refreshAll() {
    worklist.refresh()
    queue.refresh()
    notifications.refresh()
    options.refresh()
    cases.refresh()
    detail.refresh()
    availability.refresh()

    caseDetail.refresh()
  }

  function choosePatient(code: string) {
    setSelectedVisit(code)
    setSelectedCase({})
    setSelectedDoctor('')
    setSelectedProposal({})
    setNotice(null)
    setActionError(null)
  }

  async function acknowledge(id: number) {
    if (
      ackBusy.current ||
      !Number.isSafeInteger(id) ||
      id <= 0
    ) {
      return
    }

    if (!window.confirm(
      'Acknowledge receipt of this urgent alert? This does not mean clinical assistance has been completed.',
    )) {
      return
    }

    ackBusy.current = true
    setAcknowledging(id)
    setActionError(null)
    setNotice(null)

    try {
      const response = await authorized<{
        acknowledged: boolean
      }>(
        clinicalEndpoints.acknowledge(id),
        { method: 'POST' },
      )

      if (response?.acknowledged !== true) {
        throw new Error(
          'Acknowledgement could not be confirmed.',
        )
      }

      setNotice(
        'Alert acknowledged. Clinical assistance remains a separate responsibility.',
      )
    } catch (error) {
      setActionError(
        error instanceof Error
          ? error.message
          : 'Acknowledgement failed.',
      )
    } finally {
      ackBusy.current = false
      setAcknowledging(null)
      notifications.refresh()
    }
  }

  return (
    <div className="hospital-dashboard staff-workspace">

      <WorkspaceHeader
        eyebrow="CLINICAL COORDINATION"
        title="Patient review workbench"
        description="Review patient information, coordinate immediate assistance and initiate specialist consultations."
        onRefresh={refreshAll}
      />

      <div className="hospital-kpi-grid">
        <MetricCard
          title="Awaiting clinical review"
          value={countsAvailable ? reviewCount : 'â€”'}
          description="Unresolved clinical visits"
        />

        <MetricCard
          title="Urgent handoff visits"
          value={countsAvailable ? handoffCount : 'â€”'}
          description="Human assistance workflow"
          urgent
        />

        <MetricCard
          title="Pending assigned alerts"
          value={
            parsedNotices.complete &&
            !notifications.error
              ? urgentAlerts.length
              : 'â€”'
          }
          description="Unacknowledged notifications"
          urgent
        />
      </div>

      <ErrorNotice message={contractError} />
      <ErrorNotice message={actionError} />
      <ErrorNotice message={queue.error} />

      {notice && (
        <div className="hospital-success">
          {notice}
        </div>
      )}

      <section className="panel urgent-panel">
        <h3>Immediate staff assistance</h3>

        <p className="muted">
          Assigned alerts refresh every 10 seconds.
        </p>

        <ErrorNotice message={notifications.error} />

        {notifications.loading && (
          <p>Checking assigned notifications...</p>
        )}

        {parsedNotices.complete &&
          urgentAlerts.length === 0 && (
            <p className="muted">
              No pending urgent alerts were returned.
            </p>
          )}

        {!parsedNotices.complete &&
          notifications.data != null && (
            <div className="hospital-notice">
              Some notification fields could not
              be validated.
            </div>
          )}

        {urgentAlerts.map(alert => (
          <article
            className="urgent-notification"
            key={alert.id}
          >
            <div>
              <strong>Immediate assistance requested</strong>

              <p>{alert.message}</p>

              <small>
                Visit reference ID: {
                  alert.visit_id ?? 'Unavailable'
                }
              </small>

              {alert.created_at && (
                <small>
                  Received: {
                    formatHospitalTime(alert.created_at)
                  }
                </small>
              )}
            </div>

            <button
              type="button"
              className="hospital-danger-button"
              disabled={acknowledging !== null}
              onClick={() => void acknowledge(alert.id)}
            >
              {acknowledging === alert.id
                ? 'Acknowledging...'
                : 'Acknowledge alert'}
            </button>
          </article>
        ))}

        <p className="staff-footnote">
          Acknowledgement records receipt of an alert,
          not completion of clinical assistance.
        </p>
      </section>

      <section className="panel">
        <h3>Clinical patient worklist</h3>

        <p className="muted">
          Select a patient to review their clinical
          information.
        </p>

        <ErrorNotice message={worklist.error} />
        <ErrorNotice message={identityWarning} />

        {identityLoading && (
          <p className="muted">
            Retrieving authorized patient identities...
          </p>
        )}

        {missingCodes.length > 25 && (
          <p className="muted">
            Identity enrichment is limited to 25
            records in this local demonstration.
            Other identities are available upon review.
          </p>
        )}

        <div className="staff-filter-grid">
          <label className="form-group">
            Search patients
            <input
              value={search}
              placeholder="Patient name, code or visit"
              onChange={event =>
                setSearch(event.target.value)
              }
            />
          </label>

          <label className="form-group">
            Visit status
            <select
              value={filter}
              onChange={event =>
                setFilter(event.target.value)
              }
            >
              <option value="all">All visits</option>
              <option value="awaiting_review">
                Awaiting review
              </option>
              <option value="urgent_handoff">
                Urgent handoff
              </option>
            </select>
          </label>
        </div>

        <p className="muted">
          Showing {filtered.length} of {
            enrichedVisits.length
          } clinical records
        </p>

        <div className="hospital-table-wrap">
          <table className="hospital-table">
            <thead>
              <tr>
                <th>Patient</th>
                <th>Visit reference</th>
                <th>Status</th>
                <th>Clinical priority</th>
                <th>Action</th>
              </tr>
            </thead>

            <tbody>
              {filtered.map(visit => (
                <tr
                  key={visit.visit_code}
                  className={
                    selectedVisit === visit.visit_code
                      ? 'staff-selected-row'
                      : undefined
                  }
                >
                  <td>
                    <strong>
                      {visit.patient_name ??
                        'Identity unavailable'}
                    </strong>

                    <small className="staff-table-secondary">
                      {visit.patient_code ??
                        'Patient code unavailable'}
                    </small>
                  </td>

                  <td>{visit.visit_code}</td>

                  <td>
                    <span className={
                      visit.status === 'urgent_handoff'
                        ? 'hospital-status status-urgent'
                        : 'hospital-status'
                    }>
                      {visit.status
                        ? readable(visit.status)
                        : 'Unavailable'}
                    </span>
                  </td>

                  <td>
                    {visit.clinical_priority
                      ? readable(visit.clinical_priority)
                      : 'Not provided'}
                  </td>

                  <td>
                    <button
                      className="secondary-button"
                      type="button"
                      onClick={() =>
                        choosePatient(visit.visit_code)
                      }
                    >
                      {selectedVisit === visit.visit_code
                        ? 'Selected'
                        : 'Review patient'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!countsAvailable && !worklist.loading && (
          <p className="staff-footnote">
            Status-dependent counts are withheld when
            visit statuses cannot be verified.
          </p>
        )}
      </section>

      {selectedVisit ? (
        <>
          <ErrorNotice message={detail.error} />
          <ErrorNotice message={patientError} />

          {detail.loading && (
            <section className="panel">
              Loading patient medical information...
            </section>
          )}

          {patient && (
            <PatientSummary patient={patient} />
          )}

          {patient &&
            patientInWorklist &&
            !urgentPatient &&
            patient.status === 'awaiting_review' &&
            patient.patient_confirmed === true && (
              <ActionCard
                title="Generate specialty recommendation"
                description="Retrieve an advisory AI recommendation. The clinical reviewer makes the final decision."
                contract={contract}
                operation={resolveBusinessAction(
                  contract,
                  'suggestSpecialty',
                  'clinical_assistant',
                )}
                context={clinicalContext}
              />
            )}

          {patient && patientInWorklist && (
            <ActionCard
              title={
                urgentPatient
                  ? 'Authorize clinical handoff review'
                  : 'Authorize clinical review'
              }
              description="Verify the patient's information, clinical disposition and authorized priority."
              contract={contract}
              operation={resolveBusinessAction(
                contract,
                'clinicalReview',
                'clinical_assistant',
              )}
              context={clinicalContext}
              choices={reviewChoices}
              disabled={
                !urgentPatient &&
                (
                  patient.status !== 'awaiting_review' ||
                  patient.patient_confirmed !== true
                )
              }
              onSuccess={refreshAll}
            />
          )}
        </>
      ) : (
        <section className="panel">
          <h3>Clinical review</h3>
          <p className="muted">
            Select a patient from the worklist
            to begin clinical review.
          </p>
        </section>
      )}

      <section className="panel">
        <h3>Specialist consultation cases</h3>

        <p className="muted">
          Select an existing authorized scheduling case.
          Clinical review must be completed first.
        </p>

        <ErrorNotice message={cases.error} />

        {cases.loading && (
          <p>Loading scheduling cases...</p>
        )}

        {cases.data != null && (
          <WorkflowRecords
            value={caseRows}
            kind="case"
            onSelect={context => {
              setSelectedCase(context)
              setSelectedDoctor('')
              setSelectedProposal({})
            }}
          />
        )}
      </section>

      {selectedCase.case_id && (
        <section className="panel">
          <h3>Eligible specialist selection</h3>

          <p className="muted">
            Selected scheduling case: {
              selectedCase.case_id
            }
          </p>

          <ErrorNotice message={availability.error} />

          {availability.loading && (
            <p>Retrieving eligible specialists...</p>
          )}

          {!availabilityOperation && (
            <div className="hospital-notice">
              Specialist availability is not mapped
              in the installed contract.
            </div>
          )}

          <label className="form-group">
            Select specialist doctor
            <select
              value={selectedDoctor}
              onChange={event =>
                setSelectedDoctor(event.target.value)
              }
            >
              <option value="">Choose a specialist</option>

              {doctors.map(doctor => (
                <option
                  key={doctor.value}
                  value={doctor.value}
                >
                  {doctor.label}
                </option>
              ))}
            </select>
          </label>

          {availability.data != null &&
            doctors.length === 0 && (
              <p className="muted">
                No eligible doctors were recognized
                in the availability response.
              </p>
            )}
        </section>
      )}

      {startMode === 'restart' && (
        <div className="hospital-notice">
          Previous scheduling negotiation has ended. Select an eligible
          specialist to restart. Earlier approvals cannot be reused.
        </div>
      )}

      {expiryContext && !urgentPatient && (
        <ActionCard
          key={`expire:${expiryContext.case_id}:${expiryContext.consultation_id}`}
          title="Process expired scheduling request"
          description="The approval deadline has passed. Record expiry through the authorized backend workflow before restarting."
          contract={contract}
          operation={resolveBusinessAction(contract, 'expireConsultation', 'clinical_assistant')}
          context={expiryContext}
          onSuccess={() => {
            setSelectedDoctor('')
            setSelectedProposal({})
            refreshAll()
          }}
        />
      )}

      {selectedCase.case_id &&
        selectedDoctorEligible &&
        caseStillAvailable &&
        caseReadyForConsultation &&
        !availability.loading &&
        !availability.error &&
        !urgentPatient && (
          <ActionCard
            key={`${selectedCase.case_id}:${startMode}:${selectedDoctor}`}
            title={startMode === 'restart' ? 'Restart scheduling' : 'Send consultation request'}
            description="Request the doctor's consultation acceptance. No appointment time is approved at this stage."
            contract={contract}
            operation={resolveBusinessAction(
              contract,
              'requestConsultation',
              'clinical_assistant',
            )}
            context={{
              case_id: selectedCase.case_id,
              doctor_id: selectedDoctor,
            }}
            choices={{ doctor_id: doctors }}
            onSuccess={() => {
              setSelectedDoctor('')
              setSelectedProposal({})
              refreshAll()
            }}
          />
        )}

      <section className="staff-section-heading">
        <h2>Appointment coordination</h2>
        <p>
          Review authorized appointment proposals
          and coordinate patient confirmation.
        </p>
      </section>

      <section className="panel">
        <h3>Appointment proposals</h3>

        {!selectedCase.case_id && (
          <p className="muted">
            Select an authorized scheduling case.
          </p>
        )}

        {selectedCase.case_id &&
          !caseDetailOperation && (
            <div className="hospital-notice">
              Case detail is unavailable for
              the current role.
            </div>
          )}

        <ErrorNotice message={caseDetail.error} />

        {caseDetail.loading && (
          <p>Retrieving appointment proposals...</p>
        )}

        {caseDetail.data != null &&
          !caseDetailVerified && (
            <div className="hospital-notice">
              The selected case could not be
              verified from the returned response.
            </div>
          )}

        {parsedCaseDetail.invalidRecords > 0 && (
          <div className="hospital-notice">
            Some records could not be validated.
            Missing identifiers will not be inferred.
          </div>
        )}

        {caseDetailVerified &&
          !caseDetail.loading &&
          !caseDetail.error &&
          proposalRecords.length === 0 && (
            <p className="muted">
              No actionable appointment proposals
              were returned for this case.
            </p>
          )}

        {proposalRecords.length > 0 && (
          <label className="form-group">
            Select appointment proposal

            <select
              value={
                selectedProposalRecord?.key ?? ''
              }
              disabled={
                caseDetail.loading ||
                Boolean(caseDetail.error)
              }
              onChange={event => {
                const record =
                  proposalRecords.find(
                    item =>
                      item.key === event.target.value,
                  )

                setSelectedProposal(
                  record?.context ?? {},
                )
              }}
            >
              <option value="">
                Choose an appointment proposal
              </option>

              {proposalRecords.map(record => (
                <option
                  key={record.key}
                  value={record.key}
                >
                  Proposal {record.context.proposal_id}
                  {' - '}
                  {recordState(record.data) ??
                    'State unavailable'}
                </option>
              ))}
            </select>
          </label>
        )}

        {selectedProposalRecord && (
          <div className="clinical-summary-grid">
            <div>
              <small>Proposal ID</small>
              <strong>
                {selectedProposalRecord.context.proposal_id}
              </strong>
            </div>

            <div>
              <small>Proposed appointment</small>
              <strong>
                {proposalStart
                  ? formatHospitalTime(proposalStart)
                  : 'Time unavailable'}
              </strong>
            </div>

            <div>
              <small>Proposal state</small>
              <strong>
                {proposalState ?? 'Unknown'}
              </strong>
            </div>
          </div>
        )}
      </section>

      {selectedProposalRecord && !canConfirmPatient && (
        <div className="hospital-notice">
          This proposal is read-only. Patient availability can be recorded
          only for the current doctor-approved proposal before its deadline.
        </div>
      )}

      {selectedProposalRecord && canConfirmPatient && !urgentPatient && (
        <ActionCard
          key={selectedProposalRecord.key}
          title="Record patient availability decision"
          description="Record the actual patient decision for the doctor-approved appointment time."
          contract={contract}
          operation={resolveBusinessAction(
            contract,
            'patientConfirmation',
            'clinical_assistant',
          )}
          context={selectedProposalRecord.context}
          disabled={!canConfirmPatient}
          onSuccess={() => {
            setSelectedProposal({})
            refreshAll()
          }}
        />
      )}

      <section className="panel">
        <h3>Clinical governance</h3>

        <div className="hospital-notice">
          AI recommendations remain advisory.
          Clinical authorization, consultation acceptance,
          appointment-time approval and patient
          confirmation are separate decisions.
          All workflow transitions are enforced by
          the backend.
        </div>
      </section>
    </div>
  )
}