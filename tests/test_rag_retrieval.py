"""Exercise relevance gating, bounded context, and deterministic query expansion."""

from unittest import TestCase

from core.rag_retrieval import MAX_EVIDENCE_BYTES, expand_query, select_evidence


def document(key, content, similarity):
    return {"id": key, "content": content, "similarity": similarity, "metadata": {}}


class RetrievalTests(TestCase):
    def test_expands_only_recognized_concepts(self):
        self.assertIn("emergency fund", expand_query("How do I start a rainy-day fund?"))
        self.assertIn("ownership debts obligations", expand_query("Explain assets and liabilities"))
        self.assertIn("discretionary spending", expand_query("How can I reduce unnecessary expenses?"))
        self.assertEqual(expand_query("What does a transfer do?"), "What does a transfer do?")

    def test_relevance_deduplicates_passages_and_prioritizes_matching_sentences(self):
        evidence, count = select_evidence([
            document("weak", "The kitchen needs repairs and has a broken window.", .50),
            document("budget", "Grocery spending can be grouped by month. Set a budget for groceries.", .73),
            document("copy", "Grocery spending can be grouped by month. Set a budget for groceries!", .71),
            document("other", "Rent is housing spending. Set a budget for groceries.", .70),
        ], "What is a grocery budget?", .35)
        self.assertEqual(count, 2)
        self.assertEqual({row["id"] for row, _ in evidence.values()}, {"budget", "other"})
        self.assertEqual(sum(sentence == "Set a budget for groceries." for _, sentence in evidence.values()), 1)

    def test_strong_semantic_match_can_survive_without_shared_words(self):
        evidence, count = select_evidence([
            document("semantic", "Cash reserves help absorb unexpected financial shocks.", .80),
        ], "How do I start an emergency fund?", .35)
        self.assertEqual(count, 1)
        self.assertTrue(evidence)

    def test_strong_match_excludes_weak_keyword_matches(self):
        evidence, count = select_evidence([
            document("assets", "Assets are things you own. Liabilities are debts you owe.", .86),
            document("transfer", "A transfer moves money between accounts.", .36),
            document("other-assets", "Some apps classify property as an asset.", .42),
        ], expand_query("What is the difference between assets and liabilities?"), .35)
        self.assertEqual(count, 1)
        self.assertEqual({row["id"] for row, _ in evidence.values()}, {"assets"})

    def test_current_topic_outranks_a_stale_topic_in_the_same_candidate_set(self):
        candidates = [
            document("old", "Car loan interest and loan fees increase borrowing costs.", .74),
            document("current", "An emergency fund covers unexpected expenses.", .69),
            document("irrelevant", "A ticket covers access to a concert.", .31),
        ]
        combined = "emergency fund car loan interest borrowing costs"
        old, _ = select_evidence(candidates, combined, .35)
        new, _ = select_evidence(candidates, combined, .35, focus="What is an emergency fund?")
        self.assertEqual(next(iter(old.values()))[0]["id"], "old")
        self.assertEqual(next(iter(new.values()))[0]["id"], "current")
        self.assertNotIn("irrelevant", {row["id"] for row, _ in new.values()})
        self.assertIn("auto renewals", expand_query("How can I cut subscription costs?"))

    def test_global_context_limit_and_sentence_limit(self):
        matches = [document(str(i), " ".join(f"Grocery {i} item {n} " + "guide " * 41 + "." for n in range(5)), .8)
                   for i in range(8)]
        evidence, count = select_evidence(matches, "grocery guide", .35)
        self.assertLessEqual(count, 3)
        self.assertLessEqual(sum(len(text.encode()) for _, text in evidence.values()), MAX_EVIDENCE_BYTES)
