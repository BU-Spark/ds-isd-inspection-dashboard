"""Command line entry point:  python -m isd_pipeline.cli <command> [options]

Commands
  init           write a deployment file by answering a few questions
  doctor         check a deployment end to end (sign-in, mailbox, Drive, sheet, alerts)
  run            run the daily pipeline for one report date (default: today, America/New_York)
  backfill       run every weekday in a date range, oldest first
  reclassify     re-run late logic + exports on stored data (after a rule/config change)
  check-gmail    dry run: list the matching emails for a date (no download; Gmail or Outlook)
  check-drive    create / verify the Drive folder tree and print folder ids
  status         show the latest manifest and KPIs
  powerbi-project  (re)generate the Power BI project (both reports) in powerbi/
  powerbi-check  print the numbers Power BI should show, to check the report against
  import-history import the City's history sheets (dry run unless --apply)
  red-font-report  red font vs the late rule, for the presentation (local files, counts only)
  schedule       print cron (macOS/Linux) and Windows Task Scheduler examples

Common options: --deployment NAME (deployments/NAME.yaml; default ISD_DEPLOYMENT), --mock / --live,
--lenient (holiday years), -v (verbose)
Exit codes: 0 SUCCESS, 2 PARTIAL_SUCCESS, 1 FAILURE or setup error.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from isd_pipeline.errors import PipelineError
from isd_pipeline.late_logic.calendar import HolidayYearMissingError
from isd_pipeline.settings import PROJECT_ROOT, Settings, load_settings

EXIT = {"SUCCESS": 0, "PARTIAL_SUCCESS": 2, "FAILURE": 1}


def _settings(args) -> Settings:
    mode = "live" if getattr(args, "live", False) else ("mock" if getattr(args, "mock", False) else None)
    s = load_settings(deployment=getattr(args, "deployment", None), mode=mode)
    if getattr(args, "lenient", False):
        s = s.with_overrides(strict_holidays=False)
    return s


def _date(text: str | None, settings: Settings) -> date:
    return date.fromisoformat(text) if text else datetime.now(ZoneInfo(settings.timezone)).date()


def _alert_setup_error(s: Settings, exc: Exception, what: str) -> None:
    from isd_pipeline.alerts import send, setup_error_alert
    send(s, setup_error_alert(s, exc, what))


def cmd_run(args) -> int:
    from isd_pipeline.alerts import notify_run
    from isd_pipeline.factory import make_email_source, make_storage
    from isd_pipeline.pipeline import run_daily_pipeline, validate_live_settings
    s = _settings(args)
    try:
        if not s.is_mock:
            validate_live_settings(s)   # cheap config checks before any sign-in
        storage, source = make_storage(s), make_email_source(s)
        res = run_daily_pipeline(_date(args.date, s), settings=s, storage=storage, email_source=source,
                                 trigger=args.trigger)
    except (PipelineError, HolidayYearMissingError) as exc:
        _alert_setup_error(s, exc, "run")
        raise
    print(res.summary_text())
    notify_run(s, res, storage)
    return EXIT[res.status]


def cmd_backfill(args) -> int:
    from isd_pipeline.factory import make_email_source, make_storage
    from isd_pipeline.pipeline import run_daily_pipeline
    from isd_pipeline.alerts import notify_run
    s = _settings(args)
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    try:
        if not s.is_mock:
            from isd_pipeline.pipeline import validate_live_settings
            validate_live_settings(s)
        storage, source = make_storage(s), make_email_source(s)
    except (PipelineError, HolidayYearMissingError) as exc:
        _alert_setup_error(s, exc, "backfill")
        raise
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5 or args.include_weekends]
    worst, unpublished = 0, False
    for d in days:
        # The Sheet is rewritten once, after the last day, instead of every day (much faster).
        publish = args.publish_every_day or d == days[-1]
        res = run_daily_pipeline(d, settings=s, storage=storage, email_source=source, trigger="backfill",
                                 publish=publish)
        print(res.summary_text().splitlines()[0])
        notify_run(s, res, storage)
        worst = max(worst, EXIT[res.status] if res.status != "FAILURE" else 3)
        unpublished = (unpublished or res.publish_skipped) and not (res.published_to or res.publish_error)
    if unpublished and s.sheets_enabled:
        # The last day had nothing new to save, so nothing was published with it: publish what was saved.
        from isd_pipeline.pipeline import reclassify
        out = reclassify(settings=s, storage=storage)
        print(f"Power BI sheet updated: {out['published_to']}" if out.get("published_to")
              else f"Power BI sheet NOT updated: {out.get('publish_error', '')}")
    elif s.sheets_enabled and days and (res.published_to or res.publish_error):
        print(f"Power BI sheet updated: {res.published_to}" if res.published_to
              else f"Power BI sheet NOT updated: {res.publish_error}")
    return {0: 0, 2: 2, 3: 1}[worst]


def cmd_check_gmail(args) -> int:
    from isd_pipeline.factory import make_email_source
    from isd_pipeline.ingestion.email_base import EmailQuery, find_daily_reports
    s = _settings(args)
    d = _date(args.date, s)
    src = make_email_source(s)
    rules = s.email_rules
    q = EmailQuery(subject="<subject>", after=d - timedelta(days=rules.search_padding_days),
                   before=d + timedelta(days=rules.search_padding_days), sender_address=rules.sender_address,
                   label=rules.label, has_attachment=rules.has_attachment)
    shown = q.to_gmail_query() if s.mailbox_provider == "gmail" or s.is_mock else \
        f"received {q.after}..{q.before}, has attachments; subject and sender checked exactly"
    print(f"[{s.mode.upper()}] {src.describe()}\nSearch per division: {shown}\n")
    fr = find_daily_reports(src, rules, d, tz=s.timezone, download=False, retry_attempts=s.retry_attempts,
                            retry_base_delay=s.retry_base_delay)
    for div, f in fr.divisions.items():
        if f.attachment:
            a = f.attachment
            print(f"  ✔ {div:<13} email {a.email_id}  {a.received_at.astimezone(ZoneInfo(s.timezone)):%Y-%m-%d %H:%M}  "
                  f"{a.sender}\n      subject: {a.subject}\n      attachment: {a.filename} ({a.size:,} bytes)")
        else:
            print(f"  ✘ {div:<13} {f.status}: {f.message}")
        for ign in f.ignored:
            print(f"      ignored {ign['email_id']}: {ign['reason']} ({ign['detail']})")
    for w in fr.warnings:
        print(f"  warning: {w}")
    print("\nNothing was downloaded.")
    return 0 if not fr.missing else 2


def cmd_check_drive(args) -> int:
    from isd_pipeline.factory import make_storage
    s = _settings(args)
    st = make_storage(s)
    folders = st.ensure_folders()
    print(f"[{s.mode.upper()}] {st.describe()}")
    for path, fid in folders.items():
        print(f"  {'  ' * path.count('/')}📁 {path.split('/')[-1]:<24} id={fid}  ({len(st.list_files(path))} files)")
    print("Folder tree OK.")
    return 0


def cmd_reclassify(args) -> int:
    from isd_pipeline.pipeline import reclassify
    s = _settings(args)
    out = reclassify(settings=s, strict_holidays=False if getattr(args, "lenient", False) else None)
    print(f"[{s.mode.upper()}] reclassified as batch {out['batch_id']}: on-time {out['on_time_pct']}% "
          f"({out['numerator']}/{out['denominator']} judged). No email was read.")
    if out.get("published_to"):
        print(f"Power BI sheet updated: {out['published_to']}")
    if out.get("publish_error"):
        print(f"Power BI sheet NOT updated (the data was saved): {out['publish_error']}")
        return 2
    return 0


def cmd_init(args) -> int:
    from isd_pipeline.setup_wizard import build_config, next_steps, write_deployment
    name = args.deployment or "test"
    print(f"Creating deployments/{name}.yaml. Press Enter to accept the value in brackets.\n")
    cfg = build_config()
    path = write_deployment(name, cfg, force=args.force)
    print(f"\n✔ Wrote {path}\nNext:\n{next_steps(name, cfg)}")
    return 0


def cmd_doctor(args) -> int:
    from isd_pipeline.doctor import render, run_checks
    s = _settings(args)
    print(f"Checking deployment '{s.deployment}' ({s.mode.upper()})\n")
    checks = run_checks(s, send_test_alert=args.send_test_alert)
    print(render(checks))
    return 1 if any(c.status == "FAIL" for c in checks) else 0


def cmd_powerbi_project(args) -> int:
    from isd_pipeline.powerbi_project import NAME, OUT_DIR, PRESENTATION_NAME, write
    from pathlib import Path
    out = Path(args.out) if args.out else OUT_DIR
    paths = write(out)
    print(f"✔ Wrote {len(paths)} files to {out}\n"
          f"  ISD dashboard:  {out / (NAME + '.pbip')}\n"
          f"  Presentation:   {out / (PRESENTATION_NAME + '.pbip')}\n"
          "Open one in Power BI Desktop (Windows), then Transform data > Edit parameters > SheetUrl. "
          "See docs/POWERBI_SETUP.md.")
    return 0


def cmd_powerbi_check(args) -> int:
    from isd_pipeline.factory import make_storage
    from isd_pipeline.ingestion.manifest import load_kpi_bundle, read_manifest
    s = _settings(args)
    st = make_storage(s)
    man = read_manifest(st)
    if not man:
        print("No successful run yet (no manifest).")
        return 1
    k = load_kpi_bundle(st)
    o = k["on_time_summary"].iloc[0]
    print(f"Numbers Power BI should show for batch {man['batch_id']} (report {man['report_date']}).\n"
          "Compare them with the cards in the report; they come from the same data.\n")
    print(f"  On-time %             {o['on_time_pct']}   ({o['numerator']} on time / {o['denominator']} judged)")
    print(f"  Open-overdue backlog  {o['open_overdue_backlog']}")
    print(f"  Font mismatches       {o['font_mismatches']}")
    print(f"  Requests total        {o['total_requests']}\n")
    print("  By division:")
    for _, r in k["on_time_by_division"].iterrows():
        print(f"    {r['division']:<13} {r['on_time_pct']}%  ({r['numerator']}/{r['denominator']}), "
              f"open overdue {r['open_overdue']}")
    return 0


def cmd_import_history(args) -> int:
    from isd_pipeline.factory import make_storage
    from isd_pipeline.history import import_history
    from pathlib import Path
    s = _settings(args)
    storage = make_storage(s)
    res = import_history([Path(p).expanduser() for p in args.files], s, storage, apply=args.apply,
                         division=args.division, report_dir=Path(args.report_dir) if args.report_dir else None,
                         strict_holidays=False if args.lenient else None, on_progress=print)
    print(f"[{s.mode.upper()}] " + res.text())
    if not args.apply:
        print("\nDry run: nothing was stored. Check the report, then re-run with --apply.")
    return 0


def cmd_red_font_report(args) -> int:
    from isd_pipeline.factory import make_storage
    from isd_pipeline.ingestion.manifest import load_latest_dataset, read_manifest
    from isd_pipeline.red_font_report import write
    from pathlib import Path
    s = _settings(args)
    st = make_storage(s)
    man = read_manifest(st)
    if not man:
        print("No successful run yet (no manifest).")
        return 1
    out, k = write(load_latest_dataset(st, "requests_classified"), man["batch_id"],
                   Path(args.report_dir) if args.report_dir else None)
    print(f"Red font vs the late rule ({k['judged_requests']:,} judged requests, as of {k['as_of']}):\n"
          f"  agree {k['agree']:,} ({k['agree_pct']}%), corrected by the rule {k['corrected']:,} ({k['corrected_pct']}%):"
          f" {k['red_but_on_time']:,} shown red but on time, {k['not_red_but_late']:,} late but never red\n"
          f"Report: {out}")
    return 0


def cmd_status(args) -> int:
    from isd_pipeline.factory import make_storage
    from isd_pipeline.ingestion.manifest import load_kpi_bundle, read_manifest
    s = _settings(args)
    st = make_storage(s)
    man = read_manifest(st)
    if not man:
        print("No successful run yet (no manifest).")
        return 1
    print(f"[{s.mode.upper()}] latest batch {man['batch_id']} · report {man['report_date']} · updated {man['updated_at']}")
    for name, e in man["datasets"].items():
        print(f"  {name:<20} {e['name']}  id={e['file_id']}  rows={e.get('rows', '')}")
    k = load_kpi_bundle(st)["on_time_summary"].iloc[0]
    print(f"  on-time {k['on_time_pct']}% ({k['numerator']}/{k['denominator']}), backlog {k['open_overdue_backlog']}, "
          f"red-font mismatches {k['font_mismatches']}, duplicates collapsed {k['duplicates_collapsed']}, "
          f"review queue {k['review_queue']}")
    return 0


def cmd_schedule(args) -> int:
    s = _settings(args)
    hh, mm = s.run_time.split(":")
    dep = f" --deployment {s.deployment}" if s.deployment != "default" else ""
    py = PROJECT_ROOT / ".venv" / "bin" / "python"
    pyw = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    print(f"""Scheduled run time: {s.run_time} {s.timezone} (settings.yaml -> schedule.run_time)

macOS / Linux (crontab -e). cron uses the machine's local time - set the machine to Eastern time, or
add CRON_TZ=America/New_York on Linux:
  CRON_TZ=America/New_York
  {int(mm)} {int(hh)} * * 1-5 cd "{PROJECT_ROOT}" && "{py}" -m isd_pipeline.cli run --live --trigger scheduled{dep} >> "{PROJECT_ROOT}/pipeline_cron.log" 2>&1

Windows Task Scheduler (PowerShell, run once):
  $a = New-ScheduledTaskAction -Execute "{pyw}" -Argument "-m isd_pipeline.cli run --live --trigger scheduled{dep}" -WorkingDirectory "{PROJECT_ROOT}"
  $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At {s.run_time}
  $o = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName "ISD Permit Pipeline" -Action $a -Trigger $t -Settings $o
(The settings line lets it run on battery, and runs a missed 7:45 as soon as the computer is on again.
It runs while you are signed in to Windows. Check it: Task Scheduler > Task Scheduler Library > ISD Permit Pipeline.)

macOS: cron can't read a project in Desktop, Documents or Downloads until you allow it: System Settings >
Privacy & Security > Full Disk Access > + > Cmd+Shift+G > /usr/sbin/cron. cron skips runs missed while asleep.

Each run searches the whole report day, so a late delivery is picked up by a later run
(e.g. re-run at noon: python -m isd_pipeline.cli run --date YYYY-MM-DD). The machine must be on.""")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m isd_pipeline.cli", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp, lenient=False):
        sp.add_argument("--deployment", help="deployments/<NAME>.yaml to use (default: ISD_DEPLOYMENT env var)")
        g = sp.add_mutually_exclusive_group()
        g.add_argument("--mock", action="store_true", help="force mock adapters")
        g.add_argument("--live", action="store_true", help="force live Gmail + Drive")
        if lenient:
            sp.add_argument("--lenient", action="store_true", help="flag rows in years without holidays instead of failing")

    sp = sub.add_parser("run", help="run the pipeline for one report date")
    sp.add_argument("--date", help="YYYY-MM-DD (default: today in America/New_York)")
    sp.add_argument("--trigger", default="manual", choices=["manual", "scheduled", "backfill"])
    common(sp, lenient=True)
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("backfill", help="run every weekday in a range")
    sp.add_argument("--start", required=True)
    sp.add_argument("--end", required=True)
    sp.add_argument("--include-weekends", action="store_true")
    sp.add_argument("--publish-every-day", action="store_true",
                    help="update the Power BI sheet after every day (slower); default: once, after the last day")
    common(sp, lenient=True)
    sp.set_defaults(func=cmd_backfill)

    sp = sub.add_parser("check-gmail", help="list matching emails for a date (no download)")
    sp.add_argument("--date")
    common(sp)
    sp.set_defaults(func=cmd_check_gmail)

    sp = sub.add_parser("check-drive", help="create/verify the Drive folder tree")
    common(sp)
    sp.set_defaults(func=cmd_check_drive)

    sp = sub.add_parser("reclassify", help="re-run late logic + exports on stored data (after a rule/config change)")
    common(sp, lenient=True)
    sp.set_defaults(func=cmd_reclassify)

    sp = sub.add_parser("status", help="show the latest manifest and KPIs")
    common(sp)
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("schedule", help="print cron / Task Scheduler examples")
    common(sp)
    sp.set_defaults(func=cmd_schedule)

    sp = sub.add_parser("init", help="write a deployment file by answering questions")
    sp.add_argument("--deployment", help="name of the deployment file to write (default: test)")
    sp.add_argument("--force", action="store_true", help="overwrite an existing deployment file")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("doctor", help="check a deployment end to end")
    sp.add_argument("--send-test-alert", action="store_true", help="also post a test message to the alert channel")
    common(sp)
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("powerbi-project", help="(re)generate the Power BI project in powerbi/")
    sp.add_argument("--out", help="output folder (default: powerbi/)")
    sp.set_defaults(func=cmd_powerbi_project)

    sp = sub.add_parser("powerbi-check", help="print the numbers Power BI should show")
    common(sp)
    sp.set_defaults(func=cmd_powerbi_check)

    sp = sub.add_parser("import-history", help="import the City's history sheets (dry run unless --apply)")
    sp.add_argument("files", nargs="+", help="per-department history workbooks (.xlsx)")
    sp.add_argument("--apply", action="store_true", help="store the history and re-run the late logic and exports")
    sp.add_argument("--division", help="the division, when it isn't in the file name (single file only)")
    sp.add_argument("--report-dir", help="where to write the import report (default: local_reports/)")
    common(sp, lenient=True)
    sp.set_defaults(func=cmd_import_history)

    sp = sub.add_parser("red-font-report", help="red font vs the late rule, for the presentation (local, counts only)")
    sp.add_argument("--report-dir", help="where to write the report (default: local_reports/)")
    common(sp)
    sp.set_defaults(func=cmd_red_font_report)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Windows: output written to a file uses the local code page, which has no ✔/✘.
        # Replace what can't be printed instead of crashing the run.
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        return args.func(args)
    except (PipelineError, HolidayYearMissingError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
