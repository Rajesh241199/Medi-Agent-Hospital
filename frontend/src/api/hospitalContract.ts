import type { Role } from '../auth/roles'

export type HttpMethod =
  | 'GET'
  | 'POST'
  | 'PUT'
  | 'PATCH'
  | 'DELETE'

export interface Schema {
  $ref?: string
  type?: string
  title?: string
  description?: string
  format?: string
  enum?: unknown[]
  const?: unknown
  properties?: Record<string, Schema>
  required?: string[]
  items?: Schema
  anyOf?: Schema[]
  oneOf?: Schema[]
  allOf?: Schema[]
  minLength?: number
  maxLength?: number
  minimum?: number
  maximum?: number
  nullable?: boolean
}

export interface Parameter {
  name: string
  in: 'path' | 'query'
  required?: boolean
  schema?: Schema
  description?: string
}

export interface HospitalOperation {
  id: string
  method: HttpMethod
  path: string
  title: string
  group: string
  roles: Role[]
  parameters: Parameter[]
  body?: Schema | null
}

export interface HospitalContract {
  version: number
  synthetic_only: boolean
  operations: HospitalOperation[]
  schemas: Record<string, Schema>
}

export interface ContractField {
  key: string
  name: string
  scope: 'path' | 'query' | 'body'
  required: boolean
  schema: Schema
}

export interface PreparedRequest {
  path: string
  method: HttpMethod
  body?: unknown
}

export type JsonRecord = Record<string, unknown>

export function asRecord(
  value: unknown,
): JsonRecord | null {
  if (
    !value ||
    typeof value !== 'object' ||
    Array.isArray(value)
  ) {
    return null
  }

  return value as JsonRecord
}

export function recordList(
  value: unknown,
  keys: string[],
): JsonRecord[] {

  if (Array.isArray(value)) {
    return value
      .map(asRecord)
      .filter(
        (item): item is JsonRecord => item !== null,
      )
  }

  const record = asRecord(value)

  if (!record) {
    return []
  }

  for (const key of keys) {
    if (Array.isArray(record[key])) {
      return recordList(record[key], [])
    }
  }

  return []
}

export function readable(value: string): string {
  return value
    .replace(/[_-]/g, ' ')
    .replace(/^\w/, letter => letter.toUpperCase())
}

export function displayValue(
  value: unknown,
): string {

  if (value === null || value === undefined) {
    return 'Not provided'
  }

  if (typeof value === 'string') {
    return value
  }

  if (
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return String(value)
  }

  if (Array.isArray(value)) {
    return value.map(displayValue).join(', ')
  }

  return JSON.stringify(value, null, 2)
}

export async function loadHospitalContract(
  signal?: AbortSignal,
): Promise<HospitalContract> {

  const response = await fetch(
    '/hospital-contract.json',
    {
      cache: 'no-store',
      credentials: 'omit',
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      'Hospital API contract unavailable. Run export_frontend_contract.py.',
    )
  }

  const contract =
    await response.json() as HospitalContract

  if (
    contract.version !== 1 ||
    contract.synthetic_only !== true ||
    !Array.isArray(contract.operations) ||
    !contract.schemas
  ) {
    throw new Error(
      'Invalid hospital API contract.',
    )
  }

  return contract
}

export function operationsForRole(
  contract: HospitalContract,
  role: Role,
  groups: string[],
): HospitalOperation[] {

  return contract.operations.filter(
    operation =>

      operation.roles.includes(role) &&

      groups.includes(operation.group) &&

      operation.path.startsWith('/api/v1/') &&

      operation.group !== 'legacy_approval',
  )
}

export function resolveSchema(
  input: Schema,
  schemas: Record<string, Schema>,
  depth = 0,
): Schema {

  if (depth > 20) {
    throw new Error(
      'Unsupported recursive API schema.',
    )
  }

  if (input.$ref) {

    const prefix = '#/components/schemas/'

    if (!input.$ref.startsWith(prefix)) {
      throw new Error(
        'External schema references are unsupported.',
      )
    }

    const name =
      input.$ref.slice(prefix.length)

    const target = schemas[name]

    if (!target) {
      throw new Error(
        `Missing API schema: ${name}`,
      )
    }

    return resolveSchema(
      target,
      schemas,
      depth + 1,
    )
  }

  if (input.allOf?.length) {

    let combined: Schema = {}

    for (const part of input.allOf) {

      const resolved = resolveSchema(
        part,
        schemas,
        depth + 1,
      )

      combined = {
        ...combined,
        ...resolved,

        properties: {
          ...combined.properties,
          ...resolved.properties,
        },

        required: Array.from(
          new Set([
            ...(combined.required ?? []),
            ...(resolved.required ?? []),
          ]),
        ),
      }
    }

    return {
      ...combined,
      ...input,
      allOf: undefined,
      properties: {
        ...combined.properties,
        ...input.properties,
      },
      required: Array.from(
        new Set([
          ...(combined.required ?? []),
          ...(input.required ?? []),
        ]),
      ),
    }
  }

  const alternatives =
    input.anyOf ?? input.oneOf

  if (alternatives?.length) {

    const nonNull = alternatives.filter(
      item => item.type !== 'null',
    )

    if (nonNull.length === 1) {

      const resolved = resolveSchema(
        nonNull[0],
        schemas,
        depth + 1,
      )

      return {
        ...input,
        ...resolved,

        nullable:
          alternatives.some(
            item => item.type === 'null',
          ) ||
          resolved.nullable,

        anyOf: undefined,
        oneOf: undefined,
      }
    }
  }

  return input
}

export function getFields(
  contract: HospitalContract,
  operation: HospitalOperation,
): ContractField[] {

  const fields: ContractField[] =
    operation.parameters.map(parameter => ({
      key: `${parameter.in}:${parameter.name}`,

      name: parameter.name,

      scope: parameter.in,

      required:
        parameter.in === 'path' ||
        Boolean(parameter.required),

      schema: resolveSchema(
        parameter.schema ?? { type: 'string' },
        contract.schemas,
      ),
    }))

  if (!operation.body) {
    return fields
  }

  const body = resolveSchema(
    operation.body,
    contract.schemas,
  )

  if (body.properties) {

    for (const [name, schema] of Object.entries(
      body.properties,
    )) {

      fields.push({
        key: `body:${name}`,

        name,

        scope: 'body',

        required:
          body.required?.includes(name) ?? false,

        schema: resolveSchema(
          schema,
          contract.schemas,
        ),
      })
    }

  } else {

    fields.push({
      key: 'body:$body',
      name: '$body',
      scope: 'body',
      required: true,
      schema: body,
    })
  }

  return fields
}

export function parseField(
  raw: string,
  field: ContractField,
): unknown {

  const value = raw.trim()

  const schema = field.schema

  if (!value) {

    if (field.required) {
      throw new Error(
        `${readable(field.name)} is required.`,
      )
    }

    return undefined
  }

  if (
    value === 'null' &&
    schema.nullable
  ) {
    return null
  }

  let parsed: unknown

  switch (schema.type) {

    case 'integer':
    case 'number': {

      if (
        !/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i
          .test(value)
      ) {
        throw new Error(
          `${field.name} must be numeric.`,
        )
      }

      parsed = Number(value)

      if (
        !Number.isFinite(parsed) ||
        (
          schema.type === 'integer' &&
          !Number.isInteger(parsed)
        )
      ) {
        throw new Error(
          `${field.name} is not a valid number.`,
        )
      }

      break
    }

    case 'boolean':

      if (!['true', 'false'].includes(value)) {
        throw new Error(
          `${field.name} must be true or false.`,
        )
      }

      parsed = value === 'true'

      break

    case 'array':
    case 'object':

      try {
        parsed = JSON.parse(value)
      } catch {
        throw new Error(
          `${field.name} must contain valid JSON.`,
        )
      }

      if (
        schema.type === 'array' &&
        !Array.isArray(parsed)
      ) {
        throw new Error(
          `${field.name} must be a JSON array.`,
        )
      }

      if (
        schema.type === 'object' &&
        !asRecord(parsed)
      ) {
        throw new Error(
          `${field.name} must be a JSON object.`,
        )
      }

      break

    default:

      if (
        schema.anyOf ||
        schema.oneOf ||
        !schema.type
      ) {

        try {
          parsed = JSON.parse(value)
        } catch {
          parsed = value
        }

      } else {
        parsed = value
      }
  }

  if (
    schema.enum &&
    !schema.enum.some(item => item === parsed)
  ) {
    throw new Error(
      `${field.name} contains an unsupported value.`,
    )
  }

  if (
    schema.const !== undefined &&
    schema.const !== parsed
  ) {
    throw new Error(
      `${field.name} does not match its required value.`,
    )
  }

  if (typeof parsed === 'number') {

    if (
      schema.minimum !== undefined &&
      parsed < schema.minimum
    ) {
      throw new Error(
        `${field.name} is below the allowed minimum.`,
      )
    }

    if (
      schema.maximum !== undefined &&
      parsed > schema.maximum
    ) {
      throw new Error(
        `${field.name} exceeds the allowed maximum.`,
      )
    }
  }

  if (typeof parsed === 'string') {

    if (
      schema.minLength !== undefined &&
      parsed.length < schema.minLength
    ) {
      throw new Error(
        `${field.name} is too short.`,
      )
    }

    if (
      schema.maxLength !== undefined &&
      parsed.length > schema.maxLength
    ) {
      throw new Error(
        `${field.name} is too long.`,
      )
    }

    if (schema.format === 'date-time') {

      if (
        !/(Z|[+-]\d{2}:\d{2})$/i.test(parsed) ||
        Number.isNaN(Date.parse(parsed))
      ) {
        throw new Error(
          `${field.name} requires an ISO timestamp with timezone.`,
        )
      }
    }
  }

  return parsed
}

export function prepareRequest(
  contract: HospitalContract,
  operation: HospitalOperation,
  values: Record<string, string>,
): PreparedRequest {

  if (
    !operation.path.startsWith('/api/v1/') ||
    operation.path.includes('..') ||
    operation.group === 'legacy_approval'
  ) {
    throw new Error(
      'Unsupported hospital operation.',
    )
  }

  let path = operation.path

  const query = new URLSearchParams()

  const body: JsonRecord = {}

  let rootBody: unknown = undefined

  for (const field of getFields(
    contract,
    operation,
  )) {

    const value = parseField(
      values[field.key] ?? '',
      field,
    )

    if (value === undefined) {
      continue
    }

    if (field.scope === 'path') {

      const segment = String(value)

      if (
        !segment ||
        segment === '.' ||
        segment === '..' ||
        /[\/\\]/.test(segment)
      ) {
        throw new Error(
          `Invalid path value: ${field.name}`,
        )
      }

      path = path.replace(
        `{${field.name}}`,
        encodeURIComponent(segment),
      )

    } else if (field.scope === 'query') {

      if (Array.isArray(value)) {

        for (const item of value) {
          query.append(
            field.name,
            String(item),
          )
        }

      } else {
        query.append(
          field.name,
          String(value),
        )
      }

    } else if (field.name === '$body') {
      rootBody = value

    } else {
      body[field.name] = value
    }
  }

  if (/[{}]/.test(path)) {
    throw new Error(
      'Required endpoint identifiers are missing.',
    )
  }

  if (query.size) {
    path += `?${query.toString()}`
  }

  const result: PreparedRequest = {
    path,
    method: operation.method,
  }

  if (operation.body) {

    result.body =
      rootBody !== undefined
        ? rootBody
        : body
  }

  return result
}

export function summarizeMedicalInformation(
  value: unknown,
): string {

  const record = asRecord(value)

  if (!record) {
    return 'Not documented / unknown'
  }

  const status =
    typeof record.status === 'string'
      ? readable(record.status)
      : 'Unknown'

  const items =
    Array.isArray(record.items)
      ? record.items.filter(
          item => typeof item === 'string',
        )
      : []

  return items.length
    ? `${status}: ${items.join(', ')}`
    : status
}