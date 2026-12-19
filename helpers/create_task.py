# Made By: Tomi Banjoko
# Purpose: helps users focus by closing programs at set times and days, can be used for work, school, or just to limit distractions
# Date: 08/12/2025   
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from tkinter import messagebox
from helpers import helper_funcs


def get_python_path() -> str:
    """Return the installed Python interpreter used by autostart entries and timers."""
    candidates = []
    if not getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable))
    for name in ("python3", "python"):
        which_path = shutil.which(name)
        if which_path:
            candidates.append(Path(which_path))

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    raise FileNotFoundError(
        "python3 was not found. Install Python and add it to PATH before "
        "running setup."
    )


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def _desktop_dir() -> Path:
    if shutil.which("xdg-user-dir"):
        result = subprocess.run(
            ["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, check=False
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    return Path.home() / "Desktop"


def _command(python_path: str, script_path: str, script_args: str = "") -> list[str]:
    return [str(python_path), str(Path(script_path).resolve()), *shlex.split(script_args)]


def _quote_desktop_arg(value) -> str:
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("`", "\\`")
    )
    return f'"{escaped}"'


def create_desktop_entry(
    entry_path: str | os.PathLike,
    name: str,
    python_path: str,
    script_path: str,
    script_args: str = "",
) -> bool:
    """Write a freedesktop.org .desktop launcher for a Python script."""
    entry_path = Path(entry_path)
    command = _command(python_path, script_path, script_args)
    try:
        entry_path.parent.mkdir(parents=True, exist_ok=True)
        entry_path.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={name}\n"
            f"Exec={' '.join(_quote_desktop_arg(arg) for arg in command)}\n"
            f"Path={Path(script_path).resolve().parent}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
        entry_path.chmod(0o755)
    except OSError as error:
        print(error)
        return False
    return True


def create_autostart_entry(
    task_name: str, python_path: str, script_path: str, script_args: str = ""
) -> bool:
    """Run a script whenever the user logs in to their desktop session."""
    entry_path = _config_home() / "autostart" / f"{task_name}.desktop"
    return create_desktop_entry(entry_path, task_name, python_path, script_path, script_args)


def create_daily_timer(
    task_name: str,
    python_path: str,
    script_path: str,
    script_args: str = "",
    on_calendar: str = "*-*-* 00:00:00",
) -> bool:
    """Create a systemd user timer that runs a script daily, catching up on missed runs."""
    if shutil.which("systemctl") is None:
        return False

    unit_dir = _config_home() / "systemd" / "user"
    command = " ".join(shlex.quote(arg) for arg in _command(python_path, script_path, script_args))
    try:
        unit_dir.mkdir(parents=True, exist_ok=True)
        (unit_dir / f"{task_name}.service").write_text(
            "[Unit]\n"
            f"Description=Runs {Path(script_path).name} for Focused Up\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"WorkingDirectory={Path(script_path).resolve().parent}\n"
            f"ExecStart={command}\n"
            "Restart=on-failure\n"
            "RestartSec=60\n",
            encoding="utf-8",
        )
        (unit_dir / f"{task_name}.timer").write_text(
            "[Unit]\n"
            f"Description=Runs {Path(script_path).name} daily\n\n"
            "[Timer]\n"
            f"OnCalendar={on_calendar}\n"
            "Persistent=true\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n",
            encoding="utf-8",
        )
    except OSError as error:
        print(error)
        return False

    for args in (["daemon-reload"], ["enable", "--now", f"{task_name}.timer"]):
        result = subprocess.run(
            ["systemctl", "--user", *args], capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            print(result.stderr or result.stdout)
            return False
    return True


def create_desktop_shortcut(python_path: str, script_path: str) -> bool:
    """Add Focused Up to the desktop and the application menu."""
    menu_entry = _data_home() / "applications" / "focused-up.desktop"
    desktop_entry = _desktop_dir() / "Focused Up.desktop"
    created = create_desktop_entry(menu_entry, "Focused Up", python_path, script_path)
    return create_desktop_entry(desktop_entry, "Focused Up", python_path, script_path) and created


def create_scheduled_task(
    task_name: str,
    script_path: str,
    script_args: str = "",
    python_path: str | os.PathLike | None = None,
):
    """
    Schedules the enforcement script so it:
      - Runs on desktop logon (XDG autostart entry)
      - Runs daily at 12:00 AM, catching up if a run was missed (systemd user timer)
    """
    python_path = str(python_path or get_python_path())
    if not create_autostart_entry(task_name, python_path, script_path, script_args):
        print(f"Failed to create task '{task_name}'.")
        if messagebox.askokcancel("Fatal Error!", f"Something has gone horribly wrong with setup. Please contact support at 'focusedupofficial@gmail.com' with the following error:\n\nCould not create the autostart entry for {task_name}."):
            helper_funcs.contact_support()
        sys.exit(1)
    create_daily_timer(task_name, python_path, script_path, script_args)
    return True


def create_sampler_task(
    sampler_script_path: str,
    task_name: str = "FocusedUpSampler",
    python_path: str | os.PathLike | None = None,
):
    """Start the continuously running usage sampler on logon."""
    python_path = str(python_path or get_python_path())
    return create_autostart_entry(task_name, python_path, sampler_script_path)


def create_usage_scheduler_task(
    scheduler_script_path: str,
    task_name: str = "FocusedUpUsageScheduler",
    python_path: str | os.PathLike | None = None,
):
    """Run usage maintenance on logon and daily shortly after midnight."""
    python_path = str(python_path or get_python_path())
    if not create_autostart_entry(task_name, python_path, scheduler_script_path, "--once"):
        return False
    create_daily_timer(
        task_name, python_path, scheduler_script_path, "--once", "*-*-* 00:05:00"
    )
    return True


if __name__ == "__main__":
    install_dir = _data_home() / "Focused Up" / "app"
    python_path = get_python_path()
    create_scheduled_task(
        task_name="FocusedUpTask",
        script_path=str(install_dir / "scripts" / "main.py"),
        python_path=python_path,
    )
