"""評估實驗的命令列入口：python -m eval.cli <子指令>（在 backend 容器內執行）。

check            檢查連線（LangSmith、Supabase、MCP、Google Maps）與遮蔽是否生效，不呼叫 Gemini
upload-dataset   建立／補齊 LangSmith 資料集（只有文字，沒有照片內容）
mcp-serve        用目前的程式碼另起一個 MCP server（預設 8101，不動 compose 的 mcp 服務）
run-arms         跑三組估價並上傳 experiment；--no-langsmith 只跑本機
scan             抓回專案內所有 runs，檢查有沒有照片痕跡
summary          從快取彙整指標，寫入 backend/eval/results/
"""

import argparse
import json
import os
import sys
from pathlib import Path

RESULTS_DIR = Path(__file__).parent / "results"


def _select(listings, ids: list[str] | None, limit: int | None):
    if ids:
        wanted = {i if i.startswith("R") else f"R{i}" for i in ids}
        listings = [item for item in listings if item.source_id in wanted]
    return listings[:limit] if limit else listings


def _enable_tracing(project: str) -> None:
    """只在這個程序內開 tracing；容器本身的設定不變。"""
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_PROJECT"] = project


def cmd_check(args) -> int:
    import httpx

    from app.config import get_settings
    from eval.dataset import load_listings, raw_dir
    from eval.redact import REDACTED, make_client

    settings = get_settings()
    ok = True

    def report(name: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok &= passed
        print(f"[{'OK' if passed else 'FAIL'}] {name} {detail}".rstrip())

    listings = load_listings()
    report("listings.json", len(listings) == 30, f"{len(listings)} 筆")
    missing = [p for i in listings for p in i.inputs.photo_paths if not (raw_dir() / p).exists()]
    report("照片檔案", not missing, f"缺 {len(missing)} 張")
    report("GEMINI_MODEL 已設定", bool(settings.gemini_model), settings.gemini_model)
    report("GOOGLE_API_KEY 已設定", bool(settings.google_api_key))
    report("GOOGLE_MAPS_API_KEY 已設定", bool(settings.google_maps_api_key))
    report("SUPABASE 已設定", bool(settings.supabase_url and settings.supabase_key))
    try:
        from app.data.repository import get_rental_repository

        rows = get_rental_repository().find_comparables(24.9893, 121.5747, 300, 12)
        report("Supabase 唯讀查詢", True, f"{len(rows)} 筆")
    except Exception as exc:
        report("Supabase 唯讀查詢", False, type(exc).__name__)
    mcp_url = settings.mcp_url
    try:
        status = httpx.get(mcp_url, timeout=5).status_code if mcp_url else None
        report("MCP_URL 可連線", status is not None, f"{mcp_url} -> HTTP {status}")
    except Exception as exc:
        report("MCP_URL 可連線", False, f"{mcp_url} {type(exc).__name__}")
    client = make_client()
    try:
        list(client.list_datasets(limit=1))
        report("LangSmith 連線", True)
    except Exception as exc:
        report("LangSmith 連線", False, type(exc).__name__)
    test = client._hide_run_inputs({"image_url": "data:image/jpeg;base64,AAAA", "t": "文字"})
    report("遮蔽生效", test == {"image_url": REDACTED, "t": "文字"})
    import langsmith.run_trees as rt

    report("巢狀 trace 使用遮蔽 client", rt.get_cached_client() is client)
    return 0 if ok else 1


def cmd_upload(args) -> int:
    from eval.dataset import load_listings
    from eval.redact import make_client
    from eval.smith import ensure_dataset

    print(ensure_dataset(make_client(), load_listings()))
    return 0


def cmd_mcp_serve(args) -> int:
    import app.mcp_servers.server as server

    server.PORT = args.port
    print(f"MCP server 啟動於 0.0.0.0:{args.port}（目前程式碼）", flush=True)
    server.main()
    return 0


def cmd_run_arms(args) -> int:
    from eval import calls
    from eval.arms import Cache, QuotaStop, get_arm_b, get_arm_c, get_baseline
    from eval.dataset import load_listings

    listings = _select(load_listings(), args.ids, args.limit)
    cache = Cache(use_cache=not args.no_cache)
    calls.install()
    getters = {"A": get_baseline, "B": get_arm_b, "C": get_arm_c}
    try:
        if args.no_langsmith:
            for arm in args.arms:
                for item in listings:
                    rec = getters[arm](item, cache)
                    print(
                        arm,
                        item.source_id,
                        (rec.get("estimate") or {}).get("point"),
                        rec.get("error"),
                    )
        else:
            _enable_tracing(args.project)
            from eval.redact import make_client
            from eval.smith import ensure_dataset, run_experiment

            client = make_client()
            ensure_dataset(client, load_listings())
            names = {}
            for arm in args.arms:
                result = run_experiment(client, arm, listings, cache, args.prefix, args.concurrency)
                names[arm] = result.experiment_name
                print(arm, "experiment:", result.experiment_name, flush=True)
            client.flush()
            _save_experiments(names, args.prefix)
    except QuotaStop as exc:
        print("停止：", exc, file=sys.stderr)
        print("已完成的結果在快取中；稍後重跑同一個指令即可續跑。", file=sys.stderr)
        return 2
    print("Gemini 呼叫（依標籤）：", calls.count())
    return 0


def _save_experiments(names: dict, prefix: str) -> None:
    from eval.dataset import cache_dir

    path = cache_dir() / "langsmith_experiments.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data[prefix] = {**data.get(prefix, {}), **names}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def cmd_scan(args) -> int:
    from eval.redact import make_client
    from eval.smith import scan_project

    client = make_client()
    total, hits = 0, []
    for project in args.projects:
        result = scan_project(client, project)
        total += result["runs_scanned"]
        hits += result["hits"]
        print(project, "runs:", result["runs_scanned"], "hits:", len(result["hits"]))
    print(json.dumps({"runs_scanned": total, "hits": hits}, ensure_ascii=False))
    return 1 if hits else 0


def cmd_summary(args) -> int:
    from eval import calls
    from eval.dataset import load_listings
    from eval.report import build_summary, dump_json, load_records, write_listing_csv

    listings = load_listings()
    records = load_records(listings)
    exclude = frozenset(args.exclude or [])
    summary = build_summary(listings, records)
    out = {"main": summary, "gemini_calls_by_label": calls.count()}
    if exclude:
        out["sensitivity_excluding"] = {
            "ids": sorted(exclude),
            **build_summary(listings, records, exclude),
        }
    dump_json(RESULTS_DIR / "arms_summary.json", out)
    print("CSV：", write_listing_csv(listings, records))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_behavior(args) -> int:
    from eval.arms import QuotaStop
    from eval.behavior import run as behavior

    try:
        behavior.run_all(args.cases, use_cache=not args.no_cache)
    except QuotaStop as exc:
        print("停止：", exc, file=sys.stderr)
        return 2
    return 0


def cmd_behavior_summary(args) -> int:
    from eval.behavior import run as behavior

    behavior.write_results(behavior.aggregate())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("upload-dataset").set_defaults(fn=cmd_upload)
    p = sub.add_parser("mcp-serve")
    p.add_argument("--port", type=int, default=8101)
    p.set_defaults(fn=cmd_mcp_serve)
    p = sub.add_parser("run-arms")
    p.add_argument("--arms", nargs="+", default=["A", "B", "C"], choices=["A", "B", "C"])
    p.add_argument("--ids", nargs="+", help="只跑這些物件（例如 R22513243 或 22513243）")
    p.add_argument("--limit", type=int, help="只跑前 N 筆")
    p.add_argument("--prefix", default="rashii-eval", help="experiment 名稱前綴")
    p.add_argument("--project", default="rashii-eval", help="巢狀 trace 的預設專案")
    p.add_argument(
        "--no-cache", action="store_true", help="忽略快取，全部重算（會重新呼叫 Gemini）"
    )
    p.add_argument("--no-langsmith", action="store_true", help="只跑本機，不上傳")
    p.add_argument("--concurrency", type=int, default=1)
    p.set_defaults(fn=cmd_run_arms)
    p = sub.add_parser("scan")
    p.add_argument("projects", nargs="+")
    p.set_defaults(fn=cmd_scan)
    p = sub.add_parser("summary")
    p.add_argument("--exclude", nargs="*", help="敏感度分析要排除的物件")
    p.set_defaults(fn=cmd_summary)
    p = sub.add_parser("behavior", help="黃金資料集的行為檢查（Single Agent 15 + End to End 5）")
    p.add_argument("cases", nargs="*", help="案例代號，例如 D-01 S-01 E-03；不指定就全跑")
    p.add_argument("--no-cache", action="store_true", help="忽略已存的執行結果，重新跑")
    p.set_defaults(fn=cmd_behavior)
    sub.add_parser("behavior-summary").set_defaults(fn=cmd_behavior_summary)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
