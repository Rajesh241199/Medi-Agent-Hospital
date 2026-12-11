// ==========================================================
// MEDIAGENT HOSPITAL AI
// Authentication and Session Management
// ==========================================================

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react'

import type {
  ReactNode,
} from 'react'

import {
  ApiError,
  apiRequest,
  hospitalApi,
} from '../api/client'

import type {
  RequestOptions,
} from '../api/client'

import {
  parseIdentity,
} from './roles'

import type {
  Identity,
} from './roles'


// ==========================================================
// AUTHENTICATION TYPES
// ==========================================================

export type LoginMode =
  | 'staff'
  | 'kiosk'


interface Session {
  token: string
  identity: Identity
}


export type AuthorizedOptions =
  Omit<RequestOptions, 'token'>


interface AuthContextValue {

  identity: Identity | null

  notice: string | null

  login: (
    mode: LoginMode,
    username: string,
    password: string,
  ) => Promise<Identity>

  logout: () => Promise<void>

  authorized: <T>(
    path: string,
    options?: AuthorizedOptions,
  ) => Promise<T>
}


// ==========================================================
// AUTHENTICATION CONTEXT
// ==========================================================

const AuthContext =
  createContext<AuthContextValue | null>(null)


// Backend session verification every 30 seconds.

const SESSION_CHECK_MS = 30000


// Kiosk inactivity timeout: 5 minutes.

const KIOSK_IDLE_MS = 5 * 60 * 1000


// ==========================================================
// AUTHENTICATION PROVIDER
// ==========================================================

export function AuthProvider({
  children,
}: {
  children: ReactNode
}) {

  // --------------------------------------------------------
  // Authentication state
  // --------------------------------------------------------

  const [session, setSession] =
    useState<Session | null>(null)


  const [notice, setNotice] =
    useState<string | null>(null)


  // Keep authentication tokens in memory only.

  const sessionRef =
    useRef<Session | null>(null)


  // Prevent concurrent login requests.

  const loginBusy =
    useRef(false)


  // ========================================================
  // CLEAR AUTHENTICATED SESSION
  // ========================================================

  const clearSession = useCallback(

    (
      token: string,
      message?: string,
    ) => {

      // Prevent outdated requests from clearing
      // a newly authenticated session.

      if (
        sessionRef.current?.token !== token
      ) {
        return
      }


      sessionRef.current = null

      setSession(null)

      setNotice(message ?? null)
    },

    [],
  )


  // ========================================================
  // STAFF AND KIOSK LOGIN
  // ========================================================

  const login = useCallback(

    async (
      mode: LoginMode,
      username: string,
      password: string,
    ): Promise<Identity> => {

      // ----------------------------------------------------
      // Prevent duplicate login attempts
      // ----------------------------------------------------

      if (
        loginBusy.current ||
        sessionRef.current
      ) {

        throw new Error(
          'An authentication operation is already active.',
        )
      }


      loginBusy.current = true

      let token: string | null = null


      try {

        // --------------------------------------------------
        // Step 1: Authenticate credentials
        // --------------------------------------------------

        const response =
          mode === 'staff'

            ? await hospitalApi.staffLogin(
                username,
                password,
              )

            : await hospitalApi.kioskLogin(
                username,
                password,
              )


        // --------------------------------------------------
        // Step 2: Validate authentication response
        // --------------------------------------------------

        if (

          typeof response.access_token !== 'string' ||

          !response.access_token

        ) {

          throw new Error(
            'Backend did not return a valid session.',
          )
        }


        token = response.access_token


        // --------------------------------------------------
        // Step 3: Verify authenticated backend identity
        //
        // FIX:
        // Staff accounts use /auth/me.
        // Kiosk accounts use /auth/kiosk/me.
        // --------------------------------------------------

        const responseIdentity =
          await hospitalApi.identity(

            token,

            undefined,

            mode,
          )


        const identity =
          parseIdentity(responseIdentity)


        // --------------------------------------------------
        // Step 4: Reject unsupported backend identities
        // --------------------------------------------------

        if (!identity) {

          throw new Error(
            'The backend returned an unsupported identity.',
          )
        }


        // --------------------------------------------------
        // Step 5: Enforce staff and kiosk separation
        // --------------------------------------------------

        if (

          (mode === 'kiosk') !==

          (identity.role === 'kiosk')

        ) {

          throw new Error(
            'This account cannot access the selected login mode.',
          )
        }


        // --------------------------------------------------
        // Step 6: Establish authenticated session
        // --------------------------------------------------

        const nextSession: Session = {

          token,

          identity,
        }


        sessionRef.current =
          nextSession


        setSession(nextSession)

        setNotice(null)


        return identity


      } catch (error) {

        // If credentials were accepted but subsequent
        // identity verification failed, revoke the token.

        if (token) {

          try {

            await hospitalApi.logout(token)

          } catch {

            setNotice(
              'Login verification failed. Backend session cleanup could not be confirmed.',
            )
          }
        }


        throw error


      } finally {

        loginBusy.current = false
      }
    },

    [],
  )


  // ========================================================
  // LOGOUT AND SESSION REVOCATION
  // ========================================================

  const logout = useCallback(

    async () => {

      const current =
        sessionRef.current


      if (!current) {
        return
      }


      // Remove protected content from the browser
      // immediately before contacting the backend.

      clearSession(current.token)


      try {

        await hospitalApi.logout(
          current.token,
        )


      } catch {

        if (!sessionRef.current) {

          setNotice(
            'This browser has signed out, but backend session revocation could not be confirmed.',
          )
        }
      }
    },

    [clearSession],
  )


  // ========================================================
  // AUTHORIZED API REQUESTS
  // ========================================================

  const authorized = useCallback(

    async <T,>(

      path: string,

      options: AuthorizedOptions = {},

    ): Promise<T> => {

      const current =
        sessionRef.current


      // Reject requests without authentication.

      if (!current) {

        throw new ApiError(
          401,
          'Please sign in first.',
        )
      }


      try {

        const result =
          await apiRequest<T>(

            path,

            {
              ...options,

              token: current.token,
            },
          )


        // Prevent responses belonging to an expired
        // or previous user session from being returned.

        if (

          sessionRef.current?.token !==
          current.token

        ) {

          throw new ApiError(
            401,
            'This session is no longer active.',
          )
        }


        return result


      } catch (error) {

        // An unauthorized response invalidates
        // the current browser session.

        if (

          error instanceof ApiError &&

          error.status === 401

        ) {

          clearSession(

            current.token,

            'Your session has expired. Please sign in again.',
          )
        }


        throw error
      }
    },

    [clearSession],
  )


  // ========================================================
  // PERIODIC BACKEND SESSION VERIFICATION
  // ========================================================

  useEffect(() => {

    if (!session) {
      return
    }


    const token =
      session.token


    const controller =
      new AbortController()


    let checking = false


    // ------------------------------------------------------
    // Determine correct identity endpoint
    // ------------------------------------------------------

    const mode: LoginMode =

      session.identity.role === 'kiosk'

        ? 'kiosk'

        : 'staff'


    // ------------------------------------------------------
    // Verify active backend session
    // ------------------------------------------------------

    const checkSession = async () => {

      if (checking) {
        return
      }


      checking = true


      try {

        // FIX:
        // Kiosk sessions must never use the staff-only
        // /auth/me endpoint during periodic verification.

        const payload =
          await hospitalApi.identity(

            token,

            controller.signal,

            mode,
          )


        const currentIdentity =
          parseIdentity(payload)


        // Reject changed or unsupported permissions.

        if (

          !controller.signal.aborted &&

          (

            !currentIdentity ||

            currentIdentity.role !==
              session.identity.role

          )

        ) {

          clearSession(

            token,

            'Your account permissions have changed. Sign in again.',
          )
        }


      } catch (error) {

        if (

          !controller.signal.aborted &&

          error instanceof ApiError &&

          [401, 403].includes(error.status)

        ) {

          clearSession(

            token,

            'Your session is no longer authorized.',
          )
        }

        // Temporary network errors do not prove
        // the backend session has been revoked.


      } finally {

        checking = false
      }
    }


    // ------------------------------------------------------
    // Start periodic verification
    // ------------------------------------------------------

    const interval =
      window.setInterval(

        () => void checkSession(),

        SESSION_CHECK_MS,
      )


    // ------------------------------------------------------
    // Cleanup when session changes or component unmounts
    // ------------------------------------------------------

    return () => {

      controller.abort()

      window.clearInterval(interval)
    }

  }, [session, clearSession])


  // ========================================================
  // KIOSK INACTIVITY PROTECTION
  // ========================================================

  useEffect(() => {

    // Staff sessions are not affected by
    // the kiosk-specific inactivity timeout.

    if (
      session?.identity.role !== 'kiosk'
    ) {
      return
    }


    let timer: number


    // Reset the timeout whenever the kiosk is used.

    const resetTimer = () => {

      window.clearTimeout(timer)


      timer = window.setTimeout(

        () => void logout(),

        KIOSK_IDLE_MS,
      )
    }


    resetTimer()


    // Monitor touchscreen, mouse and keyboard activity.

    window.addEventListener(

      'pointerdown',

      resetTimer,
    )


    window.addEventListener(

      'keydown',

      resetTimer,
    )


    return () => {

      window.clearTimeout(timer)


      window.removeEventListener(

        'pointerdown',

        resetTimer,
      )


      window.removeEventListener(

        'keydown',

        resetTimer,
      )
    }

  }, [session, logout])


  // ========================================================
  // CONTEXT PROVIDER
  // ========================================================

  return (

    <AuthContext.Provider

      value={{

        identity:
          session?.identity ?? null,

        notice,

        login,

        logout,

        authorized,
      }}

    >

      {children}

    </AuthContext.Provider>
  )
}


// ==========================================================
// AUTHENTICATION HOOK
// ==========================================================

export function useAuth(): AuthContextValue {

  const context =
    useContext(AuthContext)


  if (!context) {

    throw new Error(
      'useAuth must be used within AuthProvider.',
    )
  }


  return context
}