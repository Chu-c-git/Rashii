"""行程管家的長期記憶：記住使用者上次的偏好（時薪、出發地、交通方式），下次不用再問。

只記使用者自己提供的值；行程管家自行推估的預設值（例如基本工資時薪）不會被記住。
目前存在記憶體（後端重新啟動就會清空）；之後要持久化時，換成存進資料庫的實作即可，
介面（get／save）不變。
"""

from typing import Any, Protocol

REMEMBERED_FIELDS = ("hourly_wage_ntd", "start_address", "start_location", "mode", "allow_taxi")


class PreferenceMemory(Protocol):
    def get(self, user_id: str) -> dict[str, Any]:
        """使用者上次的偏好；沒有紀錄回傳空 dict。"""
        ...

    def save(self, user_id: str, preferences: dict[str, Any]) -> None:
        """更新使用者的偏好（只覆寫有提供的欄位）。"""
        ...


class InMemoryPreferenceMemory:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    def get(self, user_id: str) -> dict[str, Any]:
        return dict(self._data.get(user_id, {}))

    def save(self, user_id: str, preferences: dict[str, Any]) -> None:
        kept = {k: v for k, v in preferences.items() if k in REMEMBERED_FIELDS and v is not None}
        self._data[user_id] = {**self._data.get(user_id, {}), **kept}


_memory = InMemoryPreferenceMemory()


def get_preference_memory() -> PreferenceMemory:
    return _memory
