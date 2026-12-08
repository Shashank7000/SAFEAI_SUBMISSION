# claim-checker

Checks which claims in an AI-generated answer are backed by a reference document.
It's deterministic and uses only the Python standard library (3.10+).

## Usage

```
python checker.py --reference examples/policy.txt \
  --answer "Opened items can be returned within 14 days for store credit. We will also send you a free gift." \
  --require "contact support with their order number"
```

```
OVERALL: PARTIAL

[SUPPORTED   ] Opened items can be returned within 14 days for store credit.
    coverage 1.00
    closest reference: Opened items can be returned within 14 days and receive store credit only.
[UNSUPPORTED ] We will also send you a free gift.
    coverage 0.00 - no reference sentence covers this
    not in reference: free, gift, send

MISSING REQUIRED FACTS:
  - contact support with their order number
```

Options:

- `--answer TEXT` or `--answer-file PATH`: the answer to check (give one).
- `--require FACT`: a fact the answer must mention. You can repeat it.
- `--json`: print the report as JSON.

From Python: `from checker import check; report = check(reference_text, answer_text, required_facts)`.

## How it works

1. The answer is split into claims: sentences, bullet lines and `;` clauses.
2. Each claim and each reference sentence becomes a set of content words. The checker lowercases them, drops stopwords, applies crude stemming and a small synonym map, and turns number words into digits.
3. For each claim it finds the reference sentence that covers the largest share of the claim's words. That share is the claim's coverage.
4. It assigns a verdict:

| Verdict | Rule |
|---|---|
| `contradicted` | coverage ≥ 0.5, and either the negation differs (can vs. cannot) or the claim has a number where the reference sentence has a different one |
| `supported` | coverage ≥ 0.8 and no number missing from the reference |
| `partial` | coverage ≥ 0.4 |
| `unsupported` | otherwise |

The overall verdict is `off_topic` if every claim's coverage is below 0.3. Otherwise it's `contradicted` if any claim is, `supported` if all claims are, `unsupported` if none are supported or partial, and `partial` in every other case.

A `--require` fact counts as covered when some claim contains at least 60% of its content words.

The thresholds are constants at the top of `checker.py`.

## Tests

```
python -m unittest -v
```

The cases in `examples/cases.json` run against `examples/policy.txt`: supported, unsupported, mixed, contradicted by negation, contradicted by a number, off topic, and a missing required fact.

## Known limitations

This is word overlap, not understanding. Two failures are pinned in the `KnownLimitations` tests. Those tests pass *while the bug is present*, so if a change fixes one, its test fails: delete the test and update this section.

- **Paraphrases with different words are missed.** "You have a month to get your cash back" is a fair paraphrase of "30 days ... full refund", but the two share almost no words, so the claim isn't marked supported.
- **One wrong word in a mostly matching sentence slips through.** "Opened items can be returned within 30 days for a full refund" is wrong, because opened items get 14 days and store credit. But 7 of its 8 content words match the sentence about *unopened* items, and "opened" and "unopened" aren't treated as opposites, so it's marked supported.

Also:

- The synonym map is small and specific to this domain. Every entry is a guess.
- Negation is detected per sentence, not per clause. A sentence that has a negation anywhere can falsely "contradict" a claim without one.
- Each claim is matched against a single reference sentence. A claim that combines facts from two sentences scores as partial.

## What I'd change

I'd stop treating coverage as the main signal for `supported`. The opened/unopened case shows the danger: a claim can match 7 of 8 words and still be wrong, and the eighth word is the one that matters. A confident wrong answer usually looks like that, mostly right with one swapped qualifier, number or condition.

The change I'd make is to look at the *differences* between the claim and its closest reference sentence, not just the overlap. If the claim has a content word the reference sentence lacks, and the reference sentence has a word in the same slot that the claim lacks ("opened" vs. "unopened", "credit" vs. "refund"), that's a substitution. A substitution should block `supported` and push the claim to `partial` or `contradicted`. That generalises the number-conflict check that already exists. I'd test it on more cases where one word is swapped, because the current examples are too easy for that kind of error.
