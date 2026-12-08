import pytest

from dos_win_mcp import control, service
from dos_win_mcp.service import (Service, ServiceError, action_is_current, autostart_enabled, bootstrap_arguments,
                                 new_task_xml, parse_task, plan_start, set_action, set_logon_trigger)

SID = "S-1-5-21-1-2-3-1001"
USER = "TESTPC\\Public"
VENV = r"C:\Users\Public\AppData\Local\dos-win-mcp\venv\Scripts"
LOG = r"C:\Users\Public\AppData\Local\dos-win-mcp\desktop-8765.log"
# What 0.2.0 registered on a test VM, run elevated over SSH, plus the logon trigger added by hand on
# 2026-12-08. The base64 bootstrap is byte for byte what 0.2.0 wrote.
TASK_0_2_0 = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <URI>\\dos-win-mcp-{SID}-8765</URI>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>{SID}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
  </Settings>
  <Triggers>
    <LogonTrigger>
      <UserId>{USER}</UserId>
    </LogonTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>{VENV}\\pythonw.exe</Command>
      <Arguments>-c "exec(__import__('base64').b64decode('aW1wb3J0IG9zCmltcG9ydCBzeXMKaW1wb3J0IHRyYWNlYmFjawoKbG9nID0gb3BlbihzeXMuYXJndlsxXSwgJ2EnLCBlbmNvZGluZz0ndXRmLTgnLCBidWZmZXJpbmc9MSkKc3lzLnN0ZG91dCA9IHN5cy5fX3N0ZG91dF9fID0gc3lzLnN0ZGVyciA9IHN5cy5fX3N0ZGVycl9fID0gbG9nCnN5cy5zdGRpbiA9IHN5cy5fX3N0ZGluX18gPSBvcGVuKG9zLmRldm51bGwsIGVuY29kaW5nPSd1dGYtOCcpCnRyeToKICAgIGZyb20gZG9zX3dpbl9tY3Auc2VydmVyIGltcG9ydCBtYWluCgogICAgc3lzLmFyZ3ZbMTpdID0gWydzZXJ2ZScsICctLXBvcnQnLCBzeXMuYXJndlsyXV0KICAgIG1haW4oKQpleGNlcHQgRXhjZXB0aW9uOgogICAgdHJhY2ViYWNrLnByaW50X2V4YygpCiAgICBzeXMuZXhpdCgxKQ=='))" "{LOG}" 8765</Arguments>
      <WorkingDirectory>C:\\Users\\Public\\AppData\\Local\\dos-win-mcp</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""
NAMES = (USER, SID, "Public")
PYTHONW = VENV + "\\pythonw.exe"


def test_new_tasks_get_0_2_0s_bootstrap_isolated_and_both_forms_are_recognised():
    old = parse_task(TASK_0_2_0)["arguments"]
    assert bootstrap_arguments(LOG, 8765) == "-I " + old
    # A 0.2.0 task for this interpreter is reused as it is; so is one written by 0.3.0.
    assert action_is_current(parse_task(TASK_0_2_0), PYTHONW, 8765)
    updated = parse_task(set_action(TASK_0_2_0, PYTHONW, bootstrap_arguments(LOG, 8765), VENV))
    assert action_is_current(updated, PYTHONW, 8765)


def test_a_registered_task_runs_isolated_from_the_pythons_own_folder():
    scheduler = Scheduler()
    make(scheduler, Desktop()).autostart("on")
    task = parse_task(scheduler.registered[0])
    assert task["arguments"].startswith("-I -c ") and task["working_directory"] == VENV


def test_reading_the_0_2_0_task():
    task = parse_task(TASK_0_2_0)
    assert task["command"] == PYTHONW
    assert task["run_level"] == "HighestAvailable"
    assert task["user_id"] == SID
    assert task["logon_triggers"] == [{"user": USER, "enabled": True}]
    assert autostart_enabled(task, NAMES)


def test_the_action_is_current_for_the_same_interpreter_and_port_whatever_the_case():
    task = parse_task(TASK_0_2_0)
    assert action_is_current(task, PYTHONW.upper(), 8765)
    assert action_is_current(task, PYTHONW.replace("\\Scripts", "\\Scripts\\.\\"), 8765)
    assert not action_is_current(task, r"C:\Users\Public\AppData\Local\Programs\dos-win-mcp\python\pythonw.exe", 8765)
    assert not action_is_current(task, PYTHONW, 8766)
    other = set_action(TASK_0_2_0, PYTHONW, '-c "print(1)"', r"C:\temp")
    assert not action_is_current(parse_task(other), PYTHONW, 8765)


def test_an_unelevated_caller_reuses_a_working_task_registered_elevated():
    # The 0.2.0 defect: attach without elevation re-registered the task because its run level differed.
    assert plan_start(parse_task(TASK_0_2_0), PYTHONW, 8765, elevated=False) == "reuse"
    assert plan_start(parse_task(TASK_0_2_0), PYTHONW, 8765, elevated=True) == "reuse"


def test_a_task_for_another_installation_is_updated_when_allowed_and_otherwise_started_as_it_is():
    elsewhere = r"C:\Users\Public\AppData\Local\Programs\dos-win-mcp\python\pythonw.exe"
    elevated_task = parse_task(TASK_0_2_0)
    assert plan_start(elevated_task, elsewhere, 8765, elevated=True) == "update"
    assert plan_start(elevated_task, elsewhere, 8765, elevated=False) == "stale"
    limited = parse_task(new_task_xml(PYTHONW, bootstrap_arguments(LOG, 8765), r"C:\x", SID, elevated=False))
    assert plan_start(limited, elsewhere, 8765, elevated=False) == "update"
    assert plan_start(None, elsewhere, 8765, elevated=False) == "register"


def test_updating_the_action_keeps_the_run_level_and_the_triggers():
    elsewhere = r"C:\Programs\dos-win-mcp\python\pythonw.exe"
    updated = parse_task(set_action(TASK_0_2_0, elsewhere, bootstrap_arguments(LOG, 8765), r"C:\state"))
    assert updated["command"] == elsewhere and updated["actions"] == 1
    assert updated["run_level"] == "HighestAvailable"
    assert updated["logon_triggers"] == [{"user": USER, "enabled": True}]
    assert action_is_current(updated, elsewhere, 8765)


def test_a_new_task_matches_what_0_2_0_registered():
    xml = new_task_xml(PYTHONW, bootstrap_arguments(LOG, 8765), r"C:\state", SID, elevated=False)
    task = parse_task(xml)
    assert task["run_level"] == "LeastPrivilege" and task["user_id"] == SID
    assert task["logon_triggers"] == [] and not autostart_enabled(task, NAMES)
    assert "InteractiveToken" in xml and "IgnoreNew" in xml and "PT0S" in xml
    assert not xml.startswith("<?xml")
    with_trigger = parse_task(new_task_xml(PYTHONW, "x", r"C:\state", SID, elevated=True, logon_user=USER))
    assert with_trigger["run_level"] == "HighestAvailable"
    assert with_trigger["logon_triggers"] == [{"user": USER, "enabled": True}]


def test_autostart_off_removes_the_hand_added_trigger_and_on_adds_one_back_once():
    off = set_logon_trigger(TASK_0_2_0, USER, False, NAMES)
    assert parse_task(off)["logon_triggers"] == []
    assert not autostart_enabled(parse_task(off), NAMES)
    on = set_logon_trigger(off, USER, True, NAMES)
    assert parse_task(on)["logon_triggers"] == [{"user": USER, "enabled": True}]
    again = set_logon_trigger(on, USER, True, NAMES)
    assert parse_task(again)["logon_triggers"] == [{"user": USER, "enabled": True}]
    # Everything else is kept.
    assert parse_task(on)["command"] == PYTHONW and parse_task(on)["run_level"] == "HighestAvailable"


def test_trigger_users_are_matched_by_name_short_name_or_sid_and_another_users_trigger_is_left():
    for user in (USER, USER.lower(), "Public", SID, None):
        xml = set_logon_trigger(set_logon_trigger(TASK_0_2_0, USER, False, NAMES), user, True, NAMES)
        assert autostart_enabled(parse_task(xml), NAMES), user
    other = set_logon_trigger(set_logon_trigger(TASK_0_2_0, USER, False, NAMES), "TESTPC\\Someone", True)
    assert not autostart_enabled(parse_task(other), NAMES)
    assert parse_task(set_logon_trigger(other, USER, False, NAMES))["logon_triggers"] == [
        {"user": "TESTPC\\Someone", "enabled": True}]


def test_a_disabled_trigger_is_not_autostart_and_on_enables_it():
    disabled = TASK_0_2_0.replace("<LogonTrigger>", "<LogonTrigger><Enabled>false</Enabled>")
    assert not autostart_enabled(parse_task(disabled), NAMES)
    assert parse_task(set_logon_trigger(disabled, USER, True, NAMES))["logon_triggers"] == [
        {"user": USER, "enabled": True}]


# Service, with a fake Task Scheduler

class Scheduler:
    def __init__(self, xml=None, state="ready", on_run=None):
        self.xml, self.state, self.on_run = xml, state, on_run
        self.registered, self.runs, self.stops = [], 0, 0
        self.deny = False

    def get(self, name):
        if self.xml is None:
            return None
        return {"xml": self.xml, "state": self.state, "last_result": 0x41301 if self.state == "running" else 1}

    def register(self, name, xml):
        if self.deny:
            raise ServiceError("needs_admin", "elevate")
        self.registered.append(xml)
        self.xml = xml

    def run(self, name):
        self.runs += 1
        self.state = "running"
        if self.on_run:
            self.on_run()

    def stop(self, name):
        self.stops += 1
        self.state = "ready"

    def delete(self, name):
        if self.deny:
            raise ServiceError("needs_admin", "elevate")
        self.deleted = getattr(self, "deleted", 0) + 1
        self.xml = None


class Desktop:
    """The port: nothing, dos-win-mcp, or something else."""

    def __init__(self, info=None):
        self.info = info
        self.shutdowns = 0

    def probe(self, port):
        return self.info

    def control(self, port, name, method="GET", **_):
        if self.info is None or self.info.get("version") != "0.3.0":
            raise control.Unavailable("no control")
        if name == "shutdown":
            self.shutdowns += 1
            self.info = None
            return {"ok": True}
        return {"ok": True, "pid": 4321, "version": "0.3.0", "elevated": True, "paused": False}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


def make(scheduler, desktop, elevated=False):
    clock = Clock()
    return Service(8765, scheduler=scheduler, identity=(SID, USER), executable=VENV + "\\python.exe",
                   elevated=elevated, probe=desktop.probe, control_request=desktop.control,
                   sleep=clock.sleep, clock=clock)


STATUS_KEYS = {"ok", "state", "port", "pid", "version", "autostart", "elevated", "task", "log", "install_mode"}


def test_status_of_a_stopped_service_with_no_task():
    result = make(Scheduler(), Desktop()).status()
    assert STATUS_KEYS <= set(result)
    assert result["ok"] is True and result["state"] == "stopped" and result["autostart"] is False
    assert result["task"] == f"dos-win-mcp-{SID}-8765" and result["pid"] is None and result["install_mode"] is None


def test_status_of_a_running_service_comes_from_its_control_interface():
    result = make(Scheduler(TASK_0_2_0, "running"), Desktop({"name": "dos-win-mcp", "version": "0.3.0"})).status()
    assert (result["state"], result["pid"], result["version"], result["elevated"], result["autostart"]) == (
        "running", 4321, "0.3.0", True, True)


def test_status_of_a_0_2_0_service_and_of_a_starting_one_and_of_a_foreign_port():
    old = make(Scheduler(TASK_0_2_0, "running"), Desktop({"name": "dos-win-mcp", "version": ""})).status()
    assert old["state"] == "running" and old["version"] is None and "older than 0.3.0" in old["detail"]
    starting = make(Scheduler(TASK_0_2_0, "running"), Desktop()).status()
    assert starting["state"] == "starting"
    foreign = make(Scheduler(), Desktop({})).status()
    assert foreign["state"] == "stopped" and "Another program" in foreign["detail"]


def test_install_mode_comes_from_the_install_record(tmp_path):
    from dos_win_mcp.paths import state_dir

    state_dir().mkdir(parents=True)
    (state_dir() / "install.json").write_text('{"mode": "quiet", "version": "0.3.0"}')
    assert make(Scheduler(), Desktop()).status()["install_mode"] == "quiet"


def test_start_registers_a_task_without_a_trigger_runs_it_and_waits():
    desktop = Desktop()
    scheduler = Scheduler(on_run=lambda: setattr(desktop, "info", {"name": "dos-win-mcp", "version": "0.3.0"}))
    result = make(scheduler, desktop).start()
    assert result["state"] == "running" and scheduler.runs == 1
    task = parse_task(scheduler.registered[0])
    assert task["command"] == PYTHONW and task["run_level"] == "LeastPrivilege" and task["logon_triggers"] == []


def test_start_does_not_rewrite_an_elevated_task_for_an_unelevated_caller():
    desktop = Desktop()
    scheduler = Scheduler(TASK_0_2_0, on_run=lambda: setattr(desktop, "info", {"name": "dos-win-mcp"}))
    make(scheduler, desktop, elevated=False).start()
    assert scheduler.registered == [] and scheduler.runs == 1


def test_start_of_a_running_service_does_nothing():
    scheduler = Scheduler(TASK_0_2_0, "running")
    assert make(scheduler, Desktop({"name": "dos-win-mcp"})).start()["state"] == "running"
    assert scheduler.runs == 0 and scheduler.registered == []


def test_start_waits_for_a_slow_first_start_while_the_task_runs():
    # The 0.2.0 launcher gave up after 15 s on a first start under Python 3.14 that did come up.
    desktop = Desktop()
    scheduler = Scheduler(TASK_0_2_0)
    service = make(scheduler, desktop)
    clock = service.clock

    def probe(port):
        return {"name": "dos-win-mcp"} if clock.now >= 40 else None

    service.probe = probe
    assert service.start()["state"] == "running" and 40 <= clock.now < 41


def test_start_reports_a_timeout_and_a_task_that_exited():
    scheduler = Scheduler(TASK_0_2_0)
    with pytest.raises(ServiceError) as timeout:
        make(scheduler, Desktop()).start(timeout=10)
    assert timeout.value.code == "start_timeout" and timeout.value.extra["state"] == "starting"

    class Exits(Scheduler):
        def run(self, name):
            self.runs += 1  # and the task ends at once

    with pytest.raises(ServiceError) as exited:
        make(Exits(TASK_0_2_0), Desktop()).start()
    assert exited.value.code == "start_failed"


def test_two_starts_at_once_register_and_run_the_task_once():
    # Claude Desktop launches two attach relays together; both may find the service down.
    import threading
    import time as real_time

    desktop = Desktop()
    lock = threading.Lock()

    class Slow(Scheduler):
        def register(self, name, xml):
            real_time.sleep(0.2)  # long enough for the other starter to arrive
            super().register(name, xml)

        def run(self, name):
            super().run(name)
            threading.Timer(0.3, lambda: setattr(desktop, "info", {"name": "dos-win-mcp"})).start()

    scheduler = Slow()
    results, errors = [], []

    def start():
        svc = Service(8765, scheduler=scheduler, identity=(SID, USER), executable=VENV + "\\python.exe",
                      elevated=False, probe=desktop.probe, control_request=desktop.control,
                      sleep=real_time.sleep)
        try:
            results.append(svc.start(timeout=10)["state"])
        except ServiceError as exc:
            with lock:
                errors.append(exc.result())

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert errors == [] and results == ["running", "running"]
    assert len(scheduler.registered) == 1 and scheduler.runs == 1


def test_start_refuses_a_port_held_by_another_program():
    with pytest.raises(ServiceError) as error:
        make(Scheduler(), Desktop({})).start()
    assert error.value.code == "port_in_use"


def test_start_falls_back_to_the_old_task_when_it_cannot_be_updated():
    desktop = Desktop()
    limited = new_task_xml(r"C:\old\pythonw.exe", bootstrap_arguments(LOG, 8765), r"C:\x", SID, elevated=False)
    scheduler = Scheduler(limited, on_run=lambda: setattr(desktop, "info", {"name": "dos-win-mcp"}))
    scheduler.deny = True
    result = make(scheduler, desktop).start()
    assert result["state"] == "running" and "not this installation" in result["detail"]


def test_stop_asks_the_service_to_shut_down_and_then_ends_a_task_still_running():
    desktop = Desktop({"name": "dos-win-mcp", "version": "0.3.0"})
    scheduler = Scheduler(TASK_0_2_0, "running")
    result = make(scheduler, desktop).stop()
    assert desktop.shutdowns == 1 and scheduler.stops == 1 and result["state"] == "stopped"


def test_stop_of_a_0_2_0_service_ends_its_task():
    desktop = Desktop({"name": "dos-win-mcp", "version": ""})
    scheduler = Scheduler(TASK_0_2_0, "running")

    def stop(name):
        scheduler.stops += 1
        scheduler.state = "ready"
        desktop.info = None

    scheduler.stop = stop
    assert make(scheduler, desktop).stop()["state"] == "stopped" and scheduler.stops == 1


def test_stop_reports_a_service_it_cannot_stop():
    with pytest.raises(ServiceError) as error:
        make(Scheduler(), Desktop({"name": "dos-win-mcp", "version": ""})).stop()
    assert error.value.code == "still_running"


def test_remove_stops_the_service_and_deletes_its_task():
    desktop = Desktop({"name": "dos-win-mcp", "version": "0.3.0"})
    scheduler = Scheduler(TASK_0_2_0, "running")
    svc = make(scheduler, desktop)
    assert svc.remove() == {"ok": True, "removed": True, "task": svc.name}
    assert desktop.shutdowns == 1 and scheduler.xml is None
    assert svc.remove() == {"ok": True, "removed": False, "task": svc.name}  # Nothing left to remove.


def test_remove_reports_an_elevated_task_it_cannot_delete():
    scheduler = Scheduler(TASK_0_2_0)
    scheduler.deny = True
    with pytest.raises(ServiceError) as error:
        make(scheduler, Desktop()).remove()
    assert error.value.code == "needs_admin" and scheduler.xml is not None
    assert "Run 'dos-win-mcp service remove' once from an elevated prompt" in error.value.message


def test_autostart_on_off_and_status():
    scheduler = Scheduler(TASK_0_2_0, "running")
    svc = make(scheduler, Desktop(), elevated=True)
    assert svc.autostart("status") == {"ok": True, "autostart": True, "task": svc.name, "changed": False}
    assert svc.autostart("on")["changed"] is False and scheduler.registered == []
    assert svc.autostart("off") == {"ok": True, "autostart": False, "task": svc.name, "changed": True}
    assert parse_task(scheduler.xml)["logon_triggers"] == [] and parse_task(scheduler.xml)["command"] == PYTHONW
    assert svc.autostart("on") == {"ok": True, "autostart": True, "task": svc.name, "changed": True}
    assert parse_task(scheduler.xml)["logon_triggers"] == [{"user": USER, "enabled": True}]


def test_autostart_on_creates_the_task_and_off_without_a_task_changes_nothing():
    scheduler = Scheduler()
    svc = make(scheduler, Desktop())
    assert svc.autostart("off")["changed"] is False and scheduler.registered == []
    assert svc.autostart("on")["autostart"] is True
    task = parse_task(scheduler.registered[0])
    assert task["command"] == PYTHONW and task["logon_triggers"] == [{"user": USER, "enabled": True}]
    assert scheduler.runs == 0  # autostart does not start the service


def test_autostart_reports_when_administrator_rights_are_needed():
    scheduler = Scheduler(TASK_0_2_0)
    scheduler.deny = True
    with pytest.raises(ServiceError) as error:
        make(scheduler, Desktop()).autostart("off")
    # The tray shows this message: it names the command to run, not "this command".
    assert error.value.code == "needs_admin"
    assert "Run 'dos-win-mcp service autostart off' once from an elevated prompt" in error.value.message


def test_service_commands_need_windows(monkeypatch):
    monkeypatch.setattr(service.sys, "platform", "linux")
    with pytest.raises(ServiceError) as error:
        Service.for_windows(8765)
    assert error.value.code == "not_windows"
