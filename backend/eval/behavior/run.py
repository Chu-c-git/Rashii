"""行為檢查的執行器：重複執行、彙整、存檔（本機 JSON／CSV 是結果的唯一來源）。

規則：沒有 LLM 的案例跑 1 次；S-*（Spatial）與 E-*（End to End）各跑 3 次。
一項檢查「通過」＝它的每一次執行都通過；任何一次失敗就是 fail；其餘有 not_verified 就是 not_verified。
"""

# ruff: noqa: E501  檢查的 quote 是表格原文、detail 是證據字串，刻意不折行

import csv
import json
import time
from dataclasses import asdict
from pathlib import Path

from eval.arms import QuotaStop
from eval.behavior.core import FAIL, NOT_VERIFIED, PASS, Checker
from eval.behavior.e2e import E2E_CASES
from eval.behavior.single import CASES
from eval.dataset import EvalListing, cache_dir, load_listings

RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"
LIVE_CANDIDATES = ["R22477821", "R22491062", "R22430195", "R22405127", "R22467512"]
NEIHU_CANDIDATES = ["R22408110", "R22477821"]


class Ctx:
    """案例共用的資料：30 筆刊登、仍在線上的 591 物件、座標快取。"""

    def __init__(self):
        self.listings = {item.source_id: item for item in load_listings()}
        self._live: list[str] | None = None
        self._cache_loc: dict = {}

    def listing(self, sid: str) -> EvalListing:
        return self.listings[sid]

    def maybe_listing(self, sid: str) -> EvalListing | None:
        return self.listings.get(sid)

    def _is_live(self, sid: str) -> bool:
        from app.tools.listing_extractor import _new_client, fetch_591_html

        client = _new_client()
        try:
            return len(fetch_591_html(client, sid.removeprefix("R"))) > 5000
        except Exception:
            return False
        finally:
            client.close()

    def live_ids(self) -> list[str]:
        if self._live is None:
            self._live = [s for s in LIVE_CANDIDATES if self._is_live(s)]
        return self._live

    def neihu_id(self) -> str:
        for sid in NEIHU_CANDIDATES:
            if self._is_live(sid):
                return sid
        return NEIHU_CANDIDATES[-1]

    def location(self, item: EvalListing):
        from eval.arms import Cache, get_location

        return get_location(item, Cache())


def _run_dir() -> Path:
    path = cache_dir() / "behavior"
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_case_once(case_id: str, ctx: Ctx, run_no: int, use_cache: bool = True) -> dict:
    path = _run_dir() / f"{case_id}_run{run_no}.json"
    if use_cache and path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    ck = Checker(case_id)
    extra: dict = {}
    started = time.perf_counter()
    try:
        if case_id in CASES:
            CASES[case_id][1](ck, ctx)
        else:
            E2E_CASES[case_id][0](ck, ctx, extra)
        crashed = None
    except QuotaStop:
        raise
    except Exception as exc:  # 案例本身出錯：整個案例記為一項失敗，不中斷整批
        crashed = f"{type(exc).__name__}: {str(exc)[:300]}"
        ck.ok("case_executed_without_exception", "(harness)", False, crashed)
    record = {
        "case": case_id,
        "run": run_no,
        "elapsed_s": round(time.perf_counter() - started, 1),
        "crashed": crashed,
        "checks": ck.as_dicts(),
        **extra,
    }
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return record


def runs_for(case_id: str) -> int:
    return CASES[case_id][2] if case_id in CASES else E2E_CASES[case_id][1]


def run_all(case_ids: list[str] | None, use_cache: bool = True) -> None:
    ctx = Ctx()
    for case_id in case_ids or [*CASES, *E2E_CASES]:
        for n in range(1, runs_for(case_id) + 1):
            rec = run_case_once(case_id, ctx, n, use_cache)
            counts = {
                s: sum(c["status"] == s for c in rec["checks"]) for s in (PASS, FAIL, NOT_VERIFIED)
            }
            print(f"{case_id} run{n}: {counts} ({rec['elapsed_s']}s)", flush=True)


def aggregate() -> dict:
    """彙整所有已存檔的執行。"""
    files = sorted(_run_dir().glob("*_run*.json"))
    runs: dict[str, list[dict]] = {}
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        runs.setdefault(rec["case"], []).append(rec)
    cases: dict[str, dict] = {}
    for case_id, recs in runs.items():
        by_check: dict[str, list[dict]] = {}
        for rec in recs:
            for c in rec["checks"]:
                by_check.setdefault(c["name"], []).append(c)
        checks = {}
        for name, items in by_check.items():
            statuses = [i["status"] for i in items]
            if FAIL in statuses:
                final = FAIL
            elif NOT_VERIFIED in statuses:
                final = NOT_VERIFIED
            else:
                final = PASS
            checks[name] = {
                "status": final,
                "run_statuses": statuses,
                "quote": items[0]["quote"],
                "details": [i["detail"] for i in items],
                "known_gap": items[0].get("known_gap"),
            }
        cases[case_id] = {
            "agent": CASES[case_id][0] if case_id in CASES else "End-to-End",
            "group": "single" if case_id in CASES else "e2e",
            "n_runs": len(recs),
            "expected_runs": runs_for(case_id),
            "checks": checks,
            "latency_s": [r["latency_s"] for r in recs if "latency_s" in r],
        }
    return cases


def headline(cases: dict) -> dict:
    out = {}
    for group in ("single", "e2e"):
        items = {k: v for k, v in cases.items() if v["group"] == group}
        checks = [c for v in items.values() for c in v["checks"].values()]
        run_level = [s for c in checks for s in c["run_statuses"]]
        verifiable = [c for c in checks if c["status"] != NOT_VERIFIED]
        full = [
            k
            for k, v in items.items()
            if v["checks"] and all(c["status"] == PASS for c in v["checks"].values())
        ]
        out[group] = {
            "cases": len(items),
            "checks_total": len(checks),
            "checks_passed": sum(c["status"] == PASS for c in checks),
            "checks_failed": sum(c["status"] == FAIL for c in checks),
            "checks_not_verified": sum(c["status"] == NOT_VERIFIED for c in checks),
            "verifiable_checks": len(verifiable),
            "passed_over_verifiable": f"{sum(c['status'] == PASS for c in verifiable)}/{len(verifiable)}",
            "run_level_pass_rate": (sum(s == PASS for s in run_level) / len(run_level))
            if run_level
            else None,
            "cases_fully_passed": f"{len(full)}/{len(items)}",
            "cases_fully_passed_ids": full,
        }
    per_agent: dict[str, dict] = {}
    for v in cases.values():
        a = per_agent.setdefault(
            v["agent"],
            {"cases": 0, "pass": 0, "fail": 0, "not_verified": 0, "cases_fully_passed": 0},
        )
        a["cases"] += 1
        sts = [c["status"] for c in v["checks"].values()]
        a["pass"] += sts.count(PASS)
        a["fail"] += sts.count(FAIL)
        a["not_verified"] += sts.count(NOT_VERIFIED)
        a["cases_fully_passed"] += int(bool(sts) and all(s == PASS for s in sts))
    out["per_agent"] = per_agent
    lat = [x for v in cases.values() if v["group"] == "e2e" for x in v["latency_s"]]
    out["e2e_mean_latency_s"] = sum(lat) / len(lat) if lat else None
    return out


def write_results(cases: dict) -> None:
    summary = {"headline": headline(cases), "cases": cases}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "behavior_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (cache_dir() / "behavior_checks.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(
            ["case", "agent", "check", "status", "run_statuses", "known_gap", "quote", "details"]
        )
        for cid, v in cases.items():
            for name, c in v["checks"].items():
                w.writerow(
                    [
                        cid,
                        v["agent"],
                        name,
                        c["status"],
                        "/".join(c["run_statuses"]),
                        c["known_gap"] or "",
                        c["quote"],
                        " || ".join(c["details"]),
                    ]
                )
    print(json.dumps(summary["headline"], ensure_ascii=False, indent=2))
    _ = asdict  # noqa: F841
