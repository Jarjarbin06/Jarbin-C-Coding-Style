import json
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.backend import Backend
from sources.ui.backend.live import BackOff, HookResult, HookRunner, LiveBackend, LiveState, NotifyChannel, PollerSpec, Trigger
from sources.ui.jobs import JobKind
from sources.ui.options import UiOptions
from tests.JT.UI.fakes_live import FakeHookRunner, FakePoller, HoldingExecutor, RecordingNotifier, live_backend
from tests.JT.UI.helpers import (
    CLEAN_SOURCE,
    DIRTY_SOURCE,
    FakeChildLauncher,
    FakeClock,
    make_app,
    make_project,
    make_services,
    run_pilot,
    screen_text,
    show_tab,
    temporary_global,
    tree_snapshot,
    wait_for,
)
from tests.JT.helpers import suite_exit_code


# Configuration that `[watch]` can be saved to (version 2).
CONFIG_V3: str = "[jccs]\nversion = 3\n"

# Configuration with an invalid value (error runs, ui/10 E71).
CONFIG_INVALID: str = "[jccs]\nfail_on = mnor\n"


@dataclass
class Rig:
    """
        An app with the fakes of the live tests.
        (dataclass)

        Attributes
        ----------
        app : Any
            The JccsApp.
        executor : HoldingExecutor
            Holds the live job (and the checks when asked).
        poller : FakePoller
            Poller of the live session.
        notifier : RecordingNotifier
            Notifications sent.
        hook : FakeHookRunner
            Hook runs.
        clock : FakeClock
            Clock of the app and the live session.
        root : Path
            Project root.
    """

    app: Any
    executor: HoldingExecutor
    poller: FakePoller
    notifier: RecordingNotifier
    hook: FakeHookRunner
    clock: FakeClock
    root: Path | None


def make_rig(env: dict[str, str], root: Path | None, *, hold_checks: bool = False, options: UiOptions | None = None,
             start_tab: str | None = "live", backend_name: str | None = "notify-send", cost: float = 0.0) -> Rig:
    """
        Build an app whose live session uses a fake poller, notifier and hook runner, and a FakeClock.

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        root : Path | None
            Project root.
        hold_checks : bool
            Whether check jobs wait for `release`.
        options : UiOptions | None
            Start options.
        start_tab : str | None
            Tab shown first.
        backend_name : str | None
            Notification backend found.
        cost : float
            Seconds a poll takes.

        Returns
        ----------
        Rig
            The rig.
    """
    clock: FakeClock = FakeClock()
    kinds: frozenset[JobKind] = frozenset({JobKind.LIVE, JobKind.CHECK}) if hold_checks else frozenset({JobKind.LIVE})
    executor: HoldingExecutor = HoldingExecutor(kinds)
    base: Path = root or Path(env["HOME"])
    services = make_services(env, base)
    backend: Backend = Backend.engine(services, FakeChildLauncher())
    poller: FakePoller = FakePoller(base, clock=clock, cost=cost, inputs=(base / ".JCCS" / ".jccs.ini",))
    live, notifier, hook = live_backend(services, backend.core, poller, clock, backend_name)
    backend.live = live
    app: Any = make_app(env, root, executor=executor, backend=backend, clock=clock, start_tab=start_tab, options=options)
    return Rig(app, executor, poller, notifier, hook, clock, root)


def controller(rig: Rig) -> Any:
    """
        Live controller of a rig.

        Parameters
        ----------
        rig : Rig
            The rig.

        Returns
        ----------
        Any
            The LiveController.
    """
    return rig.app.pane("live").controller


def checks_idle(rig: Rig) -> bool:
    """
        Whether no check job runs or waits.

        Parameters
        ----------
        rig : Rig
            The rig.

        Returns
        ----------
        bool
            True when idle.
    """
    return not any(job.kind is JobKind.CHECK and not job.finished for job in rig.app.jobs.jobs)


async def tick(rig: Rig, pilot: Any, advance: float = 0.0, times: int = 1) -> None:
    """
        Move the clock and let the live job tick until it waits (the test plays the live job, UIQ-15): commands and
        effects first, then at most one poll.

        Parameters
        ----------
        rig : Rig
            The rig.
        pilot : Any
            The pilot.
        advance : float
            Seconds before each tick.
        times : int
            Ticks.

        Returns
        ----------
        None
            Nothing.
    """
    for _ in range(times):
        rig.clock.advance(advance)
        engine: Any = controller(rig).engine
        for _ in range(6):
            if engine is None or engine.tick() > 0:
                break
        await pilot.pause()
        await pilot.pause()


async def start_live(rig: Rig, pilot: Any) -> bool:
    """
        Wait for the start-up check, press `w`, play STARTING and wait for the first run.

        Parameters
        ----------
        rig : Rig
            The rig.
        pilot : Any
            The pilot.

        Returns
        ----------
        bool
            Whether the first run ended.
    """
    await wait_for(pilot, lambda: checks_idle(rig))
    await pilot.press("w")
    await tick(rig, pilot)
    await wait_for(pilot, lambda: checks_idle(rig))
    await tick(rig, pilot)
    return await wait_for(pilot, lambda: bool(controller(rig).rows) and controller(rig).current is None)


async def change(rig: Rig, pilot: Any, *names: str) -> None:
    """
        Change files under the fake poller, poll (DEBOUNCE), then poll again after the debounce (run due).

        Parameters
        ----------
        rig : Rig
            The rig.
        pilot : Any
            The pilot.
        *names : str
            Changed paths.

        Returns
        ----------
        None
            Nothing.
    """
    rig.poller.touch(*names)
    await tick(rig, pilot, 1.0)
    await tick(rig, pilot, 1.0)


def runs(rig: Rig) -> list[Any]:
    """
        Rows of the run log that are runs, oldest first.

        Parameters
        ----------
        rig : Rig
            The rig.

        Returns
        ----------
        list[Any]
            The rows.
    """
    return [row for row in reversed(controller(rig).rows) if not row.separator]


def notices(rig: Rig) -> list[str]:
    """
        Texts of the toasts of the session.

        Parameters
        ----------
        rig : Rig
            The rig.

        Returns
        ----------
        list[str]
            The texts.
    """
    return [notice.text for notice in rig.app.notifications.notices]


# ---------------------------------------------------------------------------
# Shared code with `jccs watch` (no app)
# ---------------------------------------------------------------------------


def JT_live_stepper_debounce_and_cap() -> None:
    """
        WatchStepper (shared with `jccs watch`): a change starts the debounce, a quiet poll makes the run due with
        every changed path; continuous changes run anyway after debounce + 2 s (plan 14 section 2.4).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.watch.loop import WatchStepper

    clock: FakeClock = FakeClock()
    root: Path = Path("/p")
    poller: FakePoller = FakePoller(root, ("a.c", "b.c"))
    stepper: WatchStepper = WatchStepper(poller, root, 0.2, clock.now)  # type: ignore[arg-type]
    stepper.start()
    Assertion.eq(stepper.step(), None, "no change")
    poller.touch("a.c")
    Assertion.eq(stepper.step(), None, "debounce starts")
    Assertion(stepper.debouncing and stepper.delay(0.5) == 0.2, "debounce delay")
    poller.touch("b.c")
    clock.advance(0.2)
    Assertion.eq(stepper.step(), None, "more changes keep debouncing")
    clock.advance(0.2)
    Assertion.eq(stepper.step(), ("a.c", "b.c"), "due with every path")
    Assertion(not stepper.debouncing and stepper.delay(0.5) == 0.5, "IDLE again")
    poller.touch("a.c")
    stepper.step()
    due: Any = None
    steps: int = 0
    for steps in range(1, 31):
        clock.advance(0.2)
        poller.touch("a.c")
        due = stepper.step()
        if due is not None:
            break
    Assertion.eq(due, ("a.c",), "cap: runs after debounce + 2 s of changes")
    Assertion(10 <= steps <= 12, f"cap reached after {steps * 0.2:.1f} s of changes, not about 2.2 s")


def JT_live_backoff() -> None:
    """
        Auto back-off (UIL-06): doubles after 3 slow polls, at most 10 s; halves after 10 fast polls, never below the
        field; off keeps the field value.

        Returns
        ----------
        None
            Nothing.
    """
    backoff: BackOff = BackOff(0.5)
    raised: list[bool] = [backoff.observe(0.2) for _ in range(3)]
    Assertion.eq(raised, [False, False, True], "raised on the third slow poll")
    Assertion.eq(backoff.effective, 1.0, "doubled")
    for _ in range(30):
        backoff.observe(9.0)
    Assertion.eq(backoff.effective, 10.0, "capped at 10 s")
    for _ in range(10):
        backoff.observe(0.0)
    Assertion.eq(backoff.effective, 5.0, "halved after 10 fast polls")
    for _ in range(200):
        backoff.observe(0.0)
    Assertion.eq(backoff.effective, 0.5, "never below the field")
    backoff.reset(enabled=False)
    for _ in range(10):
        backoff.observe(5.0)
    Assertion.eq(backoff.effective, 0.5, "off keeps the field value")


def JT_live_notify_channel() -> None:
    """
        NotifyChannel: rate limit of 2 s, failures counted and off after 3, the test notification bypasses the rate
        limit but not the counter; no backend gives the reason (ui/05 section 6, ui/10 E76, E77).

        Returns
        ----------
        None
            Nothing.
    """
    clock: FakeClock = FakeClock()
    notifier: RecordingNotifier = RecordingNotifier(clock.now)
    channel: NotifyChannel = NotifyChannel({}, selector=lambda env: ("notify-send", ""), factory=lambda name: notifier)
    Assertion(channel.send("t", "one", False).sent, "sent")
    Assertion(channel.send("t", "two", False).dropped, "rate limited")
    Assertion(channel.send("t", "test", False, test=True).sent, "test bypasses the rate limit")
    Assertion.eq([body for _, body, _ in notifier.sent], ["one", "test"], "notifications delivered")
    clock.advance(3)
    notifier.fail = "no server"
    results = []
    for _ in range(3):
        results.append(channel.send("t", "x", False))
        clock.advance(3)
    Assertion.eq([result.problem for result in results], ["no server"] * 3, "failures")
    Assertion(results[-1].turned_off and not channel.enabled, "off after 3 failures")
    Assertion(channel.send("t", "y", False).dropped, "off: nothing sent")
    none: NotifyChannel = NotifyChannel({}, selector=lambda env: (None, "no D-Bus session bus"))
    result = none.send("t", "x", False)
    Assertion(not result.sent and result.problem == "no D-Bus session bus", f"no backend: {result}")


def JT_live_hook_runner_real() -> None:
    """
        HookRunner: `/bin/sh -c` in the root with stdin /dev/null, output tagged and capped at 64 kB, Kill stops the
        process group, a start failure is reported (ui/05 section 7.2).

        Returns
        ----------
        None
            Nothing.
    """
    runner: HookRunner = HookRunner()
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        result: HookResult = runner.run("echo out; echo err >&2; pwd; read x || echo eof; exit 3", root, {"PATH": "/usr/bin:/bin"}, threading.Event())
        Assertion.eq(result.exit_code, 3, "exit code")
        Assertion(("stdout", "out") in result.output and ("stderr", "err") in result.output, f"tagged: {result.output}")
        Assertion(("stdout", str(root)) in result.output and ("stdout", "eof") in result.output, "cwd and stdin")
        big: HookResult = runner.run("yes 0123456789 | head -n 20000", root, {"PATH": "/usr/bin:/bin"}, threading.Event())
        Assertion(big.truncated and big.output[-1] == ("stderr", "[output truncated]"), "truncated")
        Assertion(sum(len(line) + 1 for _, line in big.output[:-1]) <= 64 * 1024, "64 kB")
        kill: threading.Event = threading.Event()
        timer: threading.Timer = threading.Timer(0.2, kill.set)
        timer.start()
        killed: HookResult = runner.run("sleep 30", root, {"PATH": "/usr/bin:/bin"}, kill)
        Assertion(killed.killed and killed.duration < 10, f"killed: {killed}")
        failed: HookResult = runner.run("true", root / "missing", {}, threading.Event())
        Assertion(failed.exit_code is None and failed.start_error, f"start failure: {failed}")


def JT_live_watch_command_line() -> None:
    """
        Equivalent `jccs watch` line (ui/05 section 2.3): shared flags and paths kept, `-r`, `--no-history` and the
        other check-only flags dropped, `-S` listed as not expressible.

        Returns
        ----------
        None
            Nothing.
    """
    argv, notes = LiveBackend.watch_command(("check", "-r", "/p", "-c", "/p/x.ini", "src", "-e", "build", "tests", "--fail-on", "major",
                                             "-S", "C-F4", "max_lines", "30", "--no-history", "--min-severity", "minor"),
                                            ["--interval", "1"])
    Assertion.eq(argv, ["watch", "-c", "/p/x.ini", "src", "-e", "build", "tests", "--fail-on", "major", "--min-severity", "minor", "--interval", "1"], "argv")
    Assertion.eq(notes, ["not expressible: -S (applied by the UI)"], "notes")


def JT_live_target_refusals() -> None:
    """
        Report targets: a watched path is refused, a hidden directory or another kind is accepted, an unknown format
        is refused (ui/05 section 8.3).

        Returns
        ----------
        None
            Nothing.
    """
    root: Path = Path("/p")
    spec: PollerSpec = PollerSpec(root)
    Assertion(LiveBackend.check_target("text:src/out.c", root, spec)[1] is not None, "watched path refused")
    Assertion.eq(LiveBackend.check_target("sarif:jccs.sarif", root, spec), ("jccs.sarif", None), "sarif accepted")
    Assertion.eq(LiveBackend.check_target("json:.JCCS/r.json", root, spec)[1], None, "hidden directory")
    Assertion(LiveBackend.check_target("report.unknown", root, spec)[1] is not None, "format refused")
    only: PollerSpec = PollerSpec(root, targets=(root / "src",))
    Assertion.eq(LiveBackend.check_target("text:lib/out.h", root, only)[1], None, "outside the watched paths")


# ---------------------------------------------------------------------------
# Live tab (pilot)
# ---------------------------------------------------------------------------


def JT_live_start_first_run_and_stop() -> None:
    """
        `w` starts (STARTING, then the first run, trigger `start`), the header shows `live`, runs never fix nor
        record; `w` stops with a separator row and the `stop` JSON line (ui/05 sections 2, 4.1, 8.1, 9).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)
        before: dict[str, str] = tree_snapshot(root / "src")

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: checks_idle(rig))
            live: Any = controller(rig)
            live.set_json(True)
            await pilot.press("w")
            starting: str = live.state.value
            header_on: str = app.query_one("#header").render().plain
            await tick(rig, pilot)
            await wait_for(pilot, lambda: bool(live.rows) and live.current is None)
            first: Any = runs(rig)[0]
            argv: tuple[str, ...] = next(job.argv for job in reversed(app.jobs.jobs) if job.kind is JobKind.CHECK)
            state: str = live.state.value
            screen: str = "\n".join(screen_text(app))
            await tick(rig, pilot)
            await pilot.press("w")
            rig.executor.release_kind(JobKind.LIVE)
            await pilot.pause()
            return {"starting": starting, "header": header_on, "first": first, "argv": argv, "state": state, "screen": screen,
                    "after": live.state.value, "live": app.session.live, "rows": list(live.rows),
                    "header_off": app.query_one("#header").render().plain}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["starting"], "STARTING", "STARTING first")
        Assertion("live" in result["header"], f"header: {result['header']}")
        Assertion.eq((result["first"].number, result["first"].trigger, result["first"].result), (1, "start", "FAILED"), "first run")
        Assertion(result["first"].new is None and result["first"].counted == 2, f"first run counts: {result['first']}")
        Assertion("--no-history" in result["argv"] and "--fix" not in result["argv"], f"argv: {result['argv']}")
        Assertion.eq(result["state"], "IDLE", "IDLE after the run")
        Assertion("IDLE  run #1" in result["screen"] and "jccs watch" in result["screen"], "Live tab drawn")
        Assertion.eq((result["after"], result["live"]), ("OFF", False), "stopped")
        Assertion(result["rows"][0].separator.startswith("session stopped at") and result["rows"][0].separator.endswith("1 run"), "separator")
        Assertion(not any("live" in part.split() for part in result["header_off"].split("│")), f"header part gone: {result['header_off']}")
        lines: list[dict[str, Any]] = [json.loads(line) for line in (root / ".JCCS" / "live.jsonl").read_text(encoding="utf-8").splitlines()]
        Assertion.eq([line["kind"] for line in lines], ["run", "stop"], f"JSON lines: {lines}")
        Assertion.eq(lines[0]["run"], 1, "run number")
        Assertion.eq(tree_snapshot(root / "src"), before, "live mode never writes the sources")
        Assertion(not (root / ".JCCS" / "history").exists(), "never recorded")


def JT_live_change_debounce_and_pending_run() -> None:
    """
        A change runs after the debounce (trigger `change`, new and fixed counts); changes during a run give one
        pending run, started when the run ends (ui/10 E78, plan 14 section 2.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root, hold_checks=True)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: checks_idle(rig))
            await pilot.press("w")
            await tick(rig, pilot)
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: bool(controller(rig).rows))
            live: Any = controller(rig)
            (root / "src" / "main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
            rig.poller.touch("src/main.c")
            await tick(rig, pilot, 1.0)
            debounce: str = live.state.value
            await tick(rig, pilot, 1.0)
            running: str = live.state.value
            await change(rig, pilot, "src/main.c")
            await change(rig, pilot, "src/other.c")
            pending: Any = live.pending
            state_text: str = live.state_text()
            checks_waiting: int = len(rig.executor.held_of(JobKind.CHECK))
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: len(runs(rig)) == 2)
            second_running: bool = live.current is not None
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: len(runs(rig)) == 3)
            return {"debounce": debounce, "running": running, "pending": pending, "text": state_text, "waiting": checks_waiting,
                    "second_running": second_running, "runs": runs(rig)}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["debounce"], "DEBOUNCE", "debounce state")
        Assertion.eq(result["running"], "RUNNING", "running state")
        Assertion.eq(result["pending"], (("src/main.c", "src/other.c"), Trigger.CHANGE), "one pending run with every path")
        Assertion("changes pending" in result["text"], f"state: {result['text']}")
        Assertion.eq(result["waiting"], 1, "a run never starts during another one")
        Assertion(result["second_running"], "the pending run starts when the run ends")
        second: Any = result["runs"][1]
        Assertion.eq((second.trigger, second.result, second.counted, second.fixed, second.new), ("change", "PASSED", 0, 3, 0), f"second run: {second}")
        Assertion.eq(second.changed, ("src/main.c",), "changed files")
        Assertion.eq(len(second.fixed_items), 3, "fixed findings described from the previous report")
        Assertion.eq(len(result["runs"]), 3, "exactly one pending run")


def JT_live_manual_runs_and_settings() -> None:
    """
        `r` while live runs now (trigger `manual`), queues one run while running and never more; a run settings event
        that changes analysis fields runs at once (trigger `settings`) (ui/05 section 5.1, UIL-13).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root, hold_checks=True)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: checks_idle(rig))
            await pilot.press("w")
            await tick(rig, pilot)
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: bool(controller(rig).rows))
            await pilot.press("r")
            await pilot.press("r")
            await pilot.press("r")
            held: int = len(rig.executor.held_of(JobKind.CHECK))
            pending: Any = controller(rig).pending
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: len(runs(rig)) == 2)
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: len(runs(rig)) == 3)
            from sources.ui.run_settings import current, store

            settings: Any = current(app.session)
            from dataclasses import replace

            store(app.session, replace(settings, fail_on="major"))
            app.broadcast("run-settings")
            await pilot.pause()
            rig.executor.release_kind(JobKind.CHECK)
            await wait_for(pilot, lambda: len(runs(rig)) == 4)
            return {"held": held, "pending": pending, "runs": runs(rig)}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["held"], 1, "one run at a time")
        Assertion.eq(result["pending"], ((), Trigger.MANUAL), "one queued manual run")
        Assertion.eq([row.trigger for row in result["runs"]], ["start", "manual", "manual", "settings"], "triggers")


def JT_live_pause_and_resume() -> None:
    """
        `p` pauses (no poll, header `live paused`), `p` resumes with one poll against the kept snapshot; a change made
        while paused runs with the trigger `resume`; maintenance jobs pause and resume by themselves (UIL-07).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await start_live(rig, pilot)
            live: Any = controller(rig)
            await pilot.press("p")
            await tick(rig, pilot)
            paused: str = live.state.value
            header: str = app.query_one("#header").render().plain
            calls: int = rig.poller.calls
            rig.poller.touch("src/main.c")
            await tick(rig, pilot, 5.0, 3)
            polled_while_paused: bool = rig.poller.calls != calls
            await pilot.press("p")
            await tick(rig, pilot)
            await tick(rig, pilot, 1.0)
            await wait_for(pilot, lambda: len(runs(rig)) == 2 and live.current is None)
            trigger: str = runs(rig)[-1].trigger
            from sources.ui.jobs import JobResult, JobSpec

            gate: threading.Event = threading.Event()
            job: Any = app.submit(JobSpec(JobKind.MAINTENANCE, "Clean", ("--clean",), lambda context: (gate.wait(5), JobResult())[1], cwd=root))
            await wait_for(pilot, lambda: live.state is LiveState.PAUSED)
            auto: str = live.state.value
            gate.set()
            await wait_for(pilot, lambda: job.finished)
            await wait_for(pilot, lambda: len(runs(rig)) == 3 and live.current is None)
            return {"paused": paused, "header": header, "polled": polled_while_paused, "trigger": trigger, "auto": auto,
                    "after": live.state.value, "last": runs(rig)[-1].trigger}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["paused"], "PAUSED", "paused")
        Assertion("live paused" in result["header"], f"header: {result['header']}")
        Assertion(not result["polled"], "no poll while paused")
        Assertion.eq(result["trigger"], "resume", "change seen at resume")
        Assertion.eq(result["auto"], "PAUSED", "maintenance pauses")
        Assertion.eq((result["after"], result["last"]), ("IDLE", "resume"), "maintenance resumes with a run")


def JT_live_error_run_and_recovery() -> None:
    """
        An invalid configuration during live mode is an error run: row `ERROR`, banner, one toast per streak, header
        `live error`, no hook, `error` JSON line; saving a valid file runs again and says so (ui/05 section 11,
        ui/10 E71, E72).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: checks_idle(rig))
            live: Any = controller(rig)
            live.set_json(True)
            live.hook_text = "make -s"
            live.hook_confirmed.add("make -s")
            live.hook_on = True
            await start_live(rig, pilot)
            config: Path = root / ".JCCS" / ".jccs.ini"
            config.write_text(CONFIG_INVALID, encoding="utf-8")
            await change(rig, pilot, ".JCCS/.jccs.ini")
            await wait_for(pilot, lambda: len(runs(rig)) == 2 and live.current is None)
            await tick(rig, pilot)
            error_row: Any = runs(rig)[-1]
            banner: str = str(app.query_one("#live-banner").render())
            header: str = app.query_one("#header").render().plain
            await change(rig, pilot, "src/main.c")
            await wait_for(pilot, lambda: len(runs(rig)) == 3 and live.current is None)
            await tick(rig, pilot)
            config.write_text("[jccs]\n", encoding="utf-8")
            await change(rig, pilot, ".JCCS/.jccs.ini")
            await wait_for(pilot, lambda: len(runs(rig)) == 4 and live.current is None)
            await tick(rig, pilot)
            return {"row": error_row, "banner": banner, "header": header, "notices": notices(rig), "rows": runs(rig),
                    "banner_after": live.banner(), "hooks": len(rig.hook.calls), "config_error": app.session.config_error}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        row: Any = result["row"]
        Assertion.eq((row.result, row.trigger, row.hook), ("ERROR", "config", "-"), f"error row: {row}")
        Assertion("mnor" in row.message, f"message: {row.message}")
        Assertion("Configuration invalid since" in result["banner"], f"banner: {result['banner']}")
        Assertion("live error" in result["header"], f"header: {result['header']}")
        failed: list[str] = [text for text in result["notices"] if text.startswith("Live run failed:")]
        Assertion.eq(len(failed), 1, f"one toast per streak: {result['notices']}")
        Assertion(any(text.startswith("Live runs work again: FAILED") for text in result["notices"]), f"recovery toast: {result['notices']}")
        Assertion.eq([row.result for row in result["rows"]], ["FAILED", "ERROR", "ERROR", "FAILED"], "results")
        Assertion.eq(result["banner_after"], None, "banner removed")
        Assertion.eq(result["hooks"], 2, "no hook after an error run")
        Assertion.eq(result["config_error"], None, "configuration valid again")
        kinds: list[str] = [json.loads(line)["kind"] for line in (root / ".JCCS" / "live.jsonl").read_text(encoding="utf-8").splitlines()]
        Assertion.eq(kinds, ["run", "error", "error", "run"], f"JSON lines: {kinds}")


def JT_live_notifications_like_watch() -> None:
    """
        Notifications follow `--notify-on change` as `jccs watch` (same texts): none on the first run, one per change of
        the counted set; failures give one toast per streak and turn notifications off after 3 (ui/05 section 6,
        ui/10 E77).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: checks_idle(rig))
            live: Any = controller(rig)
            live.set_notify(True)
            await wait_for(pilot, lambda: app.backend.live.notify.detected)
            await start_live(rig, pilot)
            source: Path = root / "src" / "main.c"
            for content in (CLEAN_SOURCE, CLEAN_SOURCE + "\n", DIRTY_SOURCE):
                source.write_text(content, encoding="utf-8")
                rig.clock.advance(5)
                count: int = len(runs(rig))
                await change(rig, pilot, "src/main.c")
                await wait_for(pilot, lambda: len(runs(rig)) == count + 1 and live.current is None)
                await tick(rig, pilot)
            sent: list[tuple[str, str, bool]] = list(rig.notifier.sent)
            flags: list[bool] = [row.notified for row in runs(rig)]
            rig.notifier.fail = "no server"
            for content in (CLEAN_SOURCE, DIRTY_SOURCE, CLEAN_SOURCE):
                source.write_text(content, encoding="utf-8")
                rig.clock.advance(5)
                count = len(runs(rig))
                await change(rig, pilot, "src/main.c")
                await wait_for(pilot, lambda: len(runs(rig)) == count + 1 and live.current is None)
                await tick(rig, pilot)
            return {"sent": sent, "flags": flags, "notices": notices(rig), "notify": live.notify, "backend": live.backend_line()}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq([body for _, body, _ in result["sent"]], ["Clean - PASSED", "2 new - 2 findings (FAILED)"], f"bodies: {result['sent']}")
        Assertion.eq(result["sent"][1][2], True, "PASSED to FAILED is critical")
        Assertion.eq(result["flags"], [False, True, False, True], "N flags")
        failed: list[str] = [text for text in result["notices"] if text.startswith("Notification failed:")]
        Assertion.eq(failed, ["Notification failed: no server"], "one toast per streak")
        Assertion("Desktop notifications turned off after 3 failures" in result["notices"], "turned off toast")
        Assertion(not result["notify"] and result["backend"].startswith("Turned off after 3 failures: no server"), f"toggle off: {result['backend']}")


def JT_live_notifications_unavailable_and_test() -> None:
    """
        Without a backend the toggle stays on and the line gives the reason (W13, E76); `Send test` sends the test text
        in a read job.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root, backend_name=None)
        other: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> str:
            await wait_for(pilot, lambda: checks_idle(rig))
            controller(rig).set_notify(True)
            await wait_for(pilot, lambda: app.backend.live.notify.detected)
            return controller(rig).backend_line()

        async def tested(app: Any, pilot: Any) -> list[Any]:
            await wait_for(pilot, lambda: checks_idle(other))
            controller(other).set_notify(True)
            await wait_for(pilot, lambda: app.backend.live.notify.detected)
            await pilot.press("t")
            await wait_for(pilot, lambda: bool(other.notifier.sent))
            job: Any = next(job for job in app.jobs.jobs if job.title == "Test notification")
            return [other.notifier.sent, job.kind, job.group.value]
        line: str = run_pilot(rig.app, scenario)
        Assertion.eq(line, "unavailable: neither notify-send nor gdbus found", "reason shown")
        sent, kind, group = run_pilot(other.app, tested)
        Assertion.eq(sent, [("JCCS: demo", "Test notification from jccs ui", False)], "test notification")
        Assertion.eq((kind, group), (JobKind.READ, "free"), "read job")


def JT_live_hook_confirmation_and_results() -> None:
    """
        Hook: an empty command cannot be checked, checking asks a confirmation (Enter cancels), the confirmed hook runs
        with JCCS_* variables in the root; a text change unchecks it; a non-zero exit gives one toast per streak; a start
        failure unchecks it with an error toast (ui/05 section 7, ui/10 E73, E74).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            from sources.ui.modals.dialogs import ConfirmModal

            await wait_for(pilot, lambda: checks_idle(rig))
            live: Any = controller(rig)
            live.set_hook_on(True)
            empty: str = live.field_errors.get("hook", "")
            live.set_hook_text("make -s test")
            live.set_hook_on(True)
            await pilot.pause()
            modal: bool = isinstance(app.screen, ConfirmModal)
            await pilot.press("enter")
            await pilot.pause()
            cancelled: bool = live.hook_on
            live.set_hook_on(True)
            await pilot.pause()
            app.screen.dismiss(True)
            await pilot.pause()
            confirmed: bool = live.hook_active()
            await start_live(rig, pilot)
            await tick(rig, pilot)
            first: Any = rig.hook.calls[0] if rig.hook.calls else None
            rig.hook.results = [HookResult(2, duration=0.1), HookResult(2, duration=0.1)]
            for _ in range(2):
                count: int = len(runs(rig))
                await change(rig, pilot, "src/main.c")
                await wait_for(pilot, lambda: len(runs(rig)) == count + 1 and live.current is None)
                await tick(rig, pilot)
            hook_column: list[str] = [row.hook for row in runs(rig)]
            live.set_hook_text("make -s test2")
            unchecked: bool = live.hook_on
            live.hook_confirmed.add("make -s test2")
            live.set_hook_on(True)
            rig.hook.results = [HookResult(None, start_error="No such file or directory")]
            count = len(runs(rig))
            await change(rig, pilot, "src/main.c")
            await wait_for(pilot, lambda: len(runs(rig)) == count + 1 and live.current is None)
            await tick(rig, pilot)
            return {"empty": empty, "modal": modal, "cancelled": cancelled, "confirmed": confirmed, "first": first,
                    "column": hook_column, "unchecked": unchecked, "notices": notices(rig), "after_start_error": live.hook_on}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion(result["empty"], "empty hook refused")
        Assertion(result["modal"] and not result["cancelled"], "confirmation, Enter cancels")
        Assertion(result["confirmed"], "confirmed")
        command, cwd, env_seen = result["first"]
        Assertion.eq((command, cwd), ("make -s test", root), "hook command and directory")
        Assertion.eq((env_seen["JCCS_EXIT"], env_seen["JCCS_COUNTED"], env_seen["JCCS_NEW"], env_seen["JCCS_FIXED"]), ("84", "2", "0", "0"), "variables")
        Assertion.eq(result["column"], ["0", "2", "2"], "Hook column")
        Assertion.eq([text for text in result["notices"] if text.startswith("Hook exited")], ["Hook exited with 2"], "one toast per streak")
        Assertion(not result["unchecked"], "a text change unchecks the box")
        Assertion("Hook could not start: No such file or directory" in result["notices"], "start failure toast")
        Assertion(not result["after_start_error"], "unchecked after a start failure")


def JT_live_hook_kill_and_stop_waits() -> None:
    """
        `Kill` sets the kill event of the running hook; stopping while the hook runs waits for it (`STOPPING`)
        (ui/05 sections 4.1, 7.2).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: checks_idle(rig))
            live: Any = controller(rig)
            live.hook_text = "sleep 100"
            live.hook_confirmed.add("sleep 100")
            live.hook_on = True
            await start_live(rig, pilot)
            engine: Any = live.engine
            engine.hook_running = True
            live.hook_started = rig.clock.now()
            live.kill_hook()
            killed: bool = engine.kill.is_set()
            rig.clock.advance(31)
            live.tick()
            await pilot.pause()
            await pilot.press("w")
            stopping: str = live.state.value
            engine.hook_running = False
            from sources.ui.backend.live import EffectsResult

            live.engine_effects(EffectsResult(1, hook=HookResult(-15, killed=True, duration=1.0)))
            await pilot.pause()
            rig.executor.release_kind(JobKind.LIVE)
            return {"killed": killed, "stopping": stopping, "after": live.state.value, "notices": notices(rig)}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion(result["killed"], "kill event set")
        Assertion.eq(result["stopping"], "STOPPING", "stop waits for the hook")
        Assertion.eq(result["after"], "OFF", "stopped after the hook")
        Assertion(any(text.startswith("The hook has run for 30 s") for text in result["notices"]), f"long hook toast: {result['notices']}")


def JT_live_report_exports() -> None:
    """
        Report targets are rewritten after each successful run, kept after an error run; a watched path is refused in
        the field; a failed write flags the row `E` with one toast (ui/05 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: checks_idle(rig))
            live: Any = controller(rig)
            refused: str | None = live.set_targets("text:src/out.c", True)
            accepted: str | None = live.set_targets("sarif:jccs.sarif json:missing/dir/r.json", True)
            (root / "missing").write_text("a file, not a directory", encoding="utf-8")
            await start_live(rig, pilot)
            await tick(rig, pilot)
            first: Any = runs(rig)[0]
            return {"refused": refused, "accepted": accepted, "row": first, "notices": notices(rig),
                    "command": live.command_text()}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion(result["refused"] is not None and "watched" in result["refused"], f"refused: {result['refused']}")
        Assertion.eq(result["accepted"], None, "accepted")
        Assertion((root / "jccs.sarif").is_file(), "report written")
        Assertion(result["row"].export_failed, "E flag")
        Assertion.eq(len([text for text in result["notices"] if text.startswith("Report not written: missing/dir/r.json")]), 1, f"toast: {result['notices']}")
        Assertion("--report sarif:jccs.sarif" in result["command"], f"command: {result['command']}")


def JT_live_toasts_and_live_new() -> None:
    """
        Toasts of live runs when the Live tab is not shown: new counted findings with their codes (click opens Findings
        with the `live new` filter), `PASSED`, `Now FAILED: N findings` (ui/05 section 12); `live.new` holds the rows new
        in the run (ui/05 section 10).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, "src/b.c": CLEAN_SOURCE})
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await start_live(rig, pilot)
            live: Any = controller(rig)
            await show_tab(app, pilot, "overview")
            await pilot.pause()
            (root / "src" / "main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
            rig.clock.advance(5)
            await change(rig, pilot, "src/main.c")
            await wait_for(pilot, lambda: len(runs(rig)) == 2 and live.current is None)
            new_set: Any = app.session.extra.get("live.new")
            (root / "src" / "b.c").write_text(DIRTY_SOURCE, encoding="utf-8")
            rig.clock.advance(5)
            await change(rig, pilot, "src/b.c")
            await wait_for(pilot, lambda: len(runs(rig)) == 3 and live.current is None)
            notice: Any = next(item for item in app.notifications.notices if item.text.startswith("2 new findings"))
            (root / "src" / "main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
            (root / "src" / "b.c").write_text(CLEAN_SOURCE, encoding="utf-8")
            rig.clock.advance(5)
            await change(rig, pilot, "src/main.c", "src/b.c")
            await wait_for(pilot, lambda: len(runs(rig)) == 4 and live.current is None)
            notice.action()
            await pilot.pause()
            return {"notices": notices(rig), "new": new_set, "tab": app.active_tab, "filter": app.session.extra.get("live.filter")}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion("Now FAILED: 2 findings" in result["notices"], f"notices: {result['notices']}")
        Assertion(any(text.startswith("2 new findings: ") for text in result["notices"]), f"new findings: {result['notices']}")
        Assertion("PASSED" in result["notices"], "back to PASSED")
        Assertion(isinstance(result["new"], frozenset) and len(result["new"]) == 3, f"live.new: {result['new']}")
        Assertion.eq((result["tab"], result["filter"]), ("findings", True), "toast click opens Findings with live new")


def JT_live_backoff_and_slow_poll_banner() -> None:
    """
        Slow polls raise the effective interval with one toast per increase (UIL-06) and a poll longer than the
        interval shows the E70 banner.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root, cost=0.6)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await start_live(rig, pilot)
            live: Any = controller(rig)
            await tick(rig, pilot, 5.0, 3)
            return {"effective": live.status.effective, "notices": notices(rig), "banner": live.banner(), "text": live.effective_text()}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["effective"], 1.0, "doubled once")
        Assertion("Live polling slowed to 1 s: one poll takes 600 ms" in result["notices"], f"toast: {result['notices']}")
        Assertion(result["banner"] is not None and result["banner"][0].startswith("Polling 1 files takes 0.6 s"), f"banner: {result['banner']}")
        Assertion(result["text"].startswith("effective 1 s (one poll takes 600 ms)"), result["text"])


def JT_live_continuous_change_banner() -> None:
    """
        A path that changes before 5 runs in a row gives the E68 banner; `Exclude for this session` removes it from
        the poller.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await start_live(rig, pilot)
            live: Any = controller(rig)
            for _ in range(5):
                count: int = len(runs(rig))
                await change(rig, pilot, "gen/out.c")
                await wait_for(pilot, lambda: len(runs(rig)) == count + 1 and live.current is None)
            banner: Any = live.banner()
            live.exclude_warning_path(False)
            return {"banner": banner, "after": live.banner(), "spec": live.spec()}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion(result["banner"] is not None and result["banner"][0].startswith("gen/out.c changed before each of the last 5 runs"), f"banner: {result['banner']}")
        Assertion.eq(result["after"], None, "banner removed")
        Assertion("gen/out.c" in result["spec"].exclude, "excluded for the session")


def JT_live_session_fields_and_save() -> None:
    """
        Interval and debounce refuse values out of range and keep the previous one (W1, W2); `Ctrl+W` previews then
        writes the differing values to `[watch]`; a JCCS 2.x file (version 1) is refused, so nothing is saved to it (ui/05
        section 4.4, ui/10 E139).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        config: Path = root / ".JCCS" / ".jccs.ini"
        config.write_text(CONFIG_V3, encoding="utf-8")
        old: Path = make_project(Path(directory) / "old")
        (old / ".JCCS" / ".jccs.ini").write_text("[jccs]\nversion = 1\n", encoding="utf-8")
        rig: Rig = make_rig(env, root)
        other: Rig = make_rig(env, old)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            from sources.ui.modals.tools import DiffPreviewModal

            await start_live(rig, pilot)
            live: Any = controller(rig)
            bad: str | None = live.set_interval("20")
            kept: float = live.interval
            bad_debounce: str | None = live.set_debounce("-1")
            live.set_interval("1.5")
            live.set_debounce("0.5")
            star: bool = live.differs("interval")
            line: str = live.command_text()
            await pilot.press("ctrl+w")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            app.screen.dismiss({0})
            await wait_for(pilot, lambda: "interval" in config.read_text(encoding="utf-8"))
            await wait_for(pilot, lambda: any(text.endswith("saved") for text in notices(rig)))
            return {"bad": bad, "kept": kept, "bad_debounce": bad_debounce, "star": star, "line": line}

        async def old_scenario(app: Any, pilot: Any) -> str:
            await start_live(other, pilot)
            controller(other).save_to_watch()
            await pilot.pause()
            return notices(other)[-1]
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["bad"], "0.1 to 10 seconds", "interval range")
        Assertion.eq(result["kept"], 0.5, "previous value kept")
        Assertion.eq(result["bad_debounce"], "0 to 5 seconds", "debounce range")
        Assertion(result["star"], "differs from [watch]")
        Assertion("--interval 1.5 --debounce 0.5" in result["line"], f"line: {result['line']}")
        text: str = config.read_text(encoding="utf-8")
        Assertion("[watch]" in text and "interval = 1.5" in text and "debounce = 0.5" in text, f"saved: {text}")
        Assertion.eq(run_pilot(other.app, old_scenario), "The configuration is invalid: fix it in Project > Configuration.", "version 1 refused")


def JT_live_write_run_and_git_wait() -> None:
    """
        The check after a write of the UI is the live run (trigger `write`) and its files are the new reference, so no
        second run follows (UIL-14); a due run waits while a git operation runs (ui/10 E79).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            from sources.constants import RELOAD_REPORT
            from sources.ui.jobs import JobResult, JobSpec

            await start_live(rig, pilot)
            live: Any = controller(rig)

            def write(context: Any) -> JobResult:
                (root / "src" / "main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
                rig.poller.touch("src/main.c")
                return JobResult()
            app.submit(JobSpec(JobKind.FIX, "Fix", ("check", "--fix"), write, cwd=root, reloads=frozenset({RELOAD_REPORT})))
            await wait_for(pilot, lambda: len(runs(rig)) == 2 and live.current is None)
            await tick(rig, pilot, 1.0, 3)
            after_write: int = len(runs(rig))
            (root / ".git").mkdir(exist_ok=True)
            (root / ".git" / "index.lock").write_text("", encoding="utf-8")
            await change(rig, pilot, "src/main.c")
            waiting: str = live.state_text()
            held: int = len(runs(rig))
            (root / ".git" / "index.lock").unlink()
            await tick(rig, pilot, 0.5)
            await wait_for(pilot, lambda: len(runs(rig)) == 3 and live.current is None)
            return {"trigger": runs(rig)[1].trigger, "after_write": after_write, "waiting": waiting, "held": held, "last": runs(rig)[-1].trigger}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion.eq(result["trigger"], "write", "the run after a write is the live run")
        Assertion.eq(result["after_write"], 2, "no second run for the files the write changed")
        Assertion("waiting for git" in result["waiting"] and result["held"] == 2, f"git wait: {result['waiting']}")
        Assertion.eq(result["last"], "change", "runs when git is done")


def JT_live_copies_and_menu() -> None:
    """
        `Y` copies the equivalent command, `y` the JSON line of the selected run (read job), `.` opens the run menu
        (ui/05 sections 9, 13).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            from sources.ui.modals.tools import ContextMenu

            await start_live(rig, pilot)
            app.query_one("#live-runs").focus()
            await pilot.pause()
            await pilot.press("Y")
            await pilot.press("y")
            await wait_for(pilot, lambda: any("JSON line of run #1" in text for text in notices(rig)))
            await pilot.press("full_stop")
            await pilot.pause()
            return {"notices": notices(rig), "menu": isinstance(app.screen, ContextMenu)}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion("Copied the jccs watch command" in result["notices"], f"notices: {result['notices']}")
        Assertion("Copied the JSON line of run #1" in result["notices"], "JSON line copied")
        Assertion(result["menu"], "run menu")


def JT_live_watch_option_waits_for_project() -> None:
    """
        `jccs ui --watch` without a project: the header says `live (waiting for a project)`; live mode starts when a
        project opens (ui/10 E15), and follows a project switch (UIL-17).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        second: Path = make_project(Path(directory) / "second")
        rig: Rig = make_rig(env, None, options=UiOptions(watch=True), start_tab=None)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await pilot.pause()
            header: str = app.query_one("#header").render().plain
            app.open_project(root)
            await pilot.pause()
            state: str = controller(rig).state.value
            app.open_project(second)
            await pilot.pause()
            return {"header": header, "state": state, "second": controller(rig).state.value, "live": app.session.live,
                    "separators": [row.separator for row in controller(rig).rows if row.separator]}
        result: dict[str, Any] = run_pilot(rig.app, scenario)
        Assertion("live (waiting for a project)" in result["header"], f"header: {result['header']}")
        Assertion.eq(result["state"], "STARTING", "started on open")
        Assertion.eq((result["second"], result["live"]), ("STARTING", True), "follows the project switch")
        Assertion.eq(len(result["separators"]), 1, "the first session ended")


def JT_live_parity_with_watch() -> None:
    """
        For the same sequence of changes, live runs give the same new and fixed counts and the same notifications as
        `jccs watch --notify` (ui/05 INVARIANT, shared bookkeeping).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.cli.parser import ArgumentParser
    from sources.constants import ROOT_COMMAND
    from sources.integrations.notify.notifier import Notifier
    from sources.subcommands.watch.handler import build_session

    states: tuple[str, ...] = (CLEAN_SOURCE, DIRTY_SOURCE, DIRTY_SOURCE + "\n", CLEAN_SOURCE)
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE})
        services = make_services(env, root)
        session, _, _ = build_session(ArgumentParser(ROOT_COMMAND).parse(["watch", "--notify", "-f", "json", "--min-severity", "info"]), services)
        sent: list[str] = []
        session.notifier = Notifier("notify-send", runner=lambda command, **kwargs: (sent.append(command[-1]), type("R", (), {"returncode": 0, "stderr": b""})())[1],
                                    clock=iter(range(0, 1000, 10)).__next__)
        watch_counts: list[tuple[int, int]] = []
        session.run()
        for content in states:
            (root / "src" / "main.c").write_text(content, encoding="utf-8")
            outcome: Any = session.run(("src/main.c",))
            watch_counts.append((outcome.new, outcome.fixed))
        session.stop()
        (root / "src" / "main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        rig: Rig = make_rig(env, root)

        async def scenario(app: Any, pilot: Any) -> list[tuple[int, int]]:
            await wait_for(pilot, lambda: checks_idle(rig))
            controller(rig).set_notify(True)
            await wait_for(pilot, lambda: app.backend.live.notify.detected)
            await start_live(rig, pilot)
            await tick(rig, pilot)
            for content in states:
                (root / "src" / "main.c").write_text(content, encoding="utf-8")
                rig.clock.advance(5)
                count: int = len(runs(rig))
                await change(rig, pilot, "src/main.c")
                await wait_for(pilot, lambda: len(runs(rig)) == count + 1 and controller(rig).current is None)
                await tick(rig, pilot)
            return [(row.new, row.fixed) for row in runs(rig)[1:]]
        live_counts: list[tuple[int, int]] = run_pilot(rig.app, scenario)
        Assertion.eq(live_counts, watch_counts, f"new and fixed: {live_counts} {watch_counts}")
        Assertion.eq([body for _, body, _ in rig.notifier.sent], sent, f"notifications: {rig.notifier.sent} {sent}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the live mode of jccs ui (ui/05, ui/11 Live).
JTT_JCCS_UI_Live: JarTest = JarTest()
JTT_JCCS_UI_Live.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Live.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Live))
