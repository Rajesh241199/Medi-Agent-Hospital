import {
  useEffect,
  useRef,
  useState,
} from 'react'

import type { FormEvent } from 'react'

import { useAuth } from '../auth/AuthProvider'
import { useHospitalData } from '../hooks/useHospitalData'

import {
  asRecord,
  getFields,
  loadHospitalContract,
  prepareRequest,
  readable,
  displayValue,
} from '../api/hospitalContract'

import type {
  ContractField,
  HospitalContract,
  HospitalOperation,
  JsonRecord,
} from '../api/hospitalContract'

import {
  contextFromRecord,
  isLegacyOperation,
} from '../api/scheduling'

import type {
  FieldChoice,
  WorkflowContext,
} from '../api/scheduling'

export function useStaffContract() {
  const [contract, setContract] =
    useState<HospitalContract | null>(null)

  const [error, setError] =
    useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    loadHospitalContract(controller.signal)
      .then(value => {
        if (!controller.signal.aborted) {
          setContract(value)
        }
      })
      .catch(reason => {
        if (!controller.signal.aborted) {
          setError(
            reason instanceof Error
              ? reason.message
              : 'Hospital contract unavailable.',
          )
        }
      })

    return () => controller.abort()
  }, [])

  return { contract, error }
}

export function WorkspaceHeader({
  eyebrow,
  title,
  description,
  onRefresh,
}: {
  eyebrow: string
  title: string
  description: string
  onRefresh: () => void
}) {
  return (
    <section className="hospital-dashboard-hero">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h2>{title}</h2>
        <p>{description}</p>
      </div>

      <button
        type="button"
        className="secondary-button"
        onClick={onRefresh}
      >
        Refresh workspace
      </button>
    </section>
  )
}

export function MetricCard({
  title,
  value,
  description,
  urgent = false,
}: {
  title: string
  value: string | number
  description?: string
  urgent?: boolean
}) {
  return (
    <article className={
      urgent
        ? 'staff-metric staff-metric-urgent'
        : 'staff-metric'
    }>
      <p>{title}</p>
      <strong>{value}</strong>

      {description && (
        <small>{description}</small>
      )}
    </article>
  )
}

export function ErrorNotice({
  message,
}: {
  message: string | null | undefined
}) {
  if (!message) {
    return null
  }

  return (
    <div className="alert alert-error" role="alert">
      {message}
    </div>
  )
}

type RecordKind = 'case' | 'consultation' | 'proposal'

const displayFields = [
  'visit_code',
  'patient_code',
  'patient_name',
  'status',
  'state',
  'department_name',
  'department',
  'doctor_name',
  'specialty',
  'suggested_specialty',
  'suggested_department',
  'recommended_department',
  'recommendation',
  'reason',
  'reasoning',
  'priority',
  'clinical_priority',
  'decision',
  'message',
  'notice',
  'case_id',
  'consultation_id',
  'proposal_id',
  'appointment_id',
  'sequence',
  'starts_at',
  'ends_at',
  'start_at',
  'end_at',
  'start_time',
  'end_time',
  'slot_start',
  'slot_end',
  'start',
  'end',
  'appointment_time',
  'expires_at',
  'patient_confirmed',
  'queue_position',
]

interface DisplayRecord {
  data: JsonRecord
  kind?: RecordKind
}

function responseRecords(
  value: unknown,
  kind?: RecordKind,
): DisplayRecord[] {
  if (Array.isArray(value)) {
    return value.flatMap(item => {
      const data = asRecord(item)
      return data ? [{ data, kind }] : []
    })
  }

  const record = asRecord(value)

  if (!record) {
    return []
  }

  const collections: Array<{
    key: string
    kind?: RecordKind
  }> = [
    { key: 'cases', kind: 'case' },
    { key: 'scheduling_cases', kind: 'case' },
    { key: 'consultations', kind: 'consultation' },
    { key: 'consultation_requests', kind: 'consultation' },
    { key: 'proposals', kind: 'proposal' },
    { key: 'appointment_proposals', kind: 'proposal' },
    { key: 'slots' },
    { key: 'available_slots' },
    { key: 'availability' },
    { key: 'appointments' },
    { key: 'events' },
    { key: 'queue' },
    { key: 'entries' },
    { key: 'requests' },
    { key: 'pending' },
    { key: 'items', kind },
    { key: 'results', kind },
  ]

  const result: DisplayRecord[] = []

  let foundCollection = false

  for (const collection of collections) {
    const rows = record[collection.key]

    if (Array.isArray(rows)) {
      foundCollection = true

      result.push(
        ...responseRecords(rows, collection.kind),
      )
    }
  }

  if (foundCollection) {
    return result
  }

  // Support explicitly identified nested records.
  for (const key of [
    'case',
    'consultation',
    'proposal',
  ] as const) {
    const nested = asRecord(record[key])

    if (nested) {
      result.push({
        data: nested,
        kind: key,
      })
    }
  }

  if (result.length) {
    return result
  }

  return [{ data: record, kind }]
}

export function WorkflowRecords({
  value,
  kind,
  onSelect,
}: {
  value: unknown
  kind?: RecordKind
  onSelect?: (
    context: WorkflowContext,
    record: JsonRecord,
  ) => void
}) {
  const records = responseRecords(value, kind)

  if (!records.length) {
    return (
      <p className="muted">
        No supported records were returned.
      </p>
    )
  }

  return (
    <div className="staff-record-grid">
      {records.map(({ data, kind: recordKind }, index) => {
        const context =
          contextFromRecord(data, recordKind)

        const fields = displayFields.filter(field =>
          data[field] !== undefined &&
          data[field] !== null &&
          (
            typeof data[field] === 'string' ||
            typeof data[field] === 'number' ||
            typeof data[field] === 'boolean'
          ),
        )

        return (
          <article
            className="staff-record"
            key={`${recordKind ?? 'record'}-${index}`}
          >
            <header>
              <strong>
                {displayValue(
                  data.patient_name ??
                  data.doctor_name ??
                  data.visit_code ??
                  (
                    recordKind
                      ? readable(recordKind)
                      : 'Workflow record'
                  ),
                )}
              </strong>

              {(typeof data.state === 'string' ||
                typeof data.status === 'string') && (
                <span className="hospital-status">
                  {readable(
                    String(data.state ?? data.status),
                  )}
                </span>
              )}
            </header>

            {fields.length > 0 ? (
              <dl className="staff-record-fields">
                {fields.map(field => (
                  <div key={field}>
                    <dt>{readable(field)}</dt>
                    <dd>{displayValue(data[field])}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              <p className="muted">
                The response contains no recognized
                display fields.
              </p>
            )}

            {onSelect &&
              Object.keys(context).length > 0 && (
                <button
                  className="secondary-button"
                  type="button"
                  onClick={() => onSelect(context, data)}
                >
                  Select record
                </button>
              )}
          </article>
        )
      })}
    </div>
  )
}

function isIdentifier(field: ContractField): boolean {
  return (
    field.scope === 'path' ||
    /(^id$|_id$|_code$)/.test(field.name)
  )
}

function fieldChoices(
  field: ContractField,
  supplied?: FieldChoice[],
): FieldChoice[] | undefined {
  const schema = field.schema

  let options: FieldChoice[] | undefined

  if (schema.enum) {
    options = schema.enum.map(value => ({
      value: String(value),
      label: readable(String(value)),
    }))
  } else if (schema.const !== undefined) {
    options = [{
      value: String(schema.const),
      label: String(schema.const),
    }]
  } else if (schema.type === 'boolean') {
    options = [
      { value: 'true', label: 'Yes' },
      { value: 'false', label: 'No' },
    ]
  }

  if (supplied !== undefined) {
    options = options
      ? supplied.filter(choice =>
          options?.some(
            option => option.value === choice.value,
          ),
        )
      : supplied
  }

  if (
    schema.nullable &&
    options &&
    !options.some(option => option.value === 'null')
  ) {
    options = [
      ...options,
      { value: 'null', label: 'Not applicable' },
    ]
  }

  return options
}

interface ActionCardProps {
  title: string
  description?: string
  contract: HospitalContract | null
  operation: HospitalOperation | null
  context?: WorkflowContext
  choices?: Record<string, FieldChoice[]>
  disabled?: boolean
  onSuccess?: (result: unknown) => void
  onSelect?: (
    context: WorkflowContext,
    record: JsonRecord,
  ) => void
}

function ActionForm({
  title,
  description,
  contract,
  operation,
  context = {},
  choices = {},
  disabled = false,
  onSuccess,
  onSelect,
}: ActionCardProps & {
  contract: HospitalContract
  operation: HospitalOperation
}) {
  const { authorized } = useAuth()

  const [values, setValues] =
    useState<Record<string, string>>({})

  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [locked, setLocked] = useState(false)

  const [error, setError] =
    useState<string | null>(null)

  const [result, setResult] =
    useState<unknown>(null)

  const [completed, setCompleted] = useState(false)

  const inFlight = useRef(false)

  const controllerRef =
    useRef<AbortController | null>(null)

  useEffect(() => {
    return () => controllerRef.current?.abort()
  }, [])

  const mutation = operation.method !== 'GET'

  let fields: ContractField[]

  try {
    fields = getFields(contract, operation)
  } catch {
    return (
      <section className="panel">
        <h3>{title}</h3>
        <ErrorNotice message="Unsupported request schema." />
      </section>
    )
  }

  const fixedValue = (
    field: ContractField,
  ): string | undefined => {
    if (
      mutation &&
      field.scope === 'body' &&
      field.name === 'human_reviewed' &&
      field.schema.type === 'boolean'
    ) {
      return confirmed ? 'true' : ''
    }

    // Do not bind clinical decisions from arbitrary response fields.
    if (
      isIdentifier(field) ||
      field.name === 'version'
    ) {
      return context[field.name]
    }

    return undefined
  }

  const unsupported = fields.filter(field => {
    if (fixedValue(field) !== undefined) {
      return false
    }

    if (field.scope === 'path') {
      return true
    }

    if (isIdentifier(field)) {
      return (
        field.required &&
        !choices[field.name]?.length
      )
    }

    return (
      field.required &&
      (
        field.schema.type === 'object' ||
        field.schema.type === 'array' ||
        field.name === '$body'
      )
    )
  })

  async function submit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    if (
      disabled ||
      locked ||
      inFlight.current ||
      unsupported.length > 0 ||
      (mutation && !confirmed)
    ) {
      return
    }

    const preparedValues: Record<string, string> = {}

    for (const field of fields) {
      const fixed = fixedValue(field)

      if (fixed !== undefined) {
        preparedValues[field.key] = fixed
      } else {
        preparedValues[field.key] = values[field.key] ?? ''
      }
    }

    let request

    try {
      request = prepareRequest(
        contract,
        operation,
        preparedValues,
      )
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : 'Invalid request.',
      )
      return
    }

    inFlight.current = true

    setBusy(true)
    setError(null)
    setResult(null)
    setCompleted(false)

    if (mutation) {
      setLocked(true)
    }

    const controller = new AbortController()
    controllerRef.current = controller

    try {
      const response = await authorized<unknown>(
        request.path,
        {
          method: request.method,
          body: request.body,
          signal: controller.signal,
          timeoutMs: 180000,
        },
      )

      if (controller.signal.aborted) {
        return
      }

      setResult(response)
      setCompleted(true)
      setConfirmed(false)

      onSuccess?.(response)
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(
          reason instanceof Error
            ? reason.message
            : 'Hospital operation failed.',
        )
      }
    } finally {
      inFlight.current = false

      if (!controller.signal.aborted) {
        setBusy(false)
      }
    }
  }

  return (
    <section className="panel staff-action-card">
      <h3>{title}</h3>

      {description && (
        <p className="muted">{description}</p>
      )}

      {unsupported.length > 0 && (
        <div className="hospital-notice">
          Select the required authorized record or
          supported option before continuing.
          Missing context: {
            unsupported
              .map(field => readable(field.name))
              .join(', ')
          }.
        </div>
      )}

      <form className="staff-form" onSubmit={submit}>
        {fields.map(field => {
          const fixed = fixedValue(field)

          if (field.name === 'human_reviewed' &&
              mutation) {
            return null
          }

          if (fixed !== undefined) {
            return (
              <div className="staff-bound-field" key={field.key}>
                <small>{readable(field.name)}</small>
                <strong>{fixed}</strong>
              </div>
            )
          }

          if (unsupported.includes(field)) {
            return null
          }

          const options = fieldChoices(
            field,
            choices[field.name],
          )

          if (isIdentifier(field) && !options) {
            return null
          }

          if (
            field.schema.type === 'object' ||
            field.schema.type === 'array' ||
            field.name === '$body'
          ) {
            return null
          }

          const value = values[field.key] ?? ''

          const update = (next: string) => {
            setConfirmed(false)

            setValues(previous => ({
              ...previous,
              [field.key]: next,
            }))
          }

          return (
            <label className="form-group" key={field.key}>
              <span>
                {readable(field.name)}
                {field.required ? ' *' : ''}
              </span>

              {options ? (
                <select
                  value={value}
                  required={field.required}
                  disabled={busy || locked || disabled}
                  onChange={event =>
                    update(event.target.value)
                  }
                >
                  <option value="">
                    Select {readable(field.name).toLowerCase()}
                  </option>

                  {options.map(option => (
                    <option
                      key={option.value}
                      value={option.value}
                    >
                      {option.label}
                    </option>
                  ))}
                </select>
              ) : /notes|reason|preference|message/i.test(
                field.name,
              ) ? (
                <textarea
                  rows={3}
                  value={value}
                  required={field.required}
                  maxLength={field.schema.maxLength ?? 1000}
                  disabled={busy || locked || disabled}
                  onChange={event =>
                    update(event.target.value)
                  }
                />
              ) : (
                <input
                  type="text"
                  value={value}
                  required={field.required}
                  disabled={busy || locked || disabled}
                  autoComplete="off"
                  placeholder={
                    field.schema.format === 'date-time'
                      ? '2026-12-07T10:30:00+05:30'
                      : readable(field.name)
                  }
                  onChange={event =>
                    update(event.target.value)
                  }
                />
              )}

              {field.schema.description && (
                <small className="muted">
                  {field.schema.description}
                </small>
              )}
            </label>
          )
        })}

        {mutation && (
          <label className="human-confirmation">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={busy || locked || disabled}
              onChange={event =>
                setConfirmed(event.target.checked)
              }
            />

            <span>
              I have verified the selected record and
              authorize this action in the synthetic
              hospital workflow.
            </span>
          </label>
        )}

        <button
          type="submit"
          className="primary-button"
          disabled={
            disabled ||
            busy ||
            locked ||
            unsupported.length > 0 ||
            (mutation && !confirmed)
          }
        >
          {busy ? 'Processing...' : title}
        </button>
      </form>

      <ErrorNotice message={error} />

      {completed && (
        <div className="hospital-success" role="status">
          Backend request completed.
          Review the resulting workflow state.
        </div>
      )}

      {result !== null && result !== undefined && (
        <WorkflowRecords
          value={result}
          onSelect={onSelect}
        />
      )}

      {locked && !busy && (
        <div className="hospital-notice">
          Refresh the relevant records and verify the
          server-side outcome before starting another
          request. A timeout does not prove a write failed.

          <button
            type="button"
            className="secondary-button"
            onClick={() => {
              if (window.confirm(
                'Have you refreshed and independently verified the current workflow state?',
              )) {
                setLocked(false)
                setConfirmed(false)
                setError(null)
                setCompleted(false)
                setResult(null)
                setValues({})
              }
            }}
          >
            Prepare another action
          </button>
        </div>
      )}
    </section>
  )
}

export function ActionCard(props: ActionCardProps) {
  const { identity } = useAuth()

  const {
    contract,
    operation,
    title,
    description,
    context = {},
  } = props

  if (
    !contract ||
    !operation ||
    !identity ||
    !operation.roles.includes(identity.role) ||
    isLegacyOperation(operation)
  ) {
    return (
      <section className="panel staff-action-card">
        <h3>{title}</h3>

        {description && (
          <p className="muted">{description}</p>
        )}

        <div className="hospital-notice">
          This action is unavailable in the verified
          frontend contract for your current role.
          No backend operation will be executed.
        </div>
      </section>
    )
  }

  return (
    <ActionForm
      key={
        operation.id +
        JSON.stringify(context)
      }
      {...props}
      contract={contract}
      operation={operation}
    />
  )
}

function LiveRead({
  operation,
  onSelect,
}: {
  operation: HospitalOperation
  onSelect?: (
    context: WorkflowContext,
    record: JsonRecord,
  ) => void
}) {
  const data = useHospitalData<unknown>(
    operation.path,
    15000,
  )

  return (
    <section className="panel staff-action-card">
      <h3>{operation.title}</h3>

      <button
        type="button"
        className="secondary-button"
        onClick={data.refresh}
      >
        Refresh records
      </button>

      {data.loading && (
        <p className="muted">Loading records...</p>
      )}

      <ErrorNotice message={data.error} />

      {data.data != null && (
        <WorkflowRecords
          value={data.data}
          onSelect={onSelect}
        />
      )}
    </section>
  )
}

export function ReadWorkspaces({
  contract,
  operations,
  context = {},
  revision = 0,
  onSelect,
}: {
  contract: HospitalContract | null
  operations: HospitalOperation[]
  context?: WorkflowContext
  revision?: number
  onSelect?: (
    context: WorkflowContext,
    record: JsonRecord,
  ) => void
}) {
  const { identity } = useAuth()

  if (!contract || !identity) {
    return null
  }

  const reads = operations.filter(operation =>
    operation.method === 'GET' &&
    operation.roles.includes(identity.role) &&
    !isLegacyOperation(operation),
  )

  if (!reads.length) {
    return (
      <div className="hospital-notice">
        No matching read operations are available
        for this module.
      </div>
    )
  }

  return (
    <div className="staff-section-stack">
      {reads.map(operation => {
        const automaticallyReadable =
          !operation.path.includes('{') &&
          !operation.parameters.some(
            parameter => parameter.required,
          ) &&
          !operation.body

        return automaticallyReadable ? (
          <LiveRead
            key={`${operation.id}-${revision}`}
            operation={operation}
            onSelect={onSelect}
          />
        ) : (
          <ActionCard
            key={operation.id}
            title={operation.title}
            contract={contract}
            operation={operation}
            context={context}
            onSelect={onSelect}
          />
        )
      })}
    </div>
  )
}