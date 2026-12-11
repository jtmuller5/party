"""Traces: everything a competition did, kept for later analysis (2026-12-07).

In the round's folder, next to what the runner always wrote (agent.log, submission.md,
diff.patch, harness.log, evidence/, judge.json), each competitor and judge also gets:

    prompt.md        the exact prompt it was given
    run.json         how it ran: kind, model, the model the server reported, lean, context,
                     max_output, timeout, argv (prompt left out), the env that matters,
                     start and end, how it ended (finished, error, bailed, timed out), resumes
    agent.raw.log    codex / antigravity only: the CLI's own output, before translation

Each judged entry's commit is tagged `compete/<slug>/<label>/r<N>` (nothing is pushed).

Then each judged round is ARCHIVED outside the repo, where no cleanup of the project reaches:

    $PARTY_DATA/competitions/<project>/<slug>/       (PARTY_DATA defaults to
        manifest.jsonl                                $XDG_DATA_HOME/party, else
        rounds/<n>/<label>/agent.log.zst ...          ~/.local/share/party)
        rounds/<n>/<label>/evidence/*.png
        rounds/<n>/judge-<name>/judge.log.zst ...
        rounds/<n>/_competition/  competition.yaml, brief, rubric, events, board, credits,
                                  leaderboard and feedback as they were then

Logs and text are compressed (zstd when the `zstd` command exists, else gzip); evidence
images are copied as they are; selfcheck/ is left out. `manifest.jsonl` has one row per
competitor per round: project, slug, round, label, kind, model, score, dq, rank, tokens,
minutes, sha, tag, prompt (null when it was not saved) and the archived files. Archiving is
idempotent: a file already archived and not changed since is left alone.
"""
import gzip
import json
import os
import pathlib
import re
import shutil
import subprocess
import time

COMPRESS = ("agent.log", "agent.raw.log", "prompt.md", "run.json", "submission.md", "notes.md", "peeks.json", "diff.patch", "harness.log",
            "judge.json", "judge.log")
SNAPSHOT = ("competition.yaml", "brief.md", "rubric.md", "events.jsonl", "board.jsonl", "credits.jsonl",
            "leaderboard.json", "feedback.jsonl")
IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
ENV_KEYS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL", "CLAUDE_CODE_MAX_CONTEXT_TOKENS", "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
            "COMPETE_GATEWAY", "GRADLE_OPTS")
CONFIG = re.compile(r"model (\S+) → (\S+) from round (\d+)")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- In the round's folder ---------------------------------------------------------------------

def run_record(kind, model, argv, env, prompt, timeout, who=None):
    """The start of a run.json: what was asked, before it runs."""
    who = who or {}
    return {"kind": kind, "model": model, "served_model": None, "lean": bool(who.get("lean")),
            "context": who.get("context"), "max_output": who.get("max_output"), "timeout_s": timeout,
            "argv": ["<prompt.md>" if a == prompt else a for a in argv],
            "env": {k: env[k] for k in ENV_KEYS if env.get(k)}, "started": now(), "ended": None,
            "outcome": None, "resumes": 0, "session": None}


def served_model(log):
    """The model the run's first init line names (what the server actually served)."""
    try:
        with open(log, errors="replace") as f:
            for line in f:
                if '"subtype": "init"' in line or '"subtype":"init"' in line:
                    return json.loads(line).get("model")
    except (OSError, ValueError):
        pass
    return None


def finish_record(rec, out_dir, log, outcome, resumes=0, session=None):
    rec.update(ended=now(), outcome=outcome, resumes=resumes, session=session, served_model=served_model(log))
    (pathlib.Path(out_dir) / "run.json").write_text(json.dumps(rec, indent=1))


def tag_round(project, slug, label, rnd, sha):
    """Tag the commit judged in a round: compete/<slug>/<label>/r<N> (moved if it exists)."""
    if not sha:
        return None
    tag = f"compete/{slug}/{label.lower()}/r{rnd}"
    ok = subprocess.run(["git", "-C", str(project), "tag", "-f", tag, sha], capture_output=True).returncode == 0
    return tag if ok else None


# --- The archive -------------------------------------------------------------------------------

def data_dir():
    if os.environ.get("PARTY_DATA"):
        return pathlib.Path(os.environ["PARTY_DATA"]).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or str(pathlib.Path.home() / ".local/share")
    return pathlib.Path(base) / "party"


def archive_dir(project, slug):
    return data_dir() / "competitions" / pathlib.Path(project).name / slug


def _fresh(src, dst):
    try:
        return dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime
    except OSError:
        return False


def _compress(src, dst_base):
    """src compressed into dst_base + .zst (or .gz); the archived path."""
    zstd = shutil.which("zstd")
    dst = pathlib.Path(str(dst_base) + (".zst" if zstd else ".gz"))
    if _fresh(src, dst):
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    if zstd:
        subprocess.run([zstd, "-q", "-f", "-6", "-o", str(tmp), str(src)], check=True)
    else:
        with open(src, "rb") as i, gzip.open(tmp, "wb", compresslevel=6) as o:
            shutil.copyfileobj(i, o)
    os.replace(tmp, dst)
    return dst


def _copy(src, dst):
    if not _fresh(src, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return dst


def _lines(path):
    out = []
    try:
        with open(path, errors="replace") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    out.append(o)
    except OSError:
        pass
    return out


def _tokens(log):
    p = c = 0
    seen = False
    for o in _lines(log):
        if o.get("type") == "result":
            seen = True
            u = o.get("usage") if isinstance(o.get("usage"), dict) else {}
            p += sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            c += int(u.get("output_tokens") or 0)
    return {"prompt_tokens": p, "completion_tokens": c} if seen else None


def _iso(ts):
    try:
        return time.mktime(time.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
    except (ValueError, TypeError):
        return None


def _model_at(spec, events, label, rnd):
    who = next((r for r in spec.get("roster") or [] if isinstance(r, dict) and r.get("label") == label), {})
    kind, model = who.get("kind") or "claude", who.get("model") or ""
    changes = sorted(((int(m.group(3)), m.group(1)) for e in events if e.get("kind") == "config" and e.get("who") == label
                      for m in [CONFIG.search(str(e.get("text") or ""))] if m), reverse=True)
    for from_round, before in changes:
        if rnd < from_round and before != "?":
            for prefix, k in (("claude:", "claude"), ("codex:", "codex"), ("gemini:", "antigravity"), ("agy:", "antigravity")):
                if before.startswith(prefix):
                    kind, model = k, before[len(prefix):]
                    break
            else:
                kind, model = "gateway", before
    return kind, model


def archive(c, spec, board, rounds=None):
    """Archive the judged rounds (all, or `rounds`), tag their entries' commits if untagged,
    and rewrite manifest.jsonl. Returns the archive folder."""
    root = archive_dir(c.project, c.slug)
    events = _lines(c.dir / "events.jsonl")
    history = board.get("history") or []
    judged = sorted({r for r in (_int(h.get("round")) for h in history) if r > 0})
    todo = [r for r in judged if rounds is None or r in rounds]
    manifest_path = root / "manifest.jsonl"
    rows = {(m.get("round"), m.get("label")): m for m in _lines(manifest_path)}
    for rnd in todo:
        src = c.dir / "rounds" / str(rnd)
        dst = root / "rounds" / str(rnd)
        files_by_label = {}
        if src.is_dir():
            for sub in sorted(src.iterdir()):
                if not sub.is_dir() or sub.name.startswith("."):
                    continue
                kept = []
                for f in sorted(sub.iterdir()):
                    if f.is_file() and f.name in COMPRESS:
                        kept.append(_compress(f, dst / sub.name / f.name))
                ev = sub / "evidence"
                if ev.is_dir():
                    for f in sorted(ev.rglob("*")):
                        if f.is_file():
                            rel = f.relative_to(ev)
                            kept.append(_copy(f, dst / sub.name / "evidence" / rel) if f.suffix.lower() in IMAGES
                                        else _compress(f, dst / sub.name / "evidence" / rel))
                files_by_label[sub.name] = [str(p.relative_to(root)) for p in kept]
        for name in SNAPSHOT:
            if (c.dir / name).is_file() and not (dst / "_competition" / name).exists():
                _copy(c.dir / name, dst / "_competition" / name)
        entries = [h for h in history if _int(h.get("round")) == rnd]
        for h in entries:
            label = str(h.get("label"))
            kind, model = (h.get("kind") or _model_at(spec, events, label, rnd)[0], h["model"]) if h.get("model") \
                else _model_at(spec, events, label, rnd)
            score = 0.0 if h.get("dq") else float(h.get("score") or 0)
            judge = next((x for x in _lines_one(src / label / "judge.json")), {})
            sha = judge.get("sha") or next((str(e.get("text", "")).split(" ")[0] for e in events if e.get("kind") == "submitted"
                                            and e.get("who") == label and _int(e.get("round")) == rnd), None)
            tag = tag_round(c.project, c.slug, label, rnd, sha) if sha else None
            start = next((_iso(e.get("ts")) for e in events if e.get("kind") == "start" and e.get("who") == label
                          and _int(e.get("round")) == rnd), None)
            done = next((_iso(e.get("ts")) for e in events if e.get("kind") == "submitted" and e.get("who") == label
                         and _int(e.get("round")) == rnd), None)
            if spec.get("rolling") and h.get("ts"):
                # rolling: rounds are per competitor, so rank against each other competitor's
                # latest entry judged by the same moment
                latest = {}
                for o in history:
                    if o.get("label") != label and o.get("ts") and str(o["ts"]) <= str(h["ts"]):
                        latest[o.get("label")] = o
                peers = list(latest.values())
            else:
                peers = [o for o in entries if o is not h]
            others = [0.0 if o.get("dq") else float(o.get("score") or 0) for o in peers]
            files = files_by_label.get(label, [])
            rows[(rnd, label)] = {
                "project": pathlib.Path(c.project).name, "slug": c.slug, "round": rnd, "label": label,
                "kind": kind, "model": model, "score": score, "dq": bool(h.get("dq")),
                "judge": "human" if (h.get("judge") or judge.get("judge")) == "human" else "llm",
                "rank": 1 + sum(1 for o in others if o > score), "entries": len(others) + 1,
                "tokens": _tokens(src / label / "agent.log"),
                "minutes": round((done - start) / 60, 1) if start and done and done > start else None,
                "sha": sha, "tag": tag,
                "prompt": next((f for f in files if "/prompt.md" in f), None),
                "files": files,
            }
    root.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_name("manifest.jsonl.tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for _, r in sorted(rows.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))))
    os.replace(tmp, manifest_path)
    return root


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _lines_one(path):
    try:
        o = json.loads(pathlib.Path(path).read_text())
        return [o] if isinstance(o, dict) else []
    except (OSError, ValueError):
        return []
