import { Navigate } from 'react-router'

import type { ReactNode } from 'react'

import { useAuth } from './AuthProvider'

import {
  canAccess,
  getHomePath,
} from './roles'

import type { Role } from './roles'


interface ProtectedRouteProps {
  role: Role
  children: ReactNode
}

export default function ProtectedRoute({
  role,
  children,
}: ProtectedRouteProps) {

  const { identity } = useAuth()

  if (!identity) {
    return (
      <Navigate
        to="/login"
        replace
      />
    )
  }

  if (!canAccess(identity.role, role)) {
    return (
      <Navigate
        to={getHomePath(identity.role)}
        replace
      />
    )
  }

  return <>{children}</>
}