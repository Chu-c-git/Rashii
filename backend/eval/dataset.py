"""讀取 data/raw/eval_591/listings.json（30 筆真實 591 刊登）。

真實租金 rent_ntd 是刊登開價（asking price），不是成交價。
給各組的輸入（ListingInputs）刻意不含租金；租金只放在 EvalListing.rent_ntd 當標準答案。
"""

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.state import Listing
from app.config import get_settings

DATASET_NAME = "rashii-eval-591-30"
RAW_DIR_NAME = "raw/eval_591"
PROCESSED_DIR_NAME = "processed/eval"


def data_root() -> Path:
    return Path(get_settings().data_dir)


def raw_dir() -> Path:
    return data_root() / RAW_DIR_NAME


def cache_dir() -> Path:
    return data_root() / PROCESSED_DIR_NAME


@dataclass(frozen=True)
class ListingInputs:
    """各組都能看到的資訊（不含租金）。"""

    source_id: str
    address: str
    area_ping: float | None
    floor: int | None
    age_years: float | None
    room_type: str
    included_fees: list[str]
    service_fee: bool | None
    photo_paths: list[str]  # 相對於 data/raw/eval_591 的路徑

    def to_listing(self) -> Listing:
        """給空間鑑識／市場分析的 Listing；rent_ntd 一律是 None。"""
        return Listing(
            source="591",
            source_id=self.source_id,
            rent_ntd=None,
            address=self.address,
            area_ping=self.area_ping,
            floor=self.floor,
            age_years=self.age_years,
            room_type=self.room_type,
            included_fees=list(self.included_fees),
            service_fee=self.service_fee,
        )

    def langsmith_inputs(self) -> dict:
        """上傳到 LangSmith 的輸入：文字欄位、照片張數與相對路徑，沒有照片內容。"""
        return {
            "source_id": self.source_id,
            "address": self.address,
            "area_ping": self.area_ping,
            "floor": self.floor,
            "age_years": self.age_years,
            "room_type": self.room_type,
            "included_fees": list(self.included_fees),
            "service_fee": self.service_fee,
            "photo_count": len(self.photo_paths),
            "photo_paths": list(self.photo_paths),
        }


@dataclass(frozen=True)
class EvalListing:
    inputs: ListingInputs
    rent_ntd: int  # 標準答案：刊登開價（元/月）
    district: str
    mentions_social_housing: bool
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def source_id(self) -> str:
        return self.inputs.source_id

    @property
    def numeric_id(self) -> str:
        return self.source_id.removeprefix("R")


def load_listings(path: Path | None = None) -> list[EvalListing]:
    """讀取 listings.json；landlord 姓名、電話本來就沒有收集，這裡也不讀取 url 以外的欄位。"""
    path = path or raw_dir() / "listings.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    result = []
    for item in items:
        inputs = ListingInputs(
            source_id=item["source_id"],
            address=item["address"],
            area_ping=item.get("area_ping"),
            floor=item.get("floor"),
            age_years=item.get("age_years"),
            room_type=item["room_type"],
            included_fees=list(item.get("included_fees") or []),
            service_fee=item.get("service_fee"),
            photo_paths=list(item.get("photos") or []),
        )
        result.append(
            EvalListing(
                inputs=inputs,
                rent_ntd=int(item["rent_ntd"]),
                district=item["district"],
                mentions_social_housing=bool(item.get("mentions_social_housing")),
            )
        )
    return result


def load_photo_data_urls(inputs: ListingInputs, base: Path | None = None) -> list[str]:
    """把照片讀成 data URL（只在記憶體內使用，不寫進任何檔案或 LangSmith）。"""
    base = base or raw_dir()
    urls = []
    for rel in inputs.photo_paths:
        raw = (base / rel).read_bytes()
        mime = "image/png" if rel.lower().endswith(".png") else "image/jpeg"
        urls.append(f"data:{mime};base64,{base64.b64encode(raw).decode()}")
    return urls
