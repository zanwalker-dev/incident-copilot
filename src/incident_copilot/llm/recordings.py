"""Armazenamento de gravações de chamadas ao LLM, usado no modo replay."""

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path

from incident_copilot.llm.types import ChatRequest, ChatResponse


def request_key(request: ChatRequest) -> str:
    """Hash sha256 estável da requisição (independe da ordem das chaves de dict)."""
    payload = json.dumps(request.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class RecordingStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, request: ChatRequest) -> Path:
        return self._root / f"{request_key(request)}.json"

    def get(self, request: ChatRequest) -> ChatResponse | None:
        path = self._path(request)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        response = ChatResponse.model_validate(data["response"])
        return response.model_copy(update={"from_recording": True})

    def put(self, request: ChatRequest, response: ChatResponse) -> Path:
        """Grava de forma atômica (arquivo temporário + os.replace)."""
        self._root.mkdir(parents=True, exist_ok=True)
        path = self._path(request)
        data = {
            "request": request.model_dump(mode="json"),
            "response": response.model_dump(mode="json"),
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
        return path

    def iter_requests(self) -> Iterator[ChatRequest]:
        if not self._root.is_dir():
            return
        for path in sorted(self._root.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            yield ChatRequest.model_validate(data["request"])
