import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
} from 'react-router'

import {
  AuthProvider,
  useAuth,
} from './auth/AuthProvider'

import ProtectedRoute from './auth/ProtectedRoute'

import {
  getHomePath,
  WORKSPACES,
} from './auth/roles'

import type {
  Role,
} from './auth/roles'

import HospitalLayout from './layouts/HospitalLayout'

import LoginPage from './pages/LoginPage'

import PatientKioskPage from './pages/PatientKioskPage'

import ClinicalAssistantPage from './pages/ClinicalAssistantPage'

import DoctorPage from './pages/DoctorPage'

import ReceptionPage from './pages/ReceptionPage'

import ManagementPage from './pages/ManagementPage'


const roles: Role[] = [

  'admin',

  'doctor',

  'clinical_assistant',

  'receptionist',

  'kiosk',
]


function HomeRedirect() {

  const { identity } = useAuth()

  return (
    <Navigate

      to={
        identity
          ? getHomePath(identity.role)
          : '/login'
      }

      replace
    />
  )
}


function RoleWorkspace({
  role,
}: {
  role: Role
}) {

  switch (role) {

    case 'admin':
      return <ManagementPage />

    case 'doctor':
      return <DoctorPage />

    case 'clinical_assistant':
      return <ClinicalAssistantPage />

    case 'receptionist':
      return <ReceptionPage />

    case 'kiosk':
      return <PatientKioskPage />

    default:
      return <Navigate to="/login" replace />
  }
}


function HospitalRoutes() {

  return (
    <Routes>

      <Route

        path="/"

        element={<HomeRedirect />}
      />

      <Route

        path="/login"

        element={<LoginPage />}
      />

      {roles.map(role => (

        <Route

          key={role}

          path={WORKSPACES[role].path}

          element={

            <ProtectedRoute role={role}>

              <HospitalLayout role={role}>

                <RoleWorkspace role={role} />

              </HospitalLayout>

            </ProtectedRoute>

          }
        />

      ))}

      <Route

        path="*"

        element={<HomeRedirect />}
      />

    </Routes>
  )
}


export default function App() {

  return (
    <BrowserRouter>

      <AuthProvider>

        <HospitalRoutes />

      </AuthProvider>

    </BrowserRouter>
  )
}