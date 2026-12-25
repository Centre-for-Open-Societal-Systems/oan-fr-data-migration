"""Bring farmer profile's (Gen1) record history into the Farmer registry. Runs after migrate.py.

Reads SOURCE_DSN (farmer profile) and AUDIT_DSN (farmer profile's audit database, where its
change log is: Odoo's log_db.db.* settings), read-only; writes TARGET_DSN.

  python history.py plan                  what there is, and what would be done; writes nothing
  python history.py apply                 archive Gen1's change log and update requests, then write the versions
  python history.py apply --only archive|requests|versions
  python history.py apply --households household-12 solo-40     the versions of these households only
  python history.py validate              every record, version and Gen1 change checked
  python history.py evidence FR-...       one farmer's history, in the registry and in Gen1

apply is safe to run again: what is in is not written twice. After a delta run of migrate.py,
run it again: the households that changed get the versions of their new changes.

Exit codes: 0 done and clean; 3 done, with households left out or checks failed (see the
report); 1 it could not run.
"""
import argparse
import collections
import csv
import importlib
import os
import sys
import traceback

from farmer_profile import db
from migrate import init_registry, master_data


def _connect(name, readonly=True):
    dsn = os.environ.get(name)
    if not dsn:
        raise SystemExit(f"{name} is not set")
    conn = db.connect(dsn)
    if readonly:
        conn.set_session(readonly=True)
    return conn


def _csv(path, header, data):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(data)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    pl = sub.add_parser("plan")
    a = sub.add_parser("apply")
    a.add_argument("--only", choices=["archive", "requests", "versions"])
    a.add_argument("--households", nargs="+", metavar="HOUSEHOLD")
    a.add_argument("--migrated-only", action="store_true",
                   help="archive only the changes and update requests of the records the migration has (a first, "
                        "partial load); a full apply later adds the rest")
    a.add_argument("--batch-size", type=int, default=200, help="households per read of farmer profile")
    v = sub.add_parser("validate")
    e = sub.add_parser("evidence")
    e.add_argument("farmer", help="the farmer's functional id (FR-...) or registry id")
    for p in (pl, a, v, e):  # every command takes them, so that one set of arguments fits all
        p.add_argument("--pack-only", action="store_true", help="check codes against the country pack, not Master Data")
        p.add_argument("--pack", default=os.environ.get("PACK_ROOT", "/pack/packs"))
        p.add_argument("--report", default=os.environ.get("REPORT_DIR", "/out"))
    parser.add_argument("--report", default=os.environ.get("REPORT_DIR", "/out"))
    args = parser.parse_args(argv)

    init_registry()
    from farmer_profile import history as H
    from farmer_profile import runlog, tracking
    run_dir, log = runlog.start(args.report, f"history-{args.command}", argv)
    engine = db.engine(os.environ["TARGET_DSN"], pool_pre_ping=True)
    try:
        tracking.ensure(engine)
        dst = _connect("TARGET_DSN", readonly=False)
        regs = H.registers(dst)
        dst.rollback()
        if args.command == "plan":
            return plan(H, dst, regs, run_dir, log)
        if args.command == "apply":
            with tracking.run_lock(os.environ["TARGET_DSN"]):
                return apply(H, args, engine, dst, regs, run_dir, log)
        if args.command == "validate":
            return validate(H, dst, regs, run_dir, log)
        lines = H.evidence(dst, regs, args.farmer)
        (run_dir / f"evidence-{args.farmer}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
        return 0
    except (H.SetupError, tracking.Busy) as exc:
        log.error("%s", exc)
        return 1
    except Exception:
        log.error("history.py %s failed:\n%s", args.command, traceback.format_exc())
        return 1


def plan(H, dst, regs, run_dir, log):
    src = _connect("SOURCE_DSN")
    todo, progress, skipped = H.planned_units(dst, src)
    farmers = sorted({f for u in todo for f in u.farmers})
    states = H.rows(src, "SELECT coalesce(state, 'draft') AS state, count(*) AS n FROM res_partner "
                         "WHERE id = ANY(%s) GROUP BY 1 ORDER BY 1", (farmers,))
    log.info("households in the registry as farmer profile has them: %d; left out: %d", len(todo), len(skipped))
    for s in states:
        log.info("  farmers %s: %d (%s)", s["state"], s["n"], "versions from their first approval"
                 if s["state"] in H.APPROVED else "one version, the record as migrated, unless approved before")
    for m, reg in regs.items():
        log.info("  %-16s %s: tab %s, section %s, subject %s", m, reg.history, reg.tab_id, reg.section_id,
                 reg.subject_register)
    if os.environ.get("AUDIT_DSN"):
        audit = _connect("AUDIT_DSN")
        H.require_audit(audit)
        for r in H.rows(audit, "SELECT model_model, method, count(*) AS n, min(create_date) AS since "
                               "FROM g2p_change_log GROUP BY 1, 2 ORDER BY 1, 2"):
            log.info("  Gen1 changes %-24s %-8s %d since %s", r["model_model"], r["method"], r["n"], r["since"])
        log.info("  Gen1 field lines: %d", H.one(audit, "SELECT count(*) FROM g2p_change_log_line"))
    else:
        log.warning("AUDIT_DSN is not set: farmer profile's change log is not counted")
    archived = H.one(dst, "SELECT count(*) FROM migration.gen1_change_log")
    log.info("already archived: %d changes; versions written: %d", archived,
             H.one(dst, "SELECT count(*) FROM migration.history_version"))
    _csv(run_dir / "left-out.csv", ["household", "why"], sorted(skipped.items()))
    log.info("households left out, and why: %s", run_dir / "left-out.csv")
    return 0


def apply(H, args, engine, dst, regs, run_dir, log):
    run_id = run_dir.name
    parts = [args.only] if args.only else ["archive", "requests", "versions"]
    src = _connect("SOURCE_DSN")
    if "archive" in parts:
        audit = _connect("AUDIT_DSN")
        H.archive_log(dst, audit, src, run_id, 5000, log, migrated_only=args.migrated_only)
    if "requests" in parts:
        H.archive_requests(dst, src, run_id, 5000, log, migrated_only=args.migrated_only)
    if "versions" not in parts:
        return 0
    if not H.one(dst, "SELECT count(*) FROM migration.gen1_change_log"):
        log.warning("farmer profile's change log is not archived (apply --only archive): every approved farmer gets "
                    "one version, the record as it is")
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.transform import Transformer
    master = master_data(args, engine, log)
    transformer = Transformer(PackCodes(args.pack), Geo(args.pack, master.nodes), master)
    models = importlib.import_module("openg2p_registry_extensions.register_domain.models")
    result = H.apply_versions(dst, src, models, transformer, regs, run_id, log, args.batch_size,
                              set(args.households or ()) or None)
    counts, skipped = result["counts"], result["skipped"]
    log.info("versions written: %d baseline, %d change, %d version1 in %d households; %d households left out",
             counts["baseline"], counts["change"], counts["version1"], counts["households"], len(skipped))
    _csv(run_dir / "left-out.csv", ["household", "why"], sorted(skipped.items()))
    if skipped:
        log.warning("households left out, and why: %s (gen1_changed: run migrate.py --all first; has_gen2_history: "
                    "edited in the registry, its history is the registry's)", run_dir / "left-out.csv")
    log.info("next: python history.py validate")
    return 3 if skipped else 0


def validate(H, dst, regs, run_dir, log):
    audit = _connect("AUDIT_DSN") if os.environ.get("AUDIT_DSN") else None
    src = _connect("SOURCE_DSN") if os.environ.get("SOURCE_DSN") else None
    problems, counts = H.check(dst, regs, audit, src)
    for k, v in counts.items():
        log.info("  %s: %s", k, v)
    _csv(run_dir / "problems.csv", ["part", "what", "id", "problem"], problems)
    if problems:
        by = collections.Counter((p[0], p[1], p[3] if p[0] == "version" or p[3] == "not_accounted_for" else p[3])
                                 for p in problems)
        for (part, what, problem), n in sorted(by.items()):
            log.warning("  %s %s %s: %d", part, what, problem, n)
        log.error("validation FAILED: %d problems (%s)", len(problems), run_dir / "problems.csv")
        return 3
    log.info("validation passed: every record has its history, the newest version is the record, and every Gen1 "
             "change is archived and accounted for")
    return 0


if __name__ == "__main__":
    sys.exit(main())
