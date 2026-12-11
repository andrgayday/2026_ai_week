import sqlite3
from asyncio import to_thread
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from src.domain.assessment import AssessmentResult
from src.domain.criteria import CriteriaList
from src.domain.materials import MaterialComparison
from src.domain.records import (
    BroadcastReviewRecord,
    BroadcastReviewSummary,
    MaterialCheckRecord,
    MonthlyPlanRow,
    RequirementsRecord,
    RequirementsSummary,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS requirements (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    year INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    source_text TEXT NOT NULL,
    contents TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS monthly_plan (
    requirements_id INTEGER NOT NULL REFERENCES requirements(id),
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    expanded INTEGER NOT NULL CHECK (expanded >= 0),
    news INTEGER NOT NULL CHECK (news >= 0),
    rubrics INTEGER NOT NULL CHECK (rubrics >= 0),
    total INTEGER NOT NULL CHECK (total >= 0),
    PRIMARY KEY (requirements_id, month)
);
CREATE TABLE IF NOT EXISTS broadcast_reviews (
    id INTEGER PRIMARY KEY,
    requirements_id INTEGER NOT NULL REFERENCES requirements(id),
    name TEXT NOT NULL,
    material_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    source_text TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS broadcast_reviews_requirements
    ON broadcast_reviews(requirements_id);
CREATE TABLE IF NOT EXISTS material_checks (
    review_id INTEGER NOT NULL REFERENCES broadcast_reviews(id) ON DELETE CASCADE,
    material_id TEXT NOT NULL,
    video_name TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    comparison TEXT NOT NULL,
    PRIMARY KEY (review_id, material_id)
);
"""
_REVIEW_COLUMNS = """
    b.id, b.name, b.material_count, b.created_at,
           r.id AS requirements_id, r.name AS requirements_name,
           r.year AS requirements_year, r.created_at AS requirements_created_at
"""
_REVIEW_FROM = """
    FROM broadcast_reviews AS b
    JOIN requirements AS r ON r.id = b.requirements_id
"""


class SQLiteDatabase:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.executescript(_SCHEMA)

    async def initialize(self) -> None:
        await to_thread(self._initialize)


class SQLiteRequirementsRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    async def list_records(self) -> list[RequirementsSummary]:
        return await to_thread(self._list)

    def _list(self) -> list[RequirementsSummary]:
        with self._database.connection() as connection:
            return [
                RequirementsSummary.model_validate(dict(row))
                for row in connection.execute(
                    "SELECT id, name, year, created_at FROM requirements ORDER BY year DESC, id DESC"
                )
            ]

    async def get(self, record_id: int) -> RequirementsRecord | None:
        return await to_thread(self._get, record_id)

    def _get(self, record_id: int) -> RequirementsRecord | None:
        with self._database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM requirements WHERE id = ?", (record_id,)
            ).fetchone()
            if row is None:
                return None
            plan = connection.execute(
                "SELECT month, expanded, news, rubrics, total FROM monthly_plan "
                "WHERE requirements_id = ? ORDER BY month",
                (record_id,),
            )
            return RequirementsRecord(
                **{
                    **dict(row),
                    "contents": CriteriaList.model_validate_json(row["contents"]),
                    "monthly_plan": [MonthlyPlanRow.model_validate(dict(item)) for item in plan],
                }
            )

    async def add(
        self,
        name: str,
        year: int,
        source_text: str,
        contents: CriteriaList,
        monthly_plan: list[MonthlyPlanRow],
    ) -> RequirementsRecord:
        return await to_thread(self._add, name, year, source_text, contents, monthly_plan)

    def _add(
        self,
        name: str,
        year: int,
        source_text: str,
        contents: CriteriaList,
        monthly_plan: list[MonthlyPlanRow],
    ) -> RequirementsRecord:
        created_at = datetime.now(UTC)
        with self._database.connection() as connection:
            cursor = connection.execute(
                "INSERT INTO requirements (name, year, created_at, source_text, contents) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, year, created_at.isoformat(), source_text, contents.model_dump_json()),
            )
            record_id = cursor.lastrowid
            assert record_id is not None
            connection.executemany(
                "INSERT INTO monthly_plan (requirements_id, month, expanded, news, rubrics, total) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (record_id, r.month, r.expanded, r.news, r.rubrics, r.total)
                    for r in monthly_plan
                ],
            )
        return RequirementsRecord(
            id=record_id,
            name=name,
            year=year,
            created_at=created_at,
            source_text=source_text,
            contents=contents,
            monthly_plan=monthly_plan,
        )


def _review_summary(row: sqlite3.Row) -> BroadcastReviewSummary:
    return BroadcastReviewSummary(
        id=row["id"],
        name=row["name"],
        created_at=row["created_at"],
        material_count=row["material_count"],
        requirements=RequirementsSummary(
            id=row["requirements_id"],
            name=row["requirements_name"],
            year=row["requirements_year"],
            created_at=row["requirements_created_at"],
        ),
    )


class SQLiteBroadcastReviewRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    async def list_records(self) -> list[BroadcastReviewSummary]:
        return await to_thread(self._list)

    def _list(self) -> list[BroadcastReviewSummary]:
        with self._database.connection() as connection:
            matches = connection.execute(
                f"SELECT {_REVIEW_COLUMNS} {_REVIEW_FROM} ORDER BY b.id DESC"
            )
            return [_review_summary(row) for row in matches]

    async def get(self, record_id: int) -> BroadcastReviewRecord | None:
        return await to_thread(self._get, record_id)

    def _get(self, record_id: int) -> BroadcastReviewRecord | None:
        with self._database.connection() as connection:
            row = connection.execute(
                f"SELECT b.source_text, b.result, {_REVIEW_COLUMNS} {_REVIEW_FROM} WHERE b.id = ?",
                (record_id,),
            ).fetchone()
            if row is None:
                return None
            return BroadcastReviewRecord(
                **_review_summary(row).model_dump(),
                source_text=row["source_text"],
                result=AssessmentResult.model_validate_json(row["result"]),
            )

    async def add(
        self,
        requirements: RequirementsSummary,
        name: str,
        source_text: str,
        result: AssessmentResult,
    ) -> BroadcastReviewRecord:
        return await to_thread(self._add, requirements, name, source_text, result)

    def _add(
        self,
        requirements: RequirementsSummary,
        name: str,
        source_text: str,
        result: AssessmentResult,
    ) -> BroadcastReviewRecord:
        created_at = datetime.now(UTC)
        material_count = len(result.rows)
        with self._database.connection() as connection:
            cursor = connection.execute(
                "INSERT INTO broadcast_reviews "
                "(requirements_id, name, material_count, created_at, source_text, result) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    requirements.id,
                    name,
                    material_count,
                    created_at.isoformat(),
                    source_text,
                    result.model_dump_json(),
                ),
            )
            record_id = cursor.lastrowid
            assert record_id is not None
        return BroadcastReviewRecord(
            id=record_id,
            requirements=requirements,
            name=name,
            material_count=material_count,
            created_at=created_at,
            source_text=source_text,
            result=result,
        )


class SQLiteMaterialCheckRepository:
    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    async def list_checks(self, review_id: int) -> list[MaterialCheckRecord]:
        return await to_thread(self._list, review_id)

    def _list(self, review_id: int) -> list[MaterialCheckRecord]:
        with self._database.connection() as connection:
            rows = connection.execute(
                "SELECT material_id, video_name, checked_at, comparison "
                "FROM material_checks WHERE review_id = ?",
                (review_id,),
            )
            return [
                MaterialCheckRecord(
                    material_id=row["material_id"],
                    video_name=row["video_name"],
                    checked_at=row["checked_at"],
                    comparison=MaterialComparison.model_validate_json(row["comparison"]),
                )
                for row in rows
            ]

    async def save(
        self, review_id: int, material_id: str, video_name: str, comparison: MaterialComparison
    ) -> MaterialCheckRecord:
        return await to_thread(self._save, review_id, material_id, video_name, comparison)

    def _save(
        self, review_id: int, material_id: str, video_name: str, comparison: MaterialComparison
    ) -> MaterialCheckRecord:
        with self._database.connection() as connection:
            checked_at = datetime.now(UTC)
            connection.execute(
                "INSERT INTO material_checks "
                "(review_id, material_id, video_name, checked_at, comparison) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(review_id, material_id) DO UPDATE SET "
                "video_name = excluded.video_name, checked_at = excluded.checked_at, "
                "comparison = excluded.comparison",
                (review_id, material_id, video_name, checked_at.isoformat(), comparison.model_dump_json()),
            )
        return MaterialCheckRecord(
            material_id=material_id,
            video_name=video_name,
            checked_at=checked_at,
            comparison=comparison,
        )

    async def reset(self, review_id: int, material_id: str, checked_at: datetime) -> bool:
        return await to_thread(self._reset, review_id, material_id, checked_at)

    def _reset(self, review_id: int, material_id: str, checked_at: datetime) -> bool:
        key = (review_id, material_id)
        with self._database.connection() as connection:
            deleted = connection.execute(
                "DELETE FROM material_checks "
                "WHERE review_id = ? AND material_id = ? AND checked_at = ?",
                (*key, checked_at.astimezone(UTC).isoformat()),
            )
            if deleted.rowcount:
                return True
            current = connection.execute(
                "SELECT 1 FROM material_checks WHERE review_id = ? AND material_id = ?", key
            ).fetchone()
            return current is None
