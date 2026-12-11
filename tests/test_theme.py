import unittest

from src.domain.assessment import AssessmentCheckFinding, AssessmentReference, ReportMaterial
from src.domain.theme import theme_check, theme_subject


class ThemeTests(unittest.TestCase):
    def test_requires_substantive_evidence_but_accepts_indirect_connection(self) -> None:
        scope = {"G001": AssessmentReference(id="G001", text="Развитие экономики региона.")}
        material = ReportMaterial(
            id="M001",
            number="1",
            description="Расширенный видеоматериал по текущим событиям и темам. Обсуждение туризма в Сибири главами регионов.",
            evidence="",
        )
        claim = AssessmentCheckFinding(
            kind="theme",
            status="match",
            reason="Обсуждение местного туризма органами власти связано с развитием экономики.",
            reference_ids=["G001"],
            evidence="«обсуждение туризма в Сибири»",
        )

        self.assertEqual(
            theme_subject(material.description), "Обсуждение туризма в Сибири главами регионов."
        )
        grounded = theme_check(material, claim, scope)
        self.assertEqual(grounded.status, "match")
        self.assertEqual(grounded.evidence, "Обсуждение туризма в Сибири")
        for excerpt in ("текущим событиям и темам", "утверждение инвестиционной программы"):
            with self.subTest(excerpt=excerpt):
                unsupported = theme_check(
                    material, claim.model_copy(update={"evidence": excerpt}), scope
                )
                self.assertEqual(unsupported.status, "insufficient")

    def test_placeholder_cannot_pass_even_if_model_approves(self) -> None:
        scope = {"G001": AssessmentReference(id="G001", text="Развитие образования.")}
        material = ReportMaterial(
            id="M001",
            number="1",
            description="Расширенный видеоматериал. Тут будет описание.",
            duration_seconds=180,
            evidence="",
        )
        claim = AssessmentCheckFinding(
            kind="theme",
            status="match",
            reason="Соответствует.",
            reference_ids=["G001"],
            evidence="Тут будет описание",
        )
        self.assertEqual(theme_check(material, claim, scope).status, "mismatch")

    def test_keeps_unknown_theme_distinct_from_unrelated_subject(self) -> None:
        scope = {"G001": AssessmentReference(id="G001", text="Развитие образования.")}
        material = ReportMaterial(
            id="M001",
            number="1",
            description="Расширенный видеоматериал. 12345",
            evidence="",
        )
        claim = AssessmentCheckFinding(
            kind="theme",
            status="mismatch",
            reason="Реклама магазина не касается образования.",
            reference_ids=[],
            evidence="Реклама магазина",
        )
        self.assertEqual(theme_check(material, claim, scope).status, "insufficient")
        concrete = material.model_copy(update={"description": "Реклама магазина."})
        self.assertEqual(theme_check(concrete, claim, scope).status, "mismatch")
