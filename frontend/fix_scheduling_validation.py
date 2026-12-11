
from pathlib import Path
from datetime import datetime
import shutil
import re

import fix_scheduling_integration as repair


# ============================================================
# MEDIAGENT HOSPITAL AI
# COMBINED SCHEDULING INTEGRATION - VALIDATION REPAIR V2
# ============================================================

ROOT = Path(__file__).resolve().parent

WORKFLOW_TEST = (
    ROOT / "src/tests/staffWorkflow.test.ts"
)

OLD_BACKUP_ROOT = (
    ROOT / ".integration-backups"
)

# Backups are stored outside the application project.
BACKUP_ROOT = (
    Path.home()
    / "MediAgent-Hospital-AI-integration-backups"
)

DOCTOR_DECISION_PATH = (
    "/api/v1/scheduling/cases/{case_id}"
    "/consultations/{consultation_id}"
    "/proposals/{proposal_id}"
    "/doctor-decision"
)

EXPECTED_SCHEMA = (
    "#/components/schemas/ProposalDecision"
)

TEST_TITLE = (
    "resolves the doctor proposal decision"
)


def heading(message):

    print("\n" + "=" * 70)
    print(message)
    print("=" * 70)


def timestamp():

    return datetime.now().strftime(
        "%Y%m%d-%H%M%S-%f"
    )


def relocate_existing_backups():

    heading(
        "STEP 1: REMOVE BACKUPS FROM VITEST DISCOVERY"
    )

    BACKUP_ROOT.mkdir(
        parents=True,
        exist_ok=True,
    )

    project_root = ROOT.parent.resolve()

    if BACKUP_ROOT.resolve().is_relative_to(
        project_root
    ):

        raise RuntimeError(
            "Backup location must be outside "
            "the application project."
        )

    if not OLD_BACKUP_ROOT.exists():

        print(
            "PASS: No internal backup directory found."
        )

        return

    destination = (
        BACKUP_ROOT
        / f"previous-backups-{timestamp()}"
    )

    shutil.move(
        str(OLD_BACKUP_ROOT),
        str(destination),
    )

    if OLD_BACKUP_ROOT.exists():

        raise RuntimeError(
            "Old backup directory still exists."
        )

    print(
        "PASS: Existing backups safely relocated."
    )

    print("Backup destination:")
    print(destination)

    print(
        "No backup files were deleted."
    )


def validate_live_proposal_endpoint(openapi):

    heading(
        "STEP 2: VERIFY LIVE DOCTOR DECISION ENDPOINT"
    )

    operation = (
        openapi.get("paths", {})
        .get(DOCTOR_DECISION_PATH, {})
        .get("post")
    )

    if operation is None:

        raise RuntimeError(
            "The expected doctor decision endpoint "
            "does not exist in live FastAPI."
        )

    schema = (
        operation
        .get("requestBody", {})
        .get("content", {})
        .get("application/json", {})
        .get("schema", {})
        .get("$ref")
    )

    if schema != EXPECTED_SCHEMA:

        raise RuntimeError(
            "Unexpected request schema.\n"
            f"Expected: {EXPECTED_SCHEMA}\n"
            f"Actual: {schema}"
        )

    print("PASS: Live doctor decision route verified.")

    print("Method: POST")
    print("Path:", DOCTOR_DECISION_PATH)
    print("Schema:", schema)


def update_workflow_test(openapi):

    heading(
        "STEP 3: CORRECT EXISTING WORKFLOW TEST FIXTURE"
    )

    validate_live_proposal_endpoint(openapi)

    if not WORKFLOW_TEST.is_file():

        raise FileNotFoundError(WORKFLOW_TEST)

    source = WORKFLOW_TEST.read_text(
        encoding="utf-8-sig"
    )

    # Locate only the positive doctor decision test.
    # Other tests and security assertions remain unchanged.

    title_pattern = (
        r"""(?m)^[ \t]*(?:it|test)\s*\(\s*"""
        r"""(['"])"""
        + re.escape(TEST_TITLE)
        + r"""\1"""
    )

    matches = list(
        re.finditer(title_pattern, source)
    )

    if len(matches) != 1:

        raise RuntimeError(
            f"Expected one matching test, "
            f"found {len(matches)}."
        )

    start = matches[0].start()

    remaining = source[matches[0].end():]

    next_test = re.search(
        r"(?m)^[ \t]*(?:it|test|describe)\s*\(",
        remaining,
    )

    end = (
        matches[0].end() + next_test.start()
        if next_test
        else len(source)
    )

    test_block = source[start:end]

    if "test-proposal" not in test_block:

        raise RuntimeError(
            "Expected proposal fixture was not found "
            "inside the identified test."
        )

    if "ProposalDecision" not in test_block:

        raise RuntimeError(
            "The expected ProposalDecision schema "
            "was not found inside the test."
        )

    if "resolveBusinessAction" not in test_block:

        raise RuntimeError(
            "The identified test does not contain "
            "the expected resolver assertion."
        )

    # Identify the fixture's literal route without
    # changing assertions or expected results.

    path_pattern = (
        r"""(\bpath\s*:\s*)"""
        r"""(['"`])"""
        r"""([^'"`\r\n]+)"""
        r"""\2"""
    )

    path_matches = list(
        re.finditer(
            path_pattern,
            test_block,
        )
    )

    if len(path_matches) != 1:

        print("\nIdentified test block:\n")
        print(test_block)

        raise RuntimeError(
            f"Expected one literal fixture path, "
            f"found {len(path_matches)}."
        )

    path_match = path_matches[0]

    previous_path = path_match.group(3)

    print("\nExisting test fixture path:")
    print(previous_path)

    print("\nVerified backend endpoint:")
    print(DOCTOR_DECISION_PATH)

    if previous_path == DOCTOR_DECISION_PATH:

        print("\nIdentified test block:\n")
        print(test_block)

        raise RuntimeError(
            "The fixture already uses the correct route. "
            "The resolver mismatch requires further "
            "inspection. No test assertion was changed."
        )

    if (
        not previous_path.startswith(
            "/api/v1/scheduling/"
        )
        or "proposal" not in previous_path.lower()
        or "decision" not in previous_path.lower()
    ):

        raise RuntimeError(
            "Unexpected fixture route. "
            "Automatic modification refused."
        )

    # Replace only the path value.

    updated_block = (
        test_block[:path_match.start(3)]
        + DOCTOR_DECISION_PATH
        + test_block[path_match.end(3):]
    )

    updated_source = (
        source[:start]
        + updated_block
        + source[end:]
    )

    print(
        "\nPASS: Positive test fixture aligned "
        "with live FastAPI."
    )

    print(
        "All original assertions are preserved."
    )

    return updated_source


def prepare_updates(openapi):

    heading(
        "STEP 4: PREPARE COMBINED INTEGRATION UPDATE"
    )

    updated_files = {

        repair.CONTRACT:
            repair.update_contract(openapi),

        repair.SCHEDULING:
            repair.update_scheduling(),

        repair.STAFF_SCHEDULING:
            repair.update_staff_scheduling(),

        repair.CLINICAL_PAGE:
            repair.update_clinical_page(),

        repair.TEST_FILE:
            repair.update_tests(),

        WORKFLOW_TEST:
            update_workflow_test(openapi),
    }

    # Check that the previous unused declarations
    # have actually been removed.

    clinical_source = updated_files[
        repair.CLINICAL_PAGE
    ]

    obsolete_declarations = [

        (
            r"(?m)^[ \t]*schedulingReads,\s*$",
            "schedulingReads",
        ),

        (
            r"(?m)^[ \t]*ReadWorkspaces,\s*$",
            "ReadWorkspaces",
        ),

        (
            r"const\s*\[\s*revision\s*,"
            r"\s*setRevision\s*\]",
            "revision state",
        ),
    ]

    for pattern, name in obsolete_declarations:

        if re.search(
            pattern,
            clinical_source,
        ):

            raise RuntimeError(
                f"Obsolete declaration remains: {name}. "
                "The replacement helper must be repaired."
            )

    print(
        "PASS: Previous TypeScript issues "
        "remain corrected."
    )

    return updated_files


def create_backups(updated_files):

    heading(
        "STEP 5: CREATE EXTERNAL SOURCE BACKUPS"
    )

    backup_directory = (
        BACKUP_ROOT
        / f"combined-update-{timestamp()}"
    )

    originals = {}

    for path in updated_files:

        original = path.read_bytes()

        originals[path] = original

        relative = path.relative_to(ROOT)

        backup_path = (
            backup_directory / relative
        )

        # Add .bak even though the directory is external.
        # These files cannot be discovered as test files.

        backup_path = backup_path.with_name(
            backup_path.name + ".bak"
        )

        backup_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        backup_path.write_bytes(original)

        print("Backup:", relative)

    print("\nBackup location:")
    print(backup_directory)

    return originals, backup_directory


def restore_originals(originals):

    heading(
        "VALIDATION FAILED - RESTORING ORIGINAL SOURCES"
    )

    for path, original in originals.items():

        path.write_bytes(original)

        print(
            "Restored:",
            path.relative_to(ROOT),
        )

    print(
        "\nAll modified source files restored."
    )


def run_validations():

    heading(
        "STEP 7: TYPESCRIPT VALIDATION"
    )

    repair.run_command([

        "npx",
        "--no-install",
        "tsc",
        "--noEmit",
        "-p",
        "tsconfig.app.json",
    ])

    print(
        "\nPASS: TypeScript validation."
    )

    heading(
        "STEP 8: TARGETED SCHEDULING REGRESSION TESTS"
    )

    repair.run_command([

        "npx",
        "--no-install",
        "vitest",
        "run",
        "src/tests/staffWorkflow.test.ts",
        "src/tests/staffScheduling.test.ts",
    ])

    print(
        "\nPASS: Scheduling regression tests."
    )

    heading(
        "STEP 9: COMPLETE FRONTEND TEST SUITE"
    )

    repair.run_command([

        "npm",
        "run",
        "test",
    ])

    print(
        "\nPASS: Complete frontend test suite."
    )

    heading(
        "STEP 10: PRODUCTION BUILD"
    )

    repair.run_command([

        "npm",
        "run",
        "build",
    ])

    print(
        "\nPASS: Production build."
    )


def main():

    heading(
        "MEDIAGENT SCHEDULING INTEGRATION REPAIR V2"
    )

    # Ensure FastAPI is online before modifying files.

    openapi = repair.validate_environment()

    relocate_existing_backups()

    updated_files = prepare_updates(
        openapi
    )

    originals, backup_directory = (
        create_backups(updated_files)
    )

    try:

        heading(
            "STEP 6: APPLY ALL INTEGRATION CORRECTIONS"
        )

        for path, content in updated_files.items():

            path.write_text(
                content,
                encoding="utf-8",
            )

            print(
                "Updated:",
                path.relative_to(ROOT),
            )

        if OLD_BACKUP_ROOT.exists():

            raise RuntimeError(
                "Internal backup directory was recreated."
            )

        run_validations()

    except BaseException:

        restore_originals(originals)

        raise

    heading(
        "FINAL COMBINED INTEGRATION REPORT"
    )

    results = [

        "Backup test discovery corrected",

        "External source backups created",

        "Live doctor decision route verified",

        "Existing workflow test fixture corrected",

        "Frontend contract repaired",

        "Scheduling endpoint mappings corrected",

        "Doctor inbox response parser updated",

        "Clinical appointment coordination updated",

        "TypeScript validation passed",

        "Targeted scheduling tests passed",

        "Complete frontend test suite passed",

        "Production build passed",
    ]

    for result in results:

        print(f"PASS: {result}")

    print("\nBackup location:")
    print(backup_directory)

    print(
        "\nDatabase records were not modified."
    )

    print(
        "Backend authorization policies were not modified."
    )

    print(
        "Existing scheduling case 37 was preserved."
    )

    print(
        "\nALL SCHEDULING INTEGRATION "
        "VALIDATION STEPS PASSED"
    )

    print(
        "\nLive cross-role workflow testing "
        "is still required."
    )


if __name__ == "__main__":

    main()
