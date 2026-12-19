# Focused Up

Focused Up helps you make room for work, study, and the things that matter by keeping distracting apps out of the way.

## Technical features

Focused Up is a Linux desktop app (X11) written in Python with a tkinter interface. The setup application installs the Python scripts used for enforcement and tracking, which share state through a local SQLite database so they keep working when the main window is closed.

| Program | Role |
|---|---|
| `Focused Up` (`scripts/initialize_app.py`) | Setup wizard, schedule editor and settings |
| `FocusedUpScript` (`scripts/main.py`) | Runs in the background and closes blocked apps on schedule |
| `FocusedUpSampler` (`scripts/sampler.py`) | Always-on process that records app usage |
| `FocusedUpUsageScheduler` (`scripts/usage_scheduler.py`) | Periodic task for daily processing |

## Enforcement
- Schedules have start and end times, active days, a blocked-app list and an optional daily time allowance
- Configurable actions on start and finish (open an app or website, sleep or shut down the PC), with replacement apps or sites opened in a set order or at random
- Registered during setup as an XDG autostart entry and a daily systemd user timer, so it restarts after logins, shutdowns or errors

## Usage tracking and habit analysis
- Records the foreground app and a snapshot of open apps, and ignores idle time using `xprintidle` when it is installed
- Time asleep or hibernating is discarded instead of counted as usage
- Baselines use the median and median absolute deviation over recent days, so one unusual day doesn't skew results
- Analysis looks at habits over several days (foreground time, time open, sessions per day, late-night use), not one-off spikes **[confirm]**
- Suggestions and highlights/lowlights come from these baselines and trends **[confirm]**

## Data storage
- Everything is stored in SQLite at `$XDG_DATA_HOME/Focused Up/usage.db` (default `~/.local/share/Focused Up/usage.db`). Initialization creates empty tables and does not import schedule or configuration records from JSON
- `ban_rules` stores schedules and `app_config` stores application settings and other JSON-backed configuration. Existing databases are migrated to the current rule and pending-change schemas
- Usage lives in `samples` (raw activity) and `daily_usage` (per-app daily totals)
- Schedule edits are buffered and committed at the next day rollover, while the app applies them immediately **[confirm]**
- Write-ahead logging lets the background programs and the UI use the database at the same time **[confirm]**

## Installer
- Setup wizard with per-user installation to `~/.local/share/Focused Up/app` (no root needed), an application-menu entry and an optional desktop launcher
- Version check on launch, so setup only reruns after an upgrade
- Packaged with PyInstaller (`--onedir`, `--windowed`)
## What you can do

- **Create focus schedules** for the times and days that work for you.
- **Choose which apps to block** during each scheduled focus period.
- **Set a daily time allowance** for selected apps before they are blocked.
- **Pick a replacement app or website** to open when a blocked app gets in the way. Choose a set order or let Focused Up pick one for you.
- **Choose what happens when a focus period starts or ends**, such as opening an app or website, sleeping your PC, or shutting it down.
- **Turn schedules on or off** and update them whenever your routine changes.
- **

## How to run

Install the system tools used for window management and idle detection
(Debian/Ubuntu shown):

```bash
sudo apt install python3-tk wmctrl xdotool xprintidle libnotify-bin
```

Install the Python dependencies:

```bash
pip install -r requirements.txt
```

Run setup straight from the source tree:

```bash
python3 scripts/initialize_app.py
```

Or build the setup application:

```bash
pyinstaller --onedir --noupx --windowed --add-data "scripts/*.py:scripts" --add-data "ui/*.py:ui" --add-data "calculations/*.py:calculations" --add-data "helpers/*.py:helpers" --add-data "db/*.py:db" --name "Focused Up" scripts/initialize_app.py
```

1. Put `focused_up_logo.ico` and `focused_up_logo.png` in the `dist` folder.
2. Open the `dist` folder and run `Focused Up/Focused Up`.
3. Choose whether to create a desktop launcher when prompted.

Window detection and closing need an X11 session (or XWayland apps); on pure
Wayland sessions only process-based blocking works.

After setup, Focused Up automatically opens and you can start creating your schedules.

## Updating versions (optional)

Rebuild the setup application after making application changes and update the
current version in `scripts/initialize_app.py` before distributing a new release.

Focused Up is designed to help you stay focused while keeping your schedule and preferences in your hands.

