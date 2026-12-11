import {
  useEffect,
  useState,
} from 'react'

import {
  Activity,
  CalendarCheck,
  CalendarClock,
  ClipboardList,
  Clock,
  Hospital,
  MessagesSquare,
  RefreshCw,
  ShieldCheck,
  Stethoscope,
  Users,
  UserCheck,
  AlertCircle,
  Monitor,
} from 'lucide-react'

import type {
  LucideIcon,
} from 'lucide-react'

import {
  useAuth,
} from '../auth/AuthProvider'

import type {
  Role,
} from '../auth/roles'

import {
  WORKSPACES,
} from '../auth/roles'

import type {
  ClinicalOptionsResponse,
  OperationsResponse,
} from '../api/client'


interface Feature {
  title: string
  description: string
  icon: LucideIcon
}

const FEATURES: Record<Role, Feature[]> = {

  admin: [
    {
      title: 'Hospital operational analytics',
      description:
        'Monitor scheduling cases and registration-to-booking performance.',
      icon: Activity,
    },
    {
      title: 'Department workload',
      description:
        'Department-level reporting will be introduced in Phase 8.6.',
      icon: Hospital,
    },
    {
      title: 'Patient journey analytics',
      description:
        'Consultation and waiting-time instrumentation will be connected later.',
      icon: Clock,
    },
  ],

  doctor: [
    {
      title: 'Consultation requests',
      description:
        'Accept or reject new patient consultation requests.',
      icon: UserCheck,
    },
    {
      title: 'Doctor calendar',
      description:
        'Review working hours, appointments, blocked events and availability.',
      icon: CalendarClock,
    },
    {
      title: 'Scheduling negotiation',
      description:
        'Approve proposed times or request alternative appointment slots.',
      icon: MessagesSquare,
    },
  ],

  clinical_assistant: [
    {
      title: 'Patient review worklist',
      description:
        'Review confirmed patient-reported intake information.',
      icon: ClipboardList,
    },
    {
      title: 'Clinical authorization',
      description:
        'Independently authorize department, disposition and scheduling priority.',
      icon: Stethoscope,
    },
    {
      title: 'Immediate staff alerts',
      description:
        'Review and acknowledge requests requiring human assistance.',
      icon: Activity,
    },
  ],

  receptionist: [
    {
      title: 'Patient registration',
      description:
        'Support new and returning patient registration.',
      icon: Users,
    },
    {
      title: 'Appointment coordination',
      description:
        'Assist with approved appointments and rescheduling.',
      icon: CalendarCheck,
    },
    {
      title: 'Patient queue',
      description:
        'Coordinate authorized department-specific waiting queues.',
      icon: ClipboardList,
    },
  ],

  kiosk: [
    {
      title: 'New patient registration',
      description:
        'Start a secure fictional patient registration session.',
      icon: Users,
    },
    {
      title: 'Conversational intake',
      description:
        'Collect symptoms, history, medications and allergies.',
      icon: MessagesSquare,
    },
    {
      title: 'Appointment status',
      description:
        'Display appointment progress and confirmation when available.',
      icon: Monitor,
    },
  ],
}


const NEXT_PHASE: Record<Role, string> = {
  kiosk: '8.2',
  clinical_assistant: '8.3',
  doctor: '8.4',
  receptionist: '8.5',
  admin: '8.6',
}


function readableState(value: string): string {
  return value
    .replace(/_/g, ' ')
    .replace(
      /^\w/,
      character => character.toUpperCase(),
    )
}


function MetricCard({
  title,
  value,
  icon: Icon,
}: {
  title: string
  value: string | number
  icon: LucideIcon
}) {
  return (
    <article className="metric-card">

      <div className="metric-icon">
        <Icon size={23} />
      </div>

      <p>{title}</p>

      <strong>{value}</strong>

    </article>
  )
}


export default function WorkspacePage({
  role,
}: {
  role: Role
}) {

  const {
    identity,
    authorized,
  } = useAuth()

  const [operations, setOperations] =
    useState<OperationsResponse | null>(null)

  const [clinicalOptions, setClinicalOptions] =
    useState<ClinicalOptionsResponse | null>(null)

  const [error, setError] =
    useState<string | null>(null)

  const [loading, setLoading] =
    useState(
      role === 'admin' ||
      role === 'clinical_assistant',
    )

  const [revision, setRevision] =
    useState(0)


  useEffect(() => {

    const controller = new AbortController()

    async function loadData() {
      try {
        if (role === 'admin') {

          const result =
            await authorized<OperationsResponse>(
              '/api/v1/scheduling/operations',
              {
                signal: controller.signal,
              },
            )

          if (
            result.database !== 'mediagent_hospital'
          ) {
            throw new Error(
              'Unexpected hospital database. Management data has been withheld.',
            )
          }

          if (!controller.signal.aborted) {
            setOperations(result)
          }

        } else if (
          role === 'clinical_assistant'
        ) {

          const result =
            await authorized<ClinicalOptionsResponse>(
              '/api/v1/clinical/options',
              {
                signal: controller.signal,
              },
            )

          if (!controller.signal.aborted) {
            setClinicalOptions(result)
          }
        }

      } catch (err) {

        if (!controller.signal.aborted) {
          setOperations(null)

          setClinicalOptions(null)

          setError(
            err instanceof Error
              ? err.message
              : 'Unable to load workspace data.',
          )
        }

      } finally {

        if (!controller.signal.aborted) {
          setLoading(false)
        }

      }
    }

    void loadData()

    return () => controller.abort()

  }, [role, authorized, revision])


  function refreshData() {
    setLoading(true)

    setError(null)

    setRevision(value => value + 1)
  }


  const totalCases = operations
    ? Object.values(
        operations.case_counts ?? {},
      ).reduce(
        (sum, value) => sum + value,
        0,
      )
    : null


  return (
    <div className="workspace-page">

      <section className="welcome-panel">

        <div>

          <span className="eyebrow">
            HOSPITAL OPERATIONS PLATFORM
          </span>

          <h2>
            {role === 'kiosk'
              ? 'Welcome to the hospital'
              : `Welcome, ${identity?.displayName ?? 'Staff'}`}
          </h2>

          <p>
            {WORKSPACES[role].subtitle}
          </p>

        </div>

        <div className="verified-session">
          <ShieldCheck size={23} />

          <div>
            <strong>Authenticated</strong>

            <small>Backend-verified role</small>
          </div>
        </div>

      </section>


      {error && (
        <div
          className="alert alert-error"
          role="alert"
        >
          <AlertCircle size={20} />

          {error}
        </div>
      )}


      {(role === 'admin' ||
        role === 'clinical_assistant') && (

        <section className="data-section">

          <div className="section-heading">

            <div>
              <h2>Live backend overview</h2>

              <p>
                Data retrieved from the local FastAPI service.
              </p>
            </div>

            <button
              type="button"
              className="secondary-button"
              disabled={loading}
              onClick={refreshData}
            >
              <RefreshCw size={17} />

              {loading ? 'Loading...' : 'Refresh'}
            </button>

          </div>

          {loading && (
            <p role="status" className="muted">
              Retrieving hospital data...
            </p>
          )}


          {role === 'admin' &&
            operations &&
            !loading && (

            <>

              <div className="metrics-grid">

                <MetricCard
                  title="Total scheduling cases"
                  value={totalCases ?? 'Unavailable'}
                  icon={ClipboardList}
                />

                <MetricCard
                  title="Booked scheduling cases"
                  value={
                    operations.case_counts.booked ?? 0
                  }
                  icon={CalendarCheck}
                />

                <MetricCard
                  title="Booking metric sample size"
                  value={
                    operations.active_booking_sample_size
                  }
                  icon={Users}
                />

                <MetricCard
                  title="Mean registration-to-booking"
                  value={
                    operations.mean_registration_to_current_booking_minutes
                      == null
                      ? 'No sample'
                      : `${operations.mean_registration_to_current_booking_minutes.toFixed(2)} min`
                  }
                  icon={Clock}
                />

              </div>


              <div className="panel">

                <h3>Scheduling case distribution</h3>

                {Object.keys(
                  operations.case_counts,
                ).length === 0 ? (

                  <p className="muted">
                    No scheduling cases recorded.
                  </p>

                ) : (

                  <div className="distribution-list">

                    {Object.entries(
                      operations.case_counts,
                    ).map(
                      ([state, count]) => (

                        <div
                          className="distribution-row"
                          key={state}
                        >

                          <span>
                            {readableState(state)}
                          </span>

                          <div className="distribution-track">

                            <div
                              className="distribution-bar"
                              style={{
                                width: `${
                                  totalCases
                                    ? (count / totalCases) * 100
                                    : 0
                                }%`,
                              }}
                            />

                          </div>

                          <strong>{count}</strong>

                        </div>
                      ),
                    )}

                  </div>
                )}

                <p className="data-notice">
                  {operations.notice}
                </p>

              </div>

            </>
          )}


          {role === 'clinical_assistant' &&
            clinicalOptions &&
            !loading && (

            <div className="panel">

              <h3>Available hospital departments</h3>

              <div className="department-grid">

                {clinicalOptions.departments.map(
                  department => (

                    <div
                      className="department-item"
                      key={department.id}
                    >
                      <Hospital size={19} />

                      {department.name}
                    </div>

                  ),
                )}

              </div>

              <p className="data-notice">
                {clinicalOptions.notice}
              </p>

            </div>
          )}

        </section>
      )}


      <section className="data-section">

        <div className="section-heading">

          <div>
            <h2>Workspace capabilities</h2>

            <p>
              Functional controls are scheduled
              for Phase {NEXT_PHASE[role]}.
            </p>
          </div>

        </div>


        <div className="feature-grid">

          {FEATURES[role].map(
            ({
              title,
              description,
              icon: Icon,
            }) => (

              <article
                className="workspace-feature"
                key={title}
              >

                <div className="metric-icon">
                  <Icon size={24} />
                </div>

                <h3>{title}</h3>

                <p>{description}</p>

                <span className="module-label">
                  {role === 'admin' &&
                    title === 'Hospital operational analytics'
                      ? 'Initial metrics connected'
                      : 'Module not connected yet'}
                </span>

              </article>

            ),
          )}

        </div>

      </section>


      <section className="panel workflow-panel">

        <h3>Hospital patient journey</h3>

        <p className="muted">
          Backend workflow available for subsequent UI integration.
        </p>

        <div className="journey">

          {[
            'Patient intake',
            'Clinical review',
            'Doctor acceptance',
            'Calendar negotiation',
            'Appointment confirmation',
          ].map(
            (step, index) => (

              <div
                key={step}
                className="journey-step"
              >

                <span>{index + 1}</span>

                <strong>{step}</strong>

              </div>

            ),
          )}

        </div>

      </section>

    </div>
  )
}