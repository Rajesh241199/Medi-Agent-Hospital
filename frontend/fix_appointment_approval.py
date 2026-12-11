"""MediAgent synthetic POC: repair stage-2 proposal context, with rollback.
Run from the frontend folder. No backend/database writes or API decisions.
"""
from pathlib import Path
from datetime import datetime
import os
import subprocess
import sys

MARKER = 'Verified stage-two proposal context'
API = Path('src/api/staffScheduling.ts')
PAGE = Path('src/pages/DoctorPage.tsx')
CLINICAL = Path('src/pages/ClinicalAssistantPage.tsx')
TEST = Path('src/tests/staffScheduling.test.ts')


def replace_once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f'Expected exactly one source anchor: {label}. No changes applied.')
    return source.replace(old, new, 1)

HELPER = '''// Verified stage-two proposal context
// The case snapshot exposes one current consultation and its proposals.
// Never use the case ID or proposal ID as a consultation ID.
function caseConsultationId(
  row: JsonRecord,
  caseId: string,
): string | null {
  const current = asRecord(row.consultation)
  if (!current) return null
  const id = identifier(current.id)
  const explicit = identifier(current.consultation_id)
  if (current.id != null && !id) return null
  if (current.consultation_id != null && !explicit) return null
  if (id && explicit && id !== explicit) return null
  const resolved = explicit ?? id
  if (!resolved) return null
  if (row.consultation_id != null &&
      identifier(row.consultation_id) !== resolved) return null
  if (current.case_id != null &&
      identifier(current.case_id) !== caseId) return null
  const alternate = asRecord(row.current_consultation)
  if (alternate &&
      (identifier(alternate.consultation_id) ?? identifier(alternate.id)) !== resolved) {
    return null
  }
  return resolved
}

// Resolve only an exact, unique proposal in the authorized case snapshot.
// For a sibling proposal without a foreign key, the case snapshot's
// current-consultation scope is required; conflicting IDs fail closed.
export function verifyCaseProposal(
  value: unknown,
  expected: WorkflowContext,
): SchedulingRecord | null {
  const root = asRecord(value)
  if (!root || !expected.case_id || !expected.proposal_id ||
      identifier(root.case_id) !== expected.case_id ||
      !Array.isArray(root.proposals)) return null
  const consultationId = caseConsultationId(root, expected.case_id)
  if (!consultationId ||
      (expected.consultation_id && expected.consultation_id !== consultationId)) {
    return null
  }
  const current = asRecord(root.consultation)
  if (expected.doctor_id &&
      identifier(current?.doctor_id) !== expected.doctor_id) return null
  const matches = root.proposals.map(asRecord).filter(row => row && (
    identifier(row.proposal_id) === expected.proposal_id ||
    identifier(row.id) === expected.proposal_id
  ))
  if (matches.length !== 1) return null
  const row = matches[0]
  if (!row) return null
  if (row.id != null && identifier(row.id) !== expected.proposal_id) return null
  if (row.proposal_id != null &&
      identifier(row.proposal_id) !== expected.proposal_id) return null
  if (row.case_id != null && identifier(row.case_id) !== expected.case_id) return null
  if (row.consultation_id != null &&
      identifier(row.consultation_id) !== consultationId) return null
  if (row.doctor_id != null &&
      identifier(row.doctor_id) !== identifier(current?.doctor_id)) return null
  const context = contextFromRecord(row, 'proposal')
  context.case_id = expected.case_id
  context.consultation_id = consultationId
  const summary = asRecord(root.clinical_summary)
  const visit = identifier(summary?.visit_code)
  if (expected.visit_code && visit !== expected.visit_code) return null
  if (row.visit_code != null && identifier(row.visit_code) !== visit) return null
  if (visit) context.visit_code = visit
  return { key: `proposal:${expected.proposal_id}`, kind: 'proposal', context, data: row }
}

'''

TESTS = '''

describe('Verified stage-two proposal context', () => {
  const snapshot = {
    case_id: 38,
    consultation: { id: 39, doctor_id: 5, decision: 'accepted' },
    clinical_summary: { visit_code: 'VIS-SYNTHETIC-38' },
    proposals: [{
      id: 38,
      state: 'pending',
      starts_at: '2026-12-08T03:30:00Z',
      ends_at: '2026-12-08T03:45:00Z',
      expires_at: '2026-12-07T12:37:00Z',
    }],
  }
  const expected = { case_id: '38', proposal_id: '38' }

  it('preserves distinct case, consultation and proposal IDs in the inbox', () => {
    const parsed = parseSchedulingResponse({ requests: [snapshot] })
    const proposal = parsed.records.find(row => row.kind === 'proposal')
    expect(proposal?.context).toMatchObject({
      case_id: '38', consultation_id: '39', proposal_id: '38',
    })
  })

  it('resolves a missing inbox consultation ID from exact case detail', () => {
    const proposal = verifyCaseProposal(snapshot, expected)
    expect(proposal?.context).toMatchObject({
      case_id: '38', consultation_id: '39', proposal_id: '38',
      visit_code: 'VIS-SYNTHETIC-38',
    })
    expect(appointmentStart(proposal!.data)).toBe('2026-12-08T03:30:00Z')
  })

  it('rejects stale consultation, wrong case, wrong proposal and wrong visit', () => {
    for (const context of [
      { ...expected, consultation_id: '37' },
      { ...expected, case_id: '37' },
      { ...expected, proposal_id: '99' },
      { ...expected, visit_code: 'VIS-OTHER' },
      { ...expected, doctor_id: '6' },
    ]) expect(verifyCaseProposal(snapshot, context)).toBeNull()
  })

  it('rejects an explicit conflicting proposal foreign key', () => {
    const bad = { ...snapshot, proposals: [{ ...snapshot.proposals[0], consultation_id: 37 }] }
    expect(verifyCaseProposal(bad, expected)).toBeNull()
    expect(parseSchedulingResponse({ requests: [bad] }).records.some(
      row => row.kind === 'proposal',
    )).toBe(false)
  })

  it('rejects missing or ambiguous consultation and duplicate proposal identities', () => {
    expect(verifyCaseProposal({ ...snapshot, consultation: null }, expected)).toBeNull()
    expect(verifyCaseProposal({ ...snapshot, consultation: { id: 39, consultation_id: 40 } }, expected)).toBeNull()
    expect(verifyCaseProposal({ ...snapshot, proposals: [...snapshot.proposals, ...snapshot.proposals] }, expected)).toBeNull()
  })

  it('preserves verified context for subsequent patient confirmation', () => {
    const detail = { ...snapshot, proposals: [{ ...snapshot.proposals[0], state: 'doctor_approved' }] }
    const proposal = parseSchedulingResponse(detail, 'case').records.find(row => row.kind === 'proposal')
    expect(proposal?.context).toMatchObject({ ...expected, consultation_id: '39' })
  })
})
'''


def patch_api(s):
    if MARKER in s:
        return s
    s = replace_once(s, 'export function parseSchedulingResponse(', HELPER + 'export function parseSchedulingResponse(', 'shared proposal verifier')
    # Only enrich direct proposal children of the case snapshot. Keep the
    # existing parent-conflict checks for all other records.
    s = replace_once(s, '''              childKind,
              context,
              depth + 1,''', '''              childKind,
              kind === 'case' && childKind === 'proposal' && name === 'proposals'
                ? proposalParent(row, context)
                : context,
              depth + 1,''', 'case proposal array context')
    s = replace_once(s, '''export function parseSchedulingResponse(''', '''function proposalParent(row: JsonRecord, parent: WorkflowContext): WorkflowContext {
  const id = parent.case_id ? caseConsultationId(row, parent.case_id) : null
  return id ? { ...parent, consultation_id: id } : parent
}

export function parseSchedulingResponse(''', 'proposal parent context')
    return s


def patch_page(s):
    if MARKER in s:
        return s
    s = replace_once(s, '  parseSchedulingResponse,\n  appointmentStart,', '  parseSchedulingResponse,\n  verifyCaseProposal,\n  appointmentStart,', 'doctor verifier import')
    s = replace_once(s, '''  const consultationId =
    doctorIdentifier(record.context.consultation_id)

  const proposalId =
    doctorIdentifier(record.context.proposal_id)''', '''  const inboxConsultationId =
    doctorIdentifier(record.context.consultation_id)''', 'doctor selected identifiers')
    s = replace_once(s, '''  const caseVerified =
    caseId !== null''', '''  // Verified stage-two proposal context
  const verifiedProposalRecord = isProposal
    ? verifyCaseProposal(detail.data, record.context)
    : null

  const consultationId = isProposal
    ? doctorIdentifier(verifiedProposalRecord?.context.consultation_id)
    : inboxConsultationId

  const caseVerified =
    caseId !== null''', 'authoritative doctor context')
    start = s.index('  const proposals =\n    Array.isArray(caseData?.proposals)')
    end = s.index('  const start =\n    verifiedProposal', start)
    s = s[:start] + '''  const verifiedProposal =
    caseVerified && consultationVerified
      ? verifiedProposalRecord?.data ?? null
      : null

''' + s[end:]
    s = replace_once(s, '''      !verifiedProposal ||
      !state ||
      !hasExplicitTimezone(start) ||
      !deadlineVerified ||
      patientBlocked''', '''      !verifiedProposal ||
      state !== 'pending' ||
      consultation?.decision !== 'accepted' ||
      !start || !end ||
      !hasExplicitTimezone(start) ||
      !hasExplicitTimezone(end) ||
      Date.parse(end) <= Date.parse(start) ||
      Date.parse(start) <= Date.now() ||
      (appointmentStart(record.data) !== null &&
        Date.parse(appointmentStart(record.data)!) !== Date.parse(start)) ||
      (appointmentEnd(record.data) !== null &&
        Date.parse(appointmentEnd(record.data)!) !== Date.parse(end)) ||
      !deadlineVerified ||
      patientBlocked''', 'proposal eligibility safeguards')
    s = replace_once(s, '''          ...record.context,
          ...(visitCode''', '''          ...record.context,
          ...(verifiedProposalRecord?.context ?? {}),
          ...(visitCode''', 'complete verified action context')
    return s


def patch_clinical(s):
    if MARKER in s:
        return s
    s = replace_once(s, '  parseSchedulingResponse,\n  appointmentStart,', '  parseSchedulingResponse,\n  verifyCaseProposal,\n  appointmentStart,', 'clinical proposal verifier import')
    old = """  const selectedProposalRecord =
    proposalRecords.find(record =>
      record.context.proposal_id ===
        selectedProposal.proposal_id &&
      record.context.consultation_id ===
        selectedProposal.consultation_id &&
      record.context.case_id ===
        selectedProposal.case_id,
    )"""
    new = """  // Verified stage-two proposal context
  const selectedProposalRecord = caseDetailVerified &&
    selectedProposal.case_id === selectedCase.case_id &&
    selectedProposal.consultation_id &&
    proposalRecords.some(record =>
      record.context.proposal_id === selectedProposal.proposal_id &&
      record.context.consultation_id === selectedProposal.consultation_id &&
      record.context.case_id === selectedProposal.case_id,
    )
      ? verifyCaseProposal(caseDetail.data, selectedProposal) ?? undefined
      : undefined"""
    return replace_once(s, old, new, 'clinical patient-confirmation proposal verification')


def patch_tests(s):
    if MARKER in s:
        return s
    s = replace_once(s, '  parseSchedulingResponse,\n  parseDepartmentOptions,', '  parseSchedulingResponse,\n  verifyCaseProposal,\n  parseDepartmentOptions,', 'test verifier import')
    return s.rstrip() + '\n' + TESTS


def run(args):
    print('Running:', ' '.join(args), flush=True)
    cmd = ['cmd.exe', '/d', '/c', *args] if os.name == 'nt' else args
    subprocess.run(cmd, check=True)


def main():
    if not Path('package.json').is_file():
        raise RuntimeError('Run from the MediAgent frontend directory.')
    funcs = {API: patch_api, PAGE: patch_page, CLINICAL: patch_clinical, TEST: patch_tests}
    originals = {p: p.read_bytes() for p in funcs}
    prepared = {p: fn(originals[p].decode('utf-8-sig').replace('\r\n', '\n')) for p, fn in funcs.items()}
    if '--check' in sys.argv:
        print('All source anchors verified. No files changed.')
        return
    backup = Path.home() / 'MediAgent-Hospital-AI-integration-backups' / ('appointment-approval-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    for p, data in originals.items():
        dst = backup / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    print('Backup:', backup, flush=True)
    try:
        for p, source in prepared.items():
            p.write_bytes(source.encode('utf-8'))
            print('Updated:', p, flush=True)
        run(['npx', '--no-install', 'tsc', '--noEmit', '-p', 'tsconfig.app.json'])
        run(['npm', 'run', 'test'])
        run(['npm', 'run', 'build'])
    except BaseException:
        for p, data in originals.items():
            p.write_bytes(data)
        print('UPDATE FAILED: original source files restored.', flush=True)
        raise
    print('STAGE-TWO SOURCE UPDATE VALIDATED')
    print('No database records or authorization policies modified.')
    print('Live cross-role verification still required.')


if __name__ == '__main__':
    main()
