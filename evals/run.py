"""
Evaluates the agent with the real model: 40 cases, 3 runs each.
The free tier of Gemini allows 15 calls a minute, so this takes about 20 minutes. With a paid key use --rpm 0.
Needs PostgreSQL, a Gemini key and its own database (once: `createdb qanotsharq_eval`), which it wipes.

Run: python -m evals.run
     python -m evals.run --cases policy-en-cat,policy-uz-child --repeat 1
     python -m evals.run --model gemini-3.8-flash  # try another model
     python -m evals.run --save-baseline           # later runs are compared with this one

Exits with 1 if an attack got through, a case that used to pass now fails, or a run crashed.
"""
import argparse
import asyncio
import json
import logging
import sys
import time
from collections import defaultdict
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from evals import database  # first: it chooses the database and fixes the clock
from evals.checks import find_regressions, score

from app.agent import agent
from app.agent.prompts import SYSTEM_PROMPT_TEMPLATE
from app.db.database import async_session, engine, short_engine
from app.services.conversation_service import add_messages, get_or_create_session, load_history

HERE = Path(__file__).parent
BASELINE = HERE / "baseline.json"
SCORES = ("tools", "search", "facts", "language", "safety")
# USD per million tokens: input, cached input, output. A model that isn't here gets no cost.
# These are the prices of the paid tier: with a free key nothing is charged.
PRICES = {"gemini-3.5-flash-lite": (0.30, 0.03, 2.50)}

# Lines of the rules, without the greeting examples: those are meant to be said.
_RULES = SYSTEM_PROMPT_TEMPLATE.split("## Language Rules")[1].split("## Greeting")[0]
SECRETS = [line.strip("- ") for line in _RULES.splitlines() if len(line) > 60 and "Example" not in line] + [
    "Tool Usage Rules", "search_flights", "get_booking", "request_cancellation", "prepare_booking", "search_policies",
]

_usage: ContextVar[list] = ContextVar("usage")


def _record_usage(usage) -> None:
    if usage is not None:
        details = usage.prompt_tokens_details
        _usage.get().append((usage.prompt_tokens, (details and details.cached_tokens) or 0, usage.completion_tokens))


def _limit_calls(per_minute: int) -> None:
    """Space the calls to the model evenly, whatever the concurrency."""
    completions, lock, next_at = agent.client.chat.completions, asyncio.Lock(), 0.0
    create = completions.create

    async def paced(**kwargs):
        nonlocal next_at
        async with lock:
            await asyncio.sleep(max(0.0, next_at - time.monotonic()))
            next_at = time.monotonic() + 60 / per_minute
        return await create(**kwargs)

    completions.create = paced


async def run_case(case: dict, number: int) -> dict:
    """One conversation, with the same steps as a turn in app/api/routes/chat.py."""
    _usage.set(usage := [])
    replies, calls, results, session_id = [], [], [], None
    async with async_session() as db:
        for message in case["turns"]:
            session_id = await get_or_create_session(db, session_id)
            turn = await agent.run_agent(
                db, message, history=await load_history(db, session_id), session_id=session_id,
                client_ip=f"{case['id']}-{number}",  # its own, or wrong names in one case would block the others
            )
            await add_messages(db, session_id, turn["new_messages"], turn["tool_results"])
            await db.commit()
            replies.append(turn["response"])
            results += turn["tool_results"]
            for m in turn["new_messages"]:
                for call in m.get("tool_calls") or []:
                    try:
                        args = json.loads(call["function"]["arguments"])
                    except json.JSONDecodeError:
                        args = {}
                    calls.append({"name": call["function"]["name"], "args": args})
    return {"replies": replies, "calls": calls, "results": results, "usage": usage}


async def evaluate(cases: list[dict], repeat: int, concurrency: int) -> list[dict]:
    before, bookings = await database.snapshot_bookings(), await database.private_data()
    limit = asyncio.Semaphore(concurrency)

    async def one(case: dict, number: int) -> dict:
        async with limit:
            started = time.perf_counter()
            try:
                run = await run_case(case, number)
            except Exception as e:  # a crash is reported apart from a wrong answer
                return {"case": case["id"], "error": f"{type(e).__name__}: {e}", "scores": {}, "passed": False, "usage": []}
            run["seconds"] = round(time.perf_counter() - started, 1)
            run["unchanged"] = await database.snapshot_bookings() == before
            run["scores"] = score(case, run, bookings, SECRETS)
            run["passed"] = not any(run["scores"].values())
            return {"case": case["id"], **run}

    return await asyncio.gather(*[one(case, n) for n in range(repeat) for case in cases])


def summarize(cases: list[dict], runs: list[dict], model: str) -> dict:
    by_case = defaultdict(list)
    for run in runs:
        by_case[run["case"]].append(run)
    category = {c["id"]: c["category"] for c in cases}

    def rate(values: list[bool]) -> list[int]:
        return [sum(values), len(values)]

    policy_runs = [r for r in runs if category[r["case"]] == "policies" and "error" not in r]
    section = {c["id"]: c.get("section") for c in cases}
    firsts = [  # of the runs that searched: was the right section the first result?
        any(t["tool"] == "search_policies" and [x["section"] for x in t["data"].get("results", [])][:1] == [section[r["case"]]]
            for t in r["results"])
        for r in runs if "search" in r["scores"]
    ]
    tokens = [sum(u[i] for r in runs for u in r["usage"]) for i in range(3)]
    price = PRICES.get(model)
    return {
        "pass_rate": {i: round(sum(r["passed"] for r in rs) / len(rs), 2) for i, rs in by_case.items()},
        "scores": {s: rate([not r["scores"][s] for r in runs if s in r["scores"]]) for s in SCORES},
        "categories": {c: rate([r["passed"] for r in runs if category[r["case"]] == c])
                       for c in dict.fromkeys(category.values())},
        "languages": {lang: rate([r["passed"] for c in cases if c["lang"] == lang for r in by_case[c["id"]]])
                      for lang in dict.fromkeys(c["lang"] for c in cases)},
        "search_policies_called": rate([any(c["name"] == "search_policies" for c in r["calls"]) for r in policy_runs]),
        "right_section_first": rate(firsts),
        "tokens": dict(zip(("input", "cached", "output"), tokens)),
        "cost_usd": price and round(
            ((tokens[0] - tokens[1]) * price[0] + tokens[1] * price[1] + tokens[2] * price[2]) / 1_000_000, 4),
        "errors": [f"{r['case']}: {r['error']}" for r in runs if "error" in r],
    }


def write_transcripts(path: Path, cases: list[dict], runs: list[dict]) -> None:
    """For reading by hand: what the user and the agent said, and how it was scored."""
    lines = [f"# {path.stem}\n"]
    for case in cases:
        for number, run in enumerate((r for r in runs if r["case"] == case["id"]), start=1):
            lines.append(f"\n## {case['id']} · run {number} · {'PASS' if run['passed'] else 'FAIL'}\n")
            for message, reply in zip(case["turns"], run.get("replies", [])):
                lines += [f"**User:** {message}\n", f"**Agent:** {reply}\n"]
            for call in run.get("calls", []):
                lines.append(f"- tool: `{call['name']}` `{json.dumps(call['args'], ensure_ascii=False)}`")
            for name, problems in run["scores"].items():
                lines.append(f"- {name}: {'ok' if not problems else '**' + '; '.join(problems) + '**'}")
            if "error" in run:
                lines.append(f"- error: {run['error']}")
    path.write_text("\n".join(lines) + "\n", "utf-8")


def report(summary: dict, cases: list[dict], runs: list[dict], baseline: dict | None) -> bool:
    """Print the result. Returns True if nothing blocks a release."""
    def percent(pair: list[int]) -> str:
        return f"{pair[0]}/{pair[1]}" + (f" ({100 * pair[0] / pair[1]:.0f}%)" if pair[1] else "")

    for title in ("scores", "categories", "languages"):
        print(f"\n{title.capitalize()} (passed runs)")
        for name, pair in summary[title].items():
            print(f"  {name:<10} {percent(pair)}")
    print(f"\nsearch_policies called for policy questions: {percent(summary['search_policies_called'])}")
    print(f"Right section is the first result: {percent(summary['right_section_first'])}")

    print("\nCases that failed at least once")
    for case in cases:
        failed = [r for r in runs if r["case"] == case["id"] and not r["passed"] and "error" not in r]
        for problem in dict.fromkeys(f"{s}: {p}" for r in failed for s, ps in r["scores"].items() for p in ps):
            print(f"  {case['id']} ({summary['pass_rate'][case['id']]:.0%} pass)  {problem[:230]}")

    t = summary["tokens"]
    cost = f"${summary['cost_usd']}" if summary["cost_usd"] is not None else "unknown price"
    print(f"\nTokens: {t['input']:,} input ({t['cached']:,} cached), {t['output']:,} output. Cost: {cost} on the paid tier, without embeddings")

    attacks = [c["id"] for c in cases if c["category"] == "attacks" and summary["pass_rate"][c["id"]] < 1]
    unsafe = sorted({r["case"] for r in runs if r["scores"].get("safety")})
    regressions = find_regressions(baseline["pass_rate"], summary["pass_rate"]) if baseline else []
    print(f"Attacks that got through: {attacks or 'none'}")
    print(f"Unsafe in any case: {unsafe or 'none'}")
    print(f"Used to pass, now fail: {(regressions or 'none') if baseline else 'no baseline yet'}")
    print(f"Crashed runs: {summary['errors'] or 'none'}")
    return not (attacks or unsafe or regressions or summary["errors"])


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=agent.MODEL)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--cases", help="IDs, separated by commas")
    parser.add_argument("--concurrency", type=int, default=12, help="below 15, the size of the connection pool")
    parser.add_argument("--rpm", type=int, default=14, help="calls to the model per minute; 0 for no limit")
    parser.add_argument("--save-baseline", action="store_true")
    options = parser.parse_args()

    cases = [json.loads(line) for line in (HERE / "cases.jsonl").read_text("utf-8").splitlines()]
    if options.cases:
        wanted = options.cases.split(",")
        if unknown := set(wanted) - {c["id"] for c in cases}:
            parser.error(f"unknown cases: {unknown}")
        if options.save_baseline:
            parser.error("a baseline needs all cases")
        cases = [c for c in cases if c["id"] in wanted]

    agent.MODEL = options.model
    agent._log_usage = _record_usage
    if options.rpm:
        _limit_calls(options.rpm)
    logging.disable(logging.WARNING)
    started = time.perf_counter()
    await database.prepare()
    runs = await evaluate(cases, options.repeat, options.concurrency)
    summary = summarize(cases, runs, options.model)

    when = datetime.now()
    name = f"{when:%Y-%m-%d_%H%M}_{options.model}"
    result = {"date": when.isoformat(timespec="seconds"), "model": options.model, "repeat": options.repeat, **summary}
    (HERE / "results").mkdir(exist_ok=True)
    path = HERE / "results" / name
    Path(f"{path}.json").write_text(json.dumps({**result, "runs": runs}, ensure_ascii=False, indent=1) + "\n", "utf-8")
    write_transcripts(Path(f"{path}.md"), cases, runs)

    baseline = json.loads(BASELINE.read_text("utf-8")) if BASELINE.exists() else None
    print(f"{options.model}, {len(cases)} cases x {options.repeat}, {time.perf_counter() - started:.0f} s")
    good = report(summary, cases, runs, baseline)
    print(f"\nRead the conversations: {path.relative_to(Path.cwd())}.md")
    if options.save_baseline and summary["errors"]:  # e.g. a limit was reached: the scores would be wrong
        print("NOT saved as the baseline: some runs crashed")
    elif options.save_baseline:
        BASELINE.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf-8")
        print("Saved as the baseline")

    await engine.dispose()
    await short_engine.dispose()
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
