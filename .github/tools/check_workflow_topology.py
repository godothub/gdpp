#!/usr/bin/env python3
"""Validate the public CI control plane and immutable private-source contract."""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import shlex
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_ROOT = ROOT / ".github/workflows"
PORTABLE_RUNTIME_LOG = (
    'Path(log_path).write_text(result.stdout, encoding="utf-8", newline="\\n")'
)


def fail(message: str) -> None:
    raise SystemExit(f"workflow topology: {message}")


def load_workflow(path: Path) -> dict[str, Any]:
    try:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        fail(f"{path}: {error}")
    if not isinstance(workflow, dict):
        fail(f"{path}: workflow root must be a mapping")
    return workflow


def triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    value = workflow.get("on", workflow.get(True, {}))
    return value if isinstance(value, dict) else {}


def needs(job: dict[str, Any]) -> list[str]:
    value = job.get("needs", [])
    return value if isinstance(value, list) else [value]


def require_private_source_contract(name: str, workflow: dict[str, Any]) -> None:
    call = triggers(workflow).get("workflow_call")
    if not isinstance(call, dict):
        fail(f"{name} must support workflow_call")
    inputs = call.get("inputs", {})
    secrets = call.get("secrets", {})
    if "source_ref" not in inputs:
        fail(f"{name} must accept source_ref")
    if not secrets.get("GDPP_TOKEN", {}).get("required"):
        fail(f"{name} must require GDPP_TOKEN")


def require_single_revision(name: str, workflow: dict[str, Any]) -> None:
    """A moving input branch must be resolved once before starting the matrix."""
    jobs = workflow["jobs"]
    if jobs.get("source", {}).get("outputs", {}).get("sha") != "${{ steps.source.outputs.sha }}":
        fail(f"{name} must publish the revision resolved by checkout-source")
    for key, job in jobs.items():
        steps = [s for s in job.get("steps", []) if s.get("uses") == "./.github/actions/checkout-source"]
        if len(steps) != 1 or "if" in steps[0] or steps[0].get("continue-on-error"):
            fail(f"{name}:{key} must authenticate one source checkout")
        if key == "source":
            if steps[0].get("id") != "source":
                fail(f"{name} must use the authenticated source output")
            ref = "${{ inputs.source_ref }}"
        else:
            if "source" not in needs(job):
                fail(f"{name}:{key} does not wait for source resolution")
            ref = "${{ needs.source.outputs.sha }}"
        if steps[0].get("with", {}).get("ref") != ref:
            fail(f"{name}:{key} can check out a different source revision")


def required_command(job: dict[str, Any], tool: str, selector: str) -> list[str]:
    commands = []
    for step in job.get("steps", []):
        if "if" in step or step.get("continue-on-error"):
            continue
        for line in step.get("run", "").replace("\\\n", " ").splitlines():
            if not line.strip().startswith(tool + " "):
                continue
            args = shlex.split(line)
            selected = (("-R", selector) in zip(args, args[1:])
                        if tool == "ctest" else args[1:2] == [selector])
            if selected and not {"&&", "||", ";", "|"} & set(args):
                commands.append(args)
    if len(commands) != 1:
        fail(f"{job.get('name', 'job')} must run one mandatory {tool} {selector} check")
    return commands[0]


def require_godot_corpora(jobs: dict[str, Any], preflight: dict[str, Any]) -> None:
    for name in ("project-corpus", "official-demo-projects", "official-runtime-semantics"):
        job = jobs.get(name, {})
        if job.get("continue-on-error") or job.get("if") != (
            "${{ inputs.target == 'all' || inputs.target == 'project-corpus' || inputs.target == '4.8' }}"
        ):
            fail(f"{name} must run on the full, project-corpus and 4.8 gates")

    corpus = jobs["project-corpus"]
    expected_pin = {
        "--manifest": "test/compatibility/godot_parser_4_8.json",
        "--snapshot": "test/compatibility/godot_frontend_4_8.json",
        "--language-features": "src/gds2cil/src/frontend/language_features.cpp",
        "--unicode-table": "src/gdpp/include/gdpp/core/unicode_identifier_ranges.inc",
        "--build-root": "build",
        "--output": "build/godot-frontend-update",
    }
    for job in (preflight, corpus):
        command = required_command(job, "python3", "tools/update_godot_frontend.py")
        args = command[2:-1]
        if (command[1] != "tools/update_godot_frontend.py" or command[-1] != "--check-only"
                or len(args) != 2 * len(expected_pin)
                or dict(zip(args[::2], args[1::2])) != expected_pin):
            fail("Release and compatibility must verify the same Godot 4.8 frontend pin")
    for job, selector in (
        (corpus, r"^gdpp\.godot_frontend\.audit$"),
        (corpus, r"^gdpp\.compatibility\.frontend_snapshot$"),
        (jobs["official-runtime-semantics"], r"^gdpp\.compatibility\.official_runtime_features$"),
        (jobs["official-runtime-semantics"], r"^gdpp\.compatibility\.official_runtime_release_reflection$"),
    ):
        command = required_command(job, "ctest", selector)
        if "--no-tests=error" not in command:
            fail(f"CTest must run the mandatory {selector} test explicitly")
    demos = jobs["official-demo-projects"]
    for operation in ("fetch", "run"):
        command = required_command(demos, "python3", f"tools/{operation}_compatibility_corpus.py")
        if "--all-projects" not in command or "test/compatibility/official_projects.json" not in command:
            fail("Official demo coverage must fetch and compile the complete pinned corpus")


def require_elf_profile_gate(step: dict[str, Any], profile: str, platform: str,
                             architecture: str, library: str) -> None:
    if "if" in step or step.get("continue-on-error"):
        fail("native ELF profile checks cannot skip or ignore failures")
    if ".symtab" in step.get("run", ""):
        fail("native ELF symbol policy must use the shared verifier without conflicting shell checks")
    lines = step.get("run", "").replace("\\\n", " ").splitlines()
    commands = [shlex.split(line) for line in lines if "verify_elf_profile.py" in line]
    tool = "$GITHUB_WORKSPACE/.github/tools/verify_elf_profile.py"
    if len(commands) != 1 or commands[0][:2] != ["python3", tool]:
        fail("native ELF profile checks must use the shared verifier once")
    arguments = commands[0][2:]
    expected = {
        "--library": library,
        "--receipt": "example/addons/gdpp/build/project/diagnostics-build.json",
        "--profile": profile,
        "--platform": platform,
        "--architecture": architecture,
    }
    if len(arguments) != 2 * len(expected) or dict(zip(arguments[::2], arguments[1::2])) != expected:
        fail("native ELF profile check must bind the expected mode, target, library and receipt")


def require_release_components(workflows: dict[str, Any]) -> None:
    package_steps = workflows["package-release.yml"]["jobs"]["package"]["steps"]
    materializers = [step for step in package_steps
                     if 'component_artifact.py" materialize' in step.get("run", "")
                     and "if" not in step and not step.get("continue-on-error")]
    if len(materializers) != 1:
        fail("package-release.yml must authenticate components before assembly")
    hosts = workflows["host-components.yml"]["jobs"]["build"]["strategy"]["matrix"]["include"]
    web = workflows["web.yml"]["jobs"]["target-sdk"]["strategy"]["matrix"]
    components = ["gdpp-android-arm64", "gdpp-ios"]
    components.extend(f"gdpp-host-{entry['host']}" for entry in hosts)
    components.extend(f"gdpp-web-{profile}-{variant}"
                      for profile in web["profile"] for variant in web["variant"])
    expected = materializers[0].get("env", {}).get("COMPONENTS", "").split()
    if sorted(expected) != sorted(components):
        fail("release component list differs from the producer matrices")
    before_assembly = package_steps[:package_steps.index(materializers[0])]
    downloads = [step["with"] for step in before_assembly
                 if step.get("uses", "").startswith("actions/download-artifact@")
                 and "if" not in step and not step.get("continue-on-error")]
    for component in components:
        name = component + "-${{ steps.source.outputs.sha }}"
        if sum(d.get("name") == name or fnmatchcase(name, d.get("pattern", ""))
               for d in downloads) != 1:
            fail(f"release must download exactly one copy of {component}")


def main() -> int:
    workflows = {
        path.name: load_workflow(path)
        for path in sorted(WORKFLOW_ROOT.glob("*.yml"))
    }
    release = workflows["release.yml"]
    release_jobs = release["jobs"]

    checkout_source = (ROOT / ".github/actions/checkout-source/action.yml").read_text(
        encoding="utf-8"
    )
    if "fetch-depth: 0" not in checkout_source:
        fail("private source checkout must retain complete history for release-range gates")
    if "HEAD:.github" not in checkout_source or "source_pipeline_tree" not in checkout_source:
        fail("private source checkout must validate the public control-plane tree")
    if "pipeline_sha" in checkout_source or (
        'test "$pipeline_sha" = "$GITHUB_SHA"' in checkout_source
    ):
        fail("private source checkout cannot bind release-file commits to a pipeline SHA")
    for contract in (
        "private_step_capture.sh",
        "private_step_capture.py",
        "BASH_ENV=",
    ):
        if contract not in checkout_source:
            fail(f"private source checkout must arm the output boundary with {contract}")
    if checkout_source.find("BASH_ENV=") > checkout_source.find(
        "repository: abandoft/gdpp"
    ):
        fail("private output boundary must be armed before the private checkout")

    for name, workflow in workflows.items():
        default_run = workflow.get("defaults", {}).get("run", {})
        if default_run.get("shell") != "bash":
            fail(f"{name} must route every private run step through BASH_ENV")
        for job_name, job in workflow.get("jobs", {}).items():
            for step in job.get("steps", []):
                if "run" in step and step.get("shell", "bash") != "bash":
                    fail(
                        f"{name}:{job_name} overrides the protected Bash output boundary"
                    )
        source_text = (WORKFLOW_ROOT / name).read_text(encoding="utf-8")
        for line in source_text.splitlines():
            if "trap " in line and " EXIT" in line and (
                "gdpp_private_capture_exit" not in line
            ):
                fail(f"{name} declares an EXIT trap that bypasses the output boundary")

    setup_godot = (ROOT / ".github/actions/setup-godot/action.yml").read_text(
        encoding="utf-8"
    )
    for template_set in ("host", "linux", "macos", "windows", "android", "web"):
        if f'$GODOT_TEMPLATES" != "{template_set}"' not in setup_godot:
            fail(f"official Godot setup must accept the {template_set} template set")

    native_integration = (WORKFLOW_ROOT / "native-integration.yml").read_text(
        encoding="utf-8"
    )
    if 'test "${GDPP_PRIVATE_CAPTURE_ACTIVE:-}" = 1' not in native_integration:
        fail("native integration must exercise the private output boundary on every host")

    quality_source = (WORKFLOW_ROOT / "quality.yml").read_text(encoding="utf-8")
    if "git ls-files -z -- src test cmake" not in quality_source:
        fail("quality formatting must inspect every tracked authored C++ source")
    if "git diff" in quality_source or "git log" in quality_source:
        fail("quality formatting cannot depend on release commit ordering")
    quality = workflows["quality.yml"]["jobs"]["source"]
    if required_command(quality, "python3", "-B") != [
        "python3", "-B", "-m", "unittest", "discover",
        "-s", "$GITHUB_WORKSPACE/.github/tools", "-p", "test_*.py",
    ]:
        fail("quality.yml must run the CI tools test suite")
    for test_tool in (
        "test_sync_release_files.py",
        "test_component_artifact.py",
        "test_publish_release_transaction.py",
        "test_private_step_capture.py",
        "test_audit_packaged_binaries.py",
        "test_verify_elf_profile.py",
        "test_verify_release_assets.py",
    ):
        if not (ROOT / ".github/tools" / test_tool).is_file():
            fail(f"missing CI tool tests: {test_tool}")

    for name in ("core.yml", "godot-compatibility.yml"):
        require_single_revision(name, workflows[name])

    mixed = [step for step in workflows["core.yml"]["jobs"]["managed-aot"]["steps"]
             if "tools/run_mixed_comparison.py" in step.get("run", "")]
    if (len(mixed) != 1 or mixed[0].get("continue-on-error") or
            mixed[0].get("env", {}).get("PERFORMANCE_REFERENCE") != "${{ inputs.performance_reference }}" or
            any(item not in mixed[0]["run"] for item in (
                'tools/prepare_performance_reference.py --reference "$PERFORMANCE_REFERENCE"',
                '--addon example/addons/gdpp', '--reference-addon "$parent/example/addons/gdpp"'))):
        fail("Mixed Release calls require independent candidate and reference builds on the same runner")

    tsan = workflows["core.yml"]["jobs"]["tsan"]
    if tsan.get("env", {}).get("CXX") != "g++-12":
        fail("TSan must select the compiler/runtime with timed-condition-variable support")
    tsan_steps = tsan.get("steps", [])
    probe_steps = [
        step for step in tsan_steps
        if "tsan_runtime_smoke.cpp" in step.get("run", "")
    ]
    if len(probe_steps) != 1 or probe_steps[0].get("continue-on-error") or "if" in probe_steps[0]:
        fail("TSan must run its timed-wait capability probe without skipping failures")
    if not (ROOT / ".github/tools/tsan_runtime_smoke.cpp").is_file():
        fail("TSan timed-wait capability source is missing")
    configured = [
        index for index, step in enumerate(tsan_steps)
        if "Configure thread-safety" in step.get("name", "")
    ]
    if len(configured) != 1 or tsan_steps.index(probe_steps[0]) >= configured[0]:
        fail("TSan capability probe must precede project configuration")
    if '-DCMAKE_CXX_COMPILER="$CXX"' not in tsan_steps[configured[0]].get("run", ""):
        fail("TSan project and capability probe must use the same selected compiler")

    compatibility = workflows["godot-compatibility.yml"]
    fast_gui = compatibility["jobs"].get("editor-input", {})
    if (fast_gui.get("runs-on") != "ubuntu-22.04" or fast_gui.get("timeout-minutes") != 15
            or fast_gui.get("if") != "${{ inputs.target != 'project-corpus' }}"
            or fast_gui.get("strategy", {}).get("fail-fast") is not False):
        fail("Godot editor input must have an independent mandatory fast GUI gate")
    fast_matrix = fast_gui.get("strategy", {}).get("matrix", {}).get("version", "")
    if any(version not in fast_matrix for version in ("4.4.1", "4.5.2", "4.6.3", "4.7.2", "4.8")):
        fail("The fast GUI gate must cover all supported Godot versions")
    engine = compatibility["jobs"]["engine"]
    dedicated = compatibility["jobs"]["performance"]
    separate_versions = dedicated["strategy"]["matrix"]["version"]
    if (dedicated.get("if") != "${{ inputs.target == 'all' }}" or
            sorted(separate_versions) != ["4.6.3", "4.7.2", "4.8"]):
        fail("Full releases must split exactly the three longest runtime comparisons")
    inline = "${{ inputs.target != 'all' || matrix.version == '4.4.1' || matrix.version == '4.5.2' }}"
    for job, condition in ((engine, inline), (dedicated, None)):
        performance = [step for step in job["steps"] if "tools/run_performance_gate.py" in step.get("run", "")]
        if (job.get("continue-on-error") or job["strategy"].get("fail-fast") is not False or
                len(performance) != 1 or performance[0].get("if") != condition or
                performance[0].get("continue-on-error") or
                performance[0].get("env", {}).get("PERFORMANCE_REFERENCE") != "${{ inputs.performance_reference }}" or
                any(item not in performance[0]["run"] for item in (
                    'tools/prepare_performance_reference.py --reference "$PERFORMANCE_REFERENCE"',
                    "for performance_mode in native bridge", "--ordinary-addon-bridge",
                    "--repeats 5", "--samples 9", "--iterations 100000",
                    'run_performance_case "$parent" --record-reference', '--reference-report "$parent/',
                    'run_performance_case "$GDPP_SOURCE_ROOT" "${history_options[@]}"'))):
            fail("Each editor requires same-runner performance history in both runtime modes")
    engine_matrix = engine["strategy"]["matrix"]["version"]
    if (engine.get("continue-on-error") or engine.get("if") != (
            "${{ inputs.target != 'project-corpus' && inputs.target != 'editor-input' }}")
            or any(engine_matrix.count(f'"{version}"') != 1
                   for version in ("4.4.1", "4.5.2", *separate_versions))):
        fail("Godot compatibility must run each supported engine exactly once")
    fast_steps = [step for step in fast_gui.get("steps", [])
                  if "test/editor_progress_input_test.py" in step.get("run", "")]
    if len(fast_steps) != 1:
        fail("The fast GUI gate must execute the original editor input regression")
    fast_step = fast_steps[0]
    fast_arguments = shlex.split(fast_step.get("run", ""))
    if (fast_arguments != [
            "xvfb-run", "-a", "-s", "-screen 0 1280x720x24 -nolisten tcp",
            "python3", "test/editor_progress_input_test.py", "--godot",
            "${{ steps.godot.outputs.executable }}", "--source-root", "$GDPP_SOURCE_ROOT",
            "--work-root", "build/ci/editor-progress-input",
        ] or "if" in fast_step or fast_step.get("continue-on-error")
            or fast_step.get("timeout-minutes") != 3):
        fail("The fast GUI gate must use a fresh display and preserve its fixture and budget")
    for trigger_name in ("workflow_call", "workflow_dispatch"):
        diagnostics = triggers(compatibility)[trigger_name]["inputs"].get("private_diagnostics", {})
        if diagnostics.get("type") != "boolean" or diagnostics.get("default") is not False:
            fail("Private GUI evidence must be explicitly enabled and disabled by default")
    diagnostic_condition = "${{ failure() && inputs.private_diagnostics && inputs.target == 'editor-input' }}"
    seal_steps = [step for step in fast_gui["steps"] if step.get("id") == "sealed-evidence"]
    if len(seal_steps) != 1 or seal_steps[0].get("if") != diagnostic_condition:
        fail("Private GUI evidence may only be sealed for an explicitly requested failed GUI probe")
    installers = [step for step in fast_gui["steps"]
                  if step.get("name") == "Install the pinned private diagnostic sealer"]
    if (len(installers) != 1 or installers[0].get("if") != diagnostic_condition
            or shlex.split(installers[0].get("run", "")) != [
                "python3", "-m", "pip", "install", "--disable-pip-version-check",
                "--requirement", "$GITHUB_WORKSPACE/.github/tools/requirements.txt"]
            or fast_gui["steps"].index(installers[0]) >= fast_gui["steps"].index(seal_steps[0])
            or seal_steps[0].get("env", {}).get("SOURCE_SHA") != "${{ steps.source.outputs.sha }}"):
        fail("The private sealer dependency and source identity must remain opt-in and authenticated")
    if shlex.split(seal_steps[0].get("run", "")) != [
            "python3", "$GITHUB_WORKSPACE/.github/tools/seal_private_gui_evidence.py",
            "--root", "build/ci/editor-progress-input", "--source-sha", "$SOURCE_SHA",
            "--pipeline-sha", "$GITHUB_SHA", "--engine-version", "${{ matrix.version }}",
            "--output", "build/ci/editor-progress-input/sealed-private-gui-evidence.json"]:
        fail("The private GUI sealer must bind the fixed fixture and immutable CI identity")

    engine_steps = engine["steps"]
    parity_steps = [
        (index, step) for index, step in enumerate(engine_steps)
        if step.get("id") == "language-parity"
    ]
    if len(parity_steps) != 1:
        fail("Godot compatibility must require GDScript language parity explicitly")
    parity_index, parity = parity_steps[0]
    if (parity.get("continue-on-error") or parity.get("if") != (
            "${{ startsWith(matrix.version, '4.7') || startsWith(matrix.version, '4.8') }}")
            or shlex.split(parity.get("run", "")) != [
                "ctest", "--preset", "plugin", "--no-tests=error",
                "-R", r"^gdpp\.compatibility\.language_parity$"]):
        fail("The 4.7 and 4.8 language parity gate must fail on missing or failing tests")
    display_install = [
        index for index, step in enumerate(engine_steps)
        if all(package in step.get("run", "") for package in ("protobuf-compiler", "xvfb", "xauth"))
    ]
    lifecycle_steps = [
        (index, step) for index, step in enumerate(engine_steps)
        if index != parity_index and "ctest --preset plugin" in step.get("run", "")
    ]
    if len(display_install) != 1 or len(lifecycle_steps) != 1:
        fail("Godot compatibility must install a virtual display for its full lifecycle suite")
    lifecycle_index, lifecycle = lifecycle_steps[0]
    if display_install[0] >= lifecycle_index or not lifecycle["run"].startswith("xvfb-run "):
        fail("Godot compatibility must run its full lifecycle suite inside the virtual display")
    if "if" in lifecycle or lifecycle.get("continue-on-error"):
        fail("Godot lifecycle display validation cannot skip or ignore failures")
    exclusions = ("${{ inputs.target == 'all' && matrix.version != '4.8' && "
                  "'^(standalone-codegen|core|engine-independent)$' || '^standalone-codegen$' }}")
    if (lifecycle.get("env", {}).get("EXCLUDE_LABELS") != exclusions or
            shlex.split(lifecycle["run"])[-8:] != [
                "ctest", "--preset", "plugin", "--label-exclude", "$EXCLUDE_LABELS",
                "--no-tests=error", "-E", r"^gdpp\.compatibility\.language_parity$"]):
        fail("Only shared compiler checks and separately required parity may leave the lifecycle selection")
    gui_configurations = [
        (index, step) for index, step in enumerate(engine_steps)
        if step.get("name") == "Configure compiler plugin and SDK"
    ]
    if len(gui_configurations) != 1:
        fail("Godot compatibility must configure its editor GUI input tests")
    gui_index, gui_configuration = gui_configurations[0]
    if not gui_index < parity_index < lifecycle_index:
        fail("Run language parity after configuring the matrix editor and before the full suite")
    gui_flags = [argument for argument in shlex.split(gui_configuration.get("run", ""))
                 if argument.startswith("-DGDPP_ENABLE_EDITOR_GUI_TESTS")]
    if (gui_flags != ["-DGDPP_ENABLE_EDITOR_GUI_TESTS=ON"] or gui_index >= lifecycle_index
            or "if" in gui_configuration or gui_configuration.get("continue-on-error")):
        fail("Every supported Godot version must enable the real editor GUI input tests")
    for display_job, test_index in (
            (fast_gui, fast_gui["steps"].index(fast_step)),
            (compatibility["jobs"]["engine"], gui_index)):
        steps = display_job["steps"]
        providers = [(index, step) for index, step in enumerate(steps)
                     if step.get("uses") == "./.github/actions/setup-editor-display"]
        dependencies = [index for index, step in enumerate(steps)
                        if all(package in step.get("run", "") for package in (
                            "xvfb", "xauth", "libvulkan1", "mesa-vulkan-drivers", "vulkan-tools"))]
        if (len(providers) != 1 or len(dependencies) != 1
                or not dependencies[0] < providers[0][0] < test_index
                or "if" in providers[0][1] or providers[0][1].get("continue-on-error")):
            fail("Every editor GUI gate must configure a verified software Vulkan provider first")

    release_steps = [step for step in engine_steps
                     if step.get("name") == "Export, run and audit binary-only project"]
    debug_steps = [step for step in engine_steps if "--export-debug " in step.get("run", "")]
    android_steps = [step for step in workflows["android.yml"]["jobs"]["apk"]["steps"]
                     if "--export-release 'Android arm64'" in step.get("run", "")]
    if len(release_steps) != 1 or len(debug_steps) != 1 or len(android_steps) != 1:
        fail("ELF profile checks must cover Linux Release, native Debug and Android Release")
    require_elf_profile_gate(release_steps[0], "release", "linux", "x86_64", "$project")
    require_elf_profile_gate(debug_steps[0], "debug", "linux", "x86_64", "$project")
    require_elf_profile_gate(android_steps[0], "release", "android", "arm64", "$project_so")
    if not (ROOT / ".github/tools/verify_elf_profile.py").is_file():
        fail("the shared ELF profile verifier is missing")

    for name, workflow in workflows.items():
        if workflow.get("permissions", {}).get("contents") != "read":
            fail(f"{name} must default to contents: read")
        if "pull_request" in triggers(workflow):
            fail(f"{name} must never execute for pull requests")

    permitted_artifact_jobs = {
        ("godot-compatibility.yml", "editor-input"),
        ("android.yml", "target-sdk"),
        ("host-components.yml", "build"),
        ("ios.yml", "target-sdk"),
        ("package-release.yml", "package"),
        ("web.yml", "target-sdk"),
    }
    expected_component_uploads = {
        ("android.yml", "target-sdk"): (
            "gdpp-android-arm64-${{ steps.source.outputs.sha }}",
            "source/build/component-artifacts/"
            "gdpp-android-arm64-${{ steps.source.outputs.sha }}",
        ),
        ("host-components.yml", "build"): (
            "gdpp-host-${{ matrix.host }}-${{ steps.source.outputs.sha }}",
            "source/build/component-artifacts/"
            "gdpp-host-${{ matrix.host }}-${{ steps.source.outputs.sha }}",
        ),
        ("ios.yml", "target-sdk"): (
            "gdpp-ios-${{ steps.source.outputs.sha }}",
            "source/build/component-artifacts/gdpp-ios-${{ steps.source.outputs.sha }}",
        ),
        ("web.yml", "target-sdk"): (
            "gdpp-web-${{ matrix.profile }}-${{ matrix.variant }}-"
            "${{ steps.source.outputs.sha }}",
            "source/build/component-artifacts/"
            "gdpp-web-${{ matrix.profile }}-${{ matrix.variant }}-"
            "${{ steps.source.outputs.sha }}",
        ),
    }
    observed_artifact_jobs: set[tuple[str, str]] = set()
    for workflow_name, workflow in workflows.items():
        for job_name, job in workflow["jobs"].items():
            uploads = [
                step
                for step in job.get("steps", [])
                if str(step.get("uses", "")).startswith("actions/upload-artifact@")
            ]
            if uploads and (workflow_name, job_name) not in permitted_artifact_jobs:
                fail(
                    f"{workflow_name}:{job_name} cannot upload private diagnostics or "
                    "unreleased source trees"
                )
            if uploads:
                observed_artifact_jobs.add((workflow_name, job_name))
            if len(uploads) > (1 if (workflow_name, job_name) in permitted_artifact_jobs else 0):
                fail(f"{workflow_name}:{job_name} declares unexpected artifact uploads")
            for upload in uploads:
                options = upload.get("with", {})
                name = str(options.get("name", ""))
                path = str(options.get("path", ""))
                if (workflow_name, job_name) == ("godot-compatibility.yml", "editor-input"):
                    if (name != "gdpp-sealed-gui-${{ matrix.version }}-${{ steps.source.outputs.sha }}-${{ github.run_id }}"
                            or path != "source/build/ci/editor-progress-input/sealed-private-gui-evidence.json"
                            or upload.get("if") != "${{ failure() && inputs.private_diagnostics && inputs.target == 'editor-input' && steps.sealed-evidence.outcome == 'success' }}"
                            or options.get("if-no-files-found") != "error"
                            or options.get("retention-days") != 1
                            or options.get("include-hidden-files", False)):
                        fail("Only the exact fixed-recipient encrypted GUI envelope may be retained")
                elif workflow_name == "package-release.yml":
                    if name != "gdpp-release-packages-${{ steps.source.outputs.sha }}":
                        fail("release package artifact must bind the private source SHA")
                    package_paths = [
                        line.strip() for line in path.splitlines() if line.strip()
                    ]
                    if package_paths != [
                        "source/build/release/gdpp.zip",
                        "source/build/release/gdpp-compiler.zip",
                        "source/build/release/SHA256SUMS",
                    ]:
                        fail("release package artifact must contain the exact public assets")
                else:
                    expected_name, expected_path = expected_component_uploads[
                        (workflow_name, job_name)
                    ]
                    if name != expected_name or path != expected_path:
                        fail(f"{workflow_name}:{job_name} component upload is not exact")
                    if options.get("include-hidden-files") is not True:
                        fail(
                            f"{workflow_name}:{job_name} must preserve its exact sealed topology"
                        )
    if observed_artifact_jobs != permitted_artifact_jobs:
        fail("required authenticated component/package artifact producers are incomplete")
    control_plane_source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(WORKFLOW_ROOT.parent.rglob("*.yml"))
    )
    if "audit_public_artifact" in control_plane_source:
        fail("the control plane cannot rely on a heuristic diagnostic source scanner")
    for workflow_name in (
        "android.yml",
        "host-components.yml",
        "ios.yml",
        "web.yml",
    ):
        source = (WORKFLOW_ROOT / workflow_name).read_text(encoding="utf-8")
        if "component_artifact.py\" seal" not in source:
            fail(f"{workflow_name} must seal every uploaded component artifact")
        for job in workflows[workflow_name]["jobs"].values():
            for step in job.get("steps", []):
                commands = step.get("run", "").replace("\\\n", " ").splitlines()
                seals = [shlex.split(line) for line in commands
                         if 'component_artifact.py" seal' in line]
                if not seals:
                    continue
                audits = [shlex.split(line) for line in commands
                          if "audit_packaged_binaries.py" in line]
                if (len(seals) != 1 or len(audits) != 1 or "if" in step
                        or step.get("continue-on-error")):
                    fail(f"{workflow_name} must audit each component before sealing")
                sealed_arguments = dict(zip(seals[0][3::2], seals[0][4::2]))
                expected_audit = [
                    "python3", "$GITHUB_WORKSPACE/.github/tools/audit_packaged_binaries.py",
                    "--component-root", sealed_arguments.get("--root"),
                    "--source-root", "$GDPP_SOURCE_ROOT",
                ]
                run = step.get("run", "")
                if (audits[0] != expected_audit or
                        run.index("audit_packaged_binaries.py") > run.index("component_artifact.py")):
                    fail(f"{workflow_name} must audit the sealed component and exact source root first")
    require_release_components(workflows)

    publish = release_jobs["publish"]
    if publish.get("permissions", {}).get("contents") != "write":
        fail("only the publish job may request contents: write")
    publish_steps = publish.get("steps", [])
    public_checkout = next(
        (step for step in publish_steps if step.get("name") == "Check out public pipeline"),
        None,
    )
    if not isinstance(public_checkout, dict):
        fail("publish must check out the public control plane")
    checkout_options = public_checkout.get("with", {})
    if checkout_options.get("persist-credentials") is not True:
        fail("publish checkout must expose its scoped token for the release-file commit")
    if checkout_options.get("ref") != "${{ github.sha }}":
        fail("publish must execute trusted local actions from the triggering control-plane SHA")
    public_worktree = next(
        (step for step in publish_steps if step.get("id") == "public-worktree"), None
    )
    if not isinstance(public_worktree, dict):
        fail("publish must authenticate a separate writable default-branch worktree")
    worktree_source = str(public_worktree.get("run", ""))
    for contract in (
        'trusted_pipeline_tree="$(git rev-parse "$GITHUB_SHA:.github")"',
        'default_pipeline_tree="$(git rev-parse "$default_sha:.github")"',
        'test "$default_pipeline_tree" = "$trusted_pipeline_tree"',
        "git worktree add --detach",
    ):
        if contract not in worktree_source:
            fail(f"publish default-branch worktree authentication is missing {contract}")
    release_files = next(
        (step for step in publish_steps if step.get("id") == "release-files"), None
    )
    public_metadata = next(
        (step for step in publish_steps if step.get("id") == "public-metadata"), None
    )
    if not isinstance(release_files, dict) or not isinstance(public_metadata, dict):
        fail("publish must synchronize and commit public release files")
    if ".github/tools/sync_release_files.py" not in str(release_files.get("run", "")):
        fail("publish must use the fixed release-file synchronizer")
    metadata_source = str(public_metadata.get("run", ""))
    for release_file in ("CHANGELOG.md", "README.md", "README-ZH.md"):
        if release_file not in metadata_source:
            fail(f"publish release-file allowlist is missing {release_file}")
    if "CHANGELOG-ZH.md" in metadata_source:
        fail("publish must not synchronize the private Chinese changelog")
    if "git config user.name 'moluopro'" not in metadata_source or (
        "git config user.email 'moluopro@qq.com'"
    ) not in metadata_source:
        fail("public release-file commits must use the product owner identity")
    if "github-actions[bot]" in metadata_source:
        fail("public release-file commits must not be attributed to an automation bot")
    release_transaction = next(
        (
            step
            for step in publish_steps
            if step.get("name") == "Commit the authenticated draft release transaction"
        ),
        None,
    )
    if not isinstance(release_transaction, dict):
        fail("publish must use the authenticated draft release transaction")
    transaction_source = str(release_transaction.get("run", ""))
    for contract in (
        ".github/tools/publish_release_transaction.py",
        '--source-sha "$SOURCE_SHA"',
        '--target-sha "$PUBLIC_SHA"',
        "--assets build/release",
    ):
        if contract not in transaction_source:
            fail(f"authenticated release transaction is missing {contract}")
    if release.get("permissions", {}).get("actions") != "read":
        fail("release.yml must allow called workflows to read package artifacts")
    if set(triggers(release)) != {"workflow_dispatch"}:
        fail("release.yml must expose only workflow_dispatch")
    release_inputs = triggers(release)["workflow_dispatch"].get("inputs", {})
    source_input = release_inputs.get("source_ref", {})
    if not source_input.get("required") or "default" in source_input:
        fail("release source_ref must be a required exact SHA without a mutable default")
    source_validation = next(
        (
            step
            for step in release_jobs["preflight"].get("steps", [])
            if step.get("name") == "Validate the immutable private source input"
        ),
        None,
    )
    if not isinstance(source_validation, dict) or "^[0-9a-f]{40}$" not in str(
        source_validation.get("run", "")
    ):
        fail("release preflight must require an exact 40-character private source SHA")
    require_godot_corpora(compatibility["jobs"], release_jobs["preflight"])

    parallel = {
        "quality-gate": "quality.yml",
        "core-gate": "core.yml",
        "native-gate": "native-integration.yml",
        "godot-gate": "godot-compatibility.yml",
        "android-gate": "android.yml",
        "web-gate": "web.yml",
        "ios-gate": "ios.yml",
        "host-components": "host-components.yml",
    }
    for job_name, workflow_name in parallel.items():
        workflow = workflows[workflow_name]
        require_private_source_contract(workflow_name, workflow)
        if "workflow_dispatch" not in triggers(workflow):
            fail(f"{workflow_name} must support standalone workflow_dispatch")
        job = release_jobs[job_name]
        if job.get("uses") != f"./.github/workflows/{workflow_name}":
            fail(f"{job_name} must invoke {workflow_name}")
        if needs(job) != ["preflight"]:
            fail(f"{job_name} must start immediately after preflight")
        if job.get("with", {}).get("source_ref") != (
            "${{ needs.preflight.outputs.source_sha }}"
        ):
            fail(f"{job_name} must use the immutable preflight source SHA")
        if job.get("secrets", {}).get("GDPP_TOKEN") != "${{ secrets.GDPP_TOKEN }}":
            fail(f"{job_name} must pass only the explicit source token")
        if job_name in ("core-gate", "godot-gate") and job["with"].get("performance_reference") != (
            "${{ needs.preflight.outputs.performance_reference }}"
        ):
            fail(f"{job_name} must use the previous stable source pinned by preflight")

    package_workflow = workflows["package-release.yml"]
    require_private_source_contract("package-release.yml", package_workflow)
    if "workflow_dispatch" in triggers(package_workflow):
        fail("package-release.yml cannot run without producer artifacts")
    package_job = release_jobs["packages"]
    if package_job.get("uses") != "./.github/workflows/package-release.yml":
        fail("packages must invoke package-release.yml")
    expected_package_needs = sorted([*parallel, "preflight"])
    if sorted(needs(package_job)) != expected_package_needs:
        fail("packages must wait for preflight and every producer")
    package_source = (WORKFLOW_ROOT / "package-release.yml").read_text(encoding="utf-8")
    if "gdpp-all.zip" in package_source or "gdpp-lite.zip" in package_source:
        fail("version-neutral Host ABI releases cannot publish legacy plugin editions")
    if "gdpp.zip" not in package_source:
        fail("package-release.yml must assemble and audit gdpp.zip")
    for contract in (
        "tools/package_compiler_release.py pack",
        "tools/package_compiler_release.py verify",
        "gdpp-compiler.zip",
        "sha256sum -- gdpp-compiler.zip gdpp.zip > SHA256SUMS",
    ):
        if contract not in package_source:
            fail(f"package-release.yml must include the compiler asset contract: {contract}")
    host_source = (WORKFLOW_ROOT / "host-components.yml").read_text(encoding="utf-8")
    if "-DGDPP_BUILD_CLI=ON" not in host_source or "tools/package_compiler_release.py stage" not in host_source:
        fail("desktop host producers must build and seal their standalone compiler")
    smoke_workflow = workflows["release-package-smoke.yml"]
    require_private_source_contract("release-package-smoke.yml", smoke_workflow)
    if smoke_workflow.get("permissions", {}).get("actions") != "read":
        fail("release-package-smoke.yml must read assembled package artifacts")
    if "workflow_dispatch" in triggers(smoke_workflow):
        fail("release package smoke cannot combine an arbitrary source with a cross-run artifact")
    smoke_source_text = (WORKFLOW_ROOT / "release-package-smoke.yml").read_text(
        encoding="utf-8"
    )
    if "artifact_run_id" in smoke_source_text:
        fail("release package smoke cannot accept an unauthenticated artifact run identifier")
    smoke_matrix = smoke_workflow["jobs"]["desktop"]["strategy"]["matrix"]["include"]
    actual_smokes = sorted(
        (entry["archive"], entry["os"], entry["platform_host"], entry["toolchain"], entry["compiler"])
        for entry in smoke_matrix
    )
    expected_smokes = sorted(
        (
            ("gdpp.zip", "macos-26", "mac-universal", "clang", "clang++"),
            ("gdpp.zip", "ubuntu-22.04", "linux-x64", "gcc", "g++"),
            ("gdpp.zip", "windows-2025", "windows-x64", "msvc", "cl.exe"),
            ("gdpp.zip", "windows-2025", "windows-x64", "mingw", "g++.exe"),
        )
    )
    if actual_smokes != expected_smokes:
        fail("installed package smoke matrix is incomplete")
    smoke_job = release_jobs["package-smoke"]
    if smoke_job.get("uses") != "./.github/workflows/release-package-smoke.yml":
        fail("package-smoke must invoke release-package-smoke.yml")
    if sorted(needs(smoke_job)) != ["packages", "preflight"]:
        fail("package-smoke must retain source identity and wait for packages")

    readiness_needs = sorted([*parallel, "packages", "package-smoke"])
    if sorted(needs(release_jobs["readiness"])) != readiness_needs:
        fail("readiness must aggregate every delivery result")
    if sorted(needs(publish)) != ["preflight", "readiness"]:
        fail("publish must retain source identity and depend on readiness")

    for name, workflow in workflows.items():
        if name == "release.yml":
            continue
        source_checkouts = sum(
            step.get("uses") == "./.github/actions/checkout-source"
            for job in workflow["jobs"].values()
            for step in job.get("steps", [])
        )
        if source_checkouts == 0:
            fail(f"{name} must check out private source")

    compatibility_jobs = workflows["godot-compatibility.yml"]["jobs"]
    managed = compatibility_jobs["managed-projects"]
    managed_commands = "\n".join(step.get("run", "") for step in managed["steps"])
    for check in (
        "test/compatibility/managed/*.json",
        "tools/fetch_compatibility_corpus.py",
        "test/managed_corpus.py",
        "--target gdpp gdpp_cil_corpus",
        "--decoder build/dev/bin/gdpp_cil_corpus",
        '"$failed"',
    ):
        if check not in managed_commands:
            fail(f"the managed project corpus must retain {check}")
    if managed.get("continue-on-error") or any(
        step.get("continue-on-error") for step in managed["steps"]
    ):
        fail("managed project corpus failures must fail the workflow")
    performance_steps = compatibility_jobs["external-release-performance"]["steps"]
    performance_build = next(
        (
            step
            for step in performance_steps
            if step.get("name")
            == "Build the macOS editor add-on and universal Release SDK"
        ),
        None,
    )
    if not isinstance(performance_build, dict) or (
        "-DCMAKE_OSX_ARCHITECTURES=arm64;x86_64"
        not in str(performance_build.get("run", ""))
    ):
        fail("external Release performance must build the macOS universal SDK")
    external_projects = compatibility_jobs["external-projects"]
    external_matrix = external_projects["strategy"]["matrix"]["include"]
    supplemental_projects = {
        entry["id"]: entry.get("supplemental_engine")
        for entry in external_matrix
        if entry.get("supplemental_engine") is not None
    }
    expected_supplemental_projects = {
        "konado": "4.8",
        "source-of-mana": "4.8",
    }
    if supplemental_projects != expected_supplemental_projects:
        fail(
            "the external-project matrix must supplement the declared 4.7.1 projects "
            "with Godot 4.8"
        )
    external_steps = external_projects["steps"]
    for job, expected in ((external_projects, {"8.0.x", "10.0.x"}), (managed, {"10.0.x"})):
        installed = {
            version
            for step in job["steps"]
            if step.get("uses", "").startswith("actions/setup-dotnet@") and not step.get("if")
            for version in step.get("with", {}).get("dotnet-version", "").split()
        }
        if not expected.issubset(installed):
            fail(f"managed project tests must install the required SDKs {sorted(expected)}")
    source_checks = [
        index for index, step in enumerate(external_steps)
        if "test/managed_corpus.py" in step.get("run", "")
        and "--decoder build/plugin/bin/gdpp_cil_corpus" in step["run"]
        and not step.get("if") and not step.get("continue-on-error")
    ]
    lifecycle = [
        index for index, step in enumerate(external_steps)
        if "tools/run_external_project_e2e.py" in step.get("run", "")
    ]
    if len(source_checks) != 1 or not lifecycle or source_checks[0] >= min(lifecycle):
        fail("external projects must check every tracked Godot SDK project before import")
    steps_by_name = {
        step.get("name"): step for step in external_steps if step.get("name")
    }
    steps_by_id = {
        step.get("id"): step for step in external_steps if step.get("id")
    }
    primary_step = steps_by_name.get("Import, AOT build, export, audit and launch")
    supplemental_step = steps_by_name.get(
        "Run the source-identical supplemental complete-project lifecycle"
    )
    supplemental_rebuild = steps_by_name.get(
        "Rebuild the installed add-on for the supplemental Godot patch"
    )
    supplemental_setup = steps_by_id.get("supplemental_godot")
    if not all(
        isinstance(step, dict)
        for step in (
            primary_step,
            supplemental_step,
            supplemental_rebuild,
            supplemental_setup,
        )
    ):
        fail("external-project compatibility must declare primary and supplemental lifecycles")
    assert isinstance(primary_step, dict)
    assert isinstance(supplemental_step, dict)
    assert isinstance(supplemental_rebuild, dict)
    assert isinstance(supplemental_setup, dict)
    primary_command = str(primary_step.get("run", ""))
    supplemental_command = str(supplemental_step.get("run", ""))
    if "--mode primary" not in primary_command:
        fail("the declared-engine external-project lifecycle must be an explicit primary gate")
    for contract in (
        "--mode supplemental",
        "--primary-report build/external-e2e/${{ matrix.id }}/report.json",
        "--output build/external-e2e/${{ matrix.id }}-supplemental-",
    ):
        if contract not in supplemental_command:
            fail(f"the supplemental external-project lifecycle is missing {contract}")
    if external_steps.index(primary_step) >= external_steps.index(supplemental_setup):
        fail("the supplemental Godot patch cannot be installed before the primary lifecycle")
    supplemental_options = supplemental_setup.get("with", {})
    expected_supplemental_condition = (
        "${{ success() && matrix.supplemental_engine == '4.8' }}"
    )
    for step in (supplemental_setup, supplemental_rebuild, supplemental_step):
        if step.get("if") != expected_supplemental_condition:
            fail("the supplemental lifecycle must run only after a successful primary gate")
    if supplemental_options.get("version") != "${{ matrix.supplemental_engine }}" or (
        supplemental_options.get("edition")
        != "${{ steps.contract.outputs.edition }}"
    ):
        fail("the supplemental editor must preserve the matrix engine and declared edition")
    runtime_log_workflows = ("host-components.yml",)
    for name in runtime_log_workflows:
        source = (WORKFLOW_ROOT / name).read_text(encoding="utf-8")
        writes = source.count("Path(log_path).write_text(result.stdout")
        portable_writes = source.count(PORTABLE_RUNTIME_LOG)
        if writes == 0 or portable_writes != writes:
            fail(f"{name} must persist subprocess logs with portable LF line endings")

    smoke_source = smoke_source_text
    verifier = "$GITHUB_WORKSPACE/.github/tools/verify_release_assets.py"
    if smoke_source.count(verifier) != 1:
        fail("release package smoke must verify the downloaded package checksum once")
    if "test/compiler_package_smoke.py" not in smoke_source:
        fail("installed package smokes must execute the final standalone compiler")
    release_source = (WORKFLOW_ROOT / "release.yml").read_text(encoding="utf-8")
    if release_source.count(verifier) != 1:
        fail("release publish must verify the downloaded package before opening its draft")
    if "Create checksums" in release_source or (
        "sha256sum -- gdpp.zip > SHA256SUMS" in release_source
    ):
        fail("publish must preserve rather than replace the package checksum manifest")
    publish_step_names = [step.get("name") for step in publish_steps]
    try:
        packaged_verification_index = publish_step_names.index(
            "Verify packaged release assets"
        )
        transaction_index = publish_steps.index(release_transaction)
    except ValueError as error:
        fail("publish must verify release assets before its draft transaction")
    if packaged_verification_index >= transaction_index:
        fail("release assets must be verified before the authenticated draft transaction")
    if smoke_source.count("$GITHUB_WORKSPACE/.github/tools/run_process.py") != 5:
        fail("release-package-smoke.yml must diagnose frame transactions, export and runtime processes")
    if "test/godot/authenticated_record_frame_budget_contract.gd" not in smoke_source or (
        "--line GDPP_AUTHENTICATED_RECORD_FRAME_BUDGET_OK" not in smoke_source
    ):
        fail("installed package smokes must verify authenticated frame and long-path transactions")
    if smoke_source.count("$GITHUB_WORKSPACE/.github/tools/check_log_contract.py") != 6:
        fail("release-package-smoke.yml must validate every portable log contract")
    if "GDPP_WINDOWS_PROCDUMP" in smoke_source or "procdump" in smoke_source.lower():
        fail("release package smoke must run customer binaries without an output-hiding wrapper")

    print(
        f"Validated {len(parallel)} parallel producers, one gated package stage, "
        "installed macOS/Linux/Windows package smokes, and one publish stage."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
