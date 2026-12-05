"""把 studio_inputs/<agent>/<case>.json 轉成可以直接貼進 LangGraph Studio 的 JSON。

情境檔裡的照片用標記表示（不內嵌 591 照片），這支腳本把標記換成 data URL：
  - "@photo:<路徑>"      單張照片，例如 "@photo:data/raw/spatial_sample/set_1_new/00_6c7c05ea.webp"
  - "@photo_set:<資料夾>" 只能放在陣列裡，展開成該資料夾內依檔名排序的前 N 張照片；
                          N 取情境檔的 photo_limit（沒寫就全部），可用 --max-photos 覆寫
路徑一律相對於 repo 根目錄（data/raw/ 不進版控，需自行放好照片樣本）。

輸出到 studio_inputs/_build/<agent>/（已加入 .gitignore）：
  - <case>.input.json      貼進 Studio 的 Input
  - <case>.resume_<n>.json 第 n 次 interrupt 時貼進 Resume 的值（情境有 resume 才會產生）

用法（在 backend/ 執行，只用標準函式庫）：
  uv run python studio_inputs/build_inputs.py                       # 全部
  uv run python studio_inputs/build_inputs.py --agent 1_spatial     # 單一 Agent（也可寫 spatial）
  uv run python studio_inputs/build_inputs.py --agent 3 --case approve_normal
  uv run python studio_inputs/build_inputs.py --max-photos 2        # 每個照片組最多 2 張
"""

import argparse
import base64
import json
import mimetypes
import sys
from pathlib import Path
from typing import Any

STUDIO_DIR = Path(__file__).resolve().parent
REPO_ROOT = STUDIO_DIR.parents[1]
BUILD_DIR = STUDIO_DIR / "_build"

PHOTO_PREFIX = "@photo:"
PHOTO_SET_PREFIX = "@photo_set:"
IMAGE_SUFFIXES = (".webp", ".jpg", ".jpeg", ".png")
# mimetypes 在部分 Windows 環境不認得 webp，這裡固定對照
MIME_BY_SUFFIX = {".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MIME_BY_SUFFIX[".png"] = "image/png"


class BuildError(ValueError):
    """情境檔或照片標記有誤。"""


def to_data_url(path: Path) -> str:
    """讀取照片檔，轉成 data:image/<格式>;base64,<資料>。"""
    if not path.is_file():
        raise BuildError(f"找不到照片：{path}")
    mime = MIME_BY_SUFFIX.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0]
    if mime is None or not mime.startswith("image/"):
        raise BuildError(f"不支援的照片格式：{path}")
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{payload}"


def list_photo_set(folder: str, limit: int | None) -> list[Path]:
    """列出資料夾內的照片（依檔名排序），最多 limit 張。"""
    directory = REPO_ROOT / folder
    if not directory.is_dir():
        raise BuildError(f"找不到照片資料夾：{directory}")
    files = sorted(p for p in directory.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    if not files:
        raise BuildError(f"照片資料夾是空的：{directory}")
    return files if limit is None else files[:limit]


def resolve(value: Any, limit: int | None, encode: bool = True) -> Any:
    """遞迴把照片標記換成 data URL；encode=False 時只檢查並換成檔案路徑（驗證用，較快）。"""
    if isinstance(value, dict):
        return {k: resolve(v, limit, encode) for k, v in value.items()}
    if isinstance(value, list):
        result: list[Any] = []
        for item in value:
            if isinstance(item, str) and item.startswith(PHOTO_SET_PREFIX):
                files = list_photo_set(item.removeprefix(PHOTO_SET_PREFIX), limit)
                result.extend(to_data_url(f) if encode else str(f) for f in files)
            else:
                result.append(resolve(item, limit, encode))
        return result
    if isinstance(value, str):
        if value.startswith(PHOTO_SET_PREFIX):
            raise BuildError(f"{PHOTO_SET_PREFIX} 只能放在陣列裡：{value}")
        if value.startswith(PHOTO_PREFIX):
            path = REPO_ROOT / value.removeprefix(PHOTO_PREFIX)
            if not encode:
                if not path.is_file():
                    raise BuildError(f"找不到照片：{path}")
                return str(path)
            return to_data_url(path)
    return value


def find_cases(agent: str | None = None, case: str | None = None) -> list[Path]:
    """找出情境檔。agent 可寫完整名稱（1_spatial）、編號（1）或名稱（spatial）。"""
    agent_dirs = sorted(
        d for d in STUDIO_DIR.iterdir() if d.is_dir() and d.name[:1].isdigit() and "_" in d.name
    )
    if agent is not None:
        agent_dirs = [
            d for d in agent_dirs if agent in (d.name, d.name.split("_", 1)[0], d.name[2:])
        ]
        if not agent_dirs:
            raise BuildError(f"找不到 Agent：{agent}")
    files = [f for d in agent_dirs for f in sorted(d.glob("*.json"))]
    if case is not None:
        files = [f for f in files if f.stem == case]
        if not files:
            raise BuildError(f"找不到情境：{case}")
    return files


def load_case(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("description", "graph", "input"):
        if key not in data:
            raise BuildError(f"{path} 缺少欄位 {key}")
    return data


def photo_limit(data: dict, max_photos: int | None) -> int | None:
    limit = data.get("photo_limit")
    if max_photos is not None:
        limit = max_photos if limit is None else min(limit, max_photos)
    return limit


def build_case(path: Path, max_photos: int | None = None) -> list[Path]:
    """輸出單一情境的 input 與 resume 檔，回傳產生的檔案。"""
    data = load_case(path)
    limit = photo_limit(data, max_photos)
    out_dir = BUILD_DIR / path.parent.name
    out_dir.mkdir(parents=True, exist_ok=True)

    outputs = [(out_dir / f"{path.stem}.input.json", resolve(data["input"], limit))]
    for i, value in enumerate(data.get("resume") or [], start=1):
        outputs.append((out_dir / f"{path.stem}.resume_{i}.json", resolve(value, limit)))

    written = []
    for target, content in outputs:
        target.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(target)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="產生可直接貼進 LangGraph Studio 的輸入 JSON")
    parser.add_argument("--agent", help="例如 1_spatial、1 或 spatial；省略則全部")
    parser.add_argument("--case", help="情境檔名（不含 .json），例如 normal_new_interior")
    parser.add_argument("--max-photos", type=int, help="每個 @photo_set 最多取幾張（覆寫上限）")
    args = parser.parse_args(argv)

    try:
        cases = find_cases(args.agent, args.case)
        for path in cases:
            for target in build_case(path, args.max_photos):
                size_kb = target.stat().st_size / 1024
                print(f"{target.relative_to(STUDIO_DIR)}  ({size_kb:,.0f} KB)")
    except BuildError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
