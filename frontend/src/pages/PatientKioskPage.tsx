import { KioskDemoAssistant } from '../components/KioskDemoAssistant'
import {
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

import type {
  FormEvent,
} from 'react'

import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  BellRing,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Hospital,
  LoaderCircle,
  MessagesSquare,
  RefreshCw,
  Send,
  ShieldCheck,
  UserRound,
  UserRoundPlus,
} from 'lucide-react'

import {
  useAuth,
} from '../auth/AuthProvider'

import {
  ApiError,
} from '../api/client'

import {
  createIntakeApi,
  emptyDraft,
  suggestionToDraft,
  validDraft,
  validateActiveResponse,
} from '../api/intake'

import type {
  IntakeDraft,
  IntakeSession,
  IntakeResponse,
  MedicalDraft,
  PatientMode,
  PatientRegistration,
} from '../api/intake'

import './PatientKioskPage.css'


type Screen =
  | 'registration'
  | 'conversation'
  | 'review'
  | 'submitted'
  | 'handoff'


interface ChatMessage {
  id: number
  role: 'assistant' | 'patient'
  text: string
}


interface Receipt {
  visitCode: string
  patientCode: string
}


const INITIAL_QUESTION =
  'Welcome. Please describe the symptoms or medical concern that brought you to the hospital today.'


const STEPS = [
  'Registration',
  'Conversation',
  'Review',
  'Submitted',
]


function currentDate(): string {

  const date = new Date()

  const year = date.getFullYear()

  const month = String(
    date.getMonth() + 1,
  ).padStart(2, '0')

  const day = String(
    date.getDate(),
  ).padStart(2, '0')

  return `${year}-${month}-${day}`
}


function StepIndicator({
  screen,
}: {
  screen: Screen
}) {

  const index =
    screen === 'registration'
      ? 0
      : screen === 'conversation'
        ? 1
        : screen === 'review'
          ? 2
          : 3

  return (
    <div
      className="kiosk-steps"
      aria-label="Patient intake progress"
    >
      {STEPS.map((step, i) => (

        <div
          key={step}
          className={
            `kiosk-step ${
              i === index
                ? 'step-current'
                : i < index
                  ? 'step-complete'
                  : ''
            }`
          }
          aria-current={
            i === index ? 'step' : undefined
          }
        >

          <div className="step-number">

            {i < index
              ? <CheckCircle2 size={20} />
              : i + 1}

          </div>

          <span>{step}</span>

        </div>

      ))}
    </div>
  )
}


function MedicalField({
  title,
  value,
  disabled,
  onChange,
}: {
  title: string
  value: MedicalDraft
  disabled: boolean
  onChange: (value: MedicalDraft) => void
}) {

  return (
    <fieldset
      className="medical-field"
      disabled={disabled}
    >

      <legend>{title}</legend>

      <label>
        Select information status
      </label>

      <select
        value={value.status}
        aria-label={`${title} status`}
        onChange={event => {

          const next =
            event.target.value as MedicalDraft['status']

          onChange({
            status: next,
            text:
              next === 'present'
                ? value.text
                : '',
          })
        }}
      >

        <option value="">
          Select an answer
        </option>

        <option value="present">
          Known information — specify below
        </option>

        <option value="unknown">
          Unknown / not sure
        </option>

      </select>

      {value.status === 'present' && (

        <textarea
          value={value.text}
          rows={3}
          maxLength={1000}
          aria-label={`${title} details`}
          placeholder="Enter one item per line"
          onChange={
            event => onChange({
              ...value,
              text: event.target.value,
            })
          }
        />

      )}

      <small>
        For an explicit "none known" declaration,
        ask clinical staff to record it.
      </small>

    </fieldset>
  )
}


export default function PatientKioskPage() {

  const {
    authorized,
    identity,
    logout,
  } = useAuth()

  const intakeApi = useMemo(
    () => createIntakeApi(authorized),
    [authorized],
  )

  const [screen, setScreen] =
    useState<Screen>('registration')

  const [mode, setMode] =
    useState<PatientMode>('new')

  const [dateOfBirth, setDateOfBirth] =
    useState('')

  const [patientCode, setPatientCode] =
    useState('')

  const [syntheticConfirmed, setSyntheticConfirmed] =
    useState(false)

  const [session, setSession] =
    useState<IntakeSession | null>(null)

  const [messages, setMessages] =
    useState<ChatMessage[]>([])

  const [message, setMessage] =
    useState('')

  const [draft, setDraft] =
    useState<IntakeDraft>(emptyDraft)

  const [reviewConfirmed, setReviewConfirmed] =
    useState(false)

  const [receipt, setReceipt] =
    useState<Receipt | null>(null)

  const [busy, setBusy] =
    useState(false)

  const [busyLabel, setBusyLabel] =
    useState('')

  const [error, setError] =
    useState<string | null>(null)

  const [uncertain, setUncertain] =
    useState(false)

  const [notificationCreated, setNotificationCreated] =
    useState(false)

  const busyRef = useRef(false)

  const messageSequence = useRef(0)

  const chatEnd = useRef<HTMLDivElement>(null)

  const mounted = useRef(true)


  useEffect(() => {

    mounted.current = true

    return () => {
      mounted.current = false
    }

  }, [])


  useEffect(() => {

    chatEnd.current?.scrollIntoView({
      block: 'nearest',
    })

  }, [messages, busy])


  function appendMessage(
    role: ChatMessage['role'],
    text: string,
  ) {

    if (!mounted.current) {
      return
    }

    messageSequence.current += 1

    const id = messageSequence.current

    setMessages(previous => [
      ...previous,
      {
        id,
        role,
        text,
      },
    ])
  }


  function clearPatientInformation() {

    setSession(null)

    setMessages([])

    setMessage('')

    setDraft(emptyDraft())

    setDateOfBirth('')

    setPatientCode('')

    setReviewConfirmed(false)

    setSyntheticConfirmed(false)

    messageSequence.current = 0
  }


  function closeIntake(
    active: IntakeSession,
    status: 'awaiting_review' | 'urgent_handoff',
    notified = false,
  ) {

    const nextReceipt: Receipt = {
      visitCode: active.visit_code,
      patientCode: active.patient_code,
    }

    clearPatientInformation()

    setReceipt(nextReceipt)

    setNotificationCreated(notified)

    setUncertain(false)

    setError(null)

    setScreen(
      status === 'urgent_handoff'
        ? 'handoff'
        : 'submitted',
    )
  }


  function resetAfterCompletion() {

    if (
      screen !== 'submitted' &&
      screen !== 'handoff'
    ) {
      return
    }

    clearPatientInformation()

    setReceipt(null)

    setNotificationCreated(false)

    setMode('new')

    setError(null)

    setUncertain(false)

    setScreen('registration')
  }


  async function execute(
    label: string,
    operation: () => Promise<void>,
    mutation = true,
  ) {

    if (busyRef.current) {
      return
    }

    busyRef.current = true

    setBusy(true)

    setBusyLabel(label)

    setError(null)

    try {

      await operation()

    } catch (err) {

      if (!mounted.current) {
        return
      }

      const description =
        err instanceof Error
          ? err.message
          : 'Unable to complete the operation.'

      setError(description)

      if (mutation) {

        const definitelyRejected =
          err instanceof ApiError &&
          [400, 401, 403, 404, 422, 429]
            .includes(err.status)

        if (!definitelyRejected) {
          setUncertain(true)
        }
      }

    } finally {

      busyRef.current = false

      if (mounted.current) {

        setBusy(false)

        setBusyLabel('')
      }
    }
  }


  async function registerPatient(
    event: FormEvent<HTMLFormElement>,
  ) {

    event.preventDefault()

    if (
      busy ||
      uncertain ||
      !dateOfBirth ||
      !syntheticConfirmed
    ) {
      return
    }

    if (dateOfBirth > currentDate()) {

      setError(
        'Date of birth cannot be in the future.',
      )

      return
    }

    if (
      mode === 'returning' &&
      !patientCode.trim()
    ) {

      setError(
        'Please enter your existing patient code.',
      )

      return
    }

    await execute(
      'Registering fictional patient...',

      async () => {

        const payload: PatientRegistration = {
          mode,
          synthetic: true,
          date_of_birth: dateOfBirth,
          language: 'en',
        }

        if (mode === 'returning') {

          payload.patient_code =
            patientCode.trim().toUpperCase()
        }

        const result =
          await intakeApi.start(payload)

        if (!mounted.current) {
          return
        }

        setSession(result)

        setDraft(emptyDraft())

        setPatientCode('')

        setDateOfBirth('')

        setMessages([])

        appendMessage(
          'assistant',
          INITIAL_QUESTION,
        )

        setScreen('conversation')
      },
    )
  }


  function processResponse(
    active: IntakeSession,
    response: IntakeResponse,
  ) {

    if (
      response.visit_code &&
      response.visit_code !== active.visit_code
    ) {
      throw new Error(
        'The returned visit does not match this intake.',
      )
    }

    if (response.status === 'urgent_handoff') {

      closeIntake(
        active,
        'urgent_handoff',

        typeof response.staff_notification_records ===
          'number' &&

        response.staff_notification_records > 0,
      )

      return
    }

    if (response.status === 'awaiting_review') {

      if (response.patient_confirmed !== true) {
        throw new Error(
          'Patient confirmation could not be verified.',
        )
      }

      closeIntake(
        active,
        'awaiting_review',
      )

      return
    }

    const version =
      validateActiveResponse(response)

    if (version < active.version) {
      throw new Error(
        'A stale intake response was returned.',
      )
    }

    setSession({
      ...active,
      version,
    })

    if (response.suggested !== undefined) {

      setDraft(
        suggestionToDraft(response.suggested),
      )
    }

    setReviewConfirmed(false)

    appendMessage(
      'assistant',

      response.next_question?.trim() ||

      'Please continue describing your medical concern, or review the collected information with clinical staff.',
    )
  }


  async function sendMessage(
    event: FormEvent<HTMLFormElement>,
  ) {

    event.preventDefault()

    if (
      !session ||
      !message.trim() ||
      busy ||
      uncertain
    ) {
      return
    }

    const active = session

    const submittedMessage = message.trim()

    await execute(
      'Processing your response...',

      async () => {

        const response =
          await intakeApi.message(
            active,
            submittedMessage,
          )

        if (!mounted.current) {
          return
        }

        appendMessage(
          'patient',
          submittedMessage,
        )

        setMessage('')

        processResponse(
          active,
          response,
        )
      },
    )
  }


  async function recoverIntake() {

    if (!session) {

      setError(
        'No recoverable intake token is available. Please ask hospital staff to check the kiosk before starting again.',
      )

      return
    }

    const active = session

    await execute(
      'Checking current intake...',

      async () => {

        const result =
          await intakeApi.get(active)

        if (!mounted.current) {
          return
        }

        processResponse(
          active,
          result,
        )

        setUncertain(false)
      },

      false,
    )
  }


  async function confirmIntake(
    event: FormEvent<HTMLFormElement>,
  ) {

    event.preventDefault()

    if (
      !session ||
      !validDraft(draft) ||
      !reviewConfirmed ||
      busy ||
      uncertain
    ) {
      return
    }

    const active = session

    await execute(
      'Submitting your information...',

      async () => {

        const result =
          await intakeApi.confirm(
            active,
            draft,
          )

        if (!mounted.current) {
          return
        }

        if (
          result.status !== 'awaiting_review' ||
          result.patient_confirmed !== true
        ) {
          throw new Error(
            'The backend did not confirm successful submission.',
          )
        }

        processResponse(
          active,
          result,
        )
      },
    )
  }


  async function requestStaffHelp() {

    if (!session || busy) {
      return
    }

    const active = session

    await execute(
      'Requesting clinical staff assistance...',

      async () => {

        const result =
          await intakeApi.staffHelp(active)

        if (!mounted.current) {
          return
        }

        if (result.status !== 'urgent_handoff') {
          throw new Error(
            'The staff-assistance handoff could not be confirmed.',
          )
        }

        processResponse(
          active,
          result,
        )
      },
    )
  }


  function updateDraft(
    value: Partial<IntakeDraft>,
  ) {

    setReviewConfirmed(false)

    setDraft(previous => ({
      ...previous,
      ...value,
    }))
  }


  const activeScreen =
    screen === 'conversation' ||
    screen === 'review'


  return (
    <div className="kiosk-page">

      <section className="kiosk-heading">

        <div className="kiosk-heading-icon">
          <Hospital size={30} />
        </div>

        <div>

          <span className="eyebrow">
            PATIENT SELF-SERVICE
          </span>

          <h2>Welcome to the hospital</h2>

          <p>
            Complete your registration and share
            information with our clinical staff.
          </p>

        </div>

        <div className="kiosk-terminal">

          <ShieldCheck size={20} />

          <span>
            {identity?.displayName ?? 'Authorized kiosk'}
          </span>

        </div>

      </section>


      {screen !== 'handoff' && (
        <StepIndicator screen={screen} />
      )}


      {screen !== 'submitted' &&
        screen !== 'handoff' && (

        <section className="kiosk-help-banner">

          <BellRing size={26} />

          <div>

            <strong>
              Need immediate medical assistance?
            </strong>

            <p>
              Contact nearby hospital staff immediately.
              Do not wait for the chatbot or appointment
              process if you need urgent help.
            </p>

          </div>

          {activeScreen && session && (

            <button
              type="button"
              className="kiosk-danger-button"
              disabled={busy}
              onClick={() => void requestStaffHelp()}
            >

              <BellRing size={18} />

              Request staff help

            </button>

          )}

        </section>

      )}


      {error && (

        <div
          className="alert alert-error"
          role="alert"
        >

          <AlertCircle size={22} />

          <span>{error}</span>

        </div>

      )}


      {uncertain && (

        <section className="panel kiosk-recovery">

          <h3>Intake requires verification</h3>

          <p>
            The previous request may have been processed.
            Do not create a duplicate registration or
            repeatedly submit the same information.
          </p>

          {session && (

            <button
              type="button"
              className="secondary-button"
              disabled={busy}
              onClick={() => void recoverIntake()}
            >

              <RefreshCw size={18} />

              Check current intake

            </button>

          )}

          <p>
            If recovery is unsuccessful, ask hospital
            staff to verify this visit.
          </p>

        </section>

      )}


      {screen === 'registration' && (

        <section className="panel kiosk-registration">

          <div className="kiosk-section-title">

            <h3>Patient registration</h3>

            <p>
              Select how you would like to register.
            </p>

          </div>


          <div className="patient-mode-grid">

            <button
              type="button"

              className={
                `patient-mode ${
                  mode === 'new'
                    ? 'patient-mode-active'
                    : ''
                }`
              }

              aria-pressed={mode === 'new'}

              disabled={busy || uncertain}

              onClick={() => {

                setMode('new')

                setPatientCode('')

                setError(null)
              }}
            >

              <UserRoundPlus size={30} />

              <strong>New patient</strong>

              <span>
                First visit to this hospital
              </span>

            </button>


            <button
              type="button"

              className={
                `patient-mode ${
                  mode === 'returning'
                    ? 'patient-mode-active'
                    : ''
                }`
              }

              aria-pressed={mode === 'returning'}

              disabled={busy || uncertain}

              onClick={() => {

                setMode('returning')

                setError(null)
              }}
            >

              <UserRound size={30} />

              <strong>Returning patient</strong>

              <span>
                Already registered with the hospital
              </span>

            </button>

          </div>


          <form
            className="kiosk-form"
            onSubmit={registerPatient}
          >

            {mode === 'returning' && (

              <div className="form-group">

                <label htmlFor="patient-code">
                  Patient registration code
                </label>

                <input
                  id="patient-code"
                  value={patientCode}
                  autoComplete="off"
                  spellCheck={false}
                  maxLength={100}
                  placeholder="Enter patient code"
                  required
                  disabled={busy || uncertain}
                  onChange={
                    event =>
                      setPatientCode(event.target.value)
                  }
                />

              </div>

            )}


            <div className="form-group">

              <label htmlFor="patient-dob">
                Date of birth
              </label>

              <input
                id="patient-dob"
                type="date"
                value={dateOfBirth}
                max={currentDate()}
                required
                disabled={busy || uncertain}
                onChange={
                  event =>
                    setDateOfBirth(event.target.value)
                }
              />

            </div>


            <div className="form-group">

              <label htmlFor="intake-language">
                Conversation language
              </label>

              <select
                id="intake-language"
                defaultValue="en"
                disabled={busy || uncertain}
              >

                <option value="en">
                  English
                </option>

              </select>

              <small className="muted">
                Tamil and Hindi support will be added
                after multilingual testing.
              </small>

            </div>


            <label className="kiosk-checkbox">

              <input
                type="checkbox"
                checked={syntheticConfirmed}
                required
                disabled={busy || uncertain}
                onChange={
                  event =>
                    setSyntheticConfirmed(
                      event.target.checked,
                    )
                }
              />

              <span>
                I confirm that this registration uses
                fictional demonstration information only.
              </span>

            </label>


            <button
              type="submit"
              className="primary-button kiosk-continue"
              disabled={
                busy ||
                uncertain ||
                !syntheticConfirmed ||
                !dateOfBirth ||
                (
                  mode === 'returning' &&
                  !patientCode.trim()
                )
              }
            >

              Begin patient intake

              <ArrowRight size={20} />

            </button>

          </form>

        </section>

      )}


      {screen === 'conversation' && session && (

        <section className="panel kiosk-chat">

          <header className="kiosk-chat-header">

            <div className="kiosk-agent-icon">
              <Bot size={25} />
            </div>

            <div>

              <h3>Patient Intake Assistant</h3>

              <p>
                AI-assisted information collection
              </p>

            </div>

            <span className="kiosk-visit-label">
              {session.visit_code}
            </span>

          </header>


          <div
            className="kiosk-messages"
            aria-live="polite"
          >

            {messages.map(item => (

              <div
                className={`kiosk-message ${item.role}`}
                key={item.id}
              >

                <div className="message-avatar">

                  {item.role === 'assistant'
                    ? <Bot size={18} />
                    : <UserRound size={18} />}

                </div>

                <div className="message-bubble">

                  <strong>
                    {item.role === 'assistant'
                      ? 'MediAgent AI'
                      : 'You'}
                  </strong>

                  <p>{item.text}</p>

                </div>

              </div>

            ))}


            {busy && (

              <div
                className="kiosk-processing"
                role="status"
              >

                <LoaderCircle
                  className="kiosk-spinner"
                  size={20}
                />

                {busyLabel}

              </div>

            )}

            <div ref={chatEnd} />

          </div>


          <KioskDemoAssistant
            key={session.session_code}
            session={session}
            disabled={busy || uncertain}
            onTranscript={text => setMessage(previous => previous ? (previous + ' ' + text).slice(0, 1000) : text)}
          />

          <form
            className="kiosk-composer"
            onSubmit={sendMessage}
          >

            <textarea
              rows={3}
              value={message}
              maxLength={1000}
              placeholder="Describe your symptoms or answer the question..."
              aria-label="Patient response"
              disabled={busy || uncertain}
              onChange={
                event =>
                  setMessage(event.target.value)
              }
            />

            <div className="composer-actions">

              <small>
                {message.length}/1000
              </small>

              <button
                type="submit"
                className="primary-button"
                disabled={
                  busy ||
                  uncertain ||
                  !message.trim()
                }
              >

                Send response

                <Send size={18} />

              </button>

            </div>

          </form>


          <div className="kiosk-chat-footer">

            <p>
              This assistant collects information only.
              Clinical staff will determine medical priority.
            </p>

            <button
              type="button"
              className="secondary-button"
              disabled={
                busy ||
                uncertain ||
                session.version === 0
              }
              onClick={() => {

                setReviewConfirmed(false)

                setScreen('review')
              }}
            >

              <ClipboardCheck size={18} />

              Review collected information

            </button>

          </div>

        </section>

      )}


      {screen === 'review' && session && (

        <form
          className="panel kiosk-review"
          onSubmit={confirmIntake}
        >

          <div className="kiosk-section-title">

            <h3>Review your information</h3>

            <p>
              AI-extracted information may be inaccurate.
              Review and correct every field before submission.
            </p>

          </div>


          <div className="form-group">

            <label htmlFor="complaint">
              Main medical concern
            </label>

            <textarea
              id="complaint"
              rows={3}
              value={draft.complaint}
              maxLength={500}
              required
              disabled={busy || uncertain}
              onChange={
                event => updateDraft({
                  complaint: event.target.value,
                })
              }
            />

          </div>


          <div className="form-group">

            <label htmlFor="duration">
              Symptom duration
            </label>

            <input
              id="duration"
              value={draft.symptomDuration}
              maxLength={100}
              required
              disabled={busy || uncertain}
              placeholder="Example: 5 days"
              onChange={
                event => updateDraft({
                  symptomDuration: event.target.value,
                })
              }
            />

          </div>


          <MedicalField
            title="Past medical history"
            value={draft.medicalHistory}
            disabled={busy || uncertain}
            onChange={
              value => updateDraft({
                medicalHistory: value,
              })
            }
          />


          <MedicalField
            title="Current medications"
            value={draft.medications}
            disabled={busy || uncertain}
            onChange={
              value => updateDraft({
                medications: value,
              })
            }
          />


          <MedicalField
            title="Known allergies"
            value={draft.allergies}
            disabled={busy || uncertain}
            onChange={
              value => updateDraft({
                allergies: value,
              })
            }
          />


          <label className="kiosk-checkbox">

            <input
              type="checkbox"
              required
              checked={reviewConfirmed}
              disabled={busy || uncertain}
              onChange={
                event => setReviewConfirmed(
                  event.target.checked,
                )
              }
            />

            <span>
              I have reviewed the information above
              and confirm that it accurately represents
              the fictional patient's reported information.
            </span>

          </label>


          <div className="kiosk-review-actions">

            <button
              type="button"
              className="secondary-button"
              disabled={busy || uncertain}
              onClick={
                () => setScreen('conversation')
              }
            >

              <ArrowLeft size={18} />

              Back to conversation

            </button>

            <button
              type="submit"
              className="primary-button"
              disabled={
                busy ||
                uncertain ||
                !reviewConfirmed ||
                !validDraft(draft)
              }
            >

              <ClipboardCheck size={18} />

              Confirm and submit

            </button>

          </div>

        </form>

      )}


      {screen === 'submitted' && receipt && (

        <section className="panel kiosk-result">

          <div className="result-icon result-success">
            <CheckCircle2 size={48} />
          </div>

          <h2>Registration completed</h2>

          <p>
            Your confirmed information has been
            submitted for clinical staff review.
          </p>

          <div className="receipt-details">

            <div>
              <span>Visit reference</span>
              <strong>{receipt.visitCode}</strong>
            </div>

            <div>
              <span>Patient registration code</span>
              <strong>{receipt.patientCode}</strong>
            </div>

            <div>
              <span>Current status</span>
              <strong>Awaiting clinical review</strong>
            </div>

          </div>

          <div className="result-notice">

            Your appointment is not yet booked.
            Clinical staff must review the submitted
            information before scheduling can begin.

          </div>

          <p>
            Please retain your visit reference and follow
            instructions from hospital staff.
          </p>

          <button
            type="button"
            className="primary-button"
            onClick={resetAfterCompletion}
          >

            Finish and clear this screen

            <CheckCircle2 size={20} />

          </button>

        </section>

      )}


      {screen === 'handoff' && receipt && (

        <section className="panel kiosk-result">

          <div className="result-icon result-urgent">
            <BellRing size={48} />
          </div>

          <h2>
            Immediate staff assistance
          </h2>

          <p>
            Your intake has been transferred to the
            clinical staff-assistance workflow.
          </p>

          <div
            className="alert alert-error"
            role="alert"
          >

            <AlertCircle size={23} />

            Please alert nearby hospital staff immediately.
            Do not wait for an automated appointment.

          </div>

          <div className="receipt-details">

            <div>
              <span>Visit reference</span>
              <strong>{receipt.visitCode}</strong>
            </div>

            <div>

              <span>Notification status</span>

              <strong>
                {notificationCreated
                  ? 'Staff notification record created'
                  : 'Notification delivery not confirmed'}
              </strong>

            </div>

          </div>

          <p>
            A notification record does not guarantee
            that a clinician has received or acknowledged
            the request.
          </p>

          <button
            type="button"
            className="secondary-button"
            onClick={resetAfterCompletion}
          >

            Clear this screen

          </button>

        </section>

      )}


      {busy && screen !== 'conversation' && (

        <div
          className="kiosk-processing"
          role="status"
        >

          <LoaderCircle
            size={21}
            className="kiosk-spinner"
          />

          {busyLabel}

        </div>

      )}


      {activeScreen && (

        <div className="kiosk-session-note">

          <MessagesSquare size={18} />

          <span>
            Do not leave an unfinished intake unattended.
            Ask staff for assistance if you cannot complete it.
          </span>

          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() => {

              if (
                window.confirm(
                  'Signing out clears this browser but may leave the intake open on the server. Ask staff to resolve it. Continue?',
                )
              ) {

                clearPatientInformation()

                void logout()
              }
            }}
          >

            End browser session

          </button>

        </div>

      )}


      <footer className="kiosk-privacy">

        <ShieldCheck size={17} />

        Fictional data only · Local processing ·
        Human clinical decisions required

      </footer>

    </div>
  )
}