import {
  describe,
  expect,
  it,
} from 'vitest'

import {
  getFields,
  operationsForRole,
  parseField,
  prepareRequest,
  recordList,
  resolveSchema,
  summarizeMedicalInformation,
} from '../api/hospitalContract'

import type {
  ContractField,
  HospitalContract,
  HospitalOperation,
} from '../api/hospitalContract'


// Fictional test operation.
// These paths are test fixtures, not actual backend endpoints.

const operation: HospitalOperation = {

  id: 'synthetic-proposal-test',

  method: 'POST',

  path: '/api/v1/scheduling/test/{case_id}',

  title: 'Synthetic doctor proposal decision',

  group: 'proposal',

  roles: ['doctor'],

  parameters: [
    {
      name: 'case_id',
      in: 'path',
      required: true,
      schema: {
        type: 'integer',
      },
    },
  ],

  body: {
    $ref: '#/components/schemas/TestDecision',
  },
}


const contract: HospitalContract = {

  version: 1,

  synthetic_only: true,

  operations: [operation],

  schemas: {

    TestDecision: {

      type: 'object',

      required: [
        'decision',
        'human_reviewed',
      ],

      properties: {

        decision: {
          type: 'string',
          enum: [
            'approved',
            'rejected',
          ],
        },

        notes: {
          type: 'string',
          maxLength: 500,
        },

        human_reviewed: {
          type: 'boolean',
        },
      },
    },
  },
}


describe('Hospital contract handling', () => {

  it('resolves local schema references', () => {

    const schema = resolveSchema(
      {
        $ref: '#/components/schemas/TestDecision',
      },
      contract.schemas,
    )

    expect(schema.type).toBe('object')

    expect(
      schema.required,
    ).toContain('decision')
  })


  it('rejects external schema references', () => {

    expect(() => resolveSchema(
      {
        $ref: 'https://example.com/schema.json',
      },
      contract.schemas,
    )).toThrow()
  })


  it('preserves nullable schema fields', () => {

    const result = resolveSchema(
      {
        anyOf: [
          { type: 'integer' },
          { type: 'null' },
        ],
      },
      {},
    )

    expect(result.type).toBe('integer')

    expect(result.nullable).toBe(true)
  })


  it('extracts required path and body fields', () => {

    const fields = getFields(
      contract,
      operation,
    )

    expect(fields).toHaveLength(4)

    expect(fields).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          key: 'path:case_id',
          required: true,
        }),

        expect.objectContaining({
          key: 'body:decision',
          required: true,
        }),
      ]),
    )
  })


  it('builds an authorized operation request', () => {

    const result = prepareRequest(
      contract,
      operation,
      {
        'path:case_id': '42',

        'body:decision': 'approved',

        'body:human_reviewed': 'true',

        'body:notes': 'Fictional test',
      },
    )

    expect(result).toEqual({

      path: '/api/v1/scheduling/test/42',

      method: 'POST',

      body: {
        decision: 'approved',
        human_reviewed: true,
        notes: 'Fictional test',
      },
    })
  })


  it('rejects missing required identifiers', () => {

    expect(() => prepareRequest(
      contract,
      operation,
      {
        'body:decision': 'approved',
        'body:human_reviewed': 'true',
      },
    )).toThrow()
  })


  it('rejects unsupported decision values', () => {

    expect(() => prepareRequest(
      contract,
      operation,
      {
        'path:case_id': '42',

        'body:decision': 'auto_approved',

        'body:human_reviewed': 'true',
      },
    )).toThrow()
  })


  it('does not automatically provide human authorization', () => {

    expect(() => prepareRequest(
      contract,
      operation,
      {
        'path:case_id': '42',

        'body:decision': 'approved',
      },
    )).toThrow()
  })


  it('omits optional empty fields', () => {

    const result = prepareRequest(
      contract,
      operation,
      {
        'path:case_id': '42',

        'body:decision': 'rejected',

        'body:human_reviewed': 'true',

        'body:notes': '',
      },
    )

    expect(result.body).not.toHaveProperty(
      'notes',
    )
  })


  it('preserves null rather than converting it to zero', () => {

    const field: ContractField = {
      key: 'body:department_id',

      name: 'department_id',

      scope: 'body',

      required: true,

      schema: {
        type: 'integer',
        nullable: true,
      },
    }

    expect(
      parseField('null', field),
    ).toBeNull()
  })

})


describe('Role-specific workflow exposure', () => {

  it('exposes proposal operations to the mapped doctor role', () => {

    expect(
      operationsForRole(
        contract,
        'doctor',
        ['proposal'],
      ),
    ).toHaveLength(1)
  })


  it('does not expose doctor decisions to reception', () => {

    expect(
      operationsForRole(
        contract,
        'receptionist',
        ['proposal'],
      ),
    ).toHaveLength(0)
  })


  it('does not expose staff operations to kiosks', () => {

    expect(
      operationsForRole(
        contract,
        'kiosk',
        ['proposal'],
      ),
    ).toHaveLength(0)
  })


  it('rejects a legacy approval operation', () => {

    expect(() => prepareRequest(
      contract,
      {
        ...operation,

        group: 'legacy_approval',
      },
      {},
    )).toThrow()
  })

})


describe('Calendar and patient information', () => {

  const dateField: ContractField = {

    key: 'body:starts_at',

    name: 'starts_at',

    scope: 'body',

    required: true,

    schema: {
      type: 'string',

      format: 'date-time',
    },
  }


  it('accepts an appointment timestamp with timezone', () => {

    const value =
      '2026-12-07T10:30:00+05:30'

    expect(
      parseField(value, dateField),
    ).toBe(value)
  })


  it('rejects a timestamp without timezone', () => {

    expect(() => parseField(
      '2026-12-07T10:30:00',
      dateField,
    )).toThrow()
  })


  it('preserves unknown allergy status', () => {

    expect(
      summarizeMedicalInformation({
        status: 'unknown',
        items: [],
      }),
    ).toBe('Unknown')
  })


  it('preserves documented medication information', () => {

    expect(
      summarizeMedicalInformation({
        status: 'present',
        items: ['Metformin'],
      }),
    ).toBe('Present: Metformin')
  })


  it('does not convert missing information into no known history', () => {

    expect(
      summarizeMedicalInformation(null),
    ).toBe('Not documented / unknown')
  })


  it('extracts backend notification rows', () => {

    expect(
      recordList(
        {
          notifications: [
            {
              id: 1,
              type: 'urgent_handoff',
            },
          ],
        },
        ['notifications'],
      ),
    ).toEqual([
      {
        id: 1,
        type: 'urgent_handoff',
      },
    ])
  })

})