import {
  Activity,
  CalendarCheck,
  ClipboardList,
  Clock,
  Users,
} from 'lucide-react'

import { useHospitalData } from '../hooks/useHospitalData'

import {
  bookingMetrics,
  schedulingEndpoints,
} from '../api/scheduling'

import { readable } from '../api/hospitalContract'

import {
  ErrorNotice,
  MetricCard,
  WorkspaceHeader,
} from '../components/StaffWorkflow'

import './HospitalDashboards.css'
import './StaffWorkspace.css'

const workflowStages = [
  'Patient registration',
  'Conversational intake',
  'Clinical authorization',
  'Consultation acceptance',
  'Calendar negotiation',
  'Patient confirmation',
  'Appointment booking',
]

export default function ManagementPage() {
  const operations = useHospitalData<unknown>(
    schedulingEndpoints.operations,
    15000,
  )

  const parsed = bookingMetrics(
    operations.data,
  )

  const data =
    parsed?.database === 'mediagent_hospital'
      ? parsed
      : null

  const bookingShare =
    data && data.total > 0
      ? data.booked / data.total * 100
      : null

  const sortedStates =
    [...(data?.entries ?? [])].sort(
      (a, b) => b[1] - a[1],
    )

  const meanBookingTime =
    data?.mean !== null &&
    data?.mean !== undefined &&
    data.sample !== null &&
    data.sample > 0
      ? `${data.mean.toFixed(2)} min`
      : data?.sample === 0
        ? 'No sample'
        : '—'

  return (
    <div className="hospital-dashboard staff-workspace">

      <WorkspaceHeader
        eyebrow="EXECUTIVE OPERATIONS"
        title="Hospital performance command center"
        description="Monitor the local hospital's scheduling lifecycle and operational performance."
        onRefresh={operations.refresh}
      />

      <ErrorNotice message={operations.error} />

      {operations.loading && (
        <p className="muted">
          Loading operational analytics...
        </p>
      )}

      {operations.data != null && !data && (
        <div className="hospital-notice">
          Operational metrics could not be validated
          against the expected local demonstration
          database. Unverified metrics are withheld.
        </div>
      )}

      <div className="management-kpi-grid">
        <MetricCard
          title="Scheduling cases"
          value={data?.total ?? '—'}
          description="All returned scheduling states"
        />

        <MetricCard
          title="Booked cases"
          value={data?.booked ?? '—'}
          description="Currently booked workflow cases"
        />

        <MetricCard
          title="Current booked share"
          value={
            bookingShare !== null
              ? `${bookingShare.toFixed(1)}%`
              : '—'
          }
          description="Booked cases divided by returned cases"
        />

        <MetricCard
          title="Mean registration-to-booking"
          value={meanBookingTime}
          description="Booking-processing time"
        />
      </div>

      <div className="staff-analytics-grid">

        <section className="panel">
          <div className="hospital-section-heading">
            <Activity size={24} />

            <div>
              <h3>Scheduling case distribution</h3>
              <p>
                Workflow volume grouped by current state.
              </p>
            </div>
          </div>

          {data && sortedStates.length === 0 && (
            <p className="muted">
              No scheduling states returned.
            </p>
          )}

          {sortedStates.map(([state, count]) => (
            <div
              key={state}
              className="management-chart-row"
            >
              <div className="management-chart-label">
                <span>{readable(state)}</span>

                <strong>{count}</strong>
              </div>

              <div
                className="management-chart-track"
                role="progressbar"
                aria-label={readable(state)}
                aria-valuemin={0}
                aria-valuemax={Math.max(data?.total ?? 0, 1)}
                aria-valuenow={count}
              >
                <div
                  className={
                    state === 'booked'
                      ? 'management-chart-bar staff-booked-bar'
                      : 'management-chart-bar'
                  }
                  style={{
                    width: `${
                      data && data.total > 0
                        ? count / data.total * 100
                        : 0
                    }%`,
                  }}
                />
              </div>
            </div>
          ))}
        </section>

        <section className="panel">
          <div className="hospital-section-heading">
            <Clock size={24} />

            <div>
              <h3>Booking performance</h3>
              <p>Observed backend operational metrics</p>
            </div>
          </div>

          <div className="staff-performance-summary">
            <small>Mean registration-to-booking</small>

            <strong>{meanBookingTime}</strong>

            <div className="staff-bound-field">
              <Users size={20} />

              <div>
                <small>Eligible booking sample size</small>
                <strong>{data?.sample ?? 'Unavailable'}</strong>
              </div>
            </div>

            <div className="hospital-notice">
              This metric does not measure the patient's
              actual wait until consultation.
            </div>
          </div>
        </section>

      </div>

      <section className="panel">
        <div className="hospital-section-heading">
          <ClipboardList size={24} />

          <div>
            <h3>Hospital operational workflow</h3>

            <p>
              Human-authorized AI-assisted coordination.
              This illustrates the process architecture.
            </p>
          </div>
        </div>

        <div className="staff-journey">
          {workflowStages.map((stage, index) => (
            <article
              className="staff-journey-step"
              key={stage}
            >
              <span>{index + 1}</span>
              <strong>{stage}</strong>
            </article>
          ))}
        </div>
      </section>

      <section className="panel">
        <div className="hospital-section-heading">
          <CalendarCheck size={24} />

          <div>
            <h3>Operational measurement</h3>
            <p>Evidence available from the local POC</p>
          </div>
        </div>

        <div className="hospital-table-wrap">
          <table className="hospital-table">
            <thead>
              <tr>
                <th>Metric</th>
                <th>Measurement status</th>
              </tr>
            </thead>

            <tbody>
              <tr>
                <td>Scheduling case distribution</td>
                <td>{data ? 'Available' : 'Unavailable'}</td>
              </tr>

              <tr>
                <td>Registration-to-booking duration</td>
                <td>
                  {data?.mean != null &&
                    (data.sample ?? 0) > 0
                      ? 'Measured'
                      : 'Insufficient data'}
                </td>
              </tr>

              <tr>
                <td>Actual patient waiting time</td>
                <td>Requires arrival and consultation timestamps</td>
              </tr>

              <tr>
                <td>Staff productivity improvement</td>
                <td>Requires comparative baseline testing</td>
              </tr>

              <tr>
                <td>AI recommendation accuracy</td>
                <td>Requires a reviewed evaluation dataset</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {operations.updatedAt && (
        <p className="data-notice">
          Last updated: {
            new Date(
              operations.updatedAt,
            ).toLocaleString('en-IN', {
              timeZone: 'Asia/Kolkata',
            })
          } IST
        </p>
      )}

      <div className="hospital-notice">
        Local synthetic hospital demonstration only.
        Operational metrics must not be interpreted
        as evidence of clinical effectiveness or
        real-world hospital performance.
      </div>

    </div>
  )
}