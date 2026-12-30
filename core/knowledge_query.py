"""Recognize educational topics and resolve short, unambiguous follow-ups."""

import re

TOPICS = {
    "emergency": re.compile(r"\b(?:emergency (?:funds?|reserves?)|rainy[- ]day (?:funds?|savings))\b", re.I),
    "inflation": re.compile(r"\b(?:inflation|purchasing power|buying power)\b", re.I),
    "compound": re.compile(r"\b(?:compound(?:ing)? interest|interest on interest)\b", re.I),
    "borrowing": re.compile(r"\b(?:loan|loans|borrowing|repayment schedules?)\b", re.I),
}
RECORD_REQUEST = re.compile(
    r"\b(?:from|in|according to|based on) (?:my |our |the )?(?:ledger|recorded transactions|(?:my |our )?records)\b"
    r"|\b(?:how much|what) (?:did|have|had) (?:i|we) (?:spend|spent|earn|earned|save|saved|pay|paid)\b"
    r"|\b(?:my|our) (?:(?:current|total|net|recorded|monthly|last month.s) )?"
    r"(?:income|expenses|spending|transactions|(?:\w+ ){0,3}balances?)\b",
    re.I,
)
GUIDANCE_REQUEST = re.compile(
    r"\b(?:should|could|can|explain|example|illustrat\w*|hypothetical|define|what if)\b", re.I,
)
YEARS = ("one first", "two second", "three third", "four fourth", "five fifth",
         "six sixth", "seven seventh", "eight eighth", "nine ninth", "ten tenth")
YEAR_PERIOD = re.compile(
    r"\b(?:(?P<count>\d+|{names})[- ]years?|year (?P<ordinal>\d+|{names}))\b".format(
        names="|".join(" ".join(YEARS).split())
    ), re.I,
)
EXAMPLE_VALUES = re.compile(r"₹\s*[\d,]+(?:\.\d+)?|\b\d+(?:\.\d+)?\s*%")
FOLLOW_UP_CUES = {
    "emergency": re.compile(r"(?:how long|how many months) (?:(?:would|will|does) )?(?:it|that|this) take", re.I),
    "inflation": re.compile(r"(?:what (?:is|was) (?:the )?)?(?:percent(?:age)? (?:increase|change)|how much more)", re.I),
    "borrowing": re.compile(r"which (?:one|option|schedule) (?:costs? more|is (?:more expensive|cheaper))", re.I),
}
PERIOD_FOLLOW_UP = re.compile(
    r"(?:(?:what (?:happens|happened|about|is the balance)|how much (?:is it|would it be)) )?"
    r"(?:(?:by|at) the end of |after |in )?(?:the )?(?:period)[?.!]*", re.I,
)
LIVE_VALUE = re.compile(r"\b(?:today(?:['’]s)?|right now|current|latest|actual)\b", re.I)


def education_topics(text):
    return {name for name, pattern in TOPICS.items() if pattern.search(text)}


def _follow_up_topics(text):
    text = re.sub(r"^(?:(?:and|then)\s+)+", "", text, flags=re.I).strip(" ?!.")
    topics = {name for name, cue in FOLLOW_UP_CUES.items() if cue.fullmatch(text)}
    if PERIOD_FOLLOW_UP.fullmatch(YEAR_PERIOD.sub("period", text)):
        topics.add("compound")
    return topics


def educational_follow_up(question, previous_questions):
    """Return a standalone question using only the contiguous user-question history."""
    if education_topics(question) or RECORD_REQUEST.search(question):
        return None
    requested = _follow_up_topics(question)
    asks_for_balance = bool(re.fullmatch(
        r"(?:and |then |what about |what is )?(?:the )?(?:final |ending )?balance[?.!]?", question, re.I,
    ))
    if not requested and not asks_for_balance:
        return None
    period = YEAR_PERIOD.search(question)
    for previous in reversed(previous_questions):
        topics = education_topics(previous)
        if len(topics) == 1:
            topic, = topics
            if topic == "compound" and (topic in requested or asks_for_balance):
                period = period or YEAR_PERIOD.search(previous)
                if not period:
                    return None
                inputs = " ".join(EXAMPLE_VALUES.findall(previous))
                return f"Compound interest example, {period[0]}: {question} {inputs}".strip()
            if topic in requested:
                context = {
                    "emergency": "Emergency fund example saving timeline",
                    "inflation": "Inflation grocery basket example percentage increase",
                    "borrowing": "Compare loan repayment schedules and the total costs",
                }[topic]
                return f"{context}: {question}"
            return None
        # Cross only another compatible follow-up, never an unrelated or mixed topic.
        earlier = _follow_up_topics(previous)
        if topics or not earlier.intersection(requested or {"compound"}):
            return None
        period = period or YEAR_PERIOD.search(previous)
    return None


def requests_live_value(question):
    """This static educational collection cannot supply rates or offers as of today."""
    topics = education_topics(question)
    if not LIVE_VALUE.search(question):
        return False
    return bool(
        ("inflation" in topics and re.search(r"\b(?:rate|percent(?:age)?|figure|cpi)\b", question, re.I))
        or ("borrowing" in topics and re.search(r"\b(?:offer|quote|rate|apr)\b", question, re.I))
    )
