import {
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  cleanItems,
  confirmationPayload,
  createIntakeApi,
  emptyDraft,
  suggestionToDraft,
  validDraft,
  validateActiveResponse,
  validateSession,
} from '../api/intake'

import type {
  IntakeDraft,
  IntakeSession,
} from '../api/intake'

import type {
  AuthorizedOptions,
} from '../auth/AuthProvider'


function validExample(): IntakeDraft {

  return {
    complaint: 'Knee pain',

    symptomDuration: '5 days',

    medicalHistory: {
      status: 'present',
      text: 'Diabetes',
    },

    medications: {
      status: 'present',
      text: 'Metformin',
    },

    allergies: {
      status: 'unknown',
      text: '',
    },
  }
}


function testSession(): IntakeSession {

  return {
    session_code: 'INT-SYNTHETIC-TEST',

    intake_token: 'fictional-intake-token',

    patient_code: 'PAT-SYNTHETIC-TEST',

    visit_code: 'VIS-SYNTHETIC-TEST',

    version: 0,

    status: 'in_progress',
  }
}


describe('Patient intake information validation', () => {

  it('creates an empty intake draft', () => {

    const draft = emptyDraft()

    expect(draft.complaint).toBe('')

    expect(draft.allergies.status).toBe('')
  })


  it('rejects incomplete intake information', () => {

    expect(
      validDraft(emptyDraft()),
    ).toBe(false)
  })


  it('accepts reviewed medical information', () => {

    expect(
      validDraft(validExample()),
    ).toBe(true)
  })


  it('rejects present medical information without items', () => {

    const draft = validExample()

    draft.medicalHistory = {
      status: 'present',
      text: '   ',
    }

    expect(
      validDraft(draft),
    ).toBe(false)
  })


  it('preserves known medication names', () => {

    const draft = suggestionToDraft({
      medications: ['Metformin'],
    })

    expect(draft.medications).toEqual({
      status: 'present',
      text: 'Metformin',
    })
  })


  it('does not convert null allergies to no known allergies', () => {

    const draft = suggestionToDraft({
      allergies: null,
    })

    expect(draft.allergies.status).toBe('')
  })


  it('does not infer a negative medical declaration from an empty list', () => {

    const draft = suggestionToDraft({
      medical_history: [],
    })

    expect(draft.medicalHistory.status).toBe('')
  })


  it('cleans and deduplicates list items', () => {

    expect(
      cleanItems(
        ' Diabetes \n Metformin \n Diabetes ; ',
      ),
    ).toEqual([
      'Diabetes',
      'Metformin',
    ])
  })


  it('preserves explicitly unknown allergies', () => {

    const result = confirmationPayload(
      2,
      validExample(),
    )

    expect(result.allergies).toEqual({
      status: 'unknown',
      items: [],
    })
  })


  it('does not transmit stale items for unknown medical status', () => {

    const draft = validExample()

    draft.allergies = {
      status: 'unknown',
      text: 'Previous unused value',
    }

    expect(
      confirmationPayload(2, draft).allergies,
    ).toEqual({
      status: 'unknown',
      items: [],
    })
  })


  it('includes the current intake version', () => {

    expect(
      confirmationPayload(
        4,
        validExample(),
      ).version,
    ).toBe(4)
  })


  it('rejects an invalid intake version', () => {

    expect(
      () => confirmationPayload(
        -1,
        validExample(),
      ),
    ).toThrow()
  })

})


describe('Intake session validation', () => {

  it('accepts a valid new intake session', () => {

    expect(
      validateSession(testSession()),
    ).toEqual(testSession())
  })


  it('rejects a session without an intake token', () => {

    expect(
      () => validateSession({
        ...testSession(),
        intake_token: '',
      }),
    ).toThrow()
  })


  it('rejects an unexpected initial version', () => {

    expect(
      () => validateSession({
        ...testSession(),
        version: 5,
      }),
    ).toThrow()
  })


  it('accepts an active intake version', () => {

    expect(
      validateActiveResponse({
        status: 'in_progress',
        version: 2,
      }),
    ).toBe(2)
  })


  it('rejects a closed session as an active session', () => {

    expect(
      () => validateActiveResponse({
        status: 'awaiting_review',
        version: 2,
      }),
    ).toThrow()
  })

})


describe('Patient intake API requests', () => {

  function mockAuthorized(response: unknown) {

    const spy = vi.fn(
      async (
        _path: string,
        _options?: AuthorizedOptions,
      ) => response,
    )

    const authorized = async <T,>(
      path: string,
      options?: AuthorizedOptions,
    ): Promise<T> => {

      return await spy(
        path,
        options,
      ) as T
    }

    return {
      spy,
      api: createIntakeApi(authorized),
    }
  }


  it('starts a synthetic patient registration', async () => {

    const { spy, api } =
      mockAuthorized(testSession())

    await api.start({
      mode: 'new',

      synthetic: true,

      date_of_birth: '1990-01-01',

      language: 'en',
    })

    expect(spy).toHaveBeenCalledWith(
      '/api/v1/intake/start',
      {
        method: 'POST',

        body: {
          mode: 'new',
          synthetic: true,
          date_of_birth: '1990-01-01',
          language: 'en',
        },
      },
    )
  })


  it('includes intake token and version in messages', async () => {

    const { spy, api } =
      mockAuthorized({
        version: 2,
      })

    const session = {
      ...testSession(),
      version: 1,
    }

    await api.message(
      session,
      'Knee pain for five days',
    )

    expect(spy).toHaveBeenCalledWith(
      '/api/v1/intake/INT-SYNTHETIC-TEST/message',

      expect.objectContaining({

        method: 'POST',

        intakeToken: session.intake_token,

        body: {
          version: 1,
          message: 'Knee pain for five days',
        },
      }),
    )
  })


  it('includes the intake token in staff-help requests', async () => {

    const { spy, api } =
      mockAuthorized({
        status: 'urgent_handoff',
      })

    await api.staffHelp(testSession())

    expect(spy).toHaveBeenCalledWith(

      '/api/v1/intake/INT-SYNTHETIC-TEST/staff-help',

      expect.objectContaining({

        method: 'POST',

        intakeToken: 'fictional-intake-token',
      }),
    )
  })


  it('submits only explicitly reviewed medical information', async () => {

    const { spy, api } =
      mockAuthorized({
        status: 'awaiting_review',
        patient_confirmed: true,
      })

    await api.confirm(
      {
        ...testSession(),
        version: 3,
      },
      validExample(),
    )

    expect(spy).toHaveBeenCalledWith(

      '/api/v1/intake/INT-SYNTHETIC-TEST/confirm',

      expect.objectContaining({

        method: 'POST',

        intakeToken: 'fictional-intake-token',

        body: expect.objectContaining({

          version: 3,

          confirmed: true,

          allergies: {
            status: 'unknown',
            items: [],
          },
        }),
      }),
    )
  })

})