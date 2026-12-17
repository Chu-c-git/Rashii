"""eval/redact.py：照片不得以任何形式留在要上傳的資料裡。"""

import base64

import langsmith.run_trees as run_trees
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel

from eval.redact import REDACTED, make_client, redact

B64 = base64.b64encode(bytes(range(256)) * 20).decode()
DATA_URL = f"data:image/jpeg;base64,{B64}"


class Box(BaseModel):
    photos: list[str]
    note: str = "ok"


def test_data_url_and_long_base64_are_replaced():
    assert redact(DATA_URL) == REDACTED
    assert redact(B64) == REDACTED
    assert redact("see base64,AAAA") == REDACTED


def test_normal_text_is_kept():
    text = "台北市中山區雙城街 整層住家 24.66 坪，租金包含水電" * 30
    assert redact(text) == text
    assert redact({"a": 1, "b": None, "c": [1.5, True]}) == {"a": 1, "b": None, "c": [1.5, True]}


def test_nested_dicts_lists_and_tuples():
    out = redact({"x": [{"image_url": {"url": DATA_URL}}, ("a", B64)], "k": "v"})
    assert out == {"x": [{"image_url": {"url": REDACTED}}, ["a", REDACTED]], "k": "v"}


def test_pydantic_and_langchain_messages():
    assert redact(Box(photos=[DATA_URL, "t"]))["photos"] == [REDACTED, "t"]
    msg = HumanMessage(
        content=[{"type": "text", "text": "照片 0："}, {"type": "image_url", "image_url": DATA_URL}]
    )
    dumped = str(redact(msg))
    assert "base64" not in dumped and REDACTED in dumped and "照片 0：" in dumped
    assert "base64" not in str(redact({"messages": [msg, AIMessage(content="好")]}))


def test_bytes_are_replaced():
    assert redact({"raw": b"\xff\xd8\xff"}) == {"raw": REDACTED}


def test_make_client_installs_global_client_with_anonymizer():
    client = make_client(api_key="test-key", auto_batch_tracing=False)
    assert run_trees.get_cached_client() is client
    assert client._hide_run_inputs({"u": DATA_URL}) == {"u": REDACTED}
    assert client._hide_run_outputs({"u": [B64]}) == {"u": [REDACTED]}
    assert client._hide_run_error(f"boom {DATA_URL}") == REDACTED
    assert client._hide_run_metadata({"p": DATA_URL}) == {"p": REDACTED}
    run_trees._CLIENT = None
