# Made By: Tomi Banjoko
# Purpose: helps users focus by closing programs at set times and days, can be used for work, school, or just to limit distractions
# Date: 08/12/2025   
import subprocess
import sys
import os
import shutil
from pathlib import Path
from tkinter import messagebox
from xml.sax.saxutils import escape
from helpers import helper_funcs


def get_pythonw_path() -> str:
    """Return the installed Python windowed interpreter used by scheduled tasks."""
    candidates = []
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        candidates.append(executable)
    elif executable.name.lower() in {"python.exe", "python3.exe"}:
        candidates.append(executable.with_name("pythonw.exe"))

    candidates.append(Path(sys.base_prefix) / "pythonw.exe")
    which_path = shutil.which("pythonw.exe")
    if which_path:
        candidates.append(Path(which_path))

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    raise FileNotFoundError(
        "pythonw.exe was not found. Install Python and add it to PATH before "
        "running setup."
    )


def _python_arguments(script_path: str, script_args: str = "") -> str:
    arguments = subprocess.list2cmdline([str(script_path)])
    if script_args:
        arguments = f"{arguments} {script_args}"
    return arguments


def _powershell_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def create_desktop_shortcut(pythonw_path: str, script_path: str) -> bool:
    """Create a silent desktop shortcut that launches a Python script."""
    arguments = subprocess.list2cmdline([str(script_path)])
    script = f"""
$desktop = [Environment]::GetFolderPath("Desktop")
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut(
    (Join-Path $desktop "Focused Up.lnk")
)
$shortcut.TargetPath = {_powershell_literal(str(pythonw_path))}
$shortcut.Arguments = {_powershell_literal(arguments)}
$shortcut.WorkingDirectory = {_powershell_literal(str(Path(script_path).parent))}
$shortcut.Save()
"""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        print(result.stderr or result.stdout)
    return result.returncode == 0


def create_scheduled_task(
    task_name: str,
    script_path: str,
    script_args: str = "",
    pythonw_path: str | os.PathLike | None = None,
):
    """
    Creates a Windows scheduled task that:
      - Triggers on logon AND daily at 12:00 AM
      - Runs pythonw.exe with the Python script as the action
      - Starts only on AC power, but does NOT stop if unplugged
      - Allows on-demand run, starts ASAP if a run was missed,
        retries every 1 min up to 20 times on failure
      - Has a 1-day execution time limit and force-kills if still running
      - Won't start a new instance if one is already running
    """
    pythonw_path = str(pythonw_path or get_pythonw_path())
    arguments = _python_arguments(script_path, script_args)

    xml_content = f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Runs {Path(script_path).name} on logon and daily at 12 AM</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
    </LogonTrigger>
    <CalendarTrigger>
      <StartBoundary>2026-08-25T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>P1D</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>20</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(pythonw_path)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
    </Exec>
  </Actions>
</Task>'''


    # schtasks requires the XML file to be UTF-16 encoded
    xml_path = Path.cwd() / f"{task_name}.xml"
    xml_path.write_text(xml_content, encoding="utf-16")

    cmd = [
        "schtasks", "/create",
        "/tn", task_name,
        "/xml", str(xml_path),
        "/f",  # overwrite if it already exists
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    
    if result.returncode != 0:
        print(f"Failed to create task '{task_name}'.")
        if messagebox.askokcancel("Fatal Error!", f"Something has gone horribly wrong with setup. Please contact support at 'focusedupofficial@gmail.com' with the following error:\n\n{result.stderr}"):
            helper_funcs.contact_support()
        sys.exit(1)

    xml_path.unlink(missing_ok=True)  # clean up the temp XML
    return result.returncode == 0


def create_sampler_task(
    sampler_script_path: str,
    task_name: str = "FocusedUpSampler",
    pythonw_path: str | os.PathLike | None = None,
):
    """Create the separate, continuously running usage sampler task."""
    pythonw_path = str(pythonw_path or get_pythonw_path())
    arguments = _python_arguments(sampler_script_path)
    xml_content = '''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Focused Up usage sampler</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT1M</Interval><Count>5</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{pythonw_path}</Command>
      <Arguments>{arguments}</Arguments>
    </Exec>
  </Actions>
</Task>'''.format(
        pythonw_path=escape(pythonw_path),
        arguments=escape(arguments),
    )

    xml_path = Path.cwd() / f"{task_name.replace(' ', '_')}.xml"
    xml_path.write_text(xml_content, encoding="utf-16")
    result = subprocess.run(
        ["schtasks", "/create", "/tn", task_name, "/xml", str(xml_path), "/f"],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        print(result.stderr or result.stdout)
        xml_path.unlink(missing_ok=True)
        return False
    xml_path.unlink(missing_ok=True)
    return result.returncode == 0


def create_usage_scheduler_task(
    scheduler_script_path: str,
    task_name: str = "FocusedUpUsageScheduler",
    pythonw_path: str | os.PathLike | None = None,
):
    """Create a daily, highest-privilege task for usage maintenance."""
    pythonw_path = str(pythonw_path or get_pythonw_path())
    arguments = _python_arguments(scheduler_script_path, "--once")
    xml_content = '''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Aggregates Focused Up usage data daily</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>
    <CalendarTrigger>
      <StartBoundary>2026-08-25T00:05:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT1M</Interval><Count>5</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{pythonw_path}</Command>
      <Arguments>{arguments}</Arguments>
    </Exec>
  </Actions>
</Task>'''.format(
        pythonw_path=escape(pythonw_path),
        arguments=escape(arguments),
    )

    xml_path = Path.cwd() / f"{task_name.replace(' ', '_')}.xml"
    xml_path.write_text(xml_content, encoding="utf-16")
    result = subprocess.run(
        ["schtasks", "/create", "/tn", task_name, "/xml", str(xml_path), "/f"],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        print(result.stderr or result.stdout)
        xml_path.unlink(missing_ok=True)
        return False
    xml_path.unlink(missing_ok=True)
    return result.returncode == 0


if __name__ == "__main__":
    install_dir = Path(os.environ["ProgramFiles"]) / "Focused Up"
    pythonw_path = get_pythonw_path()
    create_scheduled_task(
        task_name="FocusedUpTask",
        script_path=str(install_dir / "scripts" / "main.py"),
        pythonw_path=pythonw_path,
    )
