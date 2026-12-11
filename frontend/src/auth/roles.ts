export type Role =
  | 'admin'
  | 'doctor'
  | 'clinical_assistant'
  | 'receptionist'
  | 'kiosk'

export interface Identity {
  role: Role
  displayName: string
}

export interface WorkspaceConfig {
  path: string
  title: string
  subtitle: string
  roleLabel: string
}

export const WORKSPACES: Record<Role, WorkspaceConfig> = {
  admin: {
    path: '/management',
    title: 'Hospital Command Center',
    subtitle: 'Hospital-wide operations and performance',
    roleLabel: 'Administrator',
  },

  doctor: {
    path: '/doctor',
    title: 'Doctor Workspace',
    subtitle: 'Consultation approvals and calendar management',
    roleLabel: 'Doctor',
  },

  clinical_assistant: {
    path: '/clinical',
    title: 'Clinical Assistant Workspace',
    subtitle: 'Patient review and clinical coordination',
    roleLabel: 'Clinical Assistant',
  },

  receptionist: {
    path: '/reception',
    title: 'Reception Workspace',
    subtitle: 'Patient registration and appointment coordination',
    roleLabel: 'Receptionist',
  },

  kiosk: {
    path: '/kiosk',
    title: 'Patient Self-Service',
    subtitle: 'Secure hospital registration and patient intake',
    roleLabel: 'Patient Kiosk',
  },
}

export function normalizeRole(value: unknown): Role | null {
  switch (value) {
    case 'admin':
      return 'admin'

    case 'doctor':
      return 'doctor'

    case 'clinical_assistant':
      return 'clinical_assistant'

    case 'reception':
    case 'receptionist':
      return 'receptionist'

    case 'kiosk':
    case 'patient_kiosk':
      return 'kiosk'

    default:
      return null
  }
}

function nonEmptyString(value: unknown): string | null {
  return typeof value === 'string' && value.trim()
    ? value.trim()
    : null
}

export function parseIdentity(
  payload: unknown,
): Identity | null {
  if (
    !payload ||
    typeof payload !== 'object' ||
    Array.isArray(payload)
  ) {
    return null
  }

  const data = payload as Record<string, unknown>

  const explicitRole = normalizeRole(data.role)

  const kioskPrincipal =
    data.principal_type === 'kiosk'

  // Never allow a kiosk identity to become a staff role.
  if (
    kioskPrincipal &&
    explicitRole &&
    explicitRole !== 'kiosk'
  ) {
    return null
  }

  const role =
    explicitRole ??
    (
      data.role == null && kioskPrincipal
        ? 'kiosk'
        : null
    )

  if (!role) {
    return null
  }

  return {
    role,

    displayName:
      nonEmptyString(data.full_name) ??
      nonEmptyString(data.display_name) ??
      nonEmptyString(data.username) ??
      nonEmptyString(data.kiosk_code) ??
      WORKSPACES[role].roleLabel,
  }
}

export function canAccess(
  actualRole: Role,
  requiredRole: Role,
): boolean {
  return actualRole === requiredRole
}

export function getHomePath(role: Role): string {
  return WORKSPACES[role].path
}