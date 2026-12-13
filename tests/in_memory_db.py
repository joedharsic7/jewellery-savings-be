from copy import deepcopy
from typing import Any, Optional

from bson import ObjectId
from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError


def _matches(doc: dict, query: dict) -> bool:
    for key, condition in query.items():
        val = doc.get(key)
        if isinstance(condition, dict):
            for op, target in condition.items():
                if op == "$ne" and val == target:
                    return False
                if op == "$gt" and not (val is not None and val > target):
                    return False
                if op == "$in" and val not in target:
                    return False
        else:
            if val != condition:
                return False
    return True


class _InsertOneResult:
    def __init__(self, inserted_id: Any) -> None:
        self.inserted_id = inserted_id


class _InsertManyResult:
    def __init__(self, inserted_ids: list[Any]) -> None:
        self.inserted_ids = inserted_ids


class _BulkWriteResult:
    def __init__(self, modified_count: int) -> None:
        self.modified_count = modified_count


class _UpdateResult:
    def __init__(self, modified_count: int) -> None:
        self.modified_count = modified_count


class _DeleteResult:
    def __init__(self, deleted_count: int) -> None:
        self.deleted_count = deleted_count


class InMemoryCursor:
    """Minimal async cursor supporting sort and to_list."""

    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    def sort(self, key_or_list, direction: Optional[int] = None) -> "InMemoryCursor":
        if isinstance(key_or_list, str):
            pairs = [(key_or_list, direction or 1)]
        else:
            pairs = list(key_or_list)

        for field, order in reversed(pairs):
            self._docs.sort(
                key=lambda d: (d.get(field) is None, d.get(field)),
                reverse=(order == -1),
            )
        return self

    async def to_list(self, length: Optional[int] = None) -> list[dict]:
        if length is None:
            return [deepcopy(d) for d in self._docs]
        return [deepcopy(d) for d in self._docs[:length]]


class InMemoryCollection:
    """Async in-memory MongoDB collection simulator with unique constraint checks."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._docs: list[dict] = []

    def _check_unique(self, candidate: dict, ignore_id: Any = None) -> None:
        for existing in self._docs:
            if ignore_id is not None and existing["_id"] == ignore_id:
                continue
            if self.name == "payments":
                if (
                    existing.get("scheme_id") == candidate.get("scheme_id")
                    and existing.get("installment_number")
                    == candidate.get("installment_number")
                ):
                    raise DuplicateKeyError("Duplicate scheme_id + installment_number")
                if (
                    existing.get("scheme_id") == candidate.get("scheme_id")
                    and existing.get("billing_month") == candidate.get("billing_month")
                ):
                    raise DuplicateKeyError("Duplicate scheme_id + billing_month")
                ref = candidate.get("transaction_reference")
                if isinstance(ref, str) and existing.get("transaction_reference") == ref:
                    raise DuplicateKeyError("Duplicate transaction_reference")
            elif self.name == "notification_settings":
                if existing.get("scheme_id") == candidate.get("scheme_id"):
                    raise DuplicateKeyError("Duplicate scheme_id in notification_settings")

    def find(self, query: Optional[dict] = None) -> InMemoryCursor:
        q = query or {}
        matched = [deepcopy(d) for d in self._docs if _matches(d, q)]
        return InMemoryCursor(matched)

    async def find_one(
        self, query: Optional[dict] = None, sort: Optional[list] = None
    ) -> Optional[dict]:
        cursor = self.find(query)
        if sort:
            cursor.sort(sort)
        docs = await cursor.to_list(length=1)
        return docs[0] if docs else None

    async def insert_one(self, document: dict) -> _InsertOneResult:
        doc = deepcopy(document)
        if "_id" not in doc:
            doc["_id"] = ObjectId()
        self._check_unique(doc)
        self._docs.append(doc)
        return _InsertOneResult(doc["_id"])

    async def insert_many(self, documents: list[dict], ordered: bool = True) -> _InsertManyResult:
        ids = []
        for raw in documents:
            res = await self.insert_one(raw)
            ids.append(res.inserted_id)
        return _InsertManyResult(ids)

    async def update_one(
        self, query: dict, update: dict, upsert: bool = False
    ) -> _UpdateResult:
        for idx, doc in enumerate(self._docs):
            if _matches(doc, query):
                updated = deepcopy(doc)
                if "$set" in update:
                    updated.update(deepcopy(update["$set"]))
                self._check_unique(updated, ignore_id=doc["_id"])
                self._docs[idx] = updated
                return _UpdateResult(1)

        if upsert:
            base = {k: v for k, v in query.items() if not isinstance(v, dict)}
            if "$setOnInsert" in update:
                base.update(deepcopy(update["$setOnInsert"]))
            if "$set" in update:
                base.update(deepcopy(update["$set"]))
            await self.insert_one(base)
            return _UpdateResult(1)
        return _UpdateResult(0)

    async def update_many(self, query: dict, update: dict) -> _UpdateResult:
        modified = 0
        for idx, doc in enumerate(self._docs):
            if _matches(doc, query):
                updated = deepcopy(doc)
                if "$set" in update:
                    updated.update(deepcopy(update["$set"]))
                self._check_unique(updated, ignore_id=doc["_id"])
                self._docs[idx] = updated
                modified += 1
        return _UpdateResult(modified)

    async def find_one_and_update(
        self, query: dict, update: dict, return_document: bool = True
    ) -> Optional[dict]:
        for idx, doc in enumerate(self._docs):
            if _matches(doc, query):
                before = deepcopy(doc)
                updated = deepcopy(doc)
                if "$set" in update:
                    updated.update(deepcopy(update["$set"]))
                self._check_unique(updated, ignore_id=doc["_id"])
                self._docs[idx] = updated
                return deepcopy(updated if return_document else before)
        return None

    async def delete_one(self, query: dict) -> _DeleteResult:
        for idx, doc in enumerate(self._docs):
            if _matches(doc, query):
                del self._docs[idx]
                return _DeleteResult(1)
        return _DeleteResult(0)

    async def delete_many(self, query: dict) -> _DeleteResult:
        kept = [d for d in self._docs if not _matches(d, query)]
        deleted = len(self._docs) - len(kept)
        self._docs = kept
        return _DeleteResult(deleted)

    async def bulk_write(
        self, operations: list[UpdateOne], ordered: bool = False
    ) -> _BulkWriteResult:
        modified = 0
        for op in operations:
            res = await self.update_one(op._filter, op._doc, upsert=op._upsert)
            modified += res.modified_count
        return _BulkWriteResult(modified)


class InMemoryDatabase:
    """Dict-like database container mirroring Motor database indexing."""

    def __init__(self) -> None:
        self._collections: dict[str, InMemoryCollection] = {}

    def __getitem__(self, name: str) -> InMemoryCollection:
        if name not in self._collections:
            self._collections[name] = InMemoryCollection(name)
        return self._collections[name]
