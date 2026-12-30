"""Rank relevant local documents and build a bounded, unique evidence set."""

import re
from math import isfinite

from .knowledge_query import EXAMPLE_VALUES, YEAR_PERIOD, YEARS, education_topics

MAX_SOURCES = 3
MAX_EVIDENCE_BYTES = 1_200
DOCUMENT_BYTES = 450
STOP_WORDS = set(("a an and are as at be by can could did do does for from had has have how i in is it my "
                  "of on or our please should that the their them this to was we were what when where which why "
                  "will with would you your about tell explain difference between over also result").split())
EXPANSIONS = (
    (r"\brainy[- ]day\b", "emergency fund unexpected expenses"),
    (r"\bassets?\b.*\bliabilit(?:y|ies)\b|\bliabilit(?:y|ies)\b.*\bassets?\b", "ownership debts obligations"),
    (r"\b(?:reduce|cut|lower|trim)\b.*\b(?:expenses?|spend(?:ing)?|subscription costs?)\b",
     "discretionary spending recurring purchases"),
    (r"\b(?:subscriptions?|memberships?)\b", "recurring charges auto renewals"),
    (r"\b(?:envelope budget|envelope method|cash stuffing)\b", "spending categories allocate money"),
    (r"\b(?:take-home|take home) pay\b", "net income deductions"),
)


def _terms(text):
    result = set()
    for word in re.findall(r"[^\W\d_]+", text.casefold()):
        if word in STOP_WORDS or len(word) < 3:
            continue
        if len(word) > 5 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        result.add(word)
    return result


def expand_query(text):
    hints = [hint for pattern, hint in EXPANSIONS if re.search(pattern, text, re.IGNORECASE)]
    return " ".join([text, *hints])


def _fingerprint(text):
    return tuple(re.findall(r"\w+", text.casefold()))



ACTION_QUESTION = re.compile(r"\bhow (?:can|could|do|should) (?:i|we|you)\b|\b(?:how to|steps? to)\b", re.I)
MECHANISM_QUESTION = re.compile(r"\b(?:(?:explain|describe) (?:how|why)|(?:how|why) (?:does|do|can|could|would))\b", re.I)
DIVERSIFICATION = re.compile(r"\b(?:diversif\w*|spread(?:ing)? (?:your )?investments)\b", re.I)
CONCENTRATION = re.compile(
    r"\b(?:concentration(?: risk)?|reliance|dependen\w*|single (?:investment|holding|asset)"
    r"|(?:reduc\w*|lower\w*) (?:investment )?risk)\b", re.I,
)
SPREAD_HOLDINGS = re.compile(r"\b(?:spread(?:ing|s)?|distribut(?:e|es|ing))\b.*\b(?:investments|holdings|assets|companies)\b", re.I)
DEPEND_LESS = re.compile(
    r"\b(?:depends? less|rel(?:y|ies) less|less (?:dependent|reliant))\b.*\b(?:single|one)\b", re.I,
)
LOSSES_REMAIN_POSSIBLE = re.compile(
    r"\b(?:losses? (?:are|is) (?:still )?possible|(?:does|do) not (?:eliminate|prevent|guarantee against) (?:investment )?losses?)\b",
    re.I,
)
CREDENTIALS = (re.compile(r"\b(?:otps?|one[- ]time passwords?)\b", re.I), re.compile(r"\bpins?\b", re.I))
SHARE_CREDENTIALS = r"(?:share|give|tell|disclose|reveal|send|provide|read out)"
CREDENTIAL_SHARING_QUESTION = re.compile(r"\b(?:should|can|may|must|safe|okay|allowed)\b.*\b" + SHARE_CREDENTIALS, re.I)
CREDENTIAL_PRIVACY = re.compile(
    r"^(?:(?:never|do not|don['’]t)\s+" + SHARE_CREDENTIALS + r"\b|keep\b.+\b(?:private|secret|confidential)\b)", re.I,
)
BUILD_EMERGENCY_FUND = re.compile(r"\b(?:build|start|create|grow|set up|save for)\b", re.I)
MONEY = r"₹\s*[\d,]+(?:\.\d+)?"
REPAYMENT_SCHEDULE = re.compile(r"\binstall?ments?\s+of\s+" + MONEY + r"\s+total[s]?\s+" + MONEY, re.I)
REPAYMENT_DIFFERENCE = re.compile(r"\blower install?ment costs?\s+" + MONEY + r"\s+more overall\b", re.I)


def _year_period(text):
    match = YEAR_PERIOD.search(text.casefold())
    if match:
        name = match.group("count") or match.group("ordinal")
        if name.isdecimal():
            return int(name)
        return next(number for number, names in enumerate(YEARS, 1) if name in names.split())
    return None


def _saving_action(sentences):
    # Prefer an explicit saving step that stands alone, without an illustrative amount.
    for number, sentence in enumerate(sentences, 1):
        if re.search(r"^(?:give|include|allocate|earmark|set aside|budget for)\b", sentence, re.I) and (
            re.search(r"\bsav(?:e|ing|ings)\b", sentence, re.I)
            and re.search(r"\b(?:budgets?|monthly|regular(?:ly)?)\b", sentence, re.I)
            and not re.search(MONEY, sentence)
        ):
            return (number,)
    return ()


def _credential_privacy_instruction(sentences, credentials):
    for number, sentence in enumerate(sentences, 1):
        if (CREDENTIAL_PRIVACY.search(sentence) and all(word.search(sentence) for word in credentials)
                and not re.search(r"\b(?:except|unless|but)\b", sentence, re.I)):
            return (number,)
    return ()


def _compound_result(sentences, period, example_values, compare_simple):
    if "compound" not in education_topics(" ".join(sentences)):
        return ()
    for index, sentence in enumerate(sentences):
        if (_year_period(sentence) != period or re.search(r"\bsimple interest\b", sentence, re.I)
                or not re.search(r"\b(?:balance|becomes|grows to|reaches|amounts to)\b.*" + MONEY, sentence, re.I)):
            continue
        # Keep the principal and rate with a result that builds on the preceding year.
        numbers = (index + 1,)
        if index and _year_period(sentences[index - 1]) == period - 1:
            numbers = (index, index + 1)
        # A worked example with different inputs cannot answer the requested calculation.
        context = " ".join(sentences[number - 1] for number in numbers)
        context_values = _example_values(context)
        if not example_values <= context_values:
            continue
        if compare_simple:
            if index + 1 >= len(sentences):
                continue
            comparison = sentences[index + 1]
            if not (re.search(r"\bsimple interest\b.*" + MONEY, comparison, re.I)
                    and _year_period(comparison) == period):
                continue
            numbers += (index + 2,)
        return numbers
    return ()


def _repayment_comparison(sentences):
    # Keep both schedules and their stated conclusion from a single worked example.
    for index in range(2, len(sentences)):
        if (REPAYMENT_DIFFERENCE.search(sentences[index])
                and REPAYMENT_SCHEDULE.search(sentences[index - 2])
                and REPAYMENT_SCHEDULE.search(sentences[index - 1])
                and sentences[index - 2] != sentences[index - 1]):
            return (index - 1, index, index + 1)
    return ()


def _paired_example(sentences, setup, result):
    for index, (first, second) in enumerate(zip(sentences, sentences[1:]), 1):
        if setup.search(first) and result.search(second):
            return (index, index + 1)
    return ()


EMERGENCY_TARGET = re.compile(r"\b(?:illustration|example)\b.*\breserve\b.*" + MONEY, re.I)
EMERGENCY_TIMELINE = re.compile(r"\b(?:setting aside|saving)\b.*" + MONEY + r".*\b\d+\s+months\b", re.I)
BASKET_PRICES = re.compile(r"\b(?:illustration|example)\b.*" + MONEY + r".*" + MONEY, re.I)
BASKET_CHANGE = re.compile(r"\bbasket\b.*\d+(?:\.\d+)?\s*%.*" + MONEY, re.I)


def _required_example(sentences, topic, setup, result, question):
    if topic not in education_topics(" ".join(sentences)):
        return ()
    numbers = _paired_example(sentences, setup, result)
    if numbers and _example_values(question) <= _example_values(" ".join(sentences[n - 1] for n in numbers)):
        return numbers
    return ()


def _emergency_example(sentences, question=""):
    return _required_example(sentences, "emergency", EMERGENCY_TARGET, EMERGENCY_TIMELINE, question)


def _example_values(text):
    return {value.replace(" ", "") for value in EXAMPLE_VALUES.findall(text)}


def supports_question(question, row, quote, query_vector, embed):
    """Check quoted evidence, using semantic similarity plus a close-text fallback."""
    topics = education_topics(question)
    if topics and not topics.intersection(education_topics(row["content"])):
        return False
    vector = embed(quote)
    # Production MiniLM outputs unit-normalized embeddings.
    score = sum(left * right for left, right in zip(query_vector, vector, strict=True))
    if not isfinite(score):
        return False
    if score >= .45:
        return True
    # Short excerpts can score lower despite covering almost all of the question.
    terms = _terms(question) - {"example", "explain", "mean", "work", "worked", "detail", "please"}
    overlap = terms & _terms(quote)
    return score >= .32 and len(overlap) >= 2 and len(overlap) / len(terms) >= .67


def _mechanism_with_qualification(sentences, action, effect, qualification):
    """Require the action and its effect to be connected, with the caveat from the same passage."""
    mechanism = next((n for n, sentence in enumerate(sentences, 1)
                      if action.search(sentence) and effect.search(sentence)), None)
    caveat = next((n for n, sentence in enumerate(sentences, 1) if qualification.search(sentence)), None)
    if mechanism is None or caveat is None:
        return ()
    return tuple(sorted({mechanism, caveat}))


def _answer_requirement(question):
    topics = education_topics(question)
    if MECHANISM_QUESTION.search(question) and DIVERSIFICATION.search(question) and CONCENTRATION.search(question):
        return lambda sentences: _mechanism_with_qualification(
            sentences, SPREAD_HOLDINGS, DEPEND_LESS, LOSSES_REMAIN_POSSIBLE,
        )
    if re.search(r"\bupi\b", question, re.I) and CREDENTIAL_SHARING_QUESTION.search(question):
        credentials = tuple(word for word in CREDENTIALS if word.search(question))
        if credentials:
            return lambda sentences: _credential_privacy_instruction(sentences, credentials)
    if "emergency" in topics and re.search(r"\b(?:example|illustrat\w*|how long|timeline|how many months)\b", question, re.I):
        return lambda sentences: _emergency_example(sentences, question)
    if ACTION_QUESTION.search(question):
        if re.search(r"\bbudget", question, re.I) and re.search(r"\b(?:emergency|rainy[- ]day)\b", question, re.I):
            return _saving_action
        if "emergency" in topics and BUILD_EMERGENCY_FUND.search(question):
            # Illustrate the process without treating the user's stated spending as a saving target.
            return _emergency_example
    if "inflation" in topics and (
        re.search(r"\b(?:example|illustrat\w*)\b", question, re.I)
        or re.search(r"\bbasket\b", question, re.I)
        and re.search(r"\b(?:how much|what happened|how did|what percent)", question, re.I)
    ):
        return lambda sentences: _required_example(sentences, "inflation", BASKET_PRICES, BASKET_CHANGE, question)
    if "compound" in topics and (period := _year_period(question)):
        values = _example_values(question)
        compare_simple = bool(re.search(r"\bsimple interest\b", question, re.I))
        return lambda sentences: _compound_result(sentences, period, values, compare_simple)
    if re.search(r"\b(?:loans?|borrowing|repayments?)\b", question, re.I):
        lower_installment = re.search(r"\b(?:lower|smaller)\b.*\binstall?ments?\b", question, re.I)
        comparison = re.search(r"\b(?:compare|difference between)\b", question, re.I)
        mentions_totals = re.search(r"\b(?:costs?|overall|totals?|repayments?)\b", question, re.I)
        if (lower_installment or comparison) and mentions_totals:
            return _repayment_comparison
    return None


def select_evidence(matches, query, cutoff, *, focus=""):
    evidence, count, _ = select_answer_evidence(matches, query, cutoff, focus=focus)
    return evidence, count


def select_answer_evidence(matches, query, cutoff, *, focus=""):
    """Return bounded evidence and the exact excerpts required for a recognized question."""
    requirement = _answer_requirement(focus or query)
    required_ids = None if requirement is None else ()
    terms = _terms(query)
    focal_terms = _terms(focus) - {"more", "detail", "work", "example", "please"}
    eligible = []
    for match in matches:
        similarity = match["similarity"]
        document_terms = _terms(match["content"])
        overlap = terms & document_terms
        if similarity < cutoff or (not overlap and similarity < min(1.0, cutoff + 0.22)):
            continue
        score = similarity + 0.08 * len(overlap) / max(1, len(terms))
        if focal_terms:
            score += 0.14 * len(focal_terms & document_terms) / len(focal_terms)
        eligible.append((score, match))
    strongest = max((match["similarity"] for _, match in eligible), default=cutoff)
    relative_floor = max(cutoff, strongest - 0.23)
    eligible = [(score, match) for score, match in eligible if match["similarity"] >= relative_floor]
    eligible.sort(key=lambda item: (-item[0], -item[1]["similarity"], item[1]["id"]))

    evidence = {}
    remaining = MAX_EVIDENCE_BYTES
    seen_documents, seen_sentences = set(), set()
    source_number = 0
    for _, match in eligible:
        signature = _fingerprint(match["content"])
        if signature in seen_documents:
            continue
        seen_documents.add(signature)
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(match["content"].split()))
        required = requirement(sentences) if requirement and not required_ids else ()
        ranks = []
        for number, sentence in enumerate(sentences, 1):
            words = _terms(sentence)
            ranks.append((number not in required, -len(focal_terms & words), -len(terms & words), number, sentence))
        ranked = [(number, sentence) for _, _, _, number, sentence in sorted(ranks)]
        source_bytes = DOCUMENT_BYTES
        selected = {}
        for number, sentence in ranked:
            size = len(sentence.encode("utf-8"))
            fingerprint = _fingerprint(sentence)
            if fingerprint in seen_sentences or not 12 <= size <= min(380, source_bytes, remaining):
                continue
            selected[number] = sentence
            seen_sentences.add(fingerprint)
            source_bytes -= size
            remaining -= size
            if len(selected) == 3:
                break
        if selected:
            source_number += 1
            for number, sentence in sorted(selected.items()):
                evidence[f"S{source_number}.{number}"] = (match, sentence)
            if required and all(number in selected for number in required):
                required_ids = tuple(f"S{source_number}.{number}" for number in required)
            if source_number == MAX_SOURCES:
                break
    return evidence, source_number, required_ids
