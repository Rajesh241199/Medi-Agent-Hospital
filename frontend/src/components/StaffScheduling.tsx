import {
  useState,
} from 'react'

import type {
  ReactNode,
  FormEvent,
} from 'react'

import { useAuth } from '../auth/AuthProvider'

import { useHospitalData } from '../hooks/useHospitalData'

import {
  getFields,
  readable,
  recordList,
} from '../api/hospitalContract'

import type {
  HospitalContract,
  HospitalOperation,
} from '../api/hospitalContract'

import {
  formatHospitalTime,
  validRows,
} from '../api/clinical'

import type {
  WorkflowContext,
} from '../api/scheduling'

import {
  appointmentStart,
  appointmentEnd,
  recordState,
  parseCalendar,
  prepareSchedulingRead,
} from '../api/staffScheduling'

import type {
  SchedulingRecord,
  SchedulingResponse,
} from '../api/staffScheduling'

import {
  ErrorNotice,
} from './StaffWorkflow'

interface LiveReadResult {
  data: unknown
  refresh: () => void
  disabled: boolean
}

interface ReadPanelProps {
  title: string
  contract: HospitalContract
  operation: HospitalOperation
  context?: WorkflowContext

  children: (
    result: LiveReadResult,
  ) => ReactNode
}

function LivePanel({
  path,
  children,
}: {
  path: string
  children: (
    result: LiveReadResult,
  ) => ReactNode
}) {
  const result = useHospitalData<unknown>(
    path,
    15000,
  )

  return (
    <>
      <div className="staff-read-toolbar">
        <button
          type="button"
          className="secondary-button"
          onClick={result.refresh}
          disabled={result.loading}
        >
          {result.loading
            ? 'Refreshing...'
            : 'Refresh records'}
        </button>
      </div>

      <ErrorNotice message={result.error} />

      {result.loading && (
        <p className="muted">
          Retrieving hospital records...
        </p>
      )}

      {result.data != null && children({
        data: result.data,
        refresh: result.refresh,
        disabled:
          result.loading ||
          Boolean(result.error),
      })}

      {!result.loading &&
        !result.error &&
        result.data == null && (
          <p className="muted">
            No response has been received.
          </p>
        )}
    </>
  )
}

export function SchedulingReadPanel({
  title,
  contract,
  operation,
  context = {},
  children,
}: ReadPanelProps) {
  const { identity } = useAuth()

  const [draft, setDraft] =
    useState<WorkflowContext>({})

  const [applied, setApplied] =
    useState<WorkflowContext>({})

  const permitted =
    identity &&
    operation.method === 'GET' &&
    operation.roles.includes(identity.role)

  if (!permitted) {
    return (
      <section className="panel">
        <h3>{title}</h3>

        <div className="hospital-notice">
          This read operation is not available
          for your current role.
        </div>
      </section>
    )
  }

  const safeQueryFields = getFields(
    contract,
    operation,
  ).filter(field =>
    field.scope === 'query' &&
    !/(^id$|_id$|_code$|token|password|secret)/i.test(
      field.name,
    ) &&
    (
      field.schema.type === 'string' ||
      field.schema.type === 'integer' ||
      field.schema.type === 'number'
    ),
  )

  const prepared = prepareSchedulingRead(
    contract,
    operation,
    {
      ...applied,
      ...context,
    },
  )

  const missingContext =
    prepared.missing.filter(name =>
      !safeQueryFields.some(
        field => field.name === name,
      ),
    )

  function applyFilters(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    setApplied({ ...draft })
  }

  return (
    <section className="panel staff-scheduling-panel">
      <h3>{title}</h3>

      {safeQueryFields.length > 0 && (
        <form
          className="staff-filter-grid"
          onSubmit={applyFilters}
        >
          {safeQueryFields.map(field => (
            <label
              className="form-group"
              key={field.key}
            >
              {readable(field.name)}

              <input
                type={
                  field.schema.format === 'date'
                    ? 'date'
                    : field.schema.type === 'integer' ||
                      field.schema.type === 'number'
                      ? 'number'
                      : 'text'
                }
                value={draft[field.name] ?? ''}
                required={field.required}
                onChange={event => {
                  const value = event.target.value

                  setDraft(previous => ({
                    ...previous,
                    [field.name]: value,
                  }))
                }}
              />
            </label>
          ))}

          <button
            type="submit"
            className="secondary-button"
          >
            Apply filters
          </button>
        </form>
      )}

      {missingContext.length > 0 && (
        <div className="hospital-notice">
          Select an authorized record supplying: {
            missingContext
              .map(readable)
              .join(', ')
          }.
        </div>
      )}

      {prepared.missing.length > 0 &&
        missingContext.length === 0 && (
          <p className="muted">
            Complete the required filters above.
          </p>
        )}

      <ErrorNotice message={prepared.error} />

      {prepared.path && (
        <LivePanel
          key={prepared.path}
          path={prepared.path}
        >
          {children}
        </LivePanel>
      )}
    </section>
  )
}

export function SchedulingRecordCards({
  response,
  records,
  selectedKey,
  onSelect,
  disabled = false,
  emptyMessage = 'No records are currently available.',
}: {
  response: SchedulingResponse
  records: SchedulingRecord[]
  selectedKey?: string
  onSelect?: (
    record: SchedulingRecord,
  ) => void
  disabled?: boolean
  emptyMessage?: string
}) {
  if (!response.recognized) {
    return (
      <div className="hospital-notice">
        The backend returned an unsupported scheduling
        response structure. No records or approval
        identifiers will be inferred.
      </div>
    )
  }

  return (
    <div className="staff-section-stack">

      {response.invalidRecords > 0 && (
        <div className="hospital-notice">
          {response.invalidRecords} record(s) could
          not be mapped safely and were excluded.
        </div>
      )}

      {records.length === 0 && (
        <p className="muted">
          {emptyMessage}
        </p>
      )}

      <div className="staff-record-grid">
        {records.map(record => {
          const row = record.data

          const start = appointmentStart(row)
          const end = appointmentEnd(row)

          const name =
            row.patient_name ??
            row.visit_code ??
            record.context.visit_code ??
            readable(record.kind)

          const state = recordState(row)

          return (
            <article
              className={
                selectedKey === record.key
                  ? 'staff-record staff-record-selected'
                  : 'staff-record'
              }
              key={record.key}
            >
              <header>
                <strong>
                  {typeof name === 'string'
                    ? name
                    : readable(record.kind)}
                </strong>

                <span className="hospital-status">
                  {state
                    ? readable(state)
                    : 'Status unavailable'}
                </span>
              </header>

              <dl className="staff-record-fields">
                {record.context.visit_code && (
                  <div>
                    <dt>Visit reference</dt>
                    <dd>
                      {record.context.visit_code}
                    </dd>
                  </div>
                )}

                {record.context.case_id && (
                  <div>
                    <dt>Scheduling case</dt>
                    <dd>
                      {record.context.case_id}
                    </dd>
                  </div>
                )}

                {record.context.consultation_id && (
                  <div>
                    <dt>Consultation reference</dt>
                    <dd>
                      {record.context.consultation_id}
                    </dd>
                  </div>
                )}

                {record.context.proposal_id && (
                  <div>
                    <dt>Proposal reference</dt>
                    <dd>
                      {record.context.proposal_id}
                    </dd>
                  </div>
                )}

                {record.context.appointment_id && (
                  <div>
                    <dt>Appointment reference</dt>
                    <dd>
                      {record.context.appointment_id}
                    </dd>
                  </div>
                )}

                {typeof row.department_name === 'string' && (
                  <div>
                    <dt>Department</dt>
                    <dd>{row.department_name}</dd>
                  </div>
                )}

                {typeof row.doctor_name === 'string' && (
                  <div>
                    <dt>Specialist</dt>
                    <dd>{row.doctor_name}</dd>
                  </div>
                )}

                {start && (
                  <div>
                    <dt>Appointment starts</dt>
                    <dd>
                      {formatHospitalTime(start)}
                    </dd>
                  </div>
                )}

                {end && (
                  <div>
                    <dt>Appointment ends</dt>
                    <dd>
                      {formatHospitalTime(end)}
                    </dd>
                  </div>
                )}

                {typeof row.expires_at === 'string' && (
                  <div>
                    <dt>Proposal expires</dt>
                    <dd>
                      {formatHospitalTime(row.expires_at)}
                    </dd>
                  </div>
                )}
              </dl>

              {onSelect && (
                <button
                  type="button"
                  className="secondary-button"
                  disabled={disabled}
                  onClick={() => onSelect(record)}
                >
                  {selectedKey === record.key
                    ? 'Selected'
                    : `Select ${readable(record.kind).toLowerCase()}`}
                </button>
              )}
            </article>
          )
        })}
      </div>
    </div>
  )
}

function dateKey(timestamp: string): string {
  const parts =
    new Intl.DateTimeFormat('en-GB', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      timeZone: 'Asia/Kolkata',
    }).formatToParts(
      new Date(timestamp),
    )

  const year =
    parts.find(part => part.type === 'year')?.value

  const month =
    parts.find(part => part.type === 'month')?.value

  const day =
    parts.find(part => part.type === 'day')?.value

  return `${year}-${month}-${day}`
}

export function DoctorCalendar({
  data,
}: {
  data: unknown
}) {
  const [selectedDate, setSelectedDate] =
    useState('all')

  const calendar = parseCalendar(data)

  const dates = Array.from(
    new Set(
      calendar.entries.map(
        entry => dateKey(entry.start),
      ),
    ),
  )

  const visibleEntries =
    calendar.entries.filter(entry =>
      selectedDate === 'all' ||
      dateKey(entry.start) === selectedDate,
    )

  if (!calendar.recognized) {
    return (
      <div className="hospital-notice">
        The calendar response structure is not
        supported by this interface.
      </div>
    )
  }

  return (
    <div className="staff-calendar">
      <div className="staff-calendar-toolbar">
        <div>
          <h4>Calendar agenda</h4>

          <p className="muted">
            Hospital time zone: Asia/Kolkata
          </p>
        </div>

        <label className="form-group">
          Select date

          <select
            value={selectedDate}
            onChange={event =>
              setSelectedDate(event.target.value)
            }
          >
            <option value="all">
              All returned dates
            </option>

            {dates.map(date => (
              <option key={date} value={date}>
                {date}
              </option>
            ))}
          </select>
        </label>
      </div>

      {calendar.invalidRecords > 0 && (
        <div className="hospital-notice">
          {calendar.invalidRecords} calendar record(s)
          have missing or invalid timestamps.
        </div>
      )}

      {visibleEntries.length === 0 && (
        <p className="muted">
          No calendar entries were returned for
          the selected date.
        </p>
      )}

      {visibleEntries.map(entry => (
        <article
          key={entry.key}
          className="staff-calendar-entry"
        >
          <div className="staff-calendar-time">
            <strong>
              {formatHospitalTime(entry.start)}
            </strong>

            {entry.end && (
              <small>
                Until {formatHospitalTime(entry.end)}
              </small>
            )}
          </div>

          <div>
            <strong>{entry.label}</strong>

            <p className="muted">
              {entry.state
                ? readable(entry.state)
                : 'Availability not specified'}
            </p>
          </div>

          <span className="hospital-status">
            {entry.state
              ? readable(entry.state)
              : 'Unknown'}
          </span>
        </article>
      ))}

      <p className="staff-footnote">
        A missing calendar entry does not establish
        that a time slot is available. Booking decisions
        remain with the backend scheduling service.
      </p>
    </div>
  )
}

export function DepartmentQueue({
  data,
}: {
  data: unknown
}) {
  const keys = [
    'queue',
    'entries',
    'appointments',
    'waiting_queue',
    'items',
    'patients',
  ]

  const rows = recordList(
    data,
    keys,
  )

  if (!validRows(data, keys)) {
    return (
      <div className="hospital-notice">
        The department queue response could not
        be validated.
      </div>
    )
  }

  if (rows.length === 0) {
    return (
      <div className="staff-empty-state">
        <strong>No eligible queue entries</strong>

        <p>
          No appointments currently meet the
          backend-defined queue conditions.
        </p>
      </div>
    )
  }

  return (
    <div className="hospital-table-wrap">
      <table className="hospital-table">
        <thead>
          <tr>
            <th>Queue position</th>
            <th>Patient</th>
            <th>Visit reference</th>
            <th>Appointment time</th>
            <th>Priority</th>
            <th>Status</th>
          </tr>
        </thead>

        <tbody>
          {rows.map((row, index) => {
            const start = appointmentStart(row)

            return (
              <tr key={`${row.id ?? 'queue'}-${index}`}>
                <td>
                  {typeof row.queue_position === 'number'
                    ? row.queue_position
                    : '—'}
                </td>

                <td>
                  {typeof row.patient_name === 'string'
                    ? row.patient_name
                    : typeof row.patient_code === 'string'
                      ? row.patient_code
                      : 'Unavailable'}
                </td>

                <td>
                  {typeof row.visit_code === 'string'
                    ? row.visit_code
                    : 'Unavailable'}
                </td>

                <td>
                  {start
                    ? formatHospitalTime(start)
                    : 'Unavailable'}
                </td>

                <td>
                  {typeof row.priority === 'string'
                    ? readable(row.priority)
                    : 'Not provided'}
                </td>

                <td>
                  <span className="hospital-status">
                    {recordState(row)
                      ? readable(recordState(row)!)
                      : 'Unknown'}
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}