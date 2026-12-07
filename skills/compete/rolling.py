"""Rolling rounds: each competitor at its own pace (`rolling: true` in competition.yaml).

In a synchronous competition a round lasts as long as its slowest entry: fast models finish
and wait. Rolling, each competitor runs its own loop, build → harness → judged → next build,
up to `max_rounds` judged entries of its own, within the same time limit per build. Its
round N still lives in rounds/<N>/<label>/, so files, traces and Party's pages are the same;
the round numbers are per competitor, not global.

JUDGING: as soon as an entry's harness is done it waits to be judged; the judge takes every
waiting entry (up to 3 a call) and never waits for the others. Judges stay blind, and also
see each other competitor's latest judged entry with its score, as a reference for
calibration that is not re-scored. Judge folders are rounds/batches/<n>/judge-<name>/, with
batch.json naming the entries.

LEADERBOARD: `entries` holds each competitor's latest judged entry (with its own `round`);
`history` rows carry the competitor's own round and the time (`ts`) it was judged.

THE BOARD, BEST BALL AND FEEDBACK work per build: a build sees the posts moderated before it
starts (moderation happens at each judging), best ball starts it from the leader's latest
entry, and feedback reaches its next build or judging.

THE END: when every active competitor has `max_rounds` judged entries, or an entry reaches
the target with no DQ. Then no new build starts; builds already running finish and are
judged (their work is not wasted), and the competition is done. STOP works the same way.

RESTART: a competitor carries on at its judged count + 1; an entry built before the restart
(its harness.log is there) goes straight to judging. A competitor benched mid-run stops
after its build in progress; one added or brought back mid-run starts when the judge next
looks at the roster (every few seconds).
"""
import json
import subprocess
import threading
import time

BATCH_MAX = 3
LOOK_EVERY = 5.0   # seconds between the judge's looks at the queue and the roster


def judged_rounds(board, label):
    return max([int(h.get("round") or 0) for h in board.get("history", []) if h.get("label") == label] or [0])


def best_ball_for(cm, c, s, label, rnd, applied):
    """Best ball for one competitor's next build: from `start_from` (by hand, once for each
    other competitor) or, with best_ball on, the leader's latest entry. Its own head is
    tagged first. Returns the record (as compete.best_ball does), or None."""
    out = c.dir / "rounds" / str(rnd) / label
    mark = out / "best_ball.json"
    if mark.exists():
        return json.loads(mark.read_text())
    if (out / "agent.log").exists():
        return None  # its build began before a restart: never reset it
    board = c.board()
    entries = board.get("entries", [])
    source, manual = s.get("start_from"), True
    if not source:
        manual = False
        if s.get("best_ball"):
            top = next((e for e in sorted(entries, key=lambda e: -e.get("score", 0)) if not e.get("dq")), None)
            source = top["label"] if top else None
    if not source or source == label:
        return None
    br = c.branch(source)
    if subprocess.run(["git", "-C", c.project, "rev-parse", "--verify", br], capture_output=True).returncode:
        return None
    sha = cm.git(c.project, "rev-parse", br)
    wt = c.ensure_worktree(label, s.get("base", "main"))
    if cm.git(wt, "status", "--porcelain"):
        cm.git(wt, "add", "-A")
        cm.git(wt, "commit", "-qm", f"compete {c.slug} {label}: kept before round {rnd} started from {source}")
    tag = cm.own_tag(c, label, rnd)
    if subprocess.run(["git", "-C", wt, "rev-parse", "--verify", f"refs/tags/{tag}"], capture_output=True).returncode:
        cm.git(wt, "tag", tag, "HEAD")
    cm.git(wt, "reset", "-q", "--hard", sha)
    entry = next((e for e in entries if e["label"] == source), {})
    rec = {"round": rnd, "source": source, "manual": manual, "sha": sha, "score": entry.get("score"),
           "summary": entry.get("summary", ""), "tags": {label: tag}}
    out.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps(rec, indent=1))
    if manual:
        applied.add(label)
        others = {w["label"] for w in s["roster"] if not w.get("benched")} - {source}
        if others <= applied:
            c.unset("start_from")
            applied.clear()
    score = f" ({entry['score']:.1f})" if isinstance(entry.get("score"), (int, float)) else ""
    c.event(rnd, "best_ball", source, f"{label} starts round {rnd} from {source}'s entry{score}")
    return rec


def run(cm, c):
    """Run a rolling competition to its end. `cm` is the compete module."""
    lock = threading.Lock()
    cond = threading.Condition(lock)
    queue = []                     # (entry, Event) waiting to be judged
    stop_new = threading.Event()   # the target was reached: no new builds
    workers = {}                   # label -> Thread
    applied = set()                # who has had this start_from applied

    def worker(label, i):
        while not stop_new.is_set() and not c.stopped():
            s = c.spec()
            who = next((w for w in s["roster"] if w["label"] == label), None)
            if not who or who.get("benched"):
                return
            with lock:
                done = judged_rounds(c.board(), label)
            if done >= int(s["max_rounds"]):
                return
            rnd = done + 1
            with lock:
                if rnd > int(c.spec().get("round") or 0):
                    c.save(round=rnd)
            try:
                bb = best_ball_for(cm, c, s, label, rnd, applied)
                entry = cm.build_entry(c, s, rnd, i, who, bb, int(s.get("timeout_min", 60)) * 60)
            except Exception as e:  # noqa: BLE001 -- one competitor's failure is not everyone's
                c.event(rnd, "error", label, f"its build failed: {e!r}; trying again in a minute")
                time.sleep(60)
                continue
            entry["round"] = rnd
            judged = threading.Event()
            with cond:
                queue.append((entry, judged))
                cond.notify_all()
            judged.wait()

    def start_workers():
        s = c.spec()
        for i, w in enumerate(s["roster"]):
            label = w["label"]
            alive = workers.get(label)
            if w.get("benched") or (alive and alive.is_alive()):
                continue
            if stop_new.is_set() or c.stopped():
                continue
            if judged_rounds(c.board(), label) >= int(s["max_rounds"]):
                continue
            t = threading.Thread(target=worker, args=(label, i), name=f"compete-{label}", daemon=True)
            workers[label] = t
            t.start()

    batch_no = 0
    batches = c.dir / "rounds" / "batches"
    if batches.is_dir():
        batch_no = max([int(p.name) for p in batches.iterdir() if p.name.isdigit()] or [0])
    start_workers()
    while True:
        with cond:
            if not queue:
                cond.wait(LOOK_EVERY)
            batch = queue[:BATCH_MAX]
            del queue[:len(batch)]
        if not batch:
            start_workers()   # someone added or brought back
            if not any(t.is_alive() for t in workers.values()):
                break
            continue
        s = c.spec()
        entries = [e for e, _ in batch]
        board = c.board()
        latest = {e["label"]: e for e in board.get("entries", [])}
        reference = [{"label": lab, "dir": str(c.dir / "rounds" / str(e.get("round") or 0) / lab),
                      "score": e.get("score", 0), "dq": e.get("dq")}
                     for lab, e in latest.items() if lab not in {x["label"] for x in entries}]
        batch_no += 1
        jroot = batches / str(batch_no)
        jroot.mkdir(parents=True, exist_ok=True)
        (jroot / "batch.json").write_text(json.dumps({"entries": [{"label": e["label"], "round": e["round"]} for e in entries],
                                                       "started": cm.now(), "done": False}))
        rnd = max(e["round"] for e in entries)
        blind = sorted(entries, key=lambda e: hash((c.slug, e["round"], e["label"])) % 997)
        what = "scoring " + ", ".join(f"{e['label']} round {e['round']}" for e in entries)
        try:
            verdicts = cm.run_judges(c, s, rnd, blind, jroot, reference=reference, what=what)
        except RuntimeError as e:
            c.event(rnd, "error", "compete", f"{e}: those entries wait for the next judging")
            with cond:
                queue[:0] = batch
            time.sleep(60)
            continue
        with lock:
            board = c.board()
            rows = cm.score_entries(c, s, entries, verdicts, rnd, board)
            for r, e in zip(rows, entries):   # score_entries keeps the entries' order
                r["round"] = e["round"]
            latest = {e["label"]: e for e in board.get("entries", [])}
            for r in rows:
                latest[r["label"]] = r
            stamp = cm.now()
            hist = board.get("history", []) + [{"round": r["round"], "label": r["label"], "score": r["score"], "dq": r["dq"],
                                                "model": r["model"], "kind": r["kind"], "ts": stamp} for r in rows]
            c.write_board({"rolling": True, "round": max(int(h["round"]) for h in hist), "updated": stamp,
                           "target": s["target"], "entries": sorted(latest.values(), key=lambda r: -r["score"]),
                           "history": hist})
        for r in rows:
            c.event(r["round"], "scored", r["label"], f"{r['score']:.2f}" + (" DQ" if r["dq"] else ""))
        meta = json.loads((jroot / "batch.json").read_text())
        meta.update(done=True, ended=cm.now())
        (jroot / "batch.json").write_text(json.dumps(meta))
        try:
            cm.traces.archive(c, c.spec(), c.board(), rounds=sorted({r["round"] for r in rows}))
        except Exception as e:  # noqa: BLE001
            c.event(rnd, "error", "compete", f"archiving failed: {e!r}")
        best = max(rows, key=lambda r: r["score"])
        if not best["dq"] and best["score"] >= float(s["target"]) and not stop_new.is_set():
            stop_new.set()
            c.event(best["round"], "winner", best["label"], f"{best['score']:.2f} ≥ {s['target']}: builds in progress finish and are judged")
        for _, ev in batch:
            ev.set()
    board = c.board()
    top = next((e for e in board.get("entries", []) if not e.get("dq")), None)
    if c.stopped() and not stop_new.is_set():
        c.save(status="stopped")
        c.event(int(c.spec().get("round") or 0), "stopped", "compete", "stopped by request")
        return
    c.save(status="done", winner=top["label"] if top else None)
    if not stop_new.is_set():
        c.event(int(board.get("round") or 0), "finished", "compete",
                f"every competitor has its rounds; best {top['label']} {top['score']:.2f}" if top else "every competitor has its rounds")
