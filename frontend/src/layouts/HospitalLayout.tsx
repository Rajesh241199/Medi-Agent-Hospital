import type { ReactNode } from 'react'

import { NavLink } from 'react-router'

import {
  Hospital,
  LayoutDashboard,
  Stethoscope,
  CalendarDays,
  Monitor,
  Users,
  LogOut,
  ShieldCheck,
  UserRound,
  Menu,
  X,
} from 'lucide-react'

import { useState } from 'react'

import { useAuth } from '../auth/AuthProvider'

import {
  WORKSPACES,
} from '../auth/roles'

import type { Role } from '../auth/roles'

import BackendStatus from '../components/BackendStatus'


const ROLE_ICONS = {
  admin: LayoutDashboard,
  doctor: CalendarDays,
  clinical_assistant: Stethoscope,
  receptionist: Users,
  kiosk: Monitor,
}


export default function HospitalLayout({
  role,
  children,
}: {
  role: Role
  children: ReactNode
}) {

  const {
    identity,
    logout,
  } = useAuth()

  const [menuOpen, setMenuOpen] =
    useState(false)

  const workspace = WORKSPACES[role]

  const WorkspaceIcon = ROLE_ICONS[role]


  return (
    <div className="hospital-app">

      {menuOpen && (
        <button
          className="mobile-overlay"
          type="button"
          aria-label="Close navigation"
          onClick={() => setMenuOpen(false)}
        />
      )}


      <aside
        className={
          `sidebar ${menuOpen ? 'sidebar-open' : ''}`
        }
      >

        <div className="sidebar-brand">

          <div className="sidebar-logo">
            <Hospital size={25} />
          </div>

          <div>
            <strong>MediAgent AI</strong>

            <small>Hospital Operations</small>
          </div>

          <button
            type="button"
            className="mobile-close icon-button"
            aria-label="Close menu"
            onClick={() => setMenuOpen(false)}
          >
            <X size={20} />
          </button>

        </div>


        <div className="sidebar-section">

          <span className="sidebar-label">
            WORKSPACE
          </span>

          <nav aria-label="Hospital navigation">

            <NavLink
              to={workspace.path}
              end
              className={
                ({ isActive }) =>
                  isActive
                    ? 'nav-item nav-active'
                    : 'nav-item'
              }
              onClick={() => setMenuOpen(false)}
            >
              <WorkspaceIcon size={19} />

              {workspace.roleLabel}

            </NavLink>

          </nav>

        </div>


        <div className="sidebar-section">

          <span className="sidebar-label">
            DEPLOYMENT
          </span>

          <div className="sidebar-info">
            <ShieldCheck size={19} />

            <div>
              <strong>Local POC</strong>

              <small>
                Synthetic data only
              </small>
            </div>
          </div>

        </div>


        <div className="sidebar-bottom">

          <BackendStatus />

          <div className="sidebar-user">

            <div className="avatar">
              <UserRound size={22} />
            </div>

            <div className="user-details">
              <strong>
                {identity?.displayName}
              </strong>

              <small>
                {workspace.roleLabel}
              </small>
            </div>

          </div>

          <button
            type="button"
            className="logout-button"
            onClick={() => void logout()}
          >
            <LogOut size={18} />

            Sign out
          </button>

        </div>

      </aside>


      <div className="hospital-main">

        <header className="topbar">

          <div className="topbar-title">

            <button
              type="button"
              className="mobile-menu icon-button"
              aria-label="Open navigation"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen(true)}
            >
              <Menu size={24} />
            </button>

            <div>
              <h1>{workspace.title}</h1>

              <p>{workspace.subtitle}</p>
            </div>

          </div>

          <div className="deployment-pill">
            <ShieldCheck size={16} />

            Local workspace
          </div>

        </header>


        <div className="safety-banner">
          Synthetic hospital demonstration only.
          No real patient records or clinical decisions.
        </div>


        <main className="workspace-content">
          {children}
        </main>

        <footer className="workspace-footer">
          MediAgent Hospital AI · Backend POC v0.7
        </footer>

      </div>

    </div>
  )
}