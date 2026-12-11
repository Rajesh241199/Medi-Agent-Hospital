import {
  useState,
} from 'react'

import type { FormEvent } from 'react'

import { Navigate } from 'react-router'

import {
  Hospital,
  Monitor,
  Users,
  LockKeyhole,
  Eye,
  EyeOff,
  ArrowRight,
  Stethoscope,
  CalendarCheck,
  ShieldCheck,
  MessagesSquare,
  AlertCircle,
} from 'lucide-react'

import {
  useAuth,
} from '../auth/AuthProvider'

import type {
  LoginMode,
} from '../auth/AuthProvider'

import {
  getHomePath,
} from '../auth/roles'

import BackendStatus from '../components/BackendStatus'


const features = [
  {
    icon: MessagesSquare,
    title: 'Intelligent patient intake',
    description: 'Collect patient-reported information efficiently.',
  },
  {
    icon: Stethoscope,
    title: 'Clinical staff coordination',
    description: 'Keep clinical decisions under human control.',
  },
  {
    icon: CalendarCheck,
    title: 'Agentic appointment scheduling',
    description: 'Coordinate doctor availability and patient preferences.',
  },
  {
    icon: ShieldCheck,
    title: 'Local hospital infrastructure',
    description: 'Role-based access and audited workflows.',
  },
]


export default function LoginPage() {

  const {
    identity,
    login,
    notice,
  } = useAuth()

  const [mode, setMode] =
    useState<LoginMode>('staff')

  const [username, setUsername] =
    useState('')

  const [password, setPassword] =
    useState('')

  const [showPassword, setShowPassword] =
    useState(false)

  const [busy, setBusy] =
    useState(false)

  const [error, setError] =
    useState<string | null>(null)


  if (identity) {
    return (
      <Navigate
        to={getHomePath(identity.role)}
        replace
      />
    )
  }


  function changeMode(nextMode: LoginMode) {
    setMode(nextMode)

    setUsername('')

    setPassword('')

    setShowPassword(false)

    setError(null)
  }


  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    if (
      busy ||
      !username.trim() ||
      !password
    ) {
      return
    }

    setBusy(true)

    setError(null)

    try {
      await login(
        mode,
        username.trim(),
        password,
      )

    } catch (err) {

      setError(
        err instanceof Error
          ? err.message
          : 'Authentication failed.',
      )

    } finally {
      setPassword('')

      setShowPassword(false)

      setBusy(false)
    }
  }


  return (
    <main className="login-page">

      <section className="login-brand">

        <div className="brand-heading">

          <div className="brand-logo">
            <Hospital size={30} />
          </div>

          <div>
            <h2>MediAgent Hospital AI</h2>

            <p>Integrated Hospital Operations</p>
          </div>

        </div>

        <div className="brand-content">

          <span className="eyebrow">
            INTELLIGENT HOSPITAL OPERATIONS
          </span>

          <h1>
            Connected care.
            <br />
            Coordinated operations.
          </h1>

          <p className="brand-description">
            An AI-assisted platform connecting patients,
            clinical staff, specialist doctors and hospital
            management through secure, coordinated workflows.
          </p>

          <div className="feature-list">

            {features.map(
              ({ icon: Icon, title, description }) => (
                <div
                  className="feature-item"
                  key={title}
                >

                  <div className="feature-icon">
                    <Icon size={22} />
                  </div>

                  <div>
                    <h3>{title}</h3>
                    <p>{description}</p>
                  </div>

                </div>
              ),
            )}

          </div>

        </div>

        <div className="brand-footer">
          <ShieldCheck size={18} />

          Local deployment · Synthetic-data POC
        </div>

      </section>


      <section className="login-area">

        <div className="login-container">

          <div className="login-mobile-brand">
            <Hospital size={28} />

            MediAgent Hospital AI
          </div>

          <div className="login-heading">

            <span className="eyebrow">
              SECURE WORKSPACE
            </span>

            <h1>Welcome back</h1>

            <p>
              Sign in to your authorized hospital workspace.
            </p>

          </div>


          <div
            className="login-mode"
            aria-label="Login mode"
          >

            <button
              type="button"
              className={
                mode === 'staff'
                  ? 'mode-button mode-active'
                  : 'mode-button'
              }
              aria-pressed={mode === 'staff'}
              disabled={busy}
              onClick={() => changeMode('staff')}
            >
              <Users size={18} />

              Hospital Staff
            </button>

            <button
              type="button"
              className={
                mode === 'kiosk'
                  ? 'mode-button mode-active'
                  : 'mode-button'
              }
              aria-pressed={mode === 'kiosk'}
              disabled={busy}
              onClick={() => changeMode('kiosk')}
            >
              <Monitor size={18} />

              Patient Kiosk
            </button>

          </div>


          <form
            className="login-form"
            onSubmit={handleSubmit}
          >

            <div className="form-group">

              <label htmlFor="username">
                {mode === 'staff'
                  ? 'Staff username'
                  : 'Kiosk code'}
              </label>

              <input
                id="username"
                type="text"
                value={username}
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                maxLength={100}
                disabled={busy}
                placeholder={
                  mode === 'staff'
                    ? 'Enter staff username'
                    : 'Example: KIOSK-01'
                }
                onChange={
                  event => setUsername(event.target.value)
                }
              />

            </div>

            <div className="form-group">

              <label htmlFor="password">
                Password
              </label>

              <div className="password-field">

                <input
                  id="password"
                  type={
                    showPassword
                      ? 'text'
                      : 'password'
                  }
                  value={password}
                  autoComplete="current-password"
                  required
                  maxLength={256}
                  disabled={busy}
                  placeholder="Enter your password"
                  onChange={
                    event => setPassword(event.target.value)
                  }
                />

                <button
                  type="button"
                  className="password-toggle"
                  aria-label={
                    showPassword
                      ? 'Hide password'
                      : 'Show password'
                  }
                  onClick={
                    () => setShowPassword(value => !value)
                  }
                >
                  {showPassword
                    ? <EyeOff size={19} />
                    : <Eye size={19} />}
                </button>

              </div>

            </div>


            {(error || notice) && (
              <div
                className="alert alert-error"
                role="alert"
              >
                <AlertCircle size={19} />

                <span>
                  {error ?? notice}
                </span>
              </div>
            )}


            <button
              type="submit"
              className="primary-button login-button"
              disabled={
                busy ||
                !username.trim() ||
                !password
              }
            >
              {busy
                ? 'Authenticating...'
                : 'Sign in securely'}

              {!busy && <ArrowRight size={19} />}

            </button>

          </form>


          <div className="login-security-note">

            <LockKeyhole size={17} />

            <span>
              Your role and permissions are verified
              by the hospital backend.
            </span>

          </div>


          <BackendStatus />


          <div className="login-disclaimer">
            For synthetic demonstration data only.
            Do not enter real patient information.
          </div>

        </div>

      </section>

    </main>
  )
}