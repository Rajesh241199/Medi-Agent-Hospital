"""MediAgent synthetic POC: scheduling recovery and patient confirmation.
Run from frontend with the local backend running on port 8001.
Only updates frontend files. Backs up outside project and rolls back on validation failure.
"""
from pathlib import Path
from datetime import datetime
import ast
import json
import os
import shutil
import subprocess
import sys
from urllib.request import urlopen

HELPERS = "\n// Recovery rules for the actual negotiation_service.view() response.\n// Booking state and current negotiation state are intentionally distinct.\nexport function consultationStartMode(\n  value: unknown,\n  caseId: string,\n): 'new' | 'restart' | null {\n  const root = asRecord(value)\n  if (!root || identifier(root.case_id) !== caseId ||\n      root.booking_state !== 'reviewed' ||\n      root.pending_approval_id !== null || root.appointment_id !== null) return null\n  const summary = asRecord(root.clinical_summary)\n  if (summary?.intake_status !== 'awaiting_review' ||\n      summary.patient_confirmed !== true) return null\n  if (root.state === 'reviewed' && root.consultation === null) return 'new'\n  if ((root.state === 'manual_intervention_required' || root.state === 'expired') &&\n      caseConsultationId(root, caseId)) return 'restart'\n  return null\n}\n\nfunction timestampMs(value: unknown): number | null {\n  return typeof value === 'string' && hasExplicitTimezone(value)\n    ? Date.parse(value) : null\n}\n\nexport function expiredConsultationContext(\n  value: unknown,\n  caseId: string,\n  now = Date.now(),\n): WorkflowContext | null {\n  const root = asRecord(value)\n  if (!root || identifier(root.case_id) !== caseId ||\n      !['awaiting_doctor_acceptance', 'awaiting_slot_approval',\n        'awaiting_patient_confirmation'].includes(String(root.state))) return null\n  const consultationId = caseConsultationId(root, caseId)\n  const deadline = timestampMs(asRecord(root.consultation)?.deadline)\n  if (!consultationId || deadline === null || deadline > now) return null\n  return { case_id: caseId, consultation_id: consultationId }\n}\n\nexport function patientConfirmationEligible(\n  value: unknown,\n  expected: WorkflowContext,\n  now = Date.now(),\n): boolean {\n  const root = asRecord(value)\n  if (!root || root.state !== 'awaiting_patient_confirmation' ||\n      asRecord(root.consultation)?.decision !== 'accepted' ||\n      !expected.consultation_id || !Array.isArray(root.proposals)) return false\n  const verified = verifyCaseProposal(value, expected)\n  if (!verified || verified.data.state !== 'doctor_accepted') return false\n  // Backend orders proposals by sequence and only accepts the latest one.\n  const last = asRecord(root.proposals[root.proposals.length - 1])\n  if (identifier(last?.id) !== expected.proposal_id) return false\n  const expiry = timestampMs(verified.data.expires_at)\n  const deadline = timestampMs(asRecord(root.consultation)?.deadline)\n  const start = timestampMs(verified.data.starts_at)\n  const end = timestampMs(verified.data.ends_at)\n  return expiry !== null && deadline !== null && start !== null && end !== null &&\n    expiry > now && deadline > now && start > now && end > start\n}\n"

TESTS = "\n// Recovery and patient confirmation guards use the exact backend states.\ndescribe('Scheduling recovery and patient confirmation', () => {\n  const now = Date.parse('2026-12-07T12:00:00Z')\n  const base = {\n    case_id: 38, booking_state: 'reviewed', state: 'reviewed',\n    pending_approval_id: null, appointment_id: null, consultation: null,\n    clinical_summary: { intake_status: 'awaiting_review', patient_confirmed: true },\n    proposals: [],\n  }\n  const consultation = { id: 39, doctor_id: 5, decision: 'accepted',\n    deadline: '2026-12-07T12:15:00Z' }\n  const proposal = { id: 38, state: 'doctor_accepted',\n    expires_at: '2026-12-07T12:15:00Z', starts_at: '2026-12-08T03:30:00Z',\n    ends_at: '2026-12-08T03:45:00Z' }\n  const active = { ...base, state: 'awaiting_patient_confirmation', consultation,\n    proposals: [proposal] }\n  const expected = { case_id: '38', consultation_id: '39', proposal_id: '38' }\n  it('allows a new reviewed case', () => {\n    expect(consultationStartMode(base, '38')).toBe('new')\n  })\n  it('restarts a manual case without resetting the booking state', () => {\n    expect(consultationStartMode({ ...active, state: 'manual_intervention_required' }, '38')).toBe('restart')\n    expect(consultationStartMode({ ...active, state: 'expired' }, '38')).toBe('restart')\n  })\n  it('blocks open negotiations, mismatches, bookings and pending approvals', () => {\n    expect(consultationStartMode(active, '38')).toBeNull()\n    expect(consultationStartMode(base, '39')).toBeNull()\n    expect(consultationStartMode({ ...base, booking_state: 'booked' }, '38')).toBeNull()\n    expect(consultationStartMode({ ...base, pending_approval_id: 4 }, '38')).toBeNull()\n    expect(consultationStartMode({ ...base, clinical_summary: { intake_status: 'urgent_handoff', patient_confirmed: true } }, '38')).toBeNull()\n  })\n  it('exposes expiry only for an overdue active request with verified IDs', () => {\n    expect(expiredConsultationContext(active, '38', now)).toBeNull()\n    expect(expiredConsultationContext(active, '38', now + 15 * 60 * 1000)).toEqual({ case_id: '38', consultation_id: '39' })\n    expect(expiredConsultationContext({ ...active, state: 'manual_intervention_required' }, '38', now + 9999999)).toBeNull()\n    expect(expiredConsultationContext(active, '99', now + 9999999)).toBeNull()\n  })\n  it('allows the actual doctor_accepted state with a valid deadline', () => {\n    expect(patientConfirmationEligible(active, expected, now)).toBe(true)\n  })\n  it('blocks pending, expired, superseded and missing-deadline proposals', () => {\n    for (const state of ['pending', 'expired', 'doctor_rejected', 'booked']) {\n      expect(patientConfirmationEligible({ ...active, proposals: [{ ...proposal, state }] }, expected, now)).toBe(false)\n    }\n    expect(patientConfirmationEligible(active, expected, now + 15 * 60 * 1000)).toBe(false)\n    expect(patientConfirmationEligible({ ...active, proposals: [proposal, { ...proposal, id: 40 }] }, expected, now)).toBe(false)\n    expect(patientConfirmationEligible({ ...active, proposals: [{ ...proposal, expires_at: null }] }, expected, now)).toBe(false)\n    expect(patientConfirmationEligible(active, { ...expected, consultation_id: '38' }, now)).toBe(false)\n    expect(patientConfirmationEligible({ ...active, state: 'manual_intervention_required' }, expected, now)).toBe(false)\n  })\n  it('maps expiry only to the exact authorized clinical assistant operation', () => {\n    const expire: HospitalOperation = { ...doctorPending, method: 'POST',\n      path: '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/expire',\n      roles: ['clinical_assistant'] }\n    const contract = { ...testContract, operations: [expire] }\n    expect(resolveBusinessAction(contract, 'expireConsultation', 'clinical_assistant')).toEqual(expire)\n    expect(resolveBusinessAction(contract, 'expireConsultation', 'doctor')).toBeNull()\n    expect(resolveBusinessAction({ ...contract, operations: [expire, expire] }, 'expireConsultation', 'clinical_assistant')).toBeNull()\n  })\n})\n"

PAGE = Path('src/pages/ClinicalAssistantPage.tsx')
API = Path('src/api/staffScheduling.ts')
MAP = Path('src/api/scheduling.ts')
TEST = Path('src/tests/staffScheduling.test.ts')
CONTRACT = Path('public/hospital-contract.json')
EXPIRE = '/api/v1/scheduling/cases/{case_id}/consultations/{consultation_id}/expire'
START = '/api/v1/scheduling/cases/{case_id}/consultations'
PATIENT = START + '/{consultation_id}/proposals/{proposal_id}/patient-decision'


def replace(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError('Expected one source anchor, found %s: %s' % (source.count(old), old[:120]))
    return source.replace(old, new, 1)


def transform(sources):
    result = dict(sources)
    a = sources[API]
    if 'export function consultationStartMode(' in a:
        raise RuntimeError('Recovery helpers already present; refusing to apply twice.')
    result[API] = a + HELPERS
    m = sources[MAP]
    m = replace(m, "  | 'requestConsultation'\n", "  | 'requestConsultation'\n  | 'expireConsultation'\n")
    m = replace(m, '  consultationDecision: {', "  expireConsultation: {\n    roles: ['clinical_assistant'],\n    path: '" + EXPIRE + "',\n  },\n\n  consultationDecision: {")
    result[MAP] = m
    t = sources[TEST]
    t = replace(t, '  verifyCaseProposal,\n', '  verifyCaseProposal,\n  consultationStartMode,\n  expiredConsultationContext,\n  patientConfirmationEligible,\n')
    result[TEST] = t + TESTS
    s = sources[PAGE]
    s = replace(s, '  hasExplicitTimezone,\n', '  consultationStartMode,\n  expiredConsultationContext,\n  patientConfirmationEligible,\n')
    s = replace(s, '''  const caseReadyForConsultation =
    currentCaseRow !== undefined &&
    recordState(currentCaseRow) === 'reviewed' &&
    !cases.loading &&
    !cases.error

''', '')
    s = replace(s, '  const proposalRecords =\n', '''  // Re-evaluate deadline guards even between network refreshes.
  const [clock, setClock] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])

  const caseSnapshotReady = caseDetailVerified && caseStillAvailable &&
    currentCaseRow !== undefined && !caseDetail.loading && !caseDetail.error &&
    !cases.loading && !cases.error

  const startMode = caseSnapshotReady
    ? consultationStartMode(caseDetail.data, selectedCase.case_id)
    : null
  const caseReadyForConsultation = startMode !== null
  const expiryContext = caseSnapshotReady
    ? expiredConsultationContext(caseDetail.data, selectedCase.case_id, clock)
    : null

  const proposalRecords =
''')
    start = s.index('  const doctorApprovedProposal =')
    end = s.index('  function refreshAll()', start)
    s = s[:start] + '''  const canConfirmPatient = Boolean(
    caseSnapshotReady && selectedProposalRecord &&
    patientConfirmationEligible(caseDetail.data, selectedProposalRecord.context, clock),
  )

''' + s[end:]
    s = replace(s, '      {selectedCase.case_id &&\n        selectedDoctorEligible &&', '''      {startMode === 'restart' && (
        <div className="hospital-notice">
          Previous scheduling negotiation has ended. Select an eligible
          specialist to restart. Earlier approvals cannot be reused.
        </div>
      )}

      {expiryContext && !urgentPatient && (
        <ActionCard
          key={`expire:${expiryContext.case_id}:${expiryContext.consultation_id}`}
          title="Process expired scheduling request"
          description="The approval deadline has passed. Record expiry through the authorized backend workflow before restarting."
          contract={contract}
          operation={resolveBusinessAction(contract, 'expireConsultation', 'clinical_assistant')}
          context={expiryContext}
          onSuccess={() => {
            setSelectedDoctor('')
            setSelectedProposal({})
            refreshAll()
          }}
        />
      )}

      {selectedCase.case_id &&
        selectedDoctorEligible &&''')
    s = replace(s, '            title="Send consultation request"\n            description="Request the doctor\'s consultation acceptance. No appointment time is approved at this stage."', '''            key={`${selectedCase.case_id}:${startMode}:${selectedDoctor}`}
            title={startMode === 'restart' ? 'Restart scheduling' : 'Send consultation request'}
            description="Request the doctor's consultation acceptance. No appointment time is approved at this stage."''')
    s = replace(s, '              ...selectedCase,\n              doctor_id: selectedDoctor,', '              case_id: selectedCase.case_id,\n              doctor_id: selectedDoctor,')
    s = replace(s, "              setSelectedDoctor('')\n              refreshAll()", "              setSelectedDoctor('')\n              setSelectedProposal({})\n              refreshAll()")
    s = replace(s, '      {selectedProposalRecord && !urgentPatient && (', '''      {selectedProposalRecord && !canConfirmPatient && (
        <div className="hospital-notice">
          This proposal is read-only. Patient availability can be recorded
          only for the current doctor-approved proposal before its deadline.
        </div>
      )}

      {selectedProposalRecord && canConfirmPatient && !urgentPatient && (''')
    s = replace(s, '''          disabled={
            caseDetail.loading ||
            Boolean(caseDetail.error) ||
            !caseDetailVerified ||
            !doctorApprovedProposal ||
            !proposalNotExpired ||
            !hasExplicitTimezone(proposalStart)
          }''', '''          disabled={!canConfirmPatient}''')
    result[PAGE] = s
    c = json.loads(sources[CONTRACT])
    rows = [o for o in c['operations'] if o['path'] == EXPIRE and o['method'] == 'POST']
    if len(rows) != 1 or rows[0].get('body') is not None:
        raise RuntimeError('Expected exactly one existing bodyless expiry contract operation.')
    if set(rows[0].get('roles', [])) - {'clinical_assistant'}:
        raise RuntimeError('Unexpected expiry role mapping; inspect rather than overwriting.')
    rows[0]['roles'] = ['clinical_assistant']
    for path in (START, PATIENT):
        matches = [o for o in c['operations'] if o['path'] == path and o['method'] == 'POST' and 'clinical_assistant' in o.get('roles', [])]
        if len(matches) != 1:
            raise RuntimeError('Existing clinical assistant contract mapping missing: ' + path)
    result[CONTRACT] = json.dumps(c, indent=2, ensure_ascii=False) + '\n'
    return result


def verify_backend():
    # Verify role in the local source rather than inferring it from OpenAPI.
    route = Path('../backend/app/api/scheduling.py')
    tree = ast.parse(route.read_text(encoding='utf-8-sig'))
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'expire']
    if len(funcs) != 1:
        raise RuntimeError('Cannot verify expiry handler in backend source.')
    fn = funcs[0]
    roles = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'staff']
    if len(roles) != 1 or len(roles[0].args) != 3 or not isinstance(roles[0].args[2], ast.Constant) or roles[0].args[2].value != 'clinical_assistant':
        raise RuntimeError('Expiry backend role differs from expected clinical assistant.')
    service = Path('../backend/app/services/negotiation_service.py').read_text(encoding='utf-8-sig')
    svc = ast.parse(service)
    states = next((ast.literal_eval(n.value) for n in svc.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'OPEN' for t in n.targets)), None)
    if states != {'awaiting_doctor_acceptance', 'awaiting_slot_approval', 'awaiting_patient_confirmation', 'checking_calendar'}:
        raise RuntimeError('Backend OPEN states differ from reviewed implementation.')
    base = 'http://127.0.0.1:8001'
    with urlopen(base + '/ready', timeout=10) as r:
        ready = json.load(r)
    if ready.get('status') != 'ready' or ready.get('poc_mode') is not True:
        raise RuntimeError('Backend is not ready in local synthetic POC mode.')
    with urlopen(base + '/openapi.json', timeout=10) as r:
        spec = json.load(r)
    for path in (EXPIRE, START, PATIENT):
        op = spec.get('paths', {}).get(path, {}).get('post')
        if not isinstance(op, dict):
            raise RuntimeError('Live API route missing: ' + path)
        if path == EXPIRE and op.get('requestBody'):
            raise RuntimeError('Expiry endpoint unexpectedly requires a body.')
    print('PASS: local POC readiness, live routes and expiry role verified.', flush=True)


def run(command):
    print('Running: ' + ' '.join(command), flush=True)
    if os.name == 'nt':
        command = ['cmd.exe', '/d', '/c', *command]
    subprocess.run(command, check=True)


def main():
    verify_backend()
    paths = [PAGE, API, MAP, TEST, CONTRACT]
    original = {p: p.read_bytes() for p in paths}
    updated = transform({p: b.decode('utf-8-sig').replace('\r\n', '\n') for p, b in original.items()})
    backup = Path.home() / 'MediAgent-Hospital-AI-integration-backups' / ('recovery-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    for p, data in original.items():
        dest = backup / p
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    print('Backup: ' + str(backup), flush=True)
    try:
        for p, source in updated.items():
            p.write_text(source, encoding='utf-8')
        run(['npx', '--no-install', 'tsc', '--noEmit', '-p', 'tsconfig.app.json'])
        run(['npm', 'run', 'test', '--', 'src/tests'])
        run(['npm', 'run', 'build'])
    except BaseException:
        for p, data in original.items():
            p.write_bytes(data)
        print('VALIDATION FAILED - original source files restored.', flush=True)
        raise
    print('SCHEDULING RECOVERY UPDATE VALIDATED', flush=True)
    print('No database records, backend authorization or deadlines modified.', flush=True)
    print('Live browser verification is required. Restart the frontend and refresh.', flush=True)


if __name__ == '__main__':
    main()
