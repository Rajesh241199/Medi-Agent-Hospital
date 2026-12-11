import {
  useCallback,
  useEffect,
  useState,
} from 'react'

import {
  RefreshCw,
  Server,
} from 'lucide-react'

import { hospitalApi } from '../api/client'

import type {
  ReadinessResponse,
} from '../api/client'


interface BackendState {
  loading: boolean
  ready: boolean
  data: ReadinessResponse | null
}

export default function BackendStatus() {
  const [state, setState] =
    useState<BackendState>({
      loading: true,
      ready: false,
      data: null,
    })

  const refresh = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const data =
          await hospitalApi.readiness(signal)

        if (signal?.aborted) {
          return
        }

        setState({
          loading: false,

          ready:
            data.status === 'ready' &&
            data.services?.postgresql === 'available' &&
            data.services?.ollama === 'model_available' &&
            data.deployment === 'local' &&
            data.poc_mode === true,

          data,
        })

      } catch {
        if (signal?.aborted) {
          return
        }

        setState({
          loading: false,
          ready: false,
          data: null,
        })
      }
    },
    [],
  )

  useEffect(() => {
    const controller = new AbortController()

    void refresh(controller.signal)

    const timer = window.setInterval(
      () => void refresh(controller.signal),
      30000,
    )

    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [refresh])

  return (
    <div className="backend-status">

      <div className="backend-status-row">

        <Server size={17} />

        <span
          className={
            `status-dot ${
              state.ready
                ? 'status-online'
                : state.loading
                  ? 'status-checking'
                  : 'status-offline'
            }`
          }
        />

        <span
          role="status"
          className="backend-status-label"
        >
          {state.loading
            ? 'Checking backend'
            : state.ready
              ? 'Backend online'
              : 'Backend unavailable'}
        </span>

        <button
          type="button"
          className="icon-button"
          aria-label="Refresh backend status"
          title="Refresh backend status"
          onClick={() => void refresh()}
        >
          <RefreshCw size={16} />
        </button>

      </div>

      {state.ready && (
        <small>
          Local POC · {state.data?.model}
        </small>
      )}

      {!state.loading && !state.ready && (
        <small>
          Verify FastAPI, PostgreSQL and Ollama.
        </small>
      )}

    </div>
  )
}