import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/AuthProvider'
import type { IntakeSession } from '../api/intake'

type Knowledge = { answer: string; source: string | null }

export function KioskDemoAssistant({ session, disabled, onTranscript }: {
  session: IntakeSession
  disabled: boolean
  onTranscript: (value: string) => void
}) {
  const { authorized } = useAuth()
  const recorder = useRef<MediaRecorder | null>(null)
  const stream = useRef<MediaStream | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const alive = useRef(false)
  const [starting, setStarting] = useState(false)
  const [recording, setRecording] = useState(false)
  const [transcribing, setTranscribing] = useState(false)
  const [asking, setAsking] = useState(false)
  const [question, setQuestion] = useState('')
  const [knowledge, setKnowledge] = useState<Knowledge | null>(null)
  const [error, setError] = useState('')
  const root = '/api/v1/intake/' + encodeURIComponent(session.session_code)
  const intakeToken = session.intake_token

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      window.clearTimeout(timer.current)
      if (recorder.current?.state === 'recording') recorder.current.stop()
      stream.current?.getTracks().forEach(track => track.stop())
    }
  }, [])

  async function startRecording() {
    if (disabled || starting || recording || transcribing) return
    setStarting(true)
    setError('')
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
        throw new Error('Microphone recording is unavailable here. Use the keyboard.')
      }
      const microphone = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!alive.current) {
        microphone.getTracks().forEach(track => track.stop())
        return
      }
      stream.current = microphone
      const active = new MediaRecorder(microphone)
      recorder.current = active
      const chunks: Blob[] = []
      active.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      active.onstop = () => {
        microphone.getTracks().forEach(track => track.stop())
        window.clearTimeout(timer.current)
        if (!alive.current) return
        setRecording(false)
        setTranscribing(true)
        const audio = new Blob(chunks, { type: active.mimeType || 'audio/webm' })
        const form = new FormData()
        form.append('audio', audio, 'synthetic-intake')
        void authorized<{ transcript: string }>(root + '/demo-voice', {
          method: 'POST', body: form, intakeToken, timeoutMs: 60000,
        }).then(({ transcript }) => {
          if (!alive.current) return
          if (transcript.trim()) onTranscript(transcript)
          else setError('No speech was detected. Try again or type your response.')
        }).catch(reason => {
          if (alive.current) setError(reason instanceof Error ? reason.message : 'Unable to transcribe.')
        }).finally(() => {
          if (alive.current) setTranscribing(false)
        })
      }
      active.start()
      setRecording(true)
      timer.current = window.setTimeout(() => {
        if (active.state === 'recording') active.stop()
      }, 20000)
    } catch (reason) {
      stream.current?.getTracks().forEach(track => track.stop())
      if (alive.current) setError(reason instanceof Error ? reason.message : 'Unable to start recording.')
    } finally {
      if (alive.current) setStarting(false)
    }
  }

  async function ask() {
    if (question.trim().length < 3 || disabled || asking) return
    setAsking(true)
    setKnowledge(null)
    setError('')
    try {
      const result = await authorized<Knowledge>(root + '/demo-knowledge', {
        method: 'POST', body: { question: question.trim() }, intakeToken, timeoutMs: 60000,
      })
      if (alive.current) setKnowledge(result)
    } catch (reason) {
      if (alive.current) setError(reason instanceof Error ? reason.message : 'Document assistant unavailable.')
    } finally {
      if (alive.current) setAsking(false)
    }
  }

  return (
    <section className="panel" aria-label="Offline demo helpers">
      <h3>Offline demo helpers</h3>
      <p>Use only fictional details. Review the transcript before sending.</p>
      <button type="button" className="secondary-button"
        disabled={!recording && (disabled || starting || transcribing)}
        onClick={() => {
          if (recorder.current?.state === 'recording') recorder.current.stop()
          else void startRecording()
        }}>
        {recording ? 'Stop recording' : transcribing ? 'Transcribing…' : starting ? 'Opening microphone…' : 'Record response'}
      </button>
      <label className="form-group">
        Question about the synthetic visitor guide
        <input maxLength={300} value={question} onChange={event => setQuestion(event.target.value)}
          placeholder="Where do I check in?" disabled={disabled || asking} />
      </label>
      <button type="button" className="secondary-button" onClick={() => void ask()}
        disabled={disabled || asking || question.trim().length < 3}>
        {asking ? 'Searching…' : 'Ask guide'}
      </button>
      {knowledge && <div role="status"><p>{knowledge.answer}</p>{knowledge.source && <small>Source: {knowledge.source}</small>}</div>}
      {error && <p role="alert">{error}</p>}
    </section>
  )
}