
from pathlib import Path
from datetime import datetime
from urllib.request import urlopen
import ast
import json
import os
import subprocess


# ============================================================
# MEDIAGENT HOSPITAL AI
# TWO-STAGE SCHEDULING INTEGRATION REPAIR
# ============================================================

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT.parent / "backend"

BASE_URL = "http://127.0.0.1:8001"

CONTRACT = ROOT / "public/hospital-contract.json"
SCHEDULING = ROOT / "src/api/scheduling.ts"
STAFF_SCHEDULING = ROOT / "src/api/staffScheduling.ts"
CLINICAL_PAGE = ROOT / "src/pages/ClinicalAssistantPage.tsx"
TEST_FILE = ROOT / "src/tests/staffScheduling.test.ts"

BACKEND_ROUTES = BACKEND / "app/api/scheduling.py"

FILES = [
    CONTRACT,
    SCHEDULING,
    STAFF_SCHEDULING,
    CLINICAL_PAGE,
    TEST_FILE,
]

PREFIX = "/api/v1/scheduling"

CASE_PATH = PREFIX + "/cases/{case_id}"

CONSULTATION_PATH = (
    CASE_PATH + "/consultations"
)

DECISION_PATH = (
    CONSULTATION_PATH
    + "/{consultation_id}/decision"
)

PROPOSAL_PATH = (
    CONSULTATION_PATH
    + "/{consultation_id}/proposals/{proposal_id}"
)

DOCTOR_DECISION_PATH = (
    PROPOSAL_PATH + "/doctor-decision"
)

PATIENT_DECISION_PATH = (
    PROPOSAL_PATH + "/patient-decision"
)


def heading(message):
    print("\n" + "=" * 70)
    print(message)
    print("=" * 70)


def read_text(path):
    return path.read_text(encoding="utf-8-sig")


def replace_once(text, old, new, description):

    if not old:
        raise RuntimeError(
            f"{description}: empty search block."
        )

    if old == new:
        print(f"No change required: {description}")
        return text

    # Handle replacements that contain the original block.
    if new and old in new and new in text:
        print(f"Already updated: {description}")
        return text

    count = text.count(old)

    # Perform the replacement before checking whether
    # the replacement text exists elsewhere.
    # This correctly handles empty-string deletions.
    if count == 1:
        print(f"Prepared: {description}")
        return text.replace(old, new, 1)

    if count == 0:
        if not new or new in text:
            print(f"Already updated: {description}")
            return text

    raise RuntimeError(
        f"{description}: expected one matching "
        f"source block, found {count}."
    )


def fetch_json(path):

    with urlopen(
        BASE_URL + path,
        timeout=15,
    ) as response:

        return json.loads(
            response.read().decode("utf-8")
        )


def validate_environment():

    heading("STEP 1: ENVIRONMENT VALIDATION")

    for path in FILES + [BACKEND_ROUTES]:

        if not path.is_file():

            raise FileNotFoundError(path)

        print(f"Found: {path.name}")

    readiness = fetch_json("/ready")

    if readiness.get("status") != "ready":
        raise RuntimeError(
            "FastAPI backend is not ready."
        )

    if readiness.get("poc_mode") is not True:

        raise RuntimeError(
            "This repair is intended only for "
            "the local synthetic hospital POC."
        )

    print("FastAPI backend ready.")
    print("Synthetic POC mode verified.")

    return fetch_json("/openapi.json")


def verified_route_roles(function_name):
    """
    Read explicit staff(...) authorization roles
    from the local backend source.

    Do not infer roles from endpoint names.
    """

    tree = ast.parse(
        read_text(BACKEND_ROUTES)
    )

    functions = [
        node
        for node in tree.body
        if isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        )
        and node.name == function_name
    ]

    if len(functions) != 1:
        return None

    function = functions[0]

    staff_calls = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "staff"
    ]

    if len(staff_calls) != 1:
        return None

    args = staff_calls[0].args[2:]

    if not args:
        return None

    supported_roles = {
        "admin",
        "doctor",
        "clinical_assistant",
        "receptionist",
    }

    roles = []

    for arg in args:

        if not isinstance(arg, ast.Constant):
            return None

        if not isinstance(arg.value, str):
            return None

        if arg.value not in supported_roles:
            return None

        roles.append(arg.value)

    return list(dict.fromkeys(roles))


def update_contract(openapi):

    heading("STEP 2: FRONTEND CONTRACT REPAIR")

    contract = json.loads(
        read_text(CONTRACT)
    )

    if (
        contract.get("version") != 1
        or contract.get("synthetic_only") is not True
    ):
        raise RuntimeError(
            "Unexpected frontend contract format."
        )

    operations = contract["operations"]

    def find_operation(method, path):

        matches = [
            operation
            for operation in operations
            if operation.get("method") == method
            and operation.get("path") == path
        ]

        if len(matches) != 1:

            raise RuntimeError(
                f"Expected one contract operation: "
                f"{method} {path}"
            )

        live = (
            openapi.get("paths", {})
            .get(path, {})
            .get(method.lower())
        )

        if live is None:

            raise RuntimeError(
                f"Missing live FastAPI route: "
                f"{method} {path}"
            )

        return matches[0], live

    def check_schema(operation, live, schema_name):

        expected = (
            "#/components/schemas/" + schema_name
        )

        actual_live = (
            live.get("requestBody", {})
            .get("content", {})
            .get("application/json", {})
            .get("schema", {})
            .get("$ref")
        )

        actual_contract = (
            operation.get("body") or {}
        ).get("$ref")

        if (
            actual_live != expected
            or actual_contract != expected
        ):
            raise RuntimeError(
                f"Schema mismatch for {schema_name}"
            )

        if schema_name not in contract["schemas"]:
            raise RuntimeError(
                f"Missing contract schema: {schema_name}"
            )

    start, live = find_operation(
        "POST",
        CONSULTATION_PATH,
    )

    check_schema(
        start,
        live,
        "ConsultationStart",
    )

    start_roles = verified_route_roles(
        "start_consultation"
    )

    if (
        start_roles is None
        or "clinical_assistant" not in start_roles
    ):
        raise RuntimeError(
            "Unable to verify clinical assistant "
            "authorization for consultation creation."
        )

    start["group"] = "consultation"
    start["roles"] = ["clinical_assistant"]

    print("Consultation creation mapping corrected.")

    decision, live = find_operation(
        "POST",
        DECISION_PATH,
    )

    check_schema(
        decision,
        live,
        "ConsultationDecision",
    )

    if "doctor" not in decision.get("roles", []):
        raise RuntimeError(
            "Doctor consultation decision role missing."
        )

    proposal, live = find_operation(
        "POST",
        DOCTOR_DECISION_PATH,
    )

    check_schema(
        proposal,
        live,
        "ProposalDecision",
    )

    if "doctor" not in proposal.get("roles", []):
        raise RuntimeError(
            "Doctor proposal decision role missing."
        )

    patient, live = find_operation(
        "POST",
        PATIENT_DECISION_PATH,
    )

    check_schema(
        patient,
        live,
        "PatientDecision",
    )

    patient_roles = verified_route_roles(
        "patient_decision"
    )

    if patient_roles is not None:

        patient["roles"] = patient_roles
        patient["group"] = "patient_confirmation"

        print(
            "Patient decision roles verified:",
            patient_roles,
        )

    else:

        print(
            "WARNING: Patient decision authorization "
            "could not be established from a direct "
            "staff(...) call."
        )

        print(
            "Existing patient decision permissions "
            "will remain unchanged."
        )

    # Reconcile receptionist read mappings only
    # when explicitly authorized by backend source.

    for function_name, path in [
        ("cases", PREFIX + "/cases"),
        ("case_detail", CASE_PATH),
    ]:

        operation, _ = find_operation("GET", path)

        roles = verified_route_roles(
            function_name
        )

        if roles is not None:

            if "receptionist" in roles:

                if "receptionist" not in operation["roles"]:

                    operation["roles"].append(
                        "receptionist"
                    )

                print(
                    "Verified receptionist read:",
                    path,
                )

            elif "receptionist" in operation["roles"]:

                operation["roles"].remove(
                    "receptionist"
                )

        else:

            print(
                "Existing read permissions preserved:",
                path,
            )

    print(
        "Backend authorization code has not been changed."
    )

    return json.dumps(
        contract,
        indent=2,
        ensure_ascii=False,
    ) + "\n"


def update_scheduling():

    heading("STEP 3: SCHEDULING ENDPOINT MAPPINGS")

    text = read_text(SCHEDULING)

    text = replace_once(
        text,
        "/availability?days=14`",
        "/doctors`",
        "Eligible specialist endpoint",
    )

    mappings = {
        "requestConsultation": CONSULTATION_PATH,
        "consultationDecision": DECISION_PATH,
        "proposalDecision": DOCTOR_DECISION_PATH,
        "patientConfirmation": PATIENT_DECISION_PATH,
    }

    for action, path in mappings.items():

        old = f"  {action}: {{"

        new = (
            f"  {action}: {{\n"
            f"    path: '{path}',"
        )

        text = replace_once(
            text,
            old,
            new,
            f"Exact mapping: {action}",
        )

    text = replace_once(
        text,
        """    if (definition.path) {
      return operation.path === definition.path
    }""",
        """    if (definition.path) {
      if (operation.path !== definition.path) {
        return false
      }

      if (definition.schemas) {
        const schemaName =
          operation.body?.$ref?.split('/').pop()

        return Boolean(
          schemaName &&
          definition.schemas.includes(schemaName),
        )
      }

      return true
    }""",
        "Exact route and schema validation",
    )

    return text


def update_staff_scheduling():

    heading("STEP 4: SCHEDULING RESPONSE PARSER")

    text = read_text(STAFF_SCHEDULING)

    text = replace_once(
        text,
        """          'pending',
          'records',""",
        """          'pending',
          'records',
          'requests',""",
        "Recognize actual doctor requests envelope",
    )

    text = replace_once(
        text,
        """  if (identifier(row.proposal_id)) {
    return 'proposal'
  }""",
        """  if (
    identifier(row.case_id) &&
    !identifier(row.consultation_id) &&
    !identifier(row.proposal_id) &&
    (
      asRecord(row.consultation) !== null ||
      Array.isArray(row.proposals) ||
      asRecord(row.clinical_summary) !== null
    )
  ) {
    return 'case'
  }

  if (identifier(row.proposal_id)) {
    return 'proposal'
  }""",
        "Recognize nested scheduling case records",
    )

    text = replace_once(
        text,
        """    for (
      const field of [
        'case_id',""",
        """    const summary =
      asRecord(row.clinical_summary)

    const summaryVisit =
      identifier(summary?.visit_code)

    if (
      summaryVisit &&
      context.visit_code &&
      context.visit_code !== summaryVisit
    ) {
      invalidRecords += 1
      return
    }

    if (
      summaryVisit &&
      !context.visit_code
    ) {
      context.visit_code = summaryVisit
    }

    for (
      const field of [
        'case_id',""",
        "Preserve nested patient visit reference",
    )

    text = replace_once(
        text,
        """      for (const [name, childKind] of children) {""",
        """      const childCollections: Array<
        [string, SchedulingRecordKind]
      > = [
        ['consultations', 'consultation'],
        ['proposals', 'proposal'],
        ['appointment_proposals', 'proposal'],
        ['appointments', 'appointment'],
      ]

      for (
        const [name, childKind]
        of childCollections
      ) {
        const rows = row[name]

        if (
          Array.isArray(rows) &&
          childKind !== kind
        ) {
          for (const child of rows) {
            add(
              child,
              childKind,
              context,
              depth + 1,
            )
          }
        }
      }

      for (const [name, childKind] of children) {""",
        "Parse explicitly named nested proposal arrays",
    )

    text = replace_once(
        text,
        """    if (root) {
      for (
        const [name, kind] of""",
        """    if (
      root &&
      (
        (
          expectedKind === 'case' &&
          Boolean(
            identifier(root.case_id) ||
            identifier(root.id),
          )
        ) ||
        (
          !expectedKind &&
          detectKind(root) === 'case'
        )
      )
    ) {
      recognized = true
      add(root, 'case')
    } else if (root) {
      for (
        const [name, kind] of""",
        "Preserve parent context for case-detail responses",
    )

    return text


def update_clinical_page():

    heading("STEP 5: CLINICAL ASSISTANT WORKSPACE")

    text = read_text(CLINICAL_PAGE)

    text = replace_once(
        text,
        """  availableDoctors,
  schedulingReads,""",
        """  availableDoctors,""",
        "Remove obsolete scheduling discovery import",
    )

    text = replace_once(
        text,
        "  ReadWorkspaces,\n",
        "",
        "Remove obsolete appointment workspace component",
    )

    text = replace_once(
        text,
        """import type { WorkflowContext } from '../api/scheduling'""",
        """import type { WorkflowContext } from '../api/scheduling'

import {
  parseSchedulingResponse,
  appointmentStart,
  recordState,
  hasExplicitTimezone,
} from '../api/staffScheduling'""",
        "Import verified scheduling response helpers",
    )

    text = replace_once(
        text,
        """  const [revision, setRevision] = useState(0)
""",
        "",
        "Remove unused workspace revision state",
    )

    text = replace_once(
        text,
        """    setRevision(value => value + 1)""",
        """    caseDetail.refresh()""",
        "Refresh selected case after scheduling actions",
    )

    text = replace_once(
        text,
        """              value: 'handoff',""",
        """              value: 'urgent_handoff',""",
        "Use backend ClinicalDecision disposition enum",
    )

    text = replace_once(
        text,
        """  function refreshAll() {""",
        """  const currentCaseRow = caseRows.find(
    row =>
      contextFromRecord(row, 'case').case_id ===
      selectedCase.case_id,
  )

  const caseReadyForConsultation =
    currentCaseRow !== undefined &&
    recordState(currentCaseRow) === 'reviewed' &&
    !cases.loading &&
    !cases.error

  const caseDetailOperation =
    contract?.operations.find(operation =>
      operation.method === 'GET' &&
      operation.path ===
        '/api/v1/scheduling/cases/{case_id}' &&
      operation.roles.includes(
        'clinical_assistant',
      ),
    )

  const caseDetailPath =
    caseDetailOperation &&
    selectedCase.case_id &&
    caseStillAvailable
      ? caseDetailOperation.path.replace(
          '{case_id}',
          encodeURIComponent(
            selectedCase.case_id,
          ),
        )
      : null

  const caseDetail =
    useHospitalData<unknown>(
      caseDetailPath,
      15000,
    )

  const parsedCaseDetail =
    parseSchedulingResponse(
      caseDetail.data,
      'case',
    )

  const caseDetailVerified =
    parsedCaseDetail.records.some(
      record =>
        record.kind === 'case' &&
        record.context.case_id ===
          selectedCase.case_id,
    )

  const proposalRecords =
    caseDetailVerified
      ? parsedCaseDetail.records.filter(
          record =>
            record.kind === 'proposal' &&
            record.context.case_id ===
              selectedCase.case_id &&
            Boolean(
              record.context.consultation_id &&
              record.context.proposal_id,
            ),
        )
      : []

  const selectedProposalRecord =
    proposalRecords.find(record =>
      record.context.proposal_id ===
        selectedProposal.proposal_id &&
      record.context.consultation_id ===
        selectedProposal.consultation_id &&
      record.context.case_id ===
        selectedProposal.case_id,
    )

  const proposalStart =
    selectedProposalRecord
      ? appointmentStart(
          selectedProposalRecord.data,
        )
      : null

  const proposalState =
    selectedProposalRecord
      ? recordState(
          selectedProposalRecord.data,
        )
      : null

  const doctorApprovedProposal =
    proposalState !== null &&
    [
      'doctor_approved',
      'awaiting_patient_confirmation',
      'pending_patient_confirmation',
      'awaiting_patient',
      'pending_patient',
    ].includes(proposalState)

  const rawExpiry =
    selectedProposalRecord?.data.expires_at

  const proposalNotExpired =
    rawExpiry == null ||
    (
      typeof rawExpiry === 'string' &&
      hasExplicitTimezone(rawExpiry) &&
      Date.parse(rawExpiry) > Date.now()
    )

  function refreshAll() {""",
        "Add authorized case-detail and proposal retrieval",
    )

    text = replace_once(
        text,
        """        selectedDoctorEligible &&
        caseStillAvailable &&
        !urgentPatient && (""",
        """        selectedDoctorEligible &&
        caseStillAvailable &&
        caseReadyForConsultation &&
        !availability.loading &&
        !availability.error &&
        !urgentPatient && (""",
        "Prevent duplicate or invalid consultation submission",
    )

    text = replace_once(
        text,
        """            choices={{ doctor_id: doctors }}
            onSuccess={refreshAll}""",
        """            choices={{ doctor_id: doctors }}
            onSuccess={() => {
              setSelectedDoctor('')
              refreshAll()
            }}""",
        "Refresh workspace after consultation creation",
    )

    old_appointment_block = """      <ReadWorkspaces
        contract={contract}
        operations={schedulingReads(
          contract,
          'clinical_assistant',
          ['proposal', 'patient_confirmation'],
        )}
        context={selectedCase}
        revision={revision}
        onSelect={context =>
          setSelectedProposal(context)
        }
      />

      {selectedProposal.proposal_id && !urgentPatient && (
        <ActionCard
          title="Record patient availability decision"
          description="Confirm the patient's actual availability only after doctor approval of the proposed appointment time."
          contract={contract}
          operation={resolveBusinessAction(
            contract,
            'patientConfirmation',
            'clinical_assistant',
          )}
          context={selectedProposal}
          onSuccess={refreshAll}
        />
      )}"""

    new_appointment_block = """      <section className="panel">
        <h3>Appointment proposals</h3>

        {!selectedCase.case_id && (
          <p className="muted">
            Select an authorized scheduling case.
          </p>
        )}

        {selectedCase.case_id &&
          !caseDetailOperation && (
            <div className="hospital-notice">
              Case detail is unavailable for
              the current role.
            </div>
          )}

        <ErrorNotice message={caseDetail.error} />

        {caseDetail.loading && (
          <p>Retrieving appointment proposals...</p>
        )}

        {caseDetail.data != null &&
          !caseDetailVerified && (
            <div className="hospital-notice">
              The selected case could not be
              verified from the returned response.
            </div>
          )}

        {parsedCaseDetail.invalidRecords > 0 && (
          <div className="hospital-notice">
            Some records could not be validated.
            Missing identifiers will not be inferred.
          </div>
        )}

        {caseDetailVerified &&
          !caseDetail.loading &&
          !caseDetail.error &&
          proposalRecords.length === 0 && (
            <p className="muted">
              No actionable appointment proposals
              were returned for this case.
            </p>
          )}

        {proposalRecords.length > 0 && (
          <label className="form-group">
            Select appointment proposal

            <select
              value={
                selectedProposalRecord?.key ?? ''
              }
              disabled={
                caseDetail.loading ||
                Boolean(caseDetail.error)
              }
              onChange={event => {
                const record =
                  proposalRecords.find(
                    item =>
                      item.key === event.target.value,
                  )

                setSelectedProposal(
                  record?.context ?? {},
                )
              }}
            >
              <option value="">
                Choose an appointment proposal
              </option>

              {proposalRecords.map(record => (
                <option
                  key={record.key}
                  value={record.key}
                >
                  Proposal {record.context.proposal_id}
                  {' - '}
                  {recordState(record.data) ??
                    'State unavailable'}
                </option>
              ))}
            </select>
          </label>
        )}

        {selectedProposalRecord && (
          <div className="clinical-summary-grid">
            <div>
              <small>Proposal ID</small>
              <strong>
                {selectedProposalRecord.context.proposal_id}
              </strong>
            </div>

            <div>
              <small>Proposed appointment</small>
              <strong>
                {proposalStart
                  ? formatHospitalTime(proposalStart)
                  : 'Time unavailable'}
              </strong>
            </div>

            <div>
              <small>Proposal state</small>
              <strong>
                {proposalState ?? 'Unknown'}
              </strong>
            </div>
          </div>
        )}
      </section>

      {selectedProposalRecord && !urgentPatient && (
        <ActionCard
          key={selectedProposalRecord.key}
          title="Record patient availability decision"
          description="Record the actual patient decision for the doctor-approved appointment time."
          contract={contract}
          operation={resolveBusinessAction(
            contract,
            'patientConfirmation',
            'clinical_assistant',
          )}
          context={selectedProposalRecord.context}
          disabled={
            caseDetail.loading ||
            Boolean(caseDetail.error) ||
            !caseDetailVerified ||
            !doctorApprovedProposal ||
            !proposalNotExpired ||
            !hasExplicitTimezone(proposalStart)
          }
          onSuccess={() => {
            setSelectedProposal({})
            refreshAll()
          }}
        />
      )}"""

    text = replace_once(
        text,
        old_appointment_block,
        new_appointment_block,
        "Replace unavailable appointment reads with authorized case detail",
    )

    return text


def update_tests():

    heading("STEP 6: REGRESSION TESTS")

    text = read_text(TEST_FILE)

    marker = "Verified scheduling integration regression"

    if marker in text:

        print("Regression tests already installed.")

        return text

    additions = """

describe('Verified scheduling integration regression', () => {

  it('recognizes the actual empty doctor inbox', () => {
    const result = parseSchedulingResponse({
      requests: [],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(0)
    expect(result.invalidRecords).toBe(0)
  })

  it('recognizes explicit consultation IDs in requests', () => {
    const result = parseSchedulingResponse({
      requests: [
        {
          case_id: 37,
          consultation_id: 101,
          visit_code: 'VIS-DEMO-37',
          state: 'pending',
        },
      ],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(1)

    expect(result.records[0].kind)
      .toBe('consultation')

    expect(result.records[0].context.consultation_id)
      .toBe('101')
  })

  it('does not invent consultation identifiers', () => {
    const result = parseSchedulingResponse({
      requests: [
        {
          id: 101,
          state: 'pending',
        },
      ],
    })

    expect(result.recognized).toBe(true)
    expect(result.records).toHaveLength(0)
    expect(result.invalidRecords).toBe(1)
  })

  it('recognizes mixed explicitly identified requests', () => {
    const result = parseSchedulingResponse({
      requests: [
        {
          case_id: 37,
          consultation_id: 101,
        },
        {
          case_id: 38,
          consultation_id: 102,
          proposal_id: 201,
        },
      ],
    })

    expect(
      result.records.map(record => record.kind),
    ).toEqual([
      'consultation',
      'proposal',
    ])
  })

  it('preserves parent case and patient context', () => {
    const result = parseSchedulingResponse(
      {
        case_id: 37,

        clinical_summary: {
          visit_code: 'VIS-DEMO-37',
        },

        consultation: {
          id: 101,
        },

        proposals: [
          {
            id: 201,
            consultation_id: 101,
            state: 'doctor_approved',
          },
        ],
      },
      'case',
    )

    const proposal = result.records.find(
      record => record.kind === 'proposal',
    )

    expect(result.recognized).toBe(true)

    expect(proposal?.context).toMatchObject({
      case_id: '37',
      consultation_id: '101',
      proposal_id: '201',
      visit_code: 'VIS-DEMO-37',
    })
  })

  it('rejects conflicting nested case references', () => {
    const result = parseSchedulingResponse(
      {
        case_id: 37,

        proposals: [
          {
            id: 201,
            case_id: 99,
            consultation_id: 101,
          },
        ],
      },
      'case',
    )

    expect(
      result.records.some(
        record => record.kind === 'proposal',
      ),
    ).toBe(false)

    expect(result.invalidRecords).toBe(1)
  })

  it('resolves only the verified consultation route', () => {
    const operation: HospitalOperation = {
      id: 'consultation-start',
      method: 'POST',
      title: 'Start Consultation',
      path: '/api/v1/scheduling/cases/{case_id}/consultations',
      group: 'consultation',
      roles: ['clinical_assistant'],
      parameters: [],
      body: {
        $ref: '#/components/schemas/ConsultationStart',
      },
    }

    const contract: HospitalContract = {
      ...testContract,
      operations: [operation],
    }

    expect(
      resolveBusinessAction(
        contract,
        'requestConsultation',
        'clinical_assistant',
      ),
    ).toEqual(operation)

    expect(
      resolveBusinessAction(
        contract,
        'requestConsultation',
        'doctor',
      ),
    ).toBeNull()
  })

  it('rejects consultation operations with incorrect schemas', () => {
    const operation: HospitalOperation = {
      id: 'incorrect-consultation-start',
      method: 'POST',
      title: 'Start Consultation',
      path: '/api/v1/scheduling/cases/{case_id}/consultations',
      group: 'consultation',
      roles: ['clinical_assistant'],
      parameters: [],
      body: {
        $ref: '#/components/schemas/ProposalDecision',
      },
    }

    const contract: HospitalContract = {
      ...testContract,
      operations: [operation],
    }

    expect(
      resolveBusinessAction(
        contract,
        'requestConsultation',
        'clinical_assistant',
      ),
    ).toBeNull()
  })

})
"""

    return text.rstrip() + "\n" + additions


def run_command(command):

    print("\nRunning:", " ".join(command))

    if os.name == "nt":

        command = [
            "cmd.exe",
            "/d",
            "/c",
            *command,
        ]

    subprocess.run(
        command,
        cwd=ROOT,
        check=True,
    )


def main():

    openapi = validate_environment()

    # Prepare all changes before modifying any file.

    updated_files = {
        CONTRACT: update_contract(openapi),
        SCHEDULING: update_scheduling(),
        STAFF_SCHEDULING: update_staff_scheduling(),
        CLINICAL_PAGE: update_clinical_page(),
        TEST_FILE: update_tests(),
    }

    heading("STEP 7: CREATE BACKUPS")

    timestamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    backup_root = (
        ROOT
        / ".integration-backups"
        / timestamp
    )

    originals = {}

    for path in updated_files:

        original = path.read_bytes()

        originals[path] = original

        backup_path = (
            backup_root
            / path.relative_to(ROOT)
        )

        backup_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        backup_path.write_bytes(original)

        print(
            "Backup:",
            path.relative_to(ROOT),
        )

    try:

        heading("STEP 8: APPLY COMBINED UPDATE")

        for path, content in updated_files.items():

            path.write_text(
                content,
                encoding="utf-8",
            )

            print(
                "Updated:",
                path.relative_to(ROOT),
            )

        heading("STEP 9: TYPESCRIPT VALIDATION")

        run_command([
            "npx",
            "--no-install",
            "tsc",
            "--noEmit",
            "-p",
            "tsconfig.app.json",
        ])

        heading("STEP 10: FRONTEND AUTOMATED TESTS")

        run_command([
            "npm",
            "run",
            "test",
        ])

        heading("STEP 11: PRODUCTION BUILD")

        run_command([
            "npm",
            "run",
            "build",
        ])

    except BaseException:

        heading("UPDATE FAILED - RESTORING ORIGINALS")

        for path, original in originals.items():

            path.write_bytes(original)

            print(
                "Restored:",
                path.relative_to(ROOT),
            )

        print(
            "\nAll modified source files restored."
        )

        raise

    heading("FINAL INTEGRATION REPORT")

    print("PASS: Frontend contract updated")
    print("PASS: Scheduling endpoints corrected")
    print("PASS: Doctor inbox parser updated")
    print("PASS: Clinical appointment coordination updated")
    print("PASS: Regression tests installed")
    print("PASS: TypeScript validation")
    print("PASS: Frontend automated tests")
    print("PASS: Production build")

    print("\nBackup location:")
    print(backup_root)

    print("\nDatabase records were not modified.")
    print("Backend security policies were not modified.")
    print("Existing scheduling case 37 was preserved.")

    print(
        "\nCOMBINED SCHEDULING UPDATE VALIDATED"
    )

    print(
        "Live cross-role workflow testing "
        "is still required."
    )


if __name__ == "__main__":
    main()
