
import { useState } from 'react'

import { useHospitalData } from '../hooks/useHospitalData'

import {
  formatHospitalTime,
} from '../api/clinical'

import {
  bookingMetrics,
  isLegacyOperation,
  resolveBusinessAction,
  schedulingEndpoints,
  schedulingReads,
} from '../api/scheduling'

import type {
  WorkflowContext,
} from '../api/scheduling'

import {
  appointmentStart,
  hasExplicitTimezone,
  parseDepartmentOptions,
  parseSchedulingResponse,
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
  WorkspaceHeader,
  useStaffContract,
} from '../components/StaffWorkflow'

import {
  SchedulingReadPanel,
  SchedulingRecordCards,
} from '../components/StaffScheduling'

import './HospitalDashboards.css'
import './StaffWorkspace.css'


// ==========================================================
// RECEPTIONIST API ENDPOINTS
// ==========================================================

const receptionEndpoints = {
  departments:
    '/api/v1/scheduling/reception/departments',

  appointments:
    '/api/v1/scheduling/reception/appointments',

  queue:
    '/api/v1/scheduling/reception/departments/{department_id}/queue',
}


// ==========================================================
// RECEPTIONIST QUEUE RESPONSE TYPES
// ==========================================================

interface ReceptionQueueRecord {
  case_id: number
  appointment_code: string
  queue_token: string
  priority_rank: number
  starts_at: string
}

interface ReceptionQueueResponse {
  department_id: number
  waiting: ReceptionQueueRecord[]
  total_waiting: number
  notice?: string
}


// ==========================================================
// QUEUE RECORD VALIDATION
// ==========================================================

function isReceptionQueueRecord(
  value: unknown,
): value is ReceptionQueueRecord {

  if (
    typeof value !== 'object' ||
    value === null ||
    Array.isArray(value)
  ) {
    return false
  }

  const row = value as Record<string, unknown>

  return (
    typeof row.case_id === 'number' &&
    Number.isSafeInteger(row.case_id) &&
    row.case_id > 0 &&

    typeof row.appointment_code === 'string' &&
    row.appointment_code.trim().length > 0 &&

    typeof row.queue_token === 'string' &&
    row.queue_token.trim().length > 0 &&

    typeof row.priority_rank === 'number' &&
    Number.isSafeInteger(row.priority_rank) &&
    row.priority_rank >= 0 &&

    typeof row.starts_at === 'string' &&
    hasExplicitTimezone(row.starts_at) &&
    Number.isFinite(Date.parse(row.starts_at))
  )
}


// ==========================================================
// QUEUE RESPONSE VALIDATION
// ==========================================================

function parseReceptionQueueResponse(
  value: unknown,
  departmentId: string,
): ReceptionQueueResponse | null {

  if (
    typeof value !== 'object' ||
    value === null ||
    Array.isArray(value)
  ) {
    return null
  }

  const response = value as Record<string, unknown>

  const returnedDepartmentId =
    response.department_id

  const totalWaiting =
    response.total_waiting

  const waiting =
    response.waiting

  // Verify that the response belongs to the
  // currently selected department.

  if (
    typeof returnedDepartmentId !== 'number' ||
    !Number.isSafeInteger(returnedDepartmentId) ||
    returnedDepartmentId <= 0 ||
    String(returnedDepartmentId) !== departmentId
  ) {
    return null
  }

  // Validate the complete waiting queue collection.

  if (
    !Array.isArray(waiting) ||
    !waiting.every(isReceptionQueueRecord)
  ) {
    return null
  }

  // Validate the returned queue record count.

  if (
    typeof totalWaiting !== 'number' ||
    !Number.isSafeInteger(totalWaiting) ||
    totalWaiting < 0 ||
    totalWaiting !== waiting.length
  ) {
    return null
  }

  // Reject duplicate queue references.

  const uniqueTokens = new Set(
    waiting.map(record => record.queue_token),
  )

  if (uniqueTokens.size !== waiting.length) {
    return null
  }

  return {
    department_id: returnedDepartmentId,

    waiting,

    total_waiting: totalWaiting,

    ...(typeof response.notice === 'string'
      ? { notice: response.notice }
      : {}),
  }
}


// ==========================================================
// RECORD KIND IDENTIFICATION
// ==========================================================

function receptionRecordKind(
  operation: HospitalOperation,
): SchedulingRecordKind | undefined {

  const path = operation.path

  if (path === schedulingEndpoints.cases) {
    return 'case'
  }

  const segments = path.split('/')

  if (
    segments.includes('proposals') ||
    segments.includes('appointment-proposals')
  ) {
    return 'proposal'
  }

  if (segments.includes('appointments')) {
    return 'appointment'
  }

  return undefined
}


// ==========================================================
// RECEPTIONIST APPOINTMENT ACTIONS
// ==========================================================

function ReceptionActions({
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

  const state = recordState(record.data)

  const start = appointmentStart(record.data)

  const terminal =
    state !== null &&
    [
      'cancelled',
      'canceled',
      'rejected',
      'expired',
      'completed',
    ].includes(state)

  const expired =
    typeof record.data.expires_at === 'string' &&
    hasExplicitTimezone(record.data.expires_at) &&
    Date.parse(record.data.expires_at) <= Date.now()

  const confirmationOperation =
    resolveBusinessAction(
      contract,
      'patientConfirmation',
      'receptionist',
    )

  const cancellationOperation =
    resolveBusinessAction(
      contract,
      'cancelAppointment',
      'receptionist',
    )

  const rescheduleCandidates =
    contract.operations.filter(operation =>
      operation.method === 'POST' &&
      operation.roles.includes('receptionist') &&
      operation.path.startsWith('/api/v1/scheduling/') &&
      operation.path.endsWith('/reschedule') &&
      !isLegacyOperation(operation),
    )

  const rescheduleOperation =
    rescheduleCandidates.length === 1
      ? rescheduleCandidates[0]
      : null

  // Doctor approval must be explicitly established.
  // The backend remains authoritative.

  const doctorApproved =
    state !== null &&
    [
      'doctor_accepted',
      'doctor_approved',
      'awaiting_patient_confirmation',
      'pending_patient_confirmation',
      'awaiting_patient',
      'pending_patient',
    ].includes(state)

  const hasActiveBooking =
    state === 'booked' ||
    (
      record.kind === 'appointment' &&
      state === 'scheduled'
    )

  const hasConfirmationContext =
    Boolean(record.context.case_id) &&
    Boolean(record.context.consultation_id) &&
    Boolean(record.context.proposal_id)

  return (
    <div className="staff-section-stack">

      {record.kind === 'proposal' && (
        <>
          <section className="staff-agent-proposal">

            <span className="eyebrow">
              PATIENT AVAILABILITY
            </span>

            <h3>Proposed appointment</h3>

            <div className="staff-proposed-time">
              {start && hasExplicitTimezone(start)
                ? formatHospitalTime(start)
                : 'Time unavailable'}
            </div>

            <p>
              Verify the patient's actual availability
              before recording their decision.
            </p>

          </section>

          {!doctorApproved && (
            <div className="hospital-notice">
              Doctor approval could not be established
              from the returned proposal state.
              Patient confirmation remains disabled.
            </div>
          )}

          {expired && (
            <div className="hospital-notice">
              This appointment proposal has expired.
              A new authorized scheduling proposal
              is required.
            </div>
          )}

          {!hasConfirmationContext && (
            <div className="hospital-notice">
              Required scheduling identifiers could
              not be verified.
            </div>
          )}

          {!confirmationOperation && (
            <div className="hospital-notice">
              Patient confirmation is not currently
              authorized for the receptionist role.
              Use the authorized Clinical Assistant
              workflow.
            </div>
          )}

          {confirmationOperation && (
            <ActionCard
              title="Record patient availability decision"
              description="Record the patient's actual response to the doctor-approved appointment proposal."
              contract={contract}
              operation={confirmationOperation}
              context={record.context}
              disabled={
                disabled ||
                terminal ||
                expired ||
                !doctorApproved ||
                !hasConfirmationContext ||
                !start ||
                !hasExplicitTimezone(start)
              }
              onSuccess={onSuccess}
            />
          )}

        </>
      )}

      {record.context.case_id &&
        hasActiveBooking && (
          <>

            {rescheduleOperation && (
              <ActionCard
                title="Request appointment rescheduling"
                description="Start an authorized replacement appointment workflow."
                contract={contract}
                operation={rescheduleOperation}
                context={record.context}
                disabled={disabled || terminal}
                onSuccess={onSuccess}
              />
            )}

            {cancellationOperation && (
              <ActionCard
                title="Cancel appointment"
                description="Verify the patient's cancellation request and the current booking state."
                contract={contract}
                operation={cancellationOperation}
                context={record.context}
                disabled={disabled || terminal}
                onSuccess={onSuccess}
              />
            )}

            {!rescheduleOperation &&
              !cancellationOperation && (
                <div className="hospital-notice">
                  This appointment is available for
                  administrative review. Appointment
                  changes require a supported and
                  authorized backend operation.
                </div>
              )}

          </>
        )}

      {record.kind === 'case' &&
        !hasActiveBooking && (
          <div className="hospital-notice">
            Select an eligible appointment proposal
            to record patient availability.

            Only cases with an active booking
            support applicable cancellation or
            rescheduling controls.
          </div>
        )}

    </div>
  )
}


// ==========================================================
// RECEPTIONIST APPOINTMENT RECORDS
// ==========================================================

function ReceptionRecords({
  contract,
  data,
  expectedKind,
  disabled,
  onSuccess,
  onContext,
}: {
  contract: HospitalContract
  data: unknown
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

  const records = response.records.filter(
    record =>
      record.kind === 'case' ||
      record.kind === 'proposal' ||
      record.kind === 'appointment',
  )

  const selected = records.find(
    record => record.key === selectedKey,
  )

  return (
    <div className="staff-section-stack">

      <SchedulingRecordCards
        response={response}
        records={records}
        selectedKey={selectedKey}
        disabled={disabled}
        onSelect={record => {
          setSelectedKey(record.key)
          onContext(record.context)
        }}
        emptyMessage="No authorized appointment records were returned."
      />

      {selected && (
        <section className="panel">

          <h3>Selected appointment information</h3>

          <div className="hospital-kpi-grid">

            <MetricCard
              title="Appointment ID"
              value={
                selected.context.appointment_id ?? '—'
              }
              description="Backend appointment reference"
            />

            <MetricCard
              title="Scheduling case"
              value={
                selected.context.case_id ?? '—'
              }
              description="Authorized scheduling record"
            />

            <MetricCard
              title="Current status"
              value={
                recordState(selected.data) ?? 'Unavailable'
              }
              description="Backend-reported state"
            />

          </div>

          <div className="staff-section-stack">

            <p>
              <strong>Visit reference:</strong>{' '}
              {selected.context.visit_code ?? 'Unavailable'}
            </p>

            <p>
              <strong>Assigned doctor:</strong>{' '}
              {typeof selected.data.doctor_name === 'string'
                ? selected.data.doctor_name
                : 'Not returned by the backend'}
            </p>

            <p>
              <strong>Department ID:</strong>{' '}
              {selected.context.department_id ?? 'Unavailable'}
            </p>

            <p>
              <strong>Appointment starts:</strong>{' '}
              {typeof selected.data.starts_at === 'string' &&
                hasExplicitTimezone(selected.data.starts_at)
                ? formatHospitalTime(selected.data.starts_at)
                : 'Time unavailable'}
            </p>

            <p>
              <strong>Appointment ends:</strong>{' '}
              {typeof selected.data.ends_at === 'string' &&
                hasExplicitTimezone(selected.data.ends_at)
                ? formatHospitalTime(selected.data.ends_at)
                : 'Time unavailable'}
            </p>

          </div>

        </section>
      )}

      {selected && (
        <ReceptionActions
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
          The previously selected record is no
          longer available.

          Refresh and select a current scheduling
          record.
        </div>
      )}

    </div>
  )
}


// ==========================================================
// RECEPTIONIST DEPARTMENT WAITING QUEUE
// ==========================================================

function ReceptionDepartmentQueue({
  data,
  departmentId,
}: {
  data: unknown
  departmentId: string
}) {

  if (data == null) {
    return (
      <p className="muted">
        Waiting for department queue data...
      </p>
    )
  }

  const response = parseReceptionQueueResponse(
    data,
    departmentId,
  )

  if (!response) {
    return (
      <div className="hospital-notice">
        The department queue response could not
        be validated. Refresh the records or
        contact the system administrator.
      </div>
    )
  }

  const records = response.waiting

  return (
    <div className="staff-section-stack">

      {/* WAITING QUEUE SUMMARY */}

      <div className="hospital-kpi-grid">

        <MetricCard
          title="Waiting queue records"
          value={response.total_waiting}
          description="Eligible appointments returned by the backend"
        />

      </div>


      {/* EMPTY QUEUE STATE */}

      {records.length === 0 ? (

        <section className="staff-empty-state">

          <strong>No waiting appointments</strong>

          <p>
            No eligible waiting queue records
            were returned for this department.
          </p>

        </section>

      ) : (

        <div
          style={{
            overflowX: 'auto',
            border: '1px solid #dce4e8',
            borderRadius: '10px',
          }}
        >

          <table
            aria-label="Department waiting queue"
            style={{
              width: '100%',
              borderCollapse: 'collapse',
              textAlign: 'left',
              whiteSpace: 'nowrap',
            }}
          >

            <thead>

              <tr
                style={{
                  backgroundColor: '#f2f7f8',
                }}
              >

                {[
                  'Queue token',
                  'Case ID',
                  'Appointment code',
                  'Priority rank',
                  'Scheduled time',
                  'Queue status',
                ].map(label => (

                  <th
                    key={label}
                    scope="col"
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #dce4e8',
                      fontWeight: 600,
                    }}
                  >
                    {label}
                  </th>

                ))}

              </tr>

            </thead>

            <tbody>

              {records.map(record => (

                <tr key={record.queue_token}>

                  <td
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #edf1f3',
                      fontWeight: 600,
                    }}
                  >
                    {record.queue_token}
                  </td>

                  <td
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #edf1f3',
                    }}
                  >
                    {record.case_id}
                  </td>

                  <td
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #edf1f3',
                    }}
                  >
                    {record.appointment_code}
                  </td>

                  <td
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #edf1f3',
                    }}
                  >
                    {record.priority_rank}
                  </td>

                  <td
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #edf1f3',
                    }}
                  >
                    {formatHospitalTime(record.starts_at)}
                  </td>

                  <td
                    style={{
                      padding: '14px 12px',
                      borderBottom: '1px solid #edf1f3',
                    }}
                  >

                    <span
                      style={{
                        display: 'inline-block',
                        padding: '5px 10px',
                        borderRadius: '6px',
                        backgroundColor: '#e6f4ef',
                        color: '#14665e',
                        fontSize: '12px',
                        fontWeight: 600,
                      }}
                    >
                      Waiting
                    </span>

                  </td>

                </tr>

              ))}

            </tbody>

          </table>

        </div>

      )}


      {/* BACKEND QUEUE POLICY */}

      {response.notice && (
        <div className="hospital-notice">
          {response.notice}
        </div>
      )}

      <p className="muted">
        Queue ordering is determined by the backend.
        A waiting queue record does not independently
        confirm patient arrival, check-in or consultation
        completion.
      </p>

    </div>
  )
}


// ==========================================================
// MAIN RECEPTIONIST WORKSPACE
// ==========================================================

export default function ReceptionPage() {

  const { contract, error } =
    useStaffContract()

  const [revision, setRevision] =
    useState(0)

  const [departmentId, setDepartmentId] =
    useState('')

  const [
    appointmentContext,
    setAppointmentContext,
  ] = useState<WorkflowContext>({})


  // ========================================================
  // OPERATIONAL METRICS
  // ========================================================

  const metrics = useHospitalData<unknown>(
    schedulingEndpoints.operations,
    15000,
  )

  const parsedMetrics =
    bookingMetrics(metrics.data)

  const validMetrics =
    parsedMetrics?.database === 'mediagent_hospital'
      ? parsedMetrics
      : null


  // ========================================================
  // AUTHORIZED DEPARTMENT DIRECTORY
  // ========================================================

  // Do not fall back to the restricted clinical
  // options endpoint.

  const departmentOperation =
    contract?.operations.find(operation =>
      operation.method === 'GET' &&
      operation.roles.includes('receptionist') &&
      operation.path === receptionEndpoints.departments &&
      !isLegacyOperation(operation),
    )

  const departmentPath =
    departmentOperation?.path ?? null

  const departmentOptions =
    useHospitalData<unknown>(
      contract
        ? departmentPath
        : null,
    )

  const departments = parseDepartmentOptions(
    departmentOptions.data,
  )

  const departmentValid =
    Boolean(departmentId) &&
    Boolean(departmentPath) &&
    !departmentOptions.loading &&
    !departmentOptions.error &&
    departments.some(
      department =>
        department.value === departmentId,
    )


  // ========================================================
  // AUTHORIZED APPOINTMENT READ OPERATIONS
  // ========================================================

  const appointmentOperations = schedulingReads(
    contract,
    'receptionist',
    [
      'scheduling',
      'cases',
      'proposal',
      'patient_confirmation',
      'appointment',
    ],
  ).filter(operation =>
    operation.path === receptionEndpoints.appointments,
  )


  // ========================================================
  // AUTHORIZED DEPARTMENT WAITING QUEUE
  // ========================================================

  // Use only the dedicated receptionist queue API.
  // Do not bypass the existing clinical queue permissions.

  const queueOperations = schedulingReads(
    contract,
    'receptionist',
    ['queue'],
  ).filter(operation =>
    operation.path === receptionEndpoints.queue,
  )


  // ========================================================
  // REFRESH AND MUTATION HANDLERS
  // ========================================================

  function refreshAll() {

    metrics.refresh()

    if (departmentPath) {
      departmentOptions.refresh()
    }

    setRevision(value => value + 1)
  }

  function afterMutation() {

    setAppointmentContext({})

    refreshAll()
  }


  // ========================================================
  // WORKSPACE UI
  // ========================================================

  return (
    <div className="hospital-dashboard staff-workspace">

      <WorkspaceHeader
        eyebrow="PATIENT SERVICES"
        title="Reception and appointment desk"
        description="Coordinate authorized appointment records, patient availability and departmental waiting queues."
        onRefresh={refreshAll}
      />

      <ErrorNotice message={error} />

      <ErrorNotice message={metrics.error} />


      {/* ==================================================
          OPERATIONAL METRICS
      ================================================== */}

      {parsedMetrics && !validMetrics && (
        <div className="hospital-notice">
          Operational metrics are withheld because
          the expected local demonstration database
          could not be verified.
        </div>
      )}

      <div className="hospital-kpi-grid">

        <MetricCard
          title="Scheduling cases"
          value={validMetrics?.total ?? '—'}
          description="Returned workflow cases"
        />

        <MetricCard
          title="Booked cases"
          value={validMetrics?.booked ?? '—'}
          description="Currently booked scheduling cases"
        />

        <MetricCard
          title="Booking metric sample"
          value={validMetrics?.sample ?? '—'}
          description="Eligible booking records"
        />

      </div>


      {/* ==================================================
          APPOINTMENT COORDINATION
      ================================================== */}

      <section className="staff-section-heading">

        <h2>Appointment coordination</h2>

        <p>
          Review appointment records authorized
          for your receptionist account.
        </p>

      </section>

      {contract &&
        appointmentOperations.length === 0 && (

          <div className="hospital-notice">

            The installed API contract does not expose
            the dedicated receptionist appointment
            read operation.

            Confirm that the backend appointment
            endpoint has been implemented and the
            frontend API contract has been updated.

          </div>

        )}

      {contract &&
        appointmentOperations.map(operation => (

          <SchedulingReadPanel
            key={`${operation.id}-${revision}`}
            title={operation.title}
            contract={contract}
            operation={operation}
            context={appointmentContext}
          >

            {({ data, disabled }) => (

              <ReceptionRecords
                contract={contract}
                data={data}
                expectedKind={
                  receptionRecordKind(operation)
                }
                disabled={disabled}
                onSuccess={afterMutation}
                onContext={setAppointmentContext}
              />

            )}

          </SchedulingReadPanel>

        ))}


      {/* ==================================================
          DEPARTMENT WAITING QUEUE
      ================================================== */}

      <section className="staff-section-heading">

        <h2>Department waiting queue</h2>

        <p>
          Select a hospital department to retrieve
          its authorized administrative waiting queue.
        </p>

      </section>


      {/* ==================================================
          DEPARTMENT SELECTION
      ================================================== */}

      <section className="panel">

        <div className="staff-calendar-toolbar">

          <div>

            <h3>Hospital department</h3>

            <p className="muted">
              Departments are retrieved from
              the receptionist-authorized backend API.
            </p>

          </div>

          <button
            type="button"
            className="secondary-button"
            disabled={
              departmentOptions.loading ||
              !departmentPath
            }
            onClick={departmentOptions.refresh}
          >
            Refresh departments
          </button>

        </div>

        {contract && !departmentPath && (

          <div className="hospital-notice">

            The dedicated receptionist department
            endpoint is not available in the
            installed API contract.

            Restricted clinical endpoints will
            not be used as a fallback.

          </div>

        )}

        <ErrorNotice
          message={departmentOptions.error}
        />

        <label className="form-group">

          Select department

          <select
            value={departmentId}
            disabled={
              !departmentPath ||
              departmentOptions.loading ||
              Boolean(departmentOptions.error) ||
              departments.length === 0
            }
            onChange={event =>
              setDepartmentId(event.target.value)
            }
          >

            <option value="">
              Choose a hospital department
            </option>

            {departments.map(department => (

              <option
                key={department.value}
                value={department.value}
              >
                {department.label}
              </option>

            ))}

          </select>

        </label>

        {departmentOptions.loading && (

          <p className="muted">
            Loading hospital departments...
          </p>

        )}

        {departmentOptions.data != null &&
          departments.length === 0 &&
          !departmentOptions.loading && (

            <div className="hospital-notice">

              No valid department choices were
              returned by the backend.

            </div>

          )}

        {departmentId &&
          !departmentValid &&
          !departmentOptions.loading && (

            <div className="hospital-notice">

              The selected department is no longer
              available or could not be verified.

            </div>

          )}

      </section>


      {/* ==================================================
          QUEUE ENDPOINT AVAILABILITY
      ================================================== */}

      {contract &&
        queueOperations.length === 0 && (

          <div className="hospital-notice">

            A dedicated receptionist waiting queue
            endpoint is not available in the
            installed API contract.

            Department selection remains available,
            but clinical queue permissions will not
            be bypassed.

          </div>

        )}


      {/* ==================================================
          DEPARTMENT QUEUE RECORDS
          Uses the dedicated receptionist response parser.
      ================================================== */}

      {contract &&
        departmentValid &&
        queueOperations.map(operation => (

          <SchedulingReadPanel
            key={`${operation.id}-${departmentId}-${revision}`}
            title={
              departments.find(
                department =>
                  department.value === departmentId,
              )?.label ?? 'Department queue'
            }
            contract={contract}
            operation={operation}
            context={{
              department_id: departmentId,
            }}
          >

            {({ data }) => (

              <ReceptionDepartmentQueue
                data={data}
                departmentId={departmentId}
              />

            )}

          </SchedulingReadPanel>

        ))}


      {/* ==================================================
          NO DEPARTMENT SELECTED
      ================================================== */}

      {!departmentId &&
        queueOperations.length > 0 && (

          <section className="staff-empty-state">

            <strong>No department selected</strong>

            <p>
              Choose a department above to view
              its current waiting queue.
            </p>

          </section>

        )}


      {/* ==================================================
          PATIENT REGISTRATION
      ================================================== */}

      <section className="panel">

        <h3>Patient registration coordination</h3>

        <p className="muted">
          New and returning patient registration
          continues through the authorized patient
          kiosk workflow.
        </p>

      </section>


      {/* ==================================================
          ADMINISTRATIVE GOVERNANCE
      ================================================== */}

      <section className="panel">

        <h3>Administrative permissions</h3>

        <div className="hospital-notice">

          Reception staff cannot independently authorize
          clinical priorities, accept consultations on
          behalf of doctors or bypass required appointment
          approvals.

          Waiting queue entries do not independently
          prove patient arrival or consultation completion.

          All administrative mutations remain subject
          to backend authorization and workflow validation.

        </div>

      </section>

    </div>
  )
}
