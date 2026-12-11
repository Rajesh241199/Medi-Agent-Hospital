import {
  describe,
  expect,
  it,
} from 'vitest'

import {
  normalizeRole,
  parseIdentity,
  canAccess,
  getHomePath,
} from '../auth/roles'

import type {
  Role,
} from '../auth/roles'


describe('Hospital role normalization', () => {

  it('recognizes the administrator role', () => {
    expect(
      normalizeRole('admin'),
    ).toBe('admin')
  })

  it('recognizes the doctor role', () => {
    expect(
      normalizeRole('doctor'),
    ).toBe('doctor')
  })

  it('recognizes the clinical assistant role', () => {
    expect(
      normalizeRole('clinical_assistant'),
    ).toBe('clinical_assistant')
  })

  it('normalizes receptionist aliases', () => {
    expect(
      normalizeRole('reception'),
    ).toBe('receptionist')

    expect(
      normalizeRole('receptionist'),
    ).toBe('receptionist')
  })

  it('recognizes an explicit kiosk role', () => {
    expect(
      normalizeRole('kiosk'),
    ).toBe('kiosk')
  })

  it('rejects unsupported roles', () => {
    expect(
      normalizeRole('superuser'),
    ).toBeNull()

    expect(
      normalizeRole('unknown'),
    ).toBeNull()

    expect(
      normalizeRole(null),
    ).toBeNull()
  })

})


describe('Backend identity validation', () => {

  it('uses the backend-verified doctor identity', () => {

    expect(
      parseIdentity({
        role: 'doctor',
        username: 'doctor01',
      }),
    ).toEqual({
      role: 'doctor',
      displayName: 'doctor01',
    })

  })

  it('recognizes a kiosk principal without a staff role', () => {

    expect(
      parseIdentity({
        principal_type: 'kiosk',
        kiosk_code: 'KIOSK-01',
      }),
    ).toEqual({
      role: 'kiosk',
      displayName: 'KIOSK-01',
    })

  })

  it('rejects conflicting kiosk and staff identities', () => {

    expect(
      parseIdentity({
        principal_type: 'kiosk',
        role: 'admin',
      }),
    ).toBeNull()

  })

  it('rejects an identity without an authorized role', () => {

    expect(
      parseIdentity({
        username: 'unknown',
      }),
    ).toBeNull()

  })

  it('rejects malformed identity payloads', () => {

    expect(
      parseIdentity(null),
    ).toBeNull()

    expect(
      parseIdentity('doctor'),
    ).toBeNull()

    expect(
      parseIdentity([]),
    ).toBeNull()

  })

})


describe('Frontend workspace access control', () => {

  it('allows access to the assigned workspace', () => {

    const roles: Role[] = [
      'admin',
      'doctor',
      'clinical_assistant',
      'receptionist',
      'kiosk',
    ]

    for (const role of roles) {

      expect(
        canAccess(role, role),
      ).toBe(true)

    }

  })

  it('prevents doctors from entering management', () => {

    expect(
      canAccess('doctor', 'admin'),
    ).toBe(false)

  })

  it('prevents kiosks from entering staff workspaces', () => {

    const staffRoles: Role[] = [
      'admin',
      'doctor',
      'clinical_assistant',
      'receptionist',
    ]

    for (const role of staffRoles) {

      expect(
        canAccess('kiosk', role),
      ).toBe(false)

    }

  })

  it('prevents reception access to clinical authorization', () => {

    expect(
      canAccess(
        'receptionist',
        'clinical_assistant',
      ),
    ).toBe(false)

  })

  it('maps every role to its authorized home route', () => {

    expect(
      getHomePath('admin'),
    ).toBe('/management')

    expect(
      getHomePath('doctor'),
    ).toBe('/doctor')

    expect(
      getHomePath('clinical_assistant'),
    ).toBe('/clinical')

    expect(
      getHomePath('receptionist'),
    ).toBe('/reception')

    expect(
      getHomePath('kiosk'),
    ).toBe('/kiosk')

  })

})