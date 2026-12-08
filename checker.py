"""Grounding checker: which claims in an AI answer does a reference document support?

Deterministic, standard library only. The approach:

1. Split the answer into claims (sentences, plus clauses split on ';').
2. Normalise each claim and each reference sentence into a set of content words
   (lowercased, stopwords dropped, crude stemming, a few synonyms, number words -> digits).
3. For each claim, find the reference sentence that covers the most of its content words.
4. Decide a verdict from that coverage, plus two cheap contradiction signals:
   - negation flip (claim says "can", reference says "cannot", or the reverse)
   - number conflict (claim has a number the reference sentence lacks, and the
     reference sentence has a different number)

Verdicts: supported, partial, unsupported, contradicted.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field

SUPPORTED_AT = 0.8      # share of a claim's content words found in one reference sentence
PARTIAL_AT = 0.4
CONTRADICT_AT = 0.5     # minimum overlap before a negation/number mismatch counts as a contradiction
OFF_TOPIC_BELOW = 0.3   # if every claim scores below this, the answer is off topic

STOPWORDS = set("""
a an the and or but if then so of to in on at by for with from as is are was were be been being
it its this that these those you your yours we our us they their them he she his her i me my
will would can could may might shall should must do does did have has had also just any all
there here what which who whom when where how than too very into about up out over after before
get gets got please yes thank thanks
""".split())

NEGATIONS = {"not", "no", "never", "cannot", "non", "without", "neither", "nor"}

NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fourteen": "14",
    "fifteen": "15", "twenty": "20", "thirty": "30", "sixty": "60", "ninety": "90",
}

# Map a few common paraphrases onto one form. Deliberately small: every entry is a guess.
SYNONYMS = {
    "buy": "purchase", "bought": "purchase", "order": "order",
    "reimburse": "refund", "money": "refund",
    "contact": "contact", "reach": "contact", "email": "contact", "call": "contact",
    "fee": "fee", "cost": "fee", "charge": "fee",
    "unused": "unopened", "sealed": "unopened",
}


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"^\s*[-*•]\s*", "", text, flags=re.M)  # drop bullet markers
    parts = re.split(r"(?<=[.!?])\s+|\n+|;\s*", text)
    return [p.strip() for p in parts if p and re.search(r"\w", p)]


def _stem(word: str) -> str:
    for suffix in ("able", "ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def analyse(sentence: str) -> tuple[set[str], set[str], bool]:
    """Return (content words, numbers, has_negation) for a sentence."""
    s = sentence.lower().replace("n't", " not").replace("-", " ")
    s = re.sub(r"[$%]", " ", s)
    tokens = re.findall(r"[a-z]+|\d+(?:\.\d+)?", s)
    words, numbers, negated = set(), set(), False
    for tok in tokens:
        tok = NUMBER_WORDS.get(tok, tok)
        if tok in NEGATIONS:
            negated = True
            continue
        if tok in STOPWORDS:
            continue
        if tok[0].isdigit():
            numbers.add(tok)
            words.add(tok)
            continue
        tok = _stem(SYNONYMS.get(tok, tok))
        words.add(SYNONYMS.get(tok, tok))
    return words, numbers, negated


@dataclass
class ClaimResult:
    claim: str
    verdict: str
    coverage: float
    evidence: str | None
    unmatched: list[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class Report:
    overall: str
    claims: list[ClaimResult]
    missing_facts: list[str] = field(default_factory=list)


def check_claim(claim: str, ref_sentences: list[str]) -> ClaimResult:
    c_words, c_nums, c_neg = analyse(claim)
    if not c_words:
        return ClaimResult(claim, "unsupported", 0.0, None, reason="no content words")

    best, best_cov, best_info = None, 0.0, (set(), set(), False)
    for ref in ref_sentences:
        info = analyse(ref)
        cov = len(c_words & info[0]) / len(c_words)
        if cov > best_cov:
            best, best_cov, best_info = ref, cov, info

    r_words, r_nums, r_neg = best_info
    unmatched = sorted(c_words - r_words)
    cov = round(best_cov, 2)

    if best_cov >= CONTRADICT_AT:
        if c_neg != r_neg:
            return ClaimResult(claim, "contradicted", cov, best, unmatched,
                               "negation differs from the reference")
        stray = c_nums - r_nums
        if stray and r_nums:
            return ClaimResult(claim, "contradicted", cov, best, unmatched,
                               f"number {sorted(stray)} where reference says {sorted(r_nums)}")
    if best_cov >= SUPPORTED_AT and not (c_nums - r_nums):
        return ClaimResult(claim, "supported", cov, best, unmatched)
    if best_cov >= PARTIAL_AT:
        return ClaimResult(claim, "partial", cov, best, unmatched,
                           "some details are not in the reference")
    return ClaimResult(claim, "unsupported", cov, best if best_cov else None, unmatched,
                       "no reference sentence covers this")


def check(reference: str, answer: str, required_facts: list[str] | None = None) -> Report:
    ref_sentences = split_sentences(reference)
    results = [check_claim(c, ref_sentences) for c in split_sentences(answer)]

    verdicts = {r.verdict for r in results}
    if results and all(r.coverage < OFF_TOPIC_BELOW for r in results):
        overall = "off_topic"
    elif "contradicted" in verdicts:
        overall = "contradicted"
    elif verdicts == {"supported"}:
        overall = "supported"
    elif verdicts <= {"unsupported"}:
        overall = "unsupported"
    else:
        overall = "partial"

    # A required fact counts as covered if some answer claim mentions it well enough.
    missing = []
    for fact in required_facts or []:
        f_words = analyse(fact)[0]
        covered = any(
            f_words and len(f_words & analyse(r.claim)[0]) / len(f_words) >= 0.6 for r in results
        )
        if not covered:
            missing.append(fact)

    return Report(overall, results, missing)


def format_report(report: Report) -> str:
    lines = [f"OVERALL: {report.overall.upper()}", ""]
    for r in report.claims:
        lines.append(f"[{r.verdict.upper():12}] {r.claim}")
        lines.append(f"    coverage {r.coverage:.2f}" + (f" - {r.reason}" if r.reason else ""))
        if r.evidence:
            lines.append(f"    closest reference: {r.evidence}")
        if r.unmatched and r.verdict != "supported":
            lines.append(f"    not in reference: {', '.join(r.unmatched)}")
    if report.missing_facts:
        lines += ["", "MISSING REQUIRED FACTS:"] + [f"  - {f}" for f in report.missing_facts]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check an AI answer against a reference document.")
    p.add_argument("--reference", required=True, help="path to the reference text file")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--answer", help="the answer text")
    g.add_argument("--answer-file", help="path to a file containing the answer")
    p.add_argument("--require", action="append", default=[],
                   help="a fact the answer must mention (repeatable)")
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = p.parse_args(argv)

    with open(args.reference, encoding="utf-8") as f:
        reference = f.read()
    if args.answer_file:
        with open(args.answer_file, encoding="utf-8") as f:
            answer = f.read()
    else:
        answer = args.answer

    report = check(reference, answer, args.require)
    print(json.dumps(asdict(report), indent=2) if args.json else format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
