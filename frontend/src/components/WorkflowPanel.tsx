import {
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

import type { FormEvent } from 'react'

import {
  AlertCircle,
  CalendarDays,
  CheckCircle2,
  ClipboardList,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react'

import { useAuth } from '../auth/AuthProvider'

import type { Role } from '../auth/roles'

import {
  asRecord,
  displayValue,
  getFields,
  loadHospitalContract,
  operationsForRole,
  prepareRequest,
  readable,
  recordList,
} from '../api/hospitalContract'

import type {
  ContractField,
  HospitalContract,
  HospitalOperation,
} from '../api/hospitalContract'


export interface FieldChoice {
  value: string
  label: string
}

interface WorkflowPanelProps {
  title: string
  description: string
  role: Role
  groups: string[]
  initialValues?: Record<string, string>
  choices?: Record<string, FieldChoice[]>
  onMutation?: () => void
}


function redact(value: unknown): unknown {

  if (Array.isArray(value)) {
    return value.map(redact)
  }

  const record = asRecord(value)

  if (!record) {
    return value
  }

  return Object.fromEntries(
    Object.entries(record)
      .filter(([key]) => !(
        /password|secret|token|authorization|credential|api_key/i
          .test(key)
      ))
      .map(([key, item]) => [
        key,
        redact(item),
      ]),
  )
}


export function DataView({
  value,
}: {
  value: unknown
}) {

  if (value === null || value === undefined) {
    return (
      <p className="muted">
        No response data available.
      </p>
    )
  }

  return (
    <pre className="hospital-data-view">
      {JSON.stringify(redact(value), null, 2)}
    </pre>
  )
}


function CalendarResult({
  value,
}: {
  value: unknown
}) {

  const rows = recordList(value, [
    'slots',
    'events',
    'appointments',
    'availability',
    'proposals',
    'items',
    'calendar',
  ])

  const entries = rows.map((row, index) => ({

    key: String(row.id ?? row.slot_id ?? index),

    start:
      row.starts_at ??
      row.start_at ??
      row.start_time ??
      row.start ??
      row.slot_start,

    end:
      row.ends_at ??
      row.end_at ??
      row.end_time ??
      row.end ??
      row.slot_end,

    status:
      row.status ??
      row.state ??
      row.event_type,

    id: row.slot_id ?? row.id,
  })).filter(
    row => typeof row.start === 'string',
  )

  if (!entries.length) {
    return null
  }

  return (
    <div className="calendar-agenda">

      <h4>Calendar agenda</h4>

      {entries.map((entry, index) => (

        <article
          className="calendar-entry"
          key={`${entry.key}-${index}`}
        >

          <CalendarDays size={22} />

          <div>

            <strong>
              {displayValue(entry.start)}
            </strong>

            <small>
              End: {displayValue(entry.end)}
            </small>

            <small>
              Reference: {displayValue(entry.id)}
            </small>

          </div>

          <span className="hospital-status">
            {displayValue(entry.status)}
          </span>

        </article>

      ))}

      <small className="muted">
        Times are displayed as returned by the backend.
        Check the timezone before confirming an appointment.
      </small>

    </div>
  )
}


function FieldInput({
  field,
  value,
  choices,
  disabled,
  onChange,
}: {
  field: ContractField
  value: string
  choices?: FieldChoice[]
  disabled: boolean
  onChange: (value: string) => void
}) {

  const schema = field.schema

  const id =
    field.key.replace(/[^a-zA-Z0-9]/g, '-')

  let options: FieldChoice[] | undefined

  if (schema.enum) {

    options = schema.enum.map(item => ({
      value: String(item),
      label: readable(String(item)),
    }))

  } else if (schema.const !== undefined) {

    options = [{
      value: String(schema.const),
      label: String(schema.const),
    }]

  } else if (schema.type === 'boolean') {

    options = [
      { value: 'true', label: 'Yes / True' },
      { value: 'false', label: 'No / False' },
    ]

  } else if (choices?.length) {
    options = choices
  }

  if (schema.nullable && options) {

    if (!options.some(item => item.value === 'null')) {

      options = [
        ...options,
        {
          value: 'null',
          label: 'Not applicable (null)',
        },
      ]
    }
  }

  return (
    <div className="form-group workflow-field">

      <label htmlFor={id}>

        {readable(field.name)}

        {field.required && (
          <span className="required-mark"> *</span>
        )}

      </label>

      {options ? (

        <select
          id={id}
          value={value}
          required={field.required}
          disabled={disabled}
          onChange={
            event => onChange(event.target.value)
          }
        >

          <option value="">
            Select a value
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

      ) : (
        schema.type === 'object' ||
        schema.type === 'array' ||
        field.name === '$body' ||
        /notes|reason|preference|message/i.test(field.name)
      ) ? (

        <textarea
          id={id}
          value={value}
          rows={3}
          required={field.required}
          disabled={disabled}
          maxLength={schema.maxLength ?? 10000}
          placeholder={
            schema.type === 'array'
              ? 'Enter a JSON array'
              : schema.type === 'object'
                ? 'Enter a JSON object'
                : 'Enter the requested information'
          }
          onChange={
            event => onChange(event.target.value)
          }
        />

      ) : (

        <input
          id={id}
          type="text"
          value={value}
          required={field.required}
          disabled={disabled}
          autoComplete="off"
          maxLength={schema.maxLength ?? 2000}
          placeholder={
            schema.format === 'date-time'
              ? '2026-12-07T10:30:00+05:30'
              : schema.nullable
                ? 'Enter value or null'
                : readable(field.name)
          }
          onChange={
            event => onChange(event.target.value)
          }
        />

      )}

      {schema.description && (

        <small className="muted">
          {schema.description}
        </small>

      )}

      <small className="field-meta">
        {field.scope} · {schema.type ?? 'schema value'}
      </small>

    </div>
  )
}


function OperationForm({
  contract,
  operation,
  initialValues,
  choices,
  onMutation,
}: {
  contract: HospitalContract
  operation: HospitalOperation
  initialValues?: Record<string, string>
  choices?: Record<string, FieldChoice[]>
  onMutation?: () => void
}) {

  const { authorized } = useAuth()

  const [values, setValues] =
    useState<Record<string, string>>(
      initialValues ?? {},
    )

  const [confirmed, setConfirmed] =
    useState(false)

  const [busy, setBusy] =
    useState(false)

  const [locked, setLocked] =
    useState(false)

  const [error, setError] =
    useState<string | null>(null)

  const [result, setResult] =
    useState<unknown>(null)

  const [success, setSuccess] =
    useState(false)

  const requestRunning = useRef(false)

  const controllerRef =
    useRef<AbortController | null>(null)

  useEffect(() => {

    return () => {
      controllerRef.current?.abort()
    }

  }, [])

  const mutation = operation.method !== 'GET'

  let fields: ContractField[] = []

  let schemaError: string | null = null

  try {
    fields = getFields(contract, operation)
  } catch (error) {
    schemaError =
      error instanceof Error
        ? error.message
        : 'Unsupported request schema.'
  }

  async function submit(
    event: FormEvent<HTMLFormElement>,
  ) {

    event.preventDefault()

    if (
      requestRunning.current ||
      locked ||
      (mutation && !confirmed)
    ) {
      return
    }

    let request

    try {

      request = prepareRequest(
        contract,
        operation,
        values,
      )

    } catch (error) {

      setError(
        error instanceof Error
          ? error.message
          : 'Invalid request.',
      )

      return
    }

    requestRunning.current = true

    setBusy(true)
    setError(null)
    setResult(null)
    setSuccess(false)

    // Never automatically repeat a write operation.

    if (mutation) {
      setLocked(true)
    }

    const controller = new AbortController()

    controllerRef.current = controller

    try {

      const response =
        await authorized<unknown>(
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

      setSuccess(true)

      setConfirmed(false)

      if (mutation) {
        onMutation?.()
      }

    } catch (error) {

      if (!controller.signal.aborted) {

        setError(
          error instanceof Error
            ? error.message
            : 'Hospital operation failed.',
        )
      }

    } finally {

      requestRunning.current = false

      if (!controller.signal.aborted) {
        setBusy(false)
      }
    }
  }

  return (
    <div className="workflow-form-container">

      <div className="endpoint-reference">

        <strong>{operation.method}</strong>

        <code>{operation.path}</code>

      </div>

      {schemaError ? (

        <div className="alert alert-error">
          {schemaError}
        </div>

      ) : (

        <form
          className="workflow-form"
          onSubmit={submit}
        >

          <div className="workflow-fields">

            {fields.map(field => (

              <FieldInput
                key={field.key}
                field={field}
                value={values[field.key] ?? ''}
                choices={choices?.[field.name]}
                disabled={busy || locked}
                onChange={value => {

                  setConfirmed(false)

                  setValues(previous => ({
                    ...previous,
                    [field.key]: value,
                  }))
                }}
              />

            ))}

          </div>

          {mutation && (

            <label className="human-confirmation">

              <input
                type="checkbox"
                checked={confirmed}
                disabled={busy || locked}
                required
                onChange={
                  event =>
                    setConfirmed(event.target.checked)
                }
              />

              <span>
                I have verified the selected record,
                requested action and entered values.
                I authorize this synthetic workflow operation.
              </span>

            </label>

          )}

          <button
            className="primary-button"
            type="submit"
            disabled={
              busy ||
              locked ||
              (mutation && !confirmed)
            }
          >

            {busy
              ? 'Processing...'
              : mutation
                ? operation.title
                : 'Load data'}

          </button>

        </form>

      )}

      {error && (

        <div className="alert alert-error" role="alert">

          <AlertCircle size={20} />

          <span>{error}</span>

        </div>

      )}

      {success && (

        <div
          className="hospital-success"
          role="status"
        >

          <CheckCircle2 size={20} />

          {mutation
            ? 'Backend accepted the request. Review the returned workflow state.'
            : 'Data loaded successfully.'}

        </div>

      )}

      {success && (

        <>

          {operation.group === 'calendar' && (

            <CalendarResult value={result} />

          )}

          <details open>

            <summary>Backend response</summary>

            <DataView value={result} />

          </details>

        </>

      )}

      {locked && !busy && (

        <div className="workflow-retry-notice">

          <p>
            Before repeating this operation, refresh the
            relevant worklist or calendar and verify its
            current backend state.
          </p>

          <button
            type="button"
            className="secondary-button"
            onClick={() => {

              if (!window.confirm(
                'Have you verified the current workflow state before starting another operation?',
              )) {
                return
              }

              setLocked(false)
              setConfirmed(false)
              setSuccess(false)
              setError(null)
              setResult(null)
            }}
          >

            <RefreshCw size={17} />

            Prepare another request

          </button>

        </div>

      )}

    </div>
  )
}


export default function WorkflowPanel({
  title,
  description,
  role,
  groups,
  initialValues,
  choices,
  onMutation,
}: WorkflowPanelProps) {

  const { identity } = useAuth()

  const [contract, setContract] =
    useState<HospitalContract | null>(null)

  const [error, setError] =
    useState<string | null>(null)

  const [selectedId, setSelectedId] =
    useState('')

  useEffect(() => {

    const controller = new AbortController()

    loadHospitalContract(
      controller.signal,
    ).then(data => {

      if (!controller.signal.aborted) {
        setContract(data)
      }

    }).catch(error => {

      if (!controller.signal.aborted) {

        setError(
          error instanceof Error
            ? error.message
            : 'Contract loading failed.',
        )
      }
    })

    return () => controller.abort()

  }, [])

  const operations = useMemo(() => {

    if (!contract || identity?.role !== role) {
      return []
    }

    return operationsForRole(
      contract,
      role,
      groups,
    )

  }, [contract, role, groups, identity])

  const selected =
    operations.find(
      operation => operation.id === selectedId,
    )

  if (identity?.role !== role) {
    return null
  }

  return (
    <section className="panel hospital-workflow-panel">

      <div className="hospital-section-heading">

        <ClipboardList size={23} />

        <div>
          <h3>{title}</h3>
          <p>{description}</p>
        </div>

      </div>

      {error && (
        <div className="alert alert-error">
          {error}
        </div>
      )}

      {!contract && !error && (
        <p className="muted">
          Loading hospital workflow contract...
        </p>
      )}

      {contract && !operations.length && (

        <div className="hospital-notice">

          <ShieldCheck size={20} />

          <span>
            No matching operations are mapped to this
            module. Review the exported API contract.
            No unsupported operation will be executed.
          </span>

        </div>

      )}

      {operations.length > 0 && (

        <div className="form-group">

          <label>
            Select hospital operation
          </label>

          <select
            aria-label={`${title} operation`}
            value={selectedId}
            onChange={
              event => setSelectedId(
                event.target.value,
              )
            }
          >

            <option value="">
              Choose an operation
            </option>

            {operations.map(operation => (

              <option
                key={operation.id}
                value={operation.id}
              >
                {operation.title} — {operation.method}
              </option>

            ))}

          </select>

        </div>

      )}

      {contract && selected && (

        <OperationForm
          key={
            selected.id +
            JSON.stringify(initialValues ?? {})
          }
          operation={selected}
          contract={contract}
          initialValues={initialValues}
          choices={choices}
          onMutation={onMutation}
        />

      )}

    </section>
  )
}