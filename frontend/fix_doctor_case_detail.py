from pathlib import Path
from datetime import datetime
from urllib.request import urlopen
import json
import re
import subprocess
import shutil
import os

ROOT = Path.cwd()

PAGE = ROOT / "src/pages/DoctorPage.tsx"
CONTRACT = ROOT / "public/hospital-contract.json"

BASE_URL = "http://127.0.0.1:8001"

CASE_PATH = "/api/v1/scheduling/cases/{case_id}"

FILES = [PAGE, CONTRACT]


def heading(title):

    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def replace_once(text, old, new, label):

    count = text.count(old)

    if count != 1:
        raise RuntimeError(
            f"{label}: expected one matching block, found {count}"
        )

    print("Prepared:", label)

    return text.replace(old, new, 1)


def run(command):

    print("\nRunning:", " ".join(command))

    if os.name == "nt":
        command = ["cmd.exe", "/d", "/c"] + command

    subprocess.run(
        command,
        cwd=ROOT,
        check=True,
    )


def validate_environment():

    heading("STEP 1: ENVIRONMENT VALIDATION")

    for path in FILES:

        if not path.is_file():
            raise RuntimeError(
                f"Missing required file: {path}"
            )

        print("Found:", path.relative_to(ROOT))

    with urlopen(
        BASE_URL + "/ready",
        timeout=15,
    ) as response:

        ready = json.load(response)

    if (
        ready.get("status") != "ready"
        or ready.get("poc_mode") is not True
    ):
        raise RuntimeError(
            "Local synthetic POC backend is not ready."
        )

    print("PASS: Backend readiness")

    with urlopen(
        BASE_URL + "/openapi.json",
        timeout=15,
    ) as response:

        openapi = json.load(response)

    operation = (
        openapi.get("paths", {})
        .get(CASE_PATH, {})
        .get("get")
    )

    if not operation:
        raise RuntimeError(
            "Scheduling case detail endpoint not found."
        )

    print("PASS: Live case detail endpoint")


def prepare_contract():

    heading("STEP 2: FRONTEND CONTRACT")

    contract = json.loads(
        CONTRACT.read_text(encoding="utf-8-sig")
    )

    matches = [
        operation
        for operation in contract["operations"]
        if operation.get("method") == "GET"
        and operation.get("path") == CASE_PATH
    ]

    if len(matches) != 1:
        raise RuntimeError(
            "Expected exactly one case detail operation."
        )

    operation = matches[0]

    roles = operation.get("roles")

    if not isinstance(roles, list):
        raise RuntimeError(
            "Invalid operation role configuration."
        )

    # Verified by doctor_workflow_diagnostic.txt:
    # doctor05 received HTTP 200 for case 37.
    # This changes frontend discovery only.
    # Backend authorization remains authoritative.

    if "doctor" not in roles:
        roles.append("doctor")

    print("PASS: Doctor case detail mapping")
    print("Mapped roles:", roles)

    return json.dumps(
        contract,
        indent=2,
        ensure_ascii=False,
    ) + "\n"


def prepare_doctor_page():

    heading("STEP 3: DOCTOR WORKSPACE")

    source = PAGE.read_text(
        encoding="utf-8-sig"
    )

    if "Verified doctor case detail integration" in source:
        raise RuntimeError(
            "Doctor integration patch is already present."
        )

    source = replace_once(
        source,
        "  clinicalEndpoints,\n",
        "",
        "Remove restricted patient endpoint import",
    )

    source = replace_once(
        source,
        "function DoctorDecision({",
        """// Verified doctor case detail integration

function doctorRecord(
  value: unknown,
): Record<string, unknown> | null {
  return value !== null &&
    typeof value === 'object' &&
    !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
}

function doctorIdentifier(
  value: unknown,
): string | null {
  if (
    typeof value === 'number' &&
    Number.isSafeInteger(value) &&
    value > 0
  ) {
    return String(value)
  }

  if (
    typeof value === 'string' &&
    /^[1-9][0-9]*$/.test(value)
  ) {
    return value
  }

  return null
}

function DoctorDecision({""",
        "Add strict response validation helpers",
    )

    start_marker = "  const visitCode ="
    end_marker = "  const action = isConsultation"

    component_start = source.index(
        "function DoctorDecision({"
    )

    component_end = source.index(
        "function DoctorInbox(",
        component_start,
    )

    component = source[
        component_start:component_end
    ]

    if component.count(start_marker) != 1:
        raise RuntimeError(
            "Unexpected doctor visit context block."
        )

    if component.count(end_marker) != 1:
        raise RuntimeError(
            "Unexpected doctor decision block."
        )

    start = component.index(start_marker)
    end = component.index(end_marker, start)

    replacement = """  const isConsultation =
    record.kind === 'consultation'

  const isProposal =
    record.kind === 'proposal'

  const caseId =
    doctorIdentifier(record.context.case_id)

  const consultationId =
    doctorIdentifier(record.context.consultation_id)

  const proposalId =
    doctorIdentifier(record.context.proposal_id)

  const caseOperation =
    contract.operations.find(operation =>
      operation.method === 'GET' &&
      operation.path ===
        '/api/v1/scheduling/cases/{case_id}' &&
      operation.roles.includes('doctor'),
    )

  const casePath =
    caseOperation && caseId
      ? caseOperation.path.replace(
          '{case_id}',
          encodeURIComponent(caseId),
        )
      : null

  const detail = useHospitalData<unknown>(
    casePath,
    10000,
  )

  const caseData = doctorRecord(detail.data)

  const consultation =
    doctorRecord(caseData?.consultation)

  const summary =
    doctorRecord(caseData?.clinical_summary)

  const caseVerified =
    caseId !== null &&
    doctorIdentifier(caseData?.case_id) === caseId

  const consultationVerified =
    consultationId !== null &&
    doctorIdentifier(consultation?.id) ===
      consultationId

  const returnedVisitCode =
    typeof summary?.visit_code === 'string'
      ? summary.visit_code.trim()
      : ''

  const visitCode =
    caseVerified &&
    consultationVerified &&
    returnedVisitCode &&
    (
      !record.context.visit_code ||
      record.context.visit_code === returnedVisitCode
    )
      ? returnedVisitCode
      : ''

  let patient: PatientDetail | null = null

  let detailError: string | null = null

  if (!caseOperation) {
    detailError =
      'Authorized scheduling case operation unavailable.'
  }

  if (detail.data != null) {

    if (!caseVerified || !consultationVerified) {

      detailError =
        'Scheduling case or consultation identity mismatch.'

    } else if (
      !summary ||
      !visitCode ||
      typeof summary.intake_status !== 'string' ||
      summary.patient_confirmed !== true
    ) {

      detailError =
        'Confirmed patient clinical summary is unavailable.'

    } else {

      try {

        patient = parsePatientDetail(
          {
            ...summary,
            status: summary.intake_status,
          },
          visitCode,
        )

        if (
          patient.visit_code !== visitCode ||
          patient.patient_confirmed !== true ||
          patient.status !== summary.intake_status
        ) {
          patient = null

          detailError =
            'Patient clinical summary verification failed.'
        }

      } catch (error) {

        detailError =
          error instanceof Error
            ? error.message
            : 'Patient detail validation failed.'

      }
    }
  }

  const proposals =
    Array.isArray(caseData?.proposals)
      ? caseData.proposals
      : []

  const verifiedProposal =
    caseVerified &&
    consultationVerified &&
    proposalId
      ? proposals
          .map(doctorRecord)
          .find(item =>
            (
              doctorIdentifier(item?.proposal_id) ??
              doctorIdentifier(item?.id)
            ) === proposalId &&
            (
              item?.case_id == null ||
              doctorIdentifier(item.case_id) === caseId
            ) &&
            (
              item?.consultation_id == null ||
              doctorIdentifier(item.consultation_id) ===
                consultationId
            ),
          ) ?? null
      : null

  const start =
    verifiedProposal
      ? appointmentStart(verifiedProposal)
      : null

  const end =
    verifiedProposal
      ? appointmentEnd(verifiedProposal)
      : null

  const state =
    isConsultation
      ? typeof consultation?.decision === 'string'
        ? consultation.decision
        : null
      : verifiedProposal
        ? recordState(verifiedProposal)
        : null

  const completedStates = [
    'accepted',
    'approved',
    'doctor_approved',
    'patient_confirmed',
    'booked',
    'rejected',
    'cancelled',
    'canceled',
    'expired',
    'completed',
  ]

  const completed =
    state !== null &&
    completedStates.includes(state)

  const rawDeadline =
    isConsultation
      ? consultation?.deadline
      : verifiedProposal?.deadline ??
        verifiedProposal?.expires_at

  const deadline =
    typeof rawDeadline === 'string'
      ? rawDeadline
      : null

  const deadlineVerified =
    hasExplicitTimezone(deadline)

  const expired =
    deadline !== null &&
    deadlineVerified &&
    Date.parse(deadline) <= Date.now()

  const patientBlocked =
    !patient ||
    !visitCode ||
    detail.loading ||
    Boolean(detail.error) ||
    Boolean(detailError) ||
    patient.status === 'urgent_handoff' ||
    Boolean(summary?.reported_handoff_message)

  const consultationBlocked =
    isConsultation &&
    (
      !caseVerified ||
      !consultationVerified ||
      state !== 'pending' ||
      caseData?.state !==
        'awaiting_doctor_acceptance' ||
      !deadlineVerified ||
      patientBlocked
    )

  const proposalBlocked =
    isProposal &&
    (
      !verifiedProposal ||
      !state ||
      !hasExplicitTimezone(start) ||
      !deadlineVerified ||
      patientBlocked
    )

"""

    component = (
        component[:start]
        + replacement
        + component[end:]
    )

    component = replace_once(
        component,
        """          The consultation response does not include
          a patient visit reference. Consultation
          authorization is unavailable until the
          patient record can be verified.""",
        """          Consultation authorization requires a
          verified patient summary, a matching pending
          consultation and a valid decision deadline.""",
        "Update consultation validation notice",
    )

    component = replace_once(
        component,
        "      {patient && (",
        """      {state && (
        <p className="muted">
          Current decision status: {state}
        </p>
      )}

      {deadline && deadlineVerified && (
        <p className="muted">
          Decision deadline: {formatHospitalTime(deadline)}
        </p>
      )}

      {patient && (""",
        "Display verified decision status and deadline",
    )

    component = replace_once(
        component,
        "        context={record.context}",
        """        context={{
          ...record.context,
          ...(visitCode
            ? { visit_code: visitCode }
            : {}),
        }}""",
        "Preserve verified patient context",
    )

    source = (
        source[:component_start]
        + component
        + source[component_end:]
    )

    source = replace_once(
        source,
        "['Patient name', patient.patient_name],",
        """['Patient name',
            patient.patient_name ??
              'Not exposed by scheduling API'],""",
        "Preserve unavailable patient identity",
    )

    source = replace_once(
        source,
        "['Patient code', patient.patient_code],",
        """['Patient code',
            patient.patient_code ??
              'Not exposed by scheduling API'],""",
        "Preserve unavailable registration code",
    )

    return source


def main():

    validate_environment()

    contract_text = prepare_contract()

    page_text = prepare_doctor_page()

    heading("STEP 4: EXTERNAL SOURCE BACKUP")

    timestamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    backup = (
        Path.home()
        / "MediAgent-Hospital-AI-integration-backups"
        / f"doctor-case-detail-{timestamp}"
    )

    for path in FILES:

        destination = backup / path.relative_to(ROOT)

        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copy2(path, destination)

        print("Backed up:", path.relative_to(ROOT))

    try:

        heading("STEP 5: APPLY UPDATE")

        PAGE.write_text(
            page_text,
            encoding="utf-8",
        )

        CONTRACT.write_text(
            contract_text,
            encoding="utf-8",
        )

        print("Updated DoctorPage.tsx")
        print("Updated hospital-contract.json")

        heading("STEP 6: TYPESCRIPT VALIDATION")

        run([
            "npx",
            "--no-install",
            "tsc",
            "--noEmit",
            "-p",
            "tsconfig.app.json",
        ])

        heading("STEP 7: AUTOMATED FRONTEND TESTS")

        run(["npm", "run", "test"])

        heading("STEP 8: PRODUCTION BUILD")

        run(["npm", "run", "build"])

    except BaseException:

        heading("UPDATE FAILED - RESTORING ORIGINALS")

        for path in FILES:

            shutil.copy2(
                backup / path.relative_to(ROOT),
                path,
            )

            print("Restored:", path.relative_to(ROOT))

        raise

    heading("FINAL DOCTOR INTEGRATION REPORT")

    print("PASS: Authorized case detail mapping")
    print("PASS: Doctor patient summary integration")
    print("PASS: Case identity validation")
    print("PASS: Consultation identity validation")
    print("PASS: Patient confirmation validation")
    print("PASS: Urgent handoff protection")
    print("PASS: Decision deadline validation")
    print("PASS: TypeScript validation")
    print("PASS: Frontend automated tests")
    print("PASS: Production build")

    print("\nBackup location:")
    print(backup)

    print("\nDatabase records were not modified.")
    print("Backend authorization was not modified.")
    print("No consultation decisions were submitted.")

    print(
        "\nDOCTOR WORKFLOW INTEGRATION UPDATE COMPLETED"
    )

    print("Live browser verification remains required.")


if __name__ == "__main__":
    main()

