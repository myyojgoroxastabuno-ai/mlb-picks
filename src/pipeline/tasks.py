"""python manage.py tasks: the Windows Task Scheduler entries that run the jobs and the bot on my laptop.

    results  2:00 PM Manila, once a day
    daily    3:00 PM Manila, once a day
    update   every hour from 9:00 PM to 10:00 AM Manila
    closing  every 15 minutes from 10:30 PM to 10:30 AM Manila
    bot      started every 5 minutes, all day: it keeps listening, so a start while it runs does nothing,
             and one that stopped (a crash, a restart of Windows) is back within 5 minutes

The times come from the [pipeline] settings. Each entry is written as a Task Scheduler XML file in
data/tasks/ (it holds this laptop's folder, so it isn't committed), with these switched on:
"Wake the computer to run this task", "Run task as soon as possible after a scheduled start is
missed" and run on battery too (keep the laptop plugged in on game nights anyway). The times carry
Manila's +08:00, so they stay right even if Windows is set to another time zone.

The jobs run with the project's pythonw.exe: the same Python without a console window, so nothing
pops up at night and nobody closes a job's window by accident. Each job's report goes to logs/.
If two jobs meet, the second waits for the first (src/pipeline/lock.py).

The command prints the schtasks lines that add the entries; nothing is added to Windows by itself,
unless I ask with --add (the menu's "Set up the automatic jobs" does), which runs those lines.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath
from typing import Any
from xml.sax.saxutils import escape

FOLDER = "Project PS5"  # the folder the entries go into, in Task Scheduler's library
NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"


@dataclass(frozen=True)
class TaskPlan:
    """One job's schedule."""

    job: str
    start: str  # HH:MM, Manila
    every_minutes: int | None = None  # repeat this often ...
    until: str | None = None  # ... until this time (Manila, the next morning)
    time_limit_minutes: int = 60  # 0: no limit (the bot keeps running)
    queue: bool = False  # a run that starts while the last one still runs waits for it, instead of being skipped
    wake: bool = True  # wake the laptop for it (not for the bot: every 5 minutes would keep it awake)

    def repeat_for(self) -> timedelta | None:
        """How long the repeats last, counting the last run (a minute more, so 10:00 itself still runs)."""
        if self.every_minutes is None or self.until is None:
            return None
        start, until = (datetime.strptime(t, "%H:%M") for t in (self.start, self.until))
        span = until - start if until > start else until + timedelta(days=1) - start
        return span + timedelta(minutes=1)


def plans(settings: Any) -> list[TaskPlan]:
    pipeline = settings.pipeline
    wait = int(pipeline.lock_wait_minutes)  # a job may first wait this long for another one to finish
    return [
        TaskPlan("results", pipeline.results_time, time_limit_minutes=wait + 100),
        TaskPlan("daily", pipeline.daily_time, time_limit_minutes=wait + 40),
        TaskPlan("update", pipeline.update_from, 60, pipeline.update_to, time_limit_minutes=wait + 25, queue=True),
        # a closing run may also wait for a wave due before the next run
        TaskPlan("closing", pipeline.closing_from, pipeline.closing_every_minutes, pipeline.closing_to,
                 time_limit_minutes=wait + pipeline.closing_every_minutes + 10, queue=True),
        TaskPlan("bot", "00:00", 5, "23:59", time_limit_minutes=0, wake=False),
    ]


def _duration(span: timedelta) -> str:
    """An XML duration like PT12H1M (PT0S: no limit)."""
    if not span:
        return "PT0S"
    minutes = int(span.total_seconds() // 60)
    hours, minutes = divmod(minutes, 60)
    return "PT" + (f"{hours}H" if hours else "") + (f"{minutes}M" if minutes or not hours else "")


def task_xml(plan: TaskPlan, python: PureWindowsPath, repo: PureWindowsPath, first_day: str) -> str:
    """One Task Scheduler entry, as the XML that schtasks /Create /XML reads."""
    repeat = plan.repeat_for()
    # the same layout as a task that Windows exports itself
    repetition = (f"""
      <Repetition>
        <Interval>{_duration(timedelta(minutes=plan.every_minutes or 0))}</Interval>
        <Duration>{_duration(repeat)}</Duration>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>""" if repeat is not None else "")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="{NAMESPACE}">
  <RegistrationInfo>
    <Description>Project PS5: python manage.py {plan.job} (made by python manage.py tasks)</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>{repetition}
      <StartBoundary>{first_day}T{plan.start}:00+08:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>{"Queue" if plan.queue else "IgnoreNew"}</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>{"true" if plan.wake else "false"}</WakeToRun>
    <ExecutionTimeLimit>{_duration(timedelta(minutes=plan.time_limit_minutes))}</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(python))}</Command>
      <Arguments>manage.py {plan.job}</Arguments>
      <WorkingDirectory>{escape(str(repo))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def write_tasks(settings: Any, repo: Path, out: Path, first_day: str,
                windows_repo: PureWindowsPath | None = None) -> list[tuple[TaskPlan, Path]]:
    """Write the XML files (UTF-16, as Task Scheduler wants) and return them with their plans."""
    where = windows_repo or PureWindowsPath(repo)
    python = where / ".venv" / "Scripts" / "pythonw.exe"  # no console window
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for plan in plans(settings):
        path = out / f"ps5-{plan.job}.xml"
        path.write_text(task_xml(plan, python, where, first_day), encoding="utf-16")
        written.append((plan, path))
    return written


def schtasks_lines(written: list[tuple[TaskPlan, Path]], windows_out: PureWindowsPath) -> list[list[str]]:
    """The schtasks command that adds each entry to Windows (/F replaces an older copy of the same entry)."""
    return [["schtasks", "/Create", "/TN", f"{FOLDER}\\{plan.job}", "/XML", str(windows_out / path.name), "/F"]
            for plan, path in written]


def instructions(written: list[tuple[TaskPlan, Path]], windows_out: PureWindowsPath) -> str:
    lines = ["Schedule (Manila time):"]
    for plan, _ in written:
        often = "every hour" if plan.every_minutes == 60 else f"every {plan.every_minutes} minutes"
        when = f"{often} from {plan.start} to {plan.until}" if plan.every_minutes else f"every day at {plan.start}"
        if plan.job == "bot":
            when = "started every 5 minutes, all day; it keeps listening, so only a stopped bot starts again"
        lines.append(f"  {plan.job:<8} {when}")
    lines += ["", f"Task Scheduler files written. To add the {len(written)} entries to Windows, paste these into "
              "PowerShell:", ""]
    for plan, path in written:  # the same lines as schtasks_lines, quoted for PowerShell
        lines.append(f'schtasks /Create /TN "{FOLDER}\\{plan.job}" /XML "{windows_out / path.name}" /F')
    lines += [
        "",
        "If you add them after a job's time today, Windows may run that job once right away to catch up.",
        "That's safe: every job can run twice without making anything twice.",
        "",
        "Then, once, so the jobs run at night:",
        "  1. Keep the laptop plugged in on game nights. The surest setting: Settings > System > Power >",
        "     Screen and sleep > When plugged in, put my device to sleep after: Never.",
        "  2. If you let it sleep anyway: Control Panel > Power Options > Change plan settings > Change advanced",
        "     power settings > Sleep > Allow wake timers: Enable, so Windows can wake it for the jobs.",
        "  3. Stay signed in to Windows (locking the screen is fine; signing out stops the jobs).",
        "",
        f'To check one:   schtasks /Query /TN "{FOLDER}\\daily" /V /FO LIST',
        f'To run one now: schtasks /Run /TN "{FOLDER}\\daily"',
        f'To remove one:  schtasks /Delete /TN "{FOLDER}\\daily" /F',
        "Each run's report and any error go to logs/<Manila date>.log.",
    ]
    return "\n".join(lines)
