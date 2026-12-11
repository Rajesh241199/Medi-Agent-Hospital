// ==========================================================
// MEDIAGENT HOSPITAL AI
// Central FastAPI Client
//
// Supports:
// - Hospital staff authentication
// - Patient kiosk authentication
// - Mode-specific identity verification
// - JWT token refresh
// - Session logout
// - Backend health monitoring
// - Clinical API communication
// - Hospital operational analytics
// ==========================================================

import type { Role } from '../auth/roles'


// ==========================================================
// API CONFIGURATION
// ==========================================================

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? ''
)
  .trim()
  .replace(/\/+$/, '')

const DEFAULT_TIMEOUT_MS = 30000


// ==========================================================
// HTTP REQUEST TYPES
// ==========================================================

export type HttpMethod =
  | 'GET'
  | 'POST'
  | 'PUT'
  | 'PATCH'
  | 'DELETE'
  | 'HEAD'
  | 'OPTIONS'


export type AuthenticationMode =
  | 'staff'
  | 'kiosk'


export interface RequestOptions {
  method?: string

  token?: string | null

  body?: unknown

  headers?: HeadersInit

  signal?: AbortSignal

  timeoutMs?: number

  intakeToken?: string | null
}


// ==========================================================
// API ERROR CLASS
// ==========================================================

export class ApiError extends Error {

  readonly status: number

  readonly statusCode: number

  readonly detail: unknown

  readonly code: string


  constructor(
    status: number,
    message: string,
    detail: unknown = null,
    code = 'API_ERROR',
  ) {

    super(message)

    this.name = 'ApiError'

    this.status = status

    this.statusCode = status

    this.detail = detail

    this.code = code

    Object.setPrototypeOf(
      this,
      ApiError.prototype,
    )

  }

}


// ==========================================================
// AUTHENTICATION REQUEST TYPES
// ==========================================================

export interface StaffLoginRequest {

  username: string

  password: string

}


export interface KioskLoginRequest {

  kiosk_code: string

  password: string

}


export interface RefreshRequest {

  refresh_token: string

}


// ==========================================================
// AUTHENTICATION TOKEN RESPONSE
// ==========================================================

export interface TokenResponse {

  access_token: string

  refresh_token: string

  token_type: string

  expires_in?: number

  expires_in_seconds?: number

  access_expires_in?: number

  refresh_expires_in?: number

  role?: Role

  username?: string

  kiosk_code?: string

  display_name?: string

  user_id?: number | null

  kiosk_id?: number | null

}


export type AuthTokens =
  TokenResponse


export type LoginResponse =
  TokenResponse


export type AuthTokenResponse =
  TokenResponse


// ==========================================================
// AUTHENTICATED IDENTITY RESPONSE
// ==========================================================

export interface IdentityResponse {

  id?: number

  user_id?: number | null

  kiosk_id?: number | null

  username?: string

  kiosk_code?: string

  full_name?: string

  display_name?: string

  role: Role

  is_active?: boolean

  department_id?: number | null

  doctor_id?: number | null

}


export type StaffIdentityResponse =
  IdentityResponse


export type MeResponse =
  IdentityResponse


// ==========================================================
// LOGOUT RESPONSE
// ==========================================================

export interface LogoutResponse {

  revoked?: boolean

  logged_out?: boolean

  success?: boolean

  message?: string

}


// ==========================================================
// BACKEND HEALTH RESPONSE
// ==========================================================

export interface HealthResponse {

  status: string

  application?: string

  version?: string

  deployment?: string

  poc_mode?: boolean

}


// ==========================================================
// BACKEND READINESS RESPONSE
// ==========================================================

export interface ReadinessResponse {

  status: string

  services: {

    postgresql: string

    ollama: string

  }

  model: string

  deployment: string

  poc_mode: boolean

  synthetic_data_only?: boolean

}


// ==========================================================
// CLINICAL DEPARTMENT OPTIONS
// ==========================================================

export interface DepartmentOption {

  id: number

  name: string

  code?: string

  description?: string | null

}


// ==========================================================
// CLINICAL OPTIONS RESPONSE
// ==========================================================

export interface ClinicalOptionsResponse {

  departments: DepartmentOption[]

  appointment_priorities: string[]

  handoff_priorities: string[]

  dispositions?: string[]

  priorities?: string[]

  notice?: string

}


// ==========================================================
// HOSPITAL OPERATIONS RESPONSE
// ==========================================================

export interface OperationsResponse {

  database: string

  case_counts: Record<string, number>

  active_booking_sample_size: number

  mean_registration_to_current_booking_minutes:
    number | null

  total_patients?: number

  total_doctors?: number

  total_departments?: number

  total_appointments?: number

  patients?: number

  doctors?: number

  departments?: number

  appointments?: number

  visit_counts?: Record<string, number>

  appointment_counts?: Record<string, number>

  notification_counts?: Record<string, number>

  deployment?: string

  poc_mode?: boolean

  synthetic_only?: boolean

  notice?: string

}


// ==========================================================
// INTERNAL RESPONSE VALIDATION
// ==========================================================

function isRecord(
  value: unknown,
): value is Record<string, unknown> {

  return (

    typeof value === 'object' &&

    value !== null &&

    !Array.isArray(value)

  )

}


// ==========================================================
// SAFE HTTP ERROR MESSAGES
// ==========================================================

function safeErrorMessage(
  status: number,
): string {

  switch (status) {

    case 400:

      return 'The request could not be processed.'


    case 401:

      return 'Authentication failed or your session has expired.'


    case 403:

      return 'You do not have permission for this operation.'


    case 404:

      return 'The requested hospital record was not found.'


    case 405:

      return 'This hospital operation is not supported.'


    case 408:

      return 'The request timed out.'


    case 409:

      return 'The record has changed or conflicts with another operation. Refresh and verify the current state.'


    case 422:

      return 'The submitted information is invalid. Please review the required fields.'


    case 429:

      return 'Too many requests. Please try again later.'


    case 500:

      return 'The hospital backend encountered an internal error.'


    case 502:

      return 'The backend service is unavailable.'


    case 503:

      return 'The hospital backend or AI service is temporarily unavailable.'


    case 504:

      return 'The backend did not respond within the permitted time.'


    default:

      return `Hospital API request failed (HTTP ${status}).`

  }

}


// ==========================================================
// EXTRACT BACKEND ERROR DETAILS
// ==========================================================

function extractErrorDetail(
  payload: unknown,
): unknown {

  if (isRecord(payload)) {

    return (

      payload.detail ??

      payload.message ??

      null

    )

  }

  return null

}


// ==========================================================
// BUILD AND VALIDATE API URL
// ==========================================================

function buildUrl(
  path: string,
): string {

  // Prevent arbitrary external URLs from receiving
  // authentication credentials.

  if (

    !path.startsWith('/') ||

    path.startsWith('//') ||

    path.includes('\\') ||

    /[\u0000-\u001f]/.test(path)

  ) {

    throw new ApiError(

      400,

      'Invalid hospital API path.',

      null,

      'INVALID_PATH',

    )

  }


  const url = new URL(

    API_BASE_URL + path,

    window.location.origin,

  )


  // Local synthetic POC only.
  //
  // Authentication credentials must not be sent
  // to external destinations.

  const allowedHosts = [

    '127.0.0.1',

    'localhost',

    '[::1]',

  ]


  if (

    !allowedHosts.includes(url.hostname) ||

    !['http:', 'https:'].includes(url.protocol) ||

    url.username ||

    url.password

  ) {

    throw new ApiError(

      400,

      'External API destinations are not permitted in local POC mode.',

      null,

      'INVALID_DESTINATION',

    )

  }


  return url.toString()

}


// ==========================================================
// CENTRAL FASTAPI REQUEST FUNCTION
// ==========================================================

export async function apiRequest<T>(

  path: string,

  options: RequestOptions = {},

): Promise<T> {

  const {

    method = 'GET',

    token,

    body,

    headers: suppliedHeaders,

    signal,

    timeoutMs = DEFAULT_TIMEOUT_MS,

    intakeToken,

  } = options


  // Validate destination before sending any request.

  const url = buildUrl(path)


  // Create independent request cancellation.

  const controller =
    new AbortController()


  let timedOut = false


  const abortFromCaller = () => {

    controller.abort()

  }


  // Propagate cancellation from the calling component.

  if (signal?.aborted) {

    controller.abort()

  } else {

    signal?.addEventListener(

      'abort',

      abortFromCaller,

      { once: true },

    )

  }


  // Request timeout handling.

  const timer = window.setTimeout(() => {

    timedOut = true

    controller.abort()

  }, timeoutMs)


  try {

    // ======================================================
    // REQUEST HEADERS
    // ======================================================

    const headers =
      new Headers(suppliedHeaders)


    headers.set(

      'Accept',

      'application/json',

    )


    // Bearer credentials are provided explicitly
    // by the authentication provider.

    if (token) {

      headers.set(

        'Authorization',

        `Bearer ${token}`,

      )

    }


    // Patient intake authorization token.

    if (intakeToken) {

      headers.set(

        'X-Intake-Token',

        intakeToken,

      )

    }


    // ======================================================
    // REQUEST BODY
    // ======================================================

    let requestBody:
      BodyInit | undefined


    if (body !== undefined) {

      if (body instanceof FormData) {

        headers.delete('Content-Type')

        requestBody = body

      } else {

        headers.set(

          'Content-Type',

          'application/json',

        )

        requestBody =
          JSON.stringify(body)

      }

    }


    // ======================================================
    // EXECUTE FASTAPI REQUEST
    // ======================================================

    const response = await fetch(

      url,

      {

        method,

        headers,

        body: requestBody,

        signal: controller.signal,

        credentials: 'omit',

        cache: 'no-store',

        redirect: 'error',

        referrerPolicy: 'no-referrer',

      },

    )


    // ======================================================
    // EMPTY RESPONSE HANDLING
    // ======================================================

    if (response.status === 204) {

      return undefined as T

    }


    // ======================================================
    // RESPONSE PARSING
    // ======================================================

    const raw =
      await response.text()


    let payload: unknown = null


    if (raw.trim()) {

      try {

        payload = JSON.parse(raw)

      } catch {

        if (!response.ok) {

          throw new ApiError(

            response.status,

            safeErrorMessage(response.status),

          )

        }


        throw new ApiError(

          502,

          'The hospital backend returned an invalid JSON response.',

          null,

          'INVALID_RESPONSE',

        )

      }

    }


    // ======================================================
    // BACKEND HTTP ERROR HANDLING
    // ======================================================

    if (!response.ok) {

      throw new ApiError(

        response.status,

        safeErrorMessage(response.status),

        extractErrorDetail(payload),

      )

    }


    return payload as T


  } catch (error) {

    // Preserve structured API errors.

    if (error instanceof ApiError) {

      throw error

    }


    // ======================================================
    // REQUEST CANCELLATION AND TIMEOUT
    // ======================================================

    if (controller.signal.aborted) {

      if (timedOut) {

        throw new ApiError(

          408,

          'The request timed out. Verify the backend state before retrying an operation.',

          null,

          'REQUEST_TIMEOUT',

        )

      }


      throw new ApiError(

        0,

        'The request was cancelled.',

        null,

        'REQUEST_ABORTED',

      )

    }


    // ======================================================
    // NETWORK CONNECTION ERROR
    // ======================================================

    throw new ApiError(

      0,

      'Unable to connect to the hospital backend. Check whether FastAPI and the frontend proxy are running.',

      null,

      'NETWORK_ERROR',

    )


  } finally {

    // Always clean up request resources.

    window.clearTimeout(timer)


    signal?.removeEventListener(

      'abort',

      abortFromCaller,

    )

  }

}


// ==========================================================
// HOSPITAL STAFF AUTHENTICATION
// ==========================================================

function staffLogin(

  usernameOrRequest:
    string | StaffLoginRequest,

  passwordOrSignal?:
    string | AbortSignal,

  signal?: AbortSignal,

): Promise<TokenResponse> {


  const payload: StaffLoginRequest =

    typeof usernameOrRequest === 'string'

      ? {

          username: usernameOrRequest,

          password:

            typeof passwordOrSignal === 'string'

              ? passwordOrSignal

              : '',

        }

      : usernameOrRequest


  const requestSignal =

    typeof passwordOrSignal === 'string'

      ? signal

      : passwordOrSignal ?? signal


  return apiRequest<TokenResponse>(

    '/api/v1/auth/login',

    {

      method: 'POST',

      body: payload,

      signal: requestSignal,

    },

  )

}


// ==========================================================
// PATIENT KIOSK AUTHENTICATION
// ==========================================================

function kioskLogin(

  codeOrRequest:
    string | KioskLoginRequest,

  passwordOrSignal?:
    string | AbortSignal,

  signal?: AbortSignal,

): Promise<TokenResponse> {


  const payload: KioskLoginRequest =

    typeof codeOrRequest === 'string'

      ? {

          kiosk_code: codeOrRequest,

          password:

            typeof passwordOrSignal === 'string'

              ? passwordOrSignal

              : '',

        }

      : codeOrRequest


  const requestSignal =

    typeof passwordOrSignal === 'string'

      ? signal

      : passwordOrSignal ?? signal


  return apiRequest<TokenResponse>(

    '/api/v1/auth/kiosk/login',

    {

      method: 'POST',

      body: payload,

      signal: requestSignal,

    },

  )

}


// ==========================================================
// JWT TOKEN REFRESH
// ==========================================================

function refreshTokens(

  tokenOrRequest:
    string | RefreshRequest,

  signal?: AbortSignal,

): Promise<TokenResponse> {


  const payload: RefreshRequest =

    typeof tokenOrRequest === 'string'

      ? {

          refresh_token: tokenOrRequest,

        }

      : tokenOrRequest


  return apiRequest<TokenResponse>(

    '/api/v1/auth/refresh',

    {

      method: 'POST',

      body: payload,

      signal,

    },

  )

}


// ==========================================================
// AUTHENTICATED IDENTITY VERIFICATION
//
// IMPORTANT FIX:
//
// AuthProvider.tsx calls:
//
// hospitalApi.identity(token, signal, mode)
//
// Staff:
// GET /api/v1/auth/me
//
// Kiosk:
// GET /api/v1/auth/kiosk/me
//
// The previous implementation accepted only two
// arguments, causing TS2554 compilation errors.
//
// This implementation supports all three arguments
// and selects the correct authentication endpoint.
// ==========================================================

function getIdentity(

  token: string,

  signal?: AbortSignal,

  mode: string | null = 'staff',

): Promise<IdentityResponse> {


  // Reject unsupported authentication modes.
  //
  // Do not silently route an unknown mode
  // to the hospital staff endpoint.

  if (

    mode !== 'staff' &&

    mode !== 'kiosk'

  ) {

    throw new ApiError(

      400,

      'Unsupported authentication mode.',

      null,

      'INVALID_AUTH_MODE',

    )

  }


  // ======================================================
  // MODE-SPECIFIC IDENTITY ENDPOINT
  // ======================================================

  const endpoint =

    mode === 'kiosk'

      ? '/api/v1/auth/kiosk/me'

      : '/api/v1/auth/me'


  // ======================================================
  // VERIFY AUTHENTICATED BACKEND IDENTITY
  // ======================================================

  return apiRequest<IdentityResponse>(

    endpoint,

    {

      method: 'GET',

      token,

      signal,

      timeoutMs: 15000,

    },

  )

}


// ==========================================================
// SESSION LOGOUT AND TOKEN REVOCATION
// ==========================================================

function logout(

  token: string,

  signal?: AbortSignal,

): Promise<LogoutResponse> {


  return apiRequest<LogoutResponse>(

    '/api/v1/auth/logout',

    {

      method: 'POST',

      token,

      signal,

    },

  )

}


// ==========================================================
// BACKEND HEALTH CHECK
// ==========================================================

function health(

  signal?: AbortSignal,

): Promise<HealthResponse> {


  return apiRequest<HealthResponse>(

    '/health',

    {

      signal,

      timeoutMs: 10000,

    },

  )

}


// ==========================================================
// BACKEND READINESS CHECK
// ==========================================================

function readiness(

  signal?: AbortSignal,

): Promise<ReadinessResponse> {


  return apiRequest<ReadinessResponse>(

    '/ready',

    {

      signal,

      timeoutMs: 15000,

    },

  )

}


// ==========================================================
// CLINICAL OPTIONS
// ==========================================================

function clinicalOptions(

  token: string,

  signal?: AbortSignal,

): Promise<ClinicalOptionsResponse> {


  return apiRequest<ClinicalOptionsResponse>(

    '/api/v1/clinical/options',

    {

      method: 'GET',

      token,

      signal,

    },

  )

}


// ==========================================================
// HOSPITAL OPERATIONAL ANALYTICS
// ==========================================================

function operations(

  token: string,

  signal?: AbortSignal,

): Promise<OperationsResponse> {


  return apiRequest<OperationsResponse>(

    '/api/v1/scheduling/operations',

    {

      method: 'GET',

      token,

      signal,

    },

  )

}


// ==========================================================
// STAFF OPERATIONS
// ==========================================================

function staffOperations(

  token: string,

  signal?: AbortSignal,

): Promise<unknown> {


  return apiRequest<unknown>(

    '/api/v1/staff/operations',

    {

      method: 'GET',

      token,

      signal,

    },

  )

}


// ==========================================================
// PUBLIC HOSPITAL API CLIENT
//
// Compatibility aliases are retained for existing
// frontend components and authentication providers.
// ==========================================================

export const hospitalApi = {


  // ======================================================
  // BACKEND STATUS
  // ======================================================

  health,

  readiness,

  ready: readiness,

  getHealth: health,

  getReadiness: readiness,


  // ======================================================
  // HOSPITAL STAFF AUTHENTICATION
  // ======================================================

  login: staffLogin,

  staffLogin,

  loginStaff: staffLogin,


  // ======================================================
  // PATIENT KIOSK AUTHENTICATION
  // ======================================================

  kioskLogin,

  loginKiosk: kioskLogin,


  // ======================================================
  // AUTHENTICATED IDENTITY
  //
  // Both staff and kiosk authentication are supported
  // through the third mode argument.
  // ======================================================

  me: getIdentity,

  identity: getIdentity,

  getIdentity,

  getMe: getIdentity,

  staffMe: getIdentity,


  // ======================================================
  // TOKEN REFRESH
  // ======================================================

  refresh: refreshTokens,

  refreshTokens,

  refreshToken: refreshTokens,


  // ======================================================
  // SESSION TERMINATION
  // ======================================================

  logout,


  // ======================================================
  // CLINICAL INFORMATION
  // ======================================================

  clinicalOptions,

  getClinicalOptions: clinicalOptions,


  // ======================================================
  // HOSPITAL OPERATIONAL ANALYTICS
  // ======================================================

  operations,

  getOperations: operations,

  staffOperations,

  getStaffOperations: staffOperations,


  // ======================================================
  // GENERIC AUTHORIZED REQUEST
  // ======================================================

  request: apiRequest,

}


// ==========================================================
// DEFAULT EXPORT
// ==========================================================

export default hospitalApi