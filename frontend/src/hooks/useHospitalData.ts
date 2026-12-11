import {
  useCallback,
  useEffect,
  useState,
} from 'react'

import { useAuth } from '../auth/AuthProvider'

interface DataState<T> {
  data: T | null
  loading: boolean
  error: string | null
  updatedAt: string | null
}

export function useHospitalData<T>(
  endpoint: string | null,
  pollingMs = 0,
) {

  const { authorized } = useAuth()

  const [revision, setRevision] =
    useState(0)

  const [state, setState] =
    useState<DataState<T>>({
      data: null,
      loading: Boolean(endpoint),
      error: null,
      updatedAt: null,
    })

  const refresh = useCallback(() => {
    setRevision(value => value + 1)
  }, [])

  useEffect(() => {

    if (!endpoint) {
      return
    }

    const controller =
      new AbortController()

    let running = false

    setState({
      data: null,
      loading: true,
      error: null,
      updatedAt: null,
    })

    async function load() {

      if (
        running ||
        controller.signal.aborted ||
        !endpoint
      ) {
        return
      }

      running = true

      try {

        const data =
          await authorized<T>(
            endpoint,
            {
              signal: controller.signal,
              timeoutMs: 20000,
            },
          )

        if (!controller.signal.aborted) {

          setState({
            data,
            loading: false,
            error: null,
            updatedAt: new Date().toISOString(),
          })
        }

      } catch (error) {

        if (!controller.signal.aborted) {

          setState({
            data: null,
            loading: false,

            error:
              error instanceof Error
                ? error.message
                : 'Unable to load hospital data.',

            updatedAt: null,
          })
        }

      } finally {
        running = false
      }
    }

    void load()

    const timer =
      pollingMs > 0
        ? window.setInterval(
            () => void load(),
            pollingMs,
          )
        : null

    return () => {

      controller.abort()

      if (timer !== null) {
        window.clearInterval(timer)
      }
    }

  }, [
    endpoint,
    authorized,
    revision,
    pollingMs,
  ])

  if (!endpoint) {

    return {
      data: null,
      loading: false,
      error: null,
      updatedAt: null,
      refresh,
    }
  }

  return {
    ...state,
    refresh,
  }
}