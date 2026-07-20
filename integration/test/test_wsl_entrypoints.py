import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import pytest


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CLOSED_LOOP = REPOSITORY_ROOT / "tools" / "wsl" / "closed-loop.ps1"
RUNTIME = REPOSITORY_ROOT / "tools" / "wsl" / "closed_loop.sh"
EXPORT_SNAPSHOT = REPOSITORY_ROOT / "tools" / "wsl" / "export_snapshot.ps1"
BASH = Path(r"D:\git\Git\bin\bash.exe")

DOCTOR_PROBE = """distribution_version=22.04
kernel=5.15.146.1-microsoft-standard-WSL2
uid=0
username=root
default_home=/root
target_user_exists=0
target_user_uid=
target_user_passwd_home=
target_home_present=0
target_home_owner_uid=
target_home_owner_gid=
ros_distro=
python_version=Python 3.10.12
git_version=git version 2.34.1
disk_free_bytes=42949672960
proxy_warning=
repository_mount=/mnt/e/3SE26-worktrees/wsl-protocol-integration
dependency:build-essential=1
dependency:cmake=1
dependency:git=1
dependency:python3=1
dependency:python3-pip=0
dependency:python3-colcon-common-extensions=0
dependency:ros-humble-ament-cmake=0
"""


def target_user_probe(
    *,
    uid="1000",
    passwd_home="/home/sdrdev",
    home_present="1",
    home_owner_uid="1000",
    home_owner_gid="1000",
    default_uid="0",
    default_username="root",
    default_home="/root",
):
    probe = DOCTOR_PROBE.replace(
        "uid=0\nusername=root\ndefault_home=/root",
        f"uid={default_uid}\nusername={default_username}\ndefault_home={default_home}",
    )
    return (
        probe.replace("target_user_exists=0", "target_user_exists=1")
        .replace("target_user_uid=", f"target_user_uid={uid}", 1)
        .replace(
            "target_user_passwd_home=",
            f"target_user_passwd_home={passwd_home}",
            1,
        )
        .replace("target_home_present=0", f"target_home_present={home_present}")
        .replace(
            "target_home_owner_uid=", f"target_home_owner_uid={home_owner_uid}", 1
        )
        .replace(
            "target_home_owner_gid=", f"target_home_owner_gid={home_owner_gid}", 1
        )
    )


def _as_msys_path(path):
    resolved = Path(path).resolve()
    return f"/{resolved.drive[0].lower()}{resolved.as_posix()[2:]}"


def _map_production_script(script, replacements):
    mapped = script
    for production_path, test_path in replacements:
        assert production_path in mapped
        mapped = mapped.replace(production_path, test_path)
        assert production_path not in mapped
    assert mapped != script
    return mapped


def _write_shims(directory, shims):
    directory.mkdir(parents=True, exist_ok=True)
    for name, body in shims.items():
        (directory / name).write_text("#!/bin/sh\n" + body, encoding="utf-8")


def _run_hermetic_script(directory, script, shims, extra_environment=None):
    assert BASH.is_file()
    directory.mkdir(parents=True, exist_ok=True)
    shim_directory = directory / "bin"
    _write_shims(shim_directory, shims)
    script_path = directory / "captured-production-stdin.sh"
    script_path.write_text(script, encoding="utf-8")
    environment = os.environ.copy()
    path_key = next(key for key in environment if key.lower() == "path")
    environment[path_key] = f"{_as_msys_path(shim_directory)}:/usr/bin"
    if extra_environment:
        environment.update(extra_environment)
    return subprocess.run(
        [
            str(BASH),
            "-c",
            'PATH="$1:/usr/bin"; export PATH; exec bash "$2"',
            "hermetic-production-stdin",
            _as_msys_path(shim_directory),
            _as_msys_path(script_path),
        ],
        cwd=REPOSITORY_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
@pytest.fixture(scope="session")
def wsl_stub_executable(tmp_path_factory):
    stub_directory = tmp_path_factory.mktemp("wsl-executable-stub")
    source = stub_directory / "wsl_stub.cs"
    executable = stub_directory / "wsl.exe"
    compiler = stub_directory / "compile.ps1"
    source.write_text(
        r'''using System;
using System.IO;
using System.Text;

public static class WslStub
{
    private static string JsonString(string value)
    {
        StringBuilder result = new StringBuilder("\"");
        foreach (char character in value)
        {
            switch (character)
            {
                case '\\': result.Append("\\\\"); break;
                case '"': result.Append("\\\""); break;
                case '\r': result.Append("\\r"); break;
                case '\n': result.Append("\\n"); break;
                case '\t': result.Append("\\t"); break;
                default:
                    if (character < 32) result.AppendFormat("\\u{0:x4}", (int)character);
                    else result.Append(character);
                    break;
            }
        }
        return result.Append('"').ToString();
    }

    public static int Main(string[] arguments)
    {
        string logPath = Environment.GetEnvironmentVariable("WSL_RECORDING_LOG");
        string joined = String.Join(" ", arguments);
        string standardInput = "";
        if (joined.Contains("SDR_WSL_DOCTOR_PROBE_V1") || joined.Contains("mutation:"))
        {
            standardInput = Console.In.ReadToEnd();
        }
        string[] encoded = new string[arguments.Length];
        for (int index = 0; index < arguments.Length; index++) encoded[index] = JsonString(arguments[index]);
        File.AppendAllText(logPath, "{\"arguments\":[" + String.Join(",", encoded) + "],\"stdin\":" + JsonString(standardInput) + "}\n", new UTF8Encoding(false));

        if (joined.Contains("--export"))
        {
            int exportIndex = Array.IndexOf(arguments, "--export");
            string exportPath = arguments[exportIndex + 2];
            string exportMode = Environment.GetEnvironmentVariable("WSL_STUB_EXPORT_MODE");
            string finalPath = exportPath;
            string fileName = Path.GetFileName(exportPath);
            System.Text.RegularExpressions.Match stagingMatch =
                System.Text.RegularExpressions.Regex.Match(fileName, @"^\.(.+)\.([0-9a-f]{32})\.staging$");
            if (stagingMatch.Success)
            {
                finalPath = Path.Combine(Path.GetDirectoryName(exportPath), stagingMatch.Groups[1].Value);
            }
            Directory.CreateDirectory(Path.GetDirectoryName(exportPath));
            if (exportMode == "snapshot_collision")
            {
                File.WriteAllBytes(finalPath, Encoding.UTF8.GetBytes("occupied-snapshot\n"));
                if (finalPath != exportPath)
                {
                    File.WriteAllBytes(exportPath, Encoding.UTF8.GetBytes("deterministic-wsl-export\n"));
                }
                return 0;
            }
            File.WriteAllBytes(
                exportPath,
                Encoding.UTF8.GetBytes(exportMode == "failure" ? "partial-export\n" : "deterministic-wsl-export\n")
            );
            if (exportMode == "manifest_write_failure" && stagingMatch.Success)
            {
                string manifestStagingPath = Path.Combine(
                    Path.GetDirectoryName(exportPath),
                    "." + stagingMatch.Groups[1].Value + "." + stagingMatch.Groups[2].Value + ".manifest-staging"
                );
                Directory.CreateDirectory(manifestStagingPath);
            }
            if (exportMode == "manifest_collision")
            {
                File.WriteAllBytes(finalPath + ".json", Encoding.UTF8.GetBytes("occupied-manifest\n"));
            }
            if (exportMode == "failure") return 74;
            return 0;
        }

        if (joined == "--version")
        {
            Console.OutputEncoding = Encoding.Unicode;
            Console.WriteLine("WSL \u7248\u672c: 2.3.26.0");
            return 0;
        }
        if (joined.Contains("SDR_WSL_DOCTOR_PROBE_V1"))
        {
            Console.OutputEncoding = new UTF8Encoding(false);
            Console.SetError(new StreamWriter(Console.OpenStandardError(), Encoding.Unicode) { AutoFlush = true });
            Console.Error.WriteLine("wsl: localhost \u4ee3\u7406 warning");
            string doctorOutput = Environment.GetEnvironmentVariable("WSL_STUB_DOCTOR");
            string workspaceMode = Environment.GetEnvironmentVariable("WSL_STUB_WORKSPACE_MODE");
            if (workspaceMode == "partial")
            {
                bool checksWorkspaceCompleteness =
                    standardInput.Contains("[ -d '/home/sdrdev/3SE26-' ]") &&
                    standardInput.Contains("stat -c %U") &&
                    standardInput.Contains("docs/superpowers/plans/2026-07-18-wsl-local-three-node-closed-loop.md") &&
                    standardInput.Contains("sdr_receiver_py_wrapper");
                if (!checksWorkspaceCompleteness) doctorOutput += "workspace_present=1\n";
            }
            if (standardInput.Contains("SDR_ROS_INSTALLATION_PROBE_V1"))
            {
                doctorOutput = doctorOutput.Replace("ros_distro=\n", "ros_distro=humble\n");
            }
            Console.Write(doctorOutput);
            return 0;
        }
        if (joined.Contains("mutation:"))
        {
            if (joined.Contains("mutation:create-user:sdrdev"))
            {
                string userState = Environment.GetEnvironmentVariable("WSL_STUB_USER_STATE");
                if (userState != "neutral")
                {
                    bool verifiesAccount =
                        standardInput.Contains("validate_sdrdev_user") &&
                        standardInput.Contains("getent passwd sdrdev") &&
                        standardInput.Contains("id -u sdrdev") &&
                        standardInput.Contains("expected_home=/home/sdrdev") &&
                        standardInput.Contains("useradd --create-home");
                    if (userState == "uid0" || userState == "wrong_home")
                    {
                        return verifiesAccount ? 78 : 0;
                    }
                    return verifiesAccount ? 0 : 77;
                }
            }
            if (joined.Contains("mutation:set-default-user:sdrdev") &&
                Environment.GetEnvironmentVariable("WSL_STUB_WSL_CONF_ABSENT") == "1")
            {
                if (standardInput.Contains("source=/dev/null") &&
                    standardInput.Contains("if [ -e \"$target\" ]") &&
                    standardInput.Contains("source=\"$target\"") &&
                    standardInput.Contains("\"$source\" 2>/dev/null > \"$temporary\""))
                {
                    return 0;
                }
                Console.SetError(new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)) { AutoFlush = true });
                Console.Error.WriteLine("missing target was not handled through /dev/null");
                return 76;
            }
            if (joined.Contains("mutation:set-default-user:sdrdev") &&
                Environment.GetEnvironmentVariable("WSL_STUB_WSL_CONF_BROKEN_SYMLINK") == "1")
            {
                bool treatsBrokenSymlinkAsExisting =
                    standardInput.Contains("if [ -e \"$target\" ] || [ -L \"$target\" ]; then") &&
                    standardInput.Contains("source=\"$target\"") &&
                    standardInput.Contains("\"$source\" 2>/dev/null > \"$temporary\"");
                return treatsBrokenSymlinkAsExisting ? 75 : 0;
            }
            if (joined.Contains("mutation:set-default-user:sdrdev") &&
                Environment.GetEnvironmentVariable("WSL_STUB_FAIL_WSL_CONF_AWK") == "1")
            {
                if (standardInput.Contains("printf '[user]\\ndefault=sdrdev\\n' > \"$temporary\""))
                {
                    return 0;
                }
                Console.SetError(new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)) { AutoFlush = true });
                Console.Error.WriteLine("simulated awk failure");
                return 75;
            }
            if (joined.Contains("mutation:create-workspace") &&
                Environment.GetEnvironmentVariable("WSL_STUB_WORKSPACE_MODE") == "copy_failure")
            {
                bool usesAtomicPublish =
                    standardInput.Contains("staging=$(mktemp -d /home/sdrdev/.3SE26-.staging.XXXXXX)") &&
                    standardInput.Contains("test ! -e \"$final\"") &&
                    standardInput.Contains("cp -a /mnt/e/3SE26-worktrees/wsl-protocol-integration/. \"$staging\"/") &&
                    standardInput.Contains("stat -c %U:%G") &&
                    standardInput.Contains("docs/superpowers/plans/2026-07-18-wsl-local-three-node-closed-loop.md") &&
                    standardInput.Contains("sdr_receiver_py_wrapper") &&
                    standardInput.Contains("mv -T --no-clobber \"$staging\" \"$final\"") &&
                    standardInput.Contains("test ! -e \"$staging\"");
                return usesAtomicPublish ? 74 : 0;
            }
            return 0;
        }
        if (joined.Contains("closed_loop.sh"))
        {
            Console.SetError(new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)) { AutoFlush = true });
            Console.Error.WriteLine("runtime commands must run as non-root user sdrdev");
            return 64;
        }
        return 0;
    }
}
''',
        encoding="utf-8",
    )
    compiler.write_text(
        "param([string]$Source, [string]$Output)\n"
        "$ErrorActionPreference = 'Stop'\n"
        "Add-Type -Path $Source -OutputAssembly $Output -OutputType ConsoleApplication\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(compiler),
            str(source),
            str(executable),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert executable.is_file()
    return executable


@pytest.fixture
def powershell_wsl_stub(tmp_path, wsl_stub_executable):
    """Run an entry point with a recording wsl.exe first on PATH."""
    log_path = tmp_path / "wsl-command-log.jsonl"
    log_path.write_text("", encoding="utf-8")
    runner = tmp_path / "invoke-with-wsl-stub.ps1"
    runner.write_text(
        r"""param(
  [Parameter(Mandatory = $true, Position = 0)][string]$ScriptPath,
  [Parameter(Mandatory = $true, Position = 1)][string]$CommandName,
  [Parameter(Mandatory = $true)][string]$OutputDirectory,
  [string]$ApprovedPlanSha256,
  [switch]$ConfirmSystemChanges
)

$entryPointArguments = @{ OutputDirectory = $OutputDirectory }
if ($PSBoundParameters.ContainsKey('ApprovedPlanSha256')) {
  $entryPointArguments.ApprovedPlanSha256 = $ApprovedPlanSha256
}
if ($ConfirmSystemChanges.IsPresent) {
  $entryPointArguments.ConfirmSystemChanges = $true
}
& $ScriptPath $CommandName @entryPointArguments
exit $LASTEXITCODE
""",
        encoding="utf-8",
    )

    def invoke(script, *arguments):
        environment = invoke.stub_environment()
        return subprocess.run(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(runner),
                str(script),
                *map(str, arguments),
            ],
            cwd=REPOSITORY_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def stub_environment():
        environment = os.environ.copy()
        environment["WSL_RECORDING_LOG"] = str(log_path)
        environment["WSL_STUB_DOCTOR"] = invoke.doctor_probe
        environment["WSL_STUB_FAIL_WSL_CONF_AWK"] = (
            "1" if invoke.fail_wsl_conf_awk else "0"
        )
        environment["WSL_STUB_WSL_CONF_ABSENT"] = (
            "1" if invoke.wsl_conf_absent else "0"
        )
        environment["WSL_STUB_WSL_CONF_BROKEN_SYMLINK"] = (
            "1" if invoke.wsl_conf_broken_symlink else "0"
        )
        environment["WSL_STUB_USER_STATE"] = invoke.user_state
        environment["WSL_STUB_WORKSPACE_MODE"] = invoke.workspace_mode
        environment["WSL_STUB_EXPORT_MODE"] = invoke.export_mode
        path_key = next(key for key in environment if key.lower() == "path")
        environment[path_key] = (
            str(wsl_stub_executable.parent) + os.pathsep + environment[path_key]
        )
        return environment

    invoke.doctor_probe = DOCTOR_PROBE
    invoke.fail_wsl_conf_awk = False
    invoke.wsl_conf_absent = False
    invoke.wsl_conf_broken_symlink = False
    invoke.user_state = "neutral"
    invoke.workspace_mode = "neutral"
    invoke.export_mode = "success"
    invoke.stub_environment = stub_environment

    def read_log():
        return [
            json.loads(line.lstrip("\ufeff"))
            for line in log_path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()
        ]

    return invoke, read_log


def _assert_safe_command_log(command_log):
    rendered = "\n".join(
        " ".join(entry["arguments"]) + "\n" + entry.get("stdin", "")
        for entry in command_log
    ).lower()
    forbidden = (
        "--unregister",
        "remove-item",
        "rm -",
        "rm /",
        "rmdir ",
        "unlink ",
        "del /",
        "netsh ",
        "set-netfirewall",
        "new-netfirewall",
        "remove-netfirewall",
        "windowsfirewall",
        "proxycfg",
        "set proxy",
        "set-proxy",
        "networkingmode",
        "networking-mode",
        "/etc/resolv.conf",
    )
    assert not any(token in rendered for token in forbidden), rendered


def test_doctor_is_read_only_and_machine_readable(tmp_path, powershell_wsl_stub):
    invoke, read_log = powershell_wsl_stub
    output_directory = tmp_path / "doctor"

    result = invoke(CLOSED_LOOP, "doctor", "-OutputDirectory", output_directory)
    command_log = read_log()

    assert result.returncode == 0, result.stderr
    doctor = json.loads((output_directory / "doctor.json").read_text(encoding="utf-8-sig"))
    assert doctor["distribution"] == {"name": "Ubuntu-22.04", "version": "22.04"}
    assert doctor["wsl"]["version"] == "2.3.26.0"
    assert doctor["wsl"]["kernel"] == "5.15.146.1-microsoft-standard-WSL2"
    assert doctor["default_identity"] == {
        "uid": 0,
        "username": "root",
        "home": "/root",
    }
    assert doctor["target_user"] == {
        "name": "sdrdev",
        "exists": False,
        "uid": None,
        "passwd_home": None,
        "home_present": False,
        "home_owner_uid": None,
        "home_owner_gid": None,
    }
    assert doctor["ros_distro"] == "humble"
    assert doctor["tools"] == {"python": "Python 3.10.12", "git": "git version 2.34.1"}
    assert doctor["disk"]["free_bytes"] == 42949672960
    assert doctor["proxy_warning"] == "localhost \u4ee3\u7406 warning"
    assert doctor["repository_mount"] == "/mnt/e/3SE26-worktrees/wsl-protocol-integration"
    assert {item["name"]: item["present"] for item in doctor["dependencies"]}[
        "python3-colcon-common-extensions"
    ] is False
    assert command_log
    doctor_commands = [
        entry["arguments"]
        for entry in command_log
        if any("SDR_WSL_DOCTOR_PROBE_V1" in argument for argument in entry["arguments"])
    ]
    assert len(doctor_commands) == 1
    assert doctor_commands[0][-3:] == ["sh", "-s", "SDR_WSL_DOCTOR_PROBE_V1"]
    doctor_entry = next(
        entry
        for entry in command_log
        if "SDR_WSL_DOCTOR_PROBE_V1" in entry["arguments"]
    )
    assert doctor_entry["stdin"].strip()
    assert "SDR_ROS_INSTALLATION_PROBE_V1" in doctor_entry["stdin"]
    assert "/opt/ros" in doctor_entry["stdin"]
    assert "getent passwd sdrdev" in doctor_entry["stdin"]
    assert "id -u sdrdev" in doctor_entry["stdin"]
    assert "stat -c %u:%g '/home/sdrdev'" in doctor_entry["stdin"]
    assert "[ -d '/home/sdrdev/3SE26-' ]" in doctor_entry["stdin"]
    assert "stat -c %U" in doctor_entry["stdin"]
    assert "docs/superpowers/plans/2026-07-18-wsl-local-three-node-closed-loop.md" in doctor_entry["stdin"]
    assert "sdr_receiver_py_wrapper" in doctor_entry["stdin"]
    for forbidden_stdin in (
        "rm -rf /tmp/evidence",
        "Set-NetFirewallProfile -Enabled False",
        "netsh winhttp set proxy localhost:8080",
        "wsl.exe --networking-mode mirrored",
    ):
        with pytest.raises(AssertionError):
            _assert_safe_command_log(
                [{"arguments": ["sh", "-s"], "stdin": forbidden_stdin}]
            )
    _assert_safe_command_log(command_log)


def test_bootstrap_plan_contains_only_manifested_mutations(tmp_path, powershell_wsl_stub):
    invoke, read_log = powershell_wsl_stub
    output_directory = tmp_path / "bootstrap"

    first = invoke(CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", output_directory)
    first_bytes = (output_directory / "bootstrap-plan.json").read_bytes() if first.returncode == 0 else b""
    second = invoke(CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", output_directory)
    command_log = read_log()

    valid_target_directory = tmp_path / "valid-target-bootstrap"
    invoke.doctor_probe = target_user_probe()
    valid_target = invoke(
        CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", valid_target_directory
    )
    invoke.doctor_probe = DOCTOR_PROBE
    valid_target_plan = json.loads(
        (valid_target_directory / "bootstrap-plan.json").read_text(encoding="utf-8-sig")
    )

    conflict_probes = {
        "uid0": target_user_probe(
            uid="0",
            default_uid="0",
            default_username="sdrdev",
            default_home="/home/sdrdev",
            home_owner_uid="0",
        ),
        "wrong-passwd-home": target_user_probe(passwd_home="/srv/sdrdev"),
        "missing-home": target_user_probe(
            home_present="0", home_owner_uid="", home_owner_gid=""
        ),
        "wrong-home-owner": target_user_probe(home_owner_uid="2000"),
    }
    conflict_results = []
    for name, probe in conflict_probes.items():
        conflict_directory = tmp_path / f"target-conflict-{name}"
        invoke.doctor_probe = probe
        log_start = len(read_log())
        conflict_result = invoke(
            CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", conflict_directory
        )
        conflict_results.append(
            (conflict_result, conflict_directory, read_log()[log_start:])
        )
    invoke.doctor_probe = DOCTOR_PROBE

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert (output_directory / "bootstrap-plan.json").read_bytes() == first_bytes
    plan = json.loads(first_bytes)
    assert [mutation["type"] for mutation in plan["mutations"]] == [
        "create_user",
        "write_wsl_default_user",
        "install_packages",
        "create_workspace",
    ]
    assert plan["mutations"][0]["user"] == "sdrdev"
    assert plan["mutations"][1] == {
        "id": "set-default-user:sdrdev",
        "type": "write_wsl_default_user",
        "path": "/etc/wsl.conf",
        "section": "user",
        "key": "default",
        "value": "sdrdev",
    }
    assert plan["mutations"][2]["packages"] == [
        "python3-pip",
        "python3-colcon-common-extensions",
        "ros-humble-ament-cmake",
    ]
    assert plan["mutations"][3]["path"] == "/home/sdrdev/3SE26-"
    assert valid_target.returncode == 0, valid_target.stderr
    assert [mutation["type"] for mutation in valid_target_plan["mutations"]] == [
        "write_wsl_default_user",
        "install_packages",
        "create_workspace",
    ]
    for conflict_result, conflict_directory, conflict_log in conflict_results:
        assert conflict_result.returncode != 0
        assert not (conflict_directory / "bootstrap-plan.json").exists()
        assert not any(
            "mutation:" in " ".join(entry["arguments"])
            or "mutation:" in entry["stdin"]
            for entry in conflict_log
        )
    assert command_log
    _assert_safe_command_log(command_log)


def test_bootstrap_apply_requires_exact_plan_hash_and_approval(tmp_path, powershell_wsl_stub):
    invoke, read_log = powershell_wsl_stub
    output_directory = tmp_path / "bootstrap-apply"
    planned = invoke(CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", output_directory)
    plan_path = output_directory / "bootstrap-plan.json"
    approved_hash = hashlib.sha256(plan_path.read_bytes()).hexdigest().upper() if planned.returncode == 0 else ""
    apply_log_path = output_directory / "bootstrap-apply-command-log.json"
    log_count_before_no_hash = len(read_log())
    no_hash = invoke(CLOSED_LOOP, "bootstrap-apply", "-OutputDirectory", output_directory)
    no_hash_log = read_log()[log_count_before_no_hash:]
    assert not apply_log_path.exists()
    log_count_before_stale_hash = len(read_log())
    stale_hash = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        output_directory,
        "-ApprovedPlanSha256",
        "0" * 64,
        "-ConfirmSystemChanges",
    )
    stale_hash_log = read_log()[log_count_before_stale_hash:]
    assert not apply_log_path.exists()
    log_count_before_no_confirmation = len(read_log())
    no_confirmation = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        output_directory,
        "-ApprovedPlanSha256",
        approved_hash,
    )
    no_confirmation_log = read_log()[log_count_before_no_confirmation:]
    assert not apply_log_path.exists()
    live_target_conflict_directory = tmp_path / "live-target-conflict-bootstrap"
    live_target_conflict_planned = invoke(
        CLOSED_LOOP,
        "bootstrap-plan",
        "-OutputDirectory",
        live_target_conflict_directory,
    )
    live_target_conflict_plan_path = (
        live_target_conflict_directory / "bootstrap-plan.json"
    )
    live_target_conflict_hash = hashlib.sha256(
        live_target_conflict_plan_path.read_bytes()
    ).hexdigest().upper()
    invoke.doctor_probe = target_user_probe(passwd_home="/srv/sdrdev")
    live_target_conflict_log_start = len(read_log())
    live_target_conflict = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        live_target_conflict_directory,
        "-ApprovedPlanSha256",
        live_target_conflict_hash,
        "-ConfirmSystemChanges",
    )
    live_target_conflict_log = read_log()[live_target_conflict_log_start:]
    invoke.doctor_probe = DOCTOR_PROBE
    locked_output_directory = tmp_path / "locked-bootstrap"
    locked_planned = invoke(
        CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", locked_output_directory
    )
    locked_plan_path = locked_output_directory / "bootstrap-plan.json"
    locked_plan_hash = hashlib.sha256(locked_plan_path.read_bytes()).hexdigest().upper()
    lock_path = locked_output_directory / "bootstrap-apply.lock"
    lock_path.write_text("first-apply-owns-this-lock\n", encoding="utf-8")
    lock_bytes = lock_path.read_bytes()
    locked_log_start = len(read_log())
    lock_rejected = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        locked_output_directory,
        "-ApprovedPlanSha256",
        locked_plan_hash,
        "-ConfirmSystemChanges",
    )
    lock_rejected_log = read_log()[locked_log_start:]
    stale_output_directory = tmp_path / "stale-live-bootstrap"
    stale_planned = invoke(
        CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", stale_output_directory
    )
    stale_plan_path = stale_output_directory / "bootstrap-plan.json"
    stale_plan_hash = hashlib.sha256(stale_plan_path.read_bytes()).hexdigest().upper()
    invoke.doctor_probe = (
        DOCTOR_PROBE.replace("uid=0\nusername=root", "uid=1000\nusername=sdrdev")
        .replace("dependency:python3-pip=0", "dependency:python3-pip=1")
        .replace(
            "dependency:ros-humble-ament-cmake=0",
            "dependency:ros-humble-ament-cmake=1\nworkspace_present=1",
        )
    )
    log_count_before_stale_apply = len(read_log())
    stale_live = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        stale_output_directory,
        "-ApprovedPlanSha256",
        stale_plan_hash,
        "-ConfirmSystemChanges",
    )
    stale_apply_log = read_log()[log_count_before_stale_apply:]
    invoke.doctor_probe = DOCTOR_PROBE

    def run_user_state_scenario(state):
        state_output_directory = tmp_path / f"user-{state}-bootstrap"
        state_planned = invoke(
            CLOSED_LOOP,
            "bootstrap-plan",
            "-OutputDirectory",
            state_output_directory,
        )
        state_plan_path = state_output_directory / "bootstrap-plan.json"
        state_plan_hash = hashlib.sha256(state_plan_path.read_bytes()).hexdigest().upper()
        invoke.user_state = state
        state_log_start = len(read_log())
        state_apply = invoke(
            CLOSED_LOOP,
            "bootstrap-apply",
            "-OutputDirectory",
            state_output_directory,
            "-ApprovedPlanSha256",
            state_plan_hash,
            "-ConfirmSystemChanges",
        )
        state_log = read_log()[state_log_start:]
        invoke.user_state = "neutral"
        return state_planned, state_apply, state_log, state_output_directory

    absent_user = run_user_state_scenario("absent")
    valid_user = run_user_state_scenario("valid")
    uid0_user = run_user_state_scenario("uid0")
    wrong_home_user = run_user_state_scenario("wrong_home")
    partial_workspace_output_directory = tmp_path / "partial-workspace-bootstrap"
    invoke.workspace_mode = "partial"
    partial_workspace_planned = invoke(
        CLOSED_LOOP,
        "bootstrap-plan",
        "-OutputDirectory",
        partial_workspace_output_directory,
    )
    invoke.workspace_mode = "neutral"
    partial_workspace_plan = json.loads(
        (partial_workspace_output_directory / "bootstrap-plan.json").read_text(
            encoding="utf-8-sig"
        )
    )
    copy_failure_output_directory = tmp_path / "copy-failure-bootstrap"
    copy_failure_planned = invoke(
        CLOSED_LOOP,
        "bootstrap-plan",
        "-OutputDirectory",
        copy_failure_output_directory,
    )
    copy_failure_plan_path = copy_failure_output_directory / "bootstrap-plan.json"
    copy_failure_plan_hash = hashlib.sha256(
        copy_failure_plan_path.read_bytes()
    ).hexdigest().upper()
    invoke.workspace_mode = "copy_failure"
    copy_failure_log_start = len(read_log())
    copy_failure_apply = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        copy_failure_output_directory,
        "-ApprovedPlanSha256",
        copy_failure_plan_hash,
        "-ConfirmSystemChanges",
    )
    copy_failure_log = read_log()[copy_failure_log_start:]
    invoke.workspace_mode = "neutral"
    absent_output_directory = tmp_path / "absent-wsl-conf-bootstrap"
    absent_planned = invoke(
        CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", absent_output_directory
    )
    absent_plan_path = absent_output_directory / "bootstrap-plan.json"
    absent_plan_hash = hashlib.sha256(absent_plan_path.read_bytes()).hexdigest().upper()
    invoke.wsl_conf_absent = True
    log_count_before_absent_apply = len(read_log())
    absent_apply = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        absent_output_directory,
        "-ApprovedPlanSha256",
        absent_plan_hash,
        "-ConfirmSystemChanges",
    )
    absent_command_log = read_log()[log_count_before_absent_apply:]
    invoke.wsl_conf_absent = False
    broken_symlink_output_directory = tmp_path / "broken-symlink-wsl-conf-bootstrap"
    broken_symlink_planned = invoke(
        CLOSED_LOOP, "bootstrap-plan", "-OutputDirectory", broken_symlink_output_directory
    )
    broken_symlink_plan_path = broken_symlink_output_directory / "bootstrap-plan.json"
    broken_symlink_plan_hash = hashlib.sha256(
        broken_symlink_plan_path.read_bytes()
    ).hexdigest().upper()
    invoke.wsl_conf_broken_symlink = True
    broken_symlink_log_start = len(read_log())
    broken_symlink_apply = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        broken_symlink_output_directory,
        "-ApprovedPlanSha256",
        broken_symlink_plan_hash,
        "-ConfirmSystemChanges",
    )
    broken_symlink_log = read_log()[broken_symlink_log_start:]
    invoke.wsl_conf_broken_symlink = False
    awk_failure_output_directory = tmp_path / "awk-failure-bootstrap"
    awk_failure_planned = invoke(
        CLOSED_LOOP,
        "bootstrap-plan",
        "-OutputDirectory",
        awk_failure_output_directory,
    )
    awk_failure_plan_path = awk_failure_output_directory / "bootstrap-plan.json"
    awk_failure_plan_hash = hashlib.sha256(
        awk_failure_plan_path.read_bytes()
    ).hexdigest().upper()
    invoke.fail_wsl_conf_awk = True
    log_count_before_awk_failure = len(read_log())
    awk_failure_apply = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        awk_failure_output_directory,
        "-ApprovedPlanSha256",
        awk_failure_plan_hash,
        "-ConfirmSystemChanges",
    )
    awk_failure_command_log = read_log()[log_count_before_awk_failure:]
    invoke.fail_wsl_conf_awk = False
    log_count_before_approved = len(read_log())
    approved = invoke(
        CLOSED_LOOP,
        "bootstrap-apply",
        "-OutputDirectory",
        output_directory,
        "-ApprovedPlanSha256",
        approved_hash,
        "-ConfirmSystemChanges",
    )
    all_command_log = read_log()
    command_log = all_command_log[log_count_before_approved:]

    assert planned.returncode == 0, planned.stderr
    assert no_hash.returncode != 0
    assert stale_hash.returncode != 0
    assert no_confirmation.returncode != 0
    for rejected_log in (no_hash_log, stale_hash_log, no_confirmation_log):
        assert not any(
            "mutation:" in " ".join(entry["arguments"])
            or "mutation:" in entry["stdin"]
            for entry in rejected_log
        )
    assert live_target_conflict_planned.returncode == 0
    assert live_target_conflict.returncode != 0
    assert not any(
        "mutation:" in " ".join(entry["arguments"])
        or "mutation:" in entry["stdin"]
        for entry in live_target_conflict_log
    )
    assert locked_planned.returncode == 0, locked_planned.stderr
    assert lock_rejected.returncode != 0
    assert lock_path.read_bytes() == lock_bytes
    assert not (locked_output_directory / "bootstrap-apply-command-log.json").exists()
    assert not any(
        "SDR_WSL_DOCTOR_PROBE_V1" in " ".join(entry["arguments"])
        or "mutation:" in " ".join(entry["arguments"])
        or "mutation:" in entry["stdin"]
        for entry in lock_rejected_log
    )
    assert stale_planned.returncode == 0, stale_planned.stderr
    assert stale_live.returncode != 0
    assert not any(
        "mutation:" in " ".join(entry["arguments"]) for entry in stale_apply_log
    )
    stale_apply_log_path = stale_output_directory / "bootstrap-apply-command-log.json"
    if stale_apply_log_path.exists():
        stale_apply_record = json.loads(
            stale_apply_log_path.read_text(encoding="utf-8-sig")
        )
        assert not any(
            entry["status"] == "started" for entry in stale_apply_record["entries"]
        )
    for planned_result, apply_result, state_log, _ in (absent_user, valid_user):
        assert planned_result.returncode == 0, planned_result.stderr
        assert apply_result.returncode == 0, apply_result.stderr
        state_mutations = [
            entry
            for entry in state_log
            if "mutation:" in " ".join(entry["arguments"])
        ]
        assert len(state_mutations) == 4
        create_user_stdin = state_mutations[0]["stdin"]
        assert "validate_sdrdev_user" in create_user_stdin
        assert "getent passwd sdrdev" in create_user_stdin
        assert "id -u sdrdev" in create_user_stdin
        assert "expected_home=/home/sdrdev" in create_user_stdin
    for planned_result, apply_result, state_log, state_output_directory in (
        uid0_user,
        wrong_home_user,
    ):
        assert planned_result.returncode == 0, planned_result.stderr
        assert apply_result.returncode != 0
        state_mutations = [
            entry
            for entry in state_log
            if "mutation:" in " ".join(entry["arguments"])
        ]
        assert [
            argument
            for argument in state_mutations[0]["arguments"]
            if argument.startswith("mutation:")
        ] == ["mutation:create-user:sdrdev"]
        assert len(state_mutations) == 1
        state_apply_log = json.loads(
            (
                state_output_directory / "bootstrap-apply-command-log.json"
            ).read_text(encoding="utf-8-sig")
        )
        assert [entry["status"] for entry in state_apply_log["entries"]] == [
            "failed"
        ]
    assert partial_workspace_planned.returncode == 0, partial_workspace_planned.stderr
    assert "create_workspace" in [
        mutation["type"] for mutation in partial_workspace_plan["mutations"]
    ]
    assert copy_failure_planned.returncode == 0, copy_failure_planned.stderr
    assert copy_failure_apply.returncode != 0
    copy_failure_mutations = [
        entry
        for entry in copy_failure_log
        if "mutation:" in " ".join(entry["arguments"])
    ]
    workspace_stdin = copy_failure_mutations[-1]["stdin"]
    assert "staging=$(mktemp -d /home/sdrdev/.3SE26-.staging.XXXXXX)" in workspace_stdin
    assert 'test ! -e "$final"' in workspace_stdin
    assert 'cp -a /mnt/e/3SE26-worktrees/wsl-protocol-integration/. "$staging"/' in workspace_stdin
    assert "stat -c %U:%G" in workspace_stdin
    assert "docs/superpowers/plans/2026-07-18-wsl-local-three-node-closed-loop.md" in workspace_stdin
    assert "sdr_receiver_py_wrapper" in workspace_stdin
    assert workspace_stdin.index('cp -a ') < workspace_stdin.index(
        'mv -T --no-clobber "$staging" "$final"'
    )
    assert "install -d -o sdrdev -g sdrdev /home/sdrdev/3SE26-" not in workspace_stdin
    copy_failure_apply_log = json.loads(
        (copy_failure_output_directory / "bootstrap-apply-command-log.json").read_text(
            encoding="utf-8-sig"
        )
    )
    assert copy_failure_apply_log["entries"][-1]["mutation_id"] == "create-workspace"
    assert copy_failure_apply_log["entries"][-1]["status"] == "failed"
    assert (copy_failure_output_directory / "bootstrap-apply.lock").is_file()
    assert absent_planned.returncode == 0, absent_planned.stderr
    assert absent_apply.returncode == 0, absent_apply.stderr
    absent_wsl_conf_entry = next(
        entry
        for entry in absent_command_log
        if "mutation:set-default-user:sdrdev" in entry["arguments"]
    )
    assert "source=/dev/null" in absent_wsl_conf_entry["stdin"]
    assert 'if [ -e "$target" ]' in absent_wsl_conf_entry["stdin"]
    assert 'source="$target"' in absent_wsl_conf_entry["stdin"]
    assert broken_symlink_planned.returncode == 0, broken_symlink_planned.stderr
    assert broken_symlink_apply.returncode != 0
    broken_symlink_mutations = [
        entry
        for entry in broken_symlink_log
        if "mutation:" in " ".join(entry["arguments"])
    ]
    assert [
        next(
            argument
            for argument in entry["arguments"]
            if argument.startswith("mutation:")
        )
        for entry in broken_symlink_mutations
    ] == ["mutation:create-user:sdrdev", "mutation:set-default-user:sdrdev"]
    broken_symlink_stdin = broken_symlink_mutations[-1]["stdin"]
    assert 'if [ -e "$target" ] || [ -L "$target" ]; then' in broken_symlink_stdin
    broken_symlink_apply_log = json.loads(
        (
            broken_symlink_output_directory / "bootstrap-apply-command-log.json"
        ).read_text(encoding="utf-8-sig")
    )
    assert broken_symlink_apply_log["entries"][-1]["mutation_id"] == (
        "set-default-user:sdrdev"
    )
    assert broken_symlink_apply_log["entries"][-1]["status"] == "failed"
    assert awk_failure_planned.returncode == 0, awk_failure_planned.stderr
    assert awk_failure_apply.returncode != 0
    awk_failure_mutations = [
        entry
        for entry in awk_failure_command_log
        if "mutation:" in " ".join(entry["arguments"])
    ]
    assert [
        next(
            argument
            for argument in entry["arguments"]
            if argument.startswith("mutation:")
        )
        for entry in awk_failure_mutations
    ] == [
        "mutation:create-user:sdrdev",
        "mutation:set-default-user:sdrdev",
    ]
    wsl_conf_stdin = awk_failure_mutations[1]["stdin"]
    assert "set -eu" in wsl_conf_stdin
    assert "printf '[user]\\ndefault=sdrdev\\n' > \"$temporary\"" not in wsl_conf_stdin
    assert wsl_conf_stdin.index("awk '") < wsl_conf_stdin.index('mv "$temporary" "$target"')
    assert approved.returncode == 0, approved.stderr
    apply_log = json.loads(
        (output_directory / "bootstrap-apply-command-log.json").read_text(
            encoding="utf-8-sig"
        )
    )
    assert apply_log["approved_plan_sha256"] == approved_hash
    assert [entry["mutation_id"] for entry in apply_log["entries"]] == [
        "create-user:sdrdev",
        "set-default-user:sdrdev",
        "install-ros-build-dependencies",
        "create-workspace",
    ]
    assert [entry["status"] for entry in apply_log["entries"]] == [
        "succeeded",
        "succeeded",
        "succeeded",
        "succeeded",
    ]
    assert (output_directory / "bootstrap-apply.lock").read_text(
        encoding="utf-8"
    ).strip() == approved_hash
    assert not list(output_directory.glob("bootstrap-apply-command-log.json.*.tmp"))
    mutation_commands = [
        " ".join(entry["arguments"])
        for entry in command_log
        if "mutation:" in " ".join(entry["arguments"])
    ]
    assert len(mutation_commands) == 4
    mutation_entries = [
        entry
        for entry in command_log
        if "mutation:" in " ".join(entry["arguments"])
    ]
    assert all(entry["stdin"].strip() for entry in mutation_entries)
    create_user_stdin = mutation_entries[0]["stdin"]
    user_shims = {
        "getent": (
            'if [ "$1" != passwd ] || [ "$2" != sdrdev ]; then exit 2; fi\n'
            'if [ "$USER_MODE" = uid0 ]; then\n'
            '  printf \'sdrdev:x:0:1000::%s:/bin/bash\\n\' "$EXPECTED_HOME"\n'
            'elif [ -f "$USER_STATE_FILE" ]; then\n'
            '  printf \'sdrdev:x:1000:1000::%s:/bin/bash\\n\' "$EXPECTED_HOME"\n'
            'else\n  exit 2\nfi\n'
        ),
        "id": (
            'if [ "$1" = -u ] && [ "$2" = sdrdev ]; then\n'
            '  if [ "$USER_MODE" = uid0 ]; then printf \'0\\n\'; else printf \'1000\\n\'; fi\n'
            '  exit 0\nfi\nexec /usr/bin/id "$@"\n'
        ),
        "stat": (
            'if [ "$1" = -c ] && [ "$2" = %u ]; then\n'
            '  printf \'%s\\n\' "${HOME_OWNER_UID:-1000}"\n'
            '  exit 0\nfi\nexec /usr/bin/stat "$@"\n'
        ),
        "useradd": (
            "home=''\n"
            'while [ "$#" -gt 0 ]; do\n'
            '  if [ "$1" = --home-dir ]; then home="$2"; shift 2; else shift; fi\n'
            'done\nmkdir -p "$home"\n: > "$USER_STATE_FILE"\n'
            'printf \'useradd\\n\' >> "$USERADD_TRACE"\n'
        ),
    }

    def run_hermetic_create_user(name, mode, precreate_home=False):
        root = tmp_path / f"hermetic-user-{name}"
        home = root / "account-home"
        home.parent.mkdir(parents=True)
        if precreate_home:
            home.mkdir()
        state_file = root / "account-created"
        trace_file = root / "useradd-trace"
        mapped = _map_production_script(
            create_user_stdin, [("/home/sdrdev", _as_msys_path(home))]
        )
        completed = _run_hermetic_script(
            root / "run",
            mapped,
            user_shims,
            {
                "USER_MODE": mode,
                "EXPECTED_HOME": _as_msys_path(home),
                "USER_STATE_FILE": _as_msys_path(state_file),
                "USERADD_TRACE": _as_msys_path(trace_file),
                "HOME_OWNER_UID": "1000",
            },
        )
        return completed, home, trace_file

    hermetic_uid0, _, uid0_trace = run_hermetic_create_user(
        "uid0", "uid0", precreate_home=True
    )
    hermetic_preexisting_home, preexisting_home, preexisting_trace = (
        run_hermetic_create_user("preexisting-home", "absent", precreate_home=True)
    )
    hermetic_new_user, new_user_home, new_user_trace = run_hermetic_create_user(
        "new", "absent"
    )
    assert hermetic_uid0.returncode != 0
    assert not uid0_trace.exists()
    assert hermetic_preexisting_home.returncode == 78
    assert preexisting_home.is_dir()
    assert not preexisting_trace.exists()
    assert hermetic_new_user.returncode == 0, hermetic_new_user.stderr
    assert new_user_home.is_dir()
    assert new_user_trace.read_text(encoding="utf-8") == "useradd\n"
    wsl_conf_stdin = mutation_entries[1]["stdin"]
    wsl_conf_shims = {
        "awk": (
            'if [ "${AWK_FAIL:-0}" = 1 ]; then exit 75; fi\n'
            'exec /usr/bin/awk "$@"\n'
        ),
        "chown": "exit 0\n",
    }

    def run_hermetic_wsl_conf(name, initial=None, awk_fail=False, broken=False):
        root = tmp_path / f"hermetic-wsl-conf-{name}"
        root.mkdir()
        target = root / "wsl.conf"
        extra_environment = {"AWK_FAIL": "1" if awk_fail else "0"}
        if initial is not None:
            target.write_bytes(initial.encode("utf-8"))
        if broken:
            extra_environment["MSYS"] = "winsymlinks:lnk"
            symlink_result = subprocess.run(
                [
                    str(BASH),
                    "-c",
                    'ln -s "$1" "$2"',
                    "create-hermetic-broken-symlink",
                    _as_msys_path(root / "missing-target"),
                    _as_msys_path(target),
                ],
                env={**os.environ, **extra_environment},
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert symlink_result.returncode == 0, symlink_result.stderr
        mapped = _map_production_script(
            wsl_conf_stdin, [("/etc/wsl.conf", _as_msys_path(target))]
        )
        completed = _run_hermetic_script(
            root / "run",
            mapped,
            wsl_conf_shims,
            extra_environment,
        )
        return completed, target, list(root.glob("wsl.conf.sdrdev.*"))

    def read_hermetic_symlink(target):
        environment = os.environ.copy()
        environment["MSYS"] = "winsymlinks:lnk"
        return subprocess.run(
            [
                str(BASH),
                "-c",
                'if [ -L "$1" ]; then readlink "$1"; else exit 1; fi',
                "read-hermetic-broken-symlink",
                _as_msys_path(target),
            ],
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    hermetic_absent_conf, absent_target, _ = run_hermetic_wsl_conf("absent")
    existing_config = (
        "[boot]\nsystemd=true\n[user]\ndefault=root\n"
        "[interop]\nappendWindowsPath=false\n"
    )
    hermetic_existing_conf, existing_target, _ = run_hermetic_wsl_conf(
        "existing", initial=existing_config
    )
    awk_original = b"[boot]\nsystemd=true\n"
    hermetic_awk_failure, awk_target, awk_temporary = run_hermetic_wsl_conf(
        "awk-failure", initial=awk_original.decode(), awk_fail=True
    )
    hermetic_broken_conf, broken_target, broken_temporary = run_hermetic_wsl_conf(
        "broken-symlink", broken=True
    )
    assert hermetic_absent_conf.returncode == 0, hermetic_absent_conf.stderr
    assert absent_target.read_text(encoding="utf-8") == "[user]\ndefault=sdrdev\n"
    assert hermetic_existing_conf.returncode == 0, hermetic_existing_conf.stderr
    transformed_existing = existing_target.read_text(encoding="utf-8")
    assert "[boot]\nsystemd=true\n" in transformed_existing
    assert "[interop]\nappendWindowsPath=false\n" in transformed_existing
    assert "[user]\ndefault=sdrdev\n" in transformed_existing
    assert "default=root" not in transformed_existing
    assert hermetic_awk_failure.returncode == 75
    assert awk_target.read_bytes() == awk_original
    assert len(awk_temporary) == 1
    assert hermetic_broken_conf.returncode != 0
    broken_link = read_hermetic_symlink(broken_target)
    assert broken_link.returncode == 0, broken_link.stderr
    assert broken_link.stdout.strip() == _as_msys_path(
        broken_target.parent / "missing-target"
    )
    assert len(broken_temporary) == 1
    workspace_stdin = mutation_entries[3]["stdin"]
    workspace_shims = {
        "cp": (
            'if [ "${CP_FAIL:-0}" = 1 ]; then\n'
            "  last=''\n"
            '  for argument in "$@"; do last="$argument"; done\n'
            '  mkdir -p "$last"\n'
            '  printf \'partial\\n\' > "$last/partial-copy"\n'
            '  exit 74\nfi\nexec /usr/bin/cp "$@"\n'
        ),
        "chown": "exit 0\n",
        "stat": (
            'if [ "$1" = -c ] && [ "$2" = %U:%G ]; then\n'
            "  printf 'sdrdev:sdrdev\\n'\n"
            '  exit 0\nfi\nexec /usr/bin/stat "$@"\n'
        ),
    }

    def run_hermetic_workspace(name, copy_fail=False):
        root = tmp_path / f"hermetic-workspace-{name}"
        source = root / "source"
        final = root / "final-workspace"
        staging_template = root / ".workspace-staging.XXXXXX"
        (source / "docs" / "superpowers" / "plans").mkdir(parents=True)
        (
            source
            / "docs"
            / "superpowers"
            / "plans"
            / "2026-07-18-wsl-local-three-node-closed-loop.md"
        ).write_text("sentinel\n", encoding="utf-8")
        (source / "sdr_receiver_py_wrapper").mkdir()
        final.parent.mkdir(parents=True, exist_ok=True)
        mapped = _map_production_script(
            workspace_stdin,
            [
                ("/home/sdrdev/3SE26-", _as_msys_path(final)),
                (
                    "/home/sdrdev/.3SE26-.staging.XXXXXX",
                    _as_msys_path(staging_template),
                ),
                (
                    "/mnt/e/3SE26-worktrees/wsl-protocol-integration",
                    _as_msys_path(source),
                ),
            ],
        )
        completed = _run_hermetic_script(
            root / "run",
            mapped,
            workspace_shims,
            {"CP_FAIL": "1" if copy_fail else "0"},
        )
        return completed, final, list(final.parent.glob(".workspace-staging.*"))

    hermetic_copy_failure, failed_final, failed_staging = run_hermetic_workspace(
        "copy-failure", copy_fail=True
    )
    hermetic_workspace_success, successful_final, successful_staging = (
        run_hermetic_workspace("success")
    )
    assert hermetic_copy_failure.returncode == 74
    assert not failed_final.exists()
    assert len(failed_staging) == 1
    assert (failed_staging[0] / "partial-copy").is_file()
    assert hermetic_workspace_success.returncode == 0, hermetic_workspace_success.stderr
    assert successful_final.is_dir()
    assert (
        successful_final
        / "docs"
        / "superpowers"
        / "plans"
        / "2026-07-18-wsl-local-three-node-closed-loop.md"
    ).is_file()
    assert (successful_final / "sdr_receiver_py_wrapper").is_dir()
    assert successful_staging == []
    assert [
        marker
        for command in mutation_commands
        for marker in (
            "mutation:create-user:sdrdev",
            "mutation:set-default-user:sdrdev",
            "mutation:install-ros-build-dependencies",
            "mutation:create-workspace",
        )
        if marker in command
    ] == [
        "mutation:create-user:sdrdev",
        "mutation:set-default-user:sdrdev",
        "mutation:install-ros-build-dependencies",
        "mutation:create-workspace",
    ]
    _assert_safe_command_log(all_command_log)


def test_runtime_commands_reject_uid_zero(tmp_path, powershell_wsl_stub):
    invoke, read_log = powershell_wsl_stub
    output_directory = tmp_path / "runtime"

    result = invoke(CLOSED_LOOP, "build", "-OutputDirectory", output_directory)
    command_log = read_log()

    bash_path = Path(r"D:\git\Git\bin\bash.exe")
    assert bash_path.is_file()
    id_shim_directory = tmp_path / "id-shim"
    id_shim_directory.mkdir()
    (id_shim_directory / "id").write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$FAKE_UID\"\n", encoding="utf-8"
    )

    def as_msys_path(path):
        resolved = path.resolve()
        return f"/{resolved.drive[0].lower()}{resolved.as_posix()[2:]}"

    def run_runtime_as(fake_uid):
        environment = os.environ.copy()
        return subprocess.run(
            [
                str(bash_path),
                "-c",
                'PATH="$1:/usr/bin"; export PATH; FAKE_UID="$2"; export FAKE_UID; exec bash "$3" build',
                "runtime-guard-test",
                as_msys_path(id_shim_directory),
                str(fake_uid),
                as_msys_path(RUNTIME),
            ],
            cwd=REPOSITORY_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    actual_root = run_runtime_as(0)
    actual_non_root = run_runtime_as(1000)

    assert result.returncode == 64
    assert "runtime commands must run as non-root user sdrdev" in result.stderr
    assert actual_root.returncode == 64
    assert actual_root.stdout == ""
    assert actual_root.stderr.strip() == "runtime commands must run as non-root user sdrdev"
    assert actual_non_root.returncode == 69
    assert "not implemented in Task 2" in actual_non_root.stderr
    assert RUNTIME.read_text(encoding="utf-8").startswith(
        'if [ "$(id -u)" -eq 0 ]; then\n'
        '  echo "runtime commands must run as non-root user sdrdev" >&2\n'
        "  exit 64\n"
        "fi\n"
    )
    assert command_log
    _assert_safe_command_log(command_log)


def test_restore_guide_prints_commands_but_never_executes_them(tmp_path, powershell_wsl_stub):
    invoke, read_log = powershell_wsl_stub
    output_directory = tmp_path / "restore-guide"

    result = invoke(CLOSED_LOOP, "restore-guide", "-OutputDirectory", output_directory)
    restore_guide_log = read_log()

    def run_export(destination, mode, distribution="Ubuntu-22.04"):
        invoke.export_mode = mode
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(EXPORT_SNAPSHOT),
                "-Distribution",
                distribution,
                "-DestinationDirectory",
                str(destination),
                "-MinimumFreeBytes",
                "1",
            ],
            cwd=REPOSITORY_ROOT,
            env=invoke.stub_environment(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        invoke.export_mode = "success"
        return completed

    success_directory = tmp_path / "snapshot-success"
    exported = run_export(success_directory, "success")
    snapshots = list(success_directory.glob("*.tar"))
    snapshot = snapshots[0] if snapshots else None
    manifest_path = Path(str(snapshot) + ".json") if snapshot else None
    snapshot_collision_directory = tmp_path / "snapshot-collision"
    snapshot_collision = run_export(snapshot_collision_directory, "snapshot_collision")
    manifest_collision_directory = tmp_path / "manifest-collision"
    manifest_collision = run_export(manifest_collision_directory, "manifest_collision")
    manifest_write_failure_directory = tmp_path / "manifest-write-failure"
    manifest_write_failure = run_export(
        manifest_write_failure_directory,
        "manifest_write_failure",
    )
    export_failure_directory = tmp_path / "export-failure"
    export_failure = run_export(export_failure_directory, "failure")
    command_log = read_log()

    assert result.returncode == 0, result.stderr
    assert "wsl.exe --shutdown" in result.stdout
    assert "wsl.exe --import Ubuntu-22.04-Restored" in result.stdout
    assert '\"<snapshot.tar>\" --version 2' in result.stdout
    assert restore_guide_log == []
    assert exported.returncode == 0, exported.stderr
    assert len(snapshots) == 1
    assert snapshot.read_bytes() == b"deterministic-wsl-export\n"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    assert manifest["path"] == str(snapshot)
    assert manifest["size_bytes"] == snapshot.stat().st_size
    assert manifest["sha256"] == hashlib.sha256(snapshot.read_bytes()).hexdigest().upper()
    assert snapshot_collision.returncode != 0
    occupied_snapshots = list(snapshot_collision_directory.glob("*.tar"))
    assert len(occupied_snapshots) == 1
    assert occupied_snapshots[0].read_bytes() == b"occupied-snapshot\n"
    assert not Path(str(occupied_snapshots[0]) + ".json").exists()
    assert list(snapshot_collision_directory.glob(".*.staging"))
    assert manifest_collision.returncode != 0
    manifest_collision_snapshots = list(manifest_collision_directory.glob("*.tar"))
    assert manifest_collision_snapshots == []
    occupied_manifests = list(manifest_collision_directory.glob("*.tar.json"))
    assert len(occupied_manifests) == 1
    assert occupied_manifests[0].read_bytes() == b"occupied-manifest\n"
    quarantined_collision_snapshots = list(
        manifest_collision_directory.glob("*.tar.unmanifested.*")
    )
    assert len(quarantined_collision_snapshots) == 1
    assert quarantined_collision_snapshots[0].read_bytes() == b"deterministic-wsl-export\n"
    assert list(manifest_collision_directory.glob(".*.manifest-staging"))
    assert manifest_write_failure.returncode != 0
    assert not list(manifest_write_failure_directory.glob("*.tar"))
    quarantined_write_failure_snapshots = list(
        manifest_write_failure_directory.glob("*.tar.unmanifested.*")
    )
    assert len(quarantined_write_failure_snapshots) == 1
    assert quarantined_write_failure_snapshots[0].read_bytes() == b"deterministic-wsl-export\n"
    assert export_failure.returncode != 0
    assert not list(export_failure_directory.glob("*.tar"))
    assert list(export_failure_directory.glob(".*.staging"))
    assert len(command_log) == 10
    export_targets = []
    for scenario_index in range(5):
        shutdown_entry = command_log[scenario_index * 2]
        export_entry = command_log[scenario_index * 2 + 1]
        assert shutdown_entry == {"arguments": ["--shutdown"], "stdin": ""}
        assert export_entry["arguments"][:2] == ["--export", "Ubuntu-22.04"]
        assert export_entry["stdin"] == ""
        assert len(export_entry["arguments"]) == 3
        export_target = Path(export_entry["arguments"][2])
        assert re.fullmatch(
            r"\..+\.tar\.[0-9a-f]{32}\.staging", export_target.name
        )
        assert not export_target.name.endswith(".tar")
        export_targets.append(export_target)
    assert len(set(export_targets)) == 5
    _assert_safe_command_log(command_log)
