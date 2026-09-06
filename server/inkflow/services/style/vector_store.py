import json
from pathlib import Path
from typing import Any
from dataclasses import dataclass, field, asdict
import numpy as np


@dataclass
class VectorItem:
    id: str
    text: str
    vector: list[float]
    metadata: dict = field(default_factory=dict)


class LocalVectorStore:
    def __init__(self, path: str | Path, dimension: int):
        self.path = Path(path)
        self.dimension = dimension
        self._items: list[VectorItem] = []
        self._vectors: np.ndarray = np.empty((0, dimension))
        self._ids: list[str] = []
        self._metadata_list: list[dict] = []
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    vector = obj.get("vector", [])
                    if len(vector) != self.dimension:
                        raise ValueError(
                            f"Vector dimension mismatch: expected {self.dimension}, got {len(vector)}"
                        )
                    item = VectorItem(
                        id=obj.get("id", ""),
                        text=obj.get("text", ""),
                        vector=vector,
                        metadata=obj.get("metadata", {}),
                    )
                    self._items.append(item)
                    self._ids.append(item.id)
                    self._metadata_list.append(item.metadata)

            if self._items:
                self._vectors = np.array([it.vector for it in self._items], dtype=np.float64)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            for item in self._items:
                f.write(json.dumps(asdict(item), ensure_ascii=False) + "\n")

    def _add_item(self, item: VectorItem) -> None:
        self._items.append(item)
        self._ids.append(item.id)
        self._metadata_list.append(item.metadata)
        v = np.array(item.vector, dtype=np.float64).reshape(1, -1)
        self._vectors = np.vstack([self._vectors, v]) if self._vectors.size else v

    def add(self, items: list[VectorItem]) -> None:
        for item in items:
            if len(item.vector) != self.dimension:
                raise ValueError(
                    f"Vector dimension mismatch: expected {self.dimension}, got {len(item.vector)}"
                )
            self._add_item(item)
        self._save()

    def delete_by_metadata(self, key: str, value: Any) -> None:
        indices_to_remove = []
        for i, meta in enumerate(self._metadata_list):
            if meta.get(key) == value:
                indices_to_remove.append(i)

        if not indices_to_remove:
            return

        indices_to_remove.reverse()
        for idx in indices_to_remove:
            self._items.pop(idx)
            self._ids.pop(idx)
            self._metadata_list.pop(idx)

        if self._items:
            self._vectors = np.array([it.vector for it in self._items], dtype=np.float64)
        else:
            self._vectors = np.empty((0, self.dimension))

        self._save()

    def query(self, vector: list[float], k: int = 5, metadata_filter: dict | None = None) -> list[dict]:
        if not self._items:
            return []

        query_vec = np.array(vector, dtype=np.float64).reshape(1, -1)
        similarities = (query_vec @ self._vectors.T).flatten()

        # Apply metadata filter
        indices = list(range(len(self._items)))
        if metadata_filter:
            filtered = []
            for i in indices:
                meta = self._metadata_list[i]
                if all(meta.get(k) == v for k, v in metadata_filter.items()):
                    filtered.append(i)
            indices = filtered

        if not indices:
            return []

        sorted_indices = sorted(indices, key=lambda i: similarities[i], reverse=True)[:k]
        results = []
        for i in sorted_indices:
            item = self._items[i]
            results.append({
                "id": item.id,
                "text": item.text,
                "score": float(similarities[i]),
                "metadata": item.metadata,
            })
        return results

    def count(self) -> int:
        return len(self._items)

    def clear(self) -> None:
        self._items.clear()
        self._vectors = np.empty((0, self.dimension))
        self._ids.clear()
        self._metadata_list.clear()
        self._save()
