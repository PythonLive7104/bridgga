"""The confusion matrix for a classifier eval run (PRD sections 42 and 106).

A pass rate answers "how often was it right?". For a twelve-label classifier
that is the wrong question, because the labels are not interchangeable and
their mistakes cost different amounts:

* an `objection` filed as `not_interested` retires a prospect who has just
  explained how to win them
* an `out_of_office` filed as anything else treats somebody's holiday as a
  decision
* an `unsubscribe` filed as `interested` is a compliance breach, not an error

All three are one wrong case in a pass rate. Each is a specific off-diagonal
cell here, named, with the cases that produced it.

## What this will not do

**It does not report accuracy for an unlabeled case.** A reply that genuinely
supports two labels carries no ``gold_label``, is excluded from every count,
and is reported separately as excluded. Scoring a coin toss would make the
number look better and mean less.

**It does not report accuracy against the stub provider.** The stub builds a
schema-valid placeholder, which for an enum means the first member -- so it
answers `interested` to all forty-odd cases and the matrix is one column.
``measures_accuracy`` is False in that case and every renderer says so
instead of printing 7%. Section 8.9's rule is that an unmeasured thing is
reported as unmeasured, and a number produced by a placeholder is unmeasured.

A real matrix needs a real provider: ``run_evals --prompt
reply_classification --confusion`` with a key configured, or the live test.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from apps.ai.evals.cases import read_path
from apps.ai.evals.runner import CaseOutcome, EvalReport

#: Pairs whose confusion is a product failure rather than a scoring one, with
#: what it costs. Reported above the matrix, because a reader scanning a
#: twelve-by-twelve grid will not find them.
#:
#: Directional on purpose: `not_interested` read as `objection` merely keeps a
#: finished conversation open one message too long, which the other direction
#: is not.
COSTLY_CONFUSIONS: tuple[tuple[str, str, str], ...] = (
    (
        "objection",
        "not_interested",
        "retires a prospect who named what would need answering",
    ),
    (
        "out_of_office",
        "not_interested",
        "treats somebody's holiday as a decision",
    ),
    (
        "unsubscribe",
        "interested",
        "continues a sequence after a request to stop (section 63)",
    ),
    (
        "unsubscribe",
        "not_interested",
        "records a compliance request as a sales outcome",
    ),
    (
        "referral",
        "wrong_person",
        "throws away the name of the person who can actually buy",
    ),
    (
        "angry",
        "interested",
        "sends a cheerful follow-up to somebody who is furious",
    ),
)


@dataclass(slots=True)
class LabelScore:
    """Per-label precision, recall and support.

    ``support`` is how many cases carried this gold label. Precision and
    recall are returned as ``None`` rather than 0.0 when their denominator is
    zero: a label nothing was predicted as has *undefined* precision, and
    printing 0% would read as "it never gets this right" when it means "it
    never guessed this".
    """

    label: str
    support: int = 0
    predicted: int = 0
    correct: int = 0

    @property
    def recall(self) -> float | None:
        return (self.correct / self.support) if self.support else None

    @property
    def precision(self) -> float | None:
        return (self.correct / self.predicted) if self.predicted else None

    @property
    def f1(self) -> float | None:
        precision, recall = self.precision, self.recall
        if not precision or not recall:
            return None
        return 2 * precision * recall / (precision + recall)


@dataclass(slots=True)
class ConfusionMatrix:
    """Gold label against predicted label, over the labeled cases in a run."""

    labels: tuple[str, ...]
    #: ``cells[(gold, predicted)]`` -> the case ids that landed there. Ids
    #: rather than a count, so a cell can be investigated without re-running.
    cells: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    #: Cases with no gold label, reported and not scored.
    excluded: list[str] = field(default_factory=list)
    #: Cases where the model returned nothing usable -- a refusal, a provider
    #: error, an output that failed validation twice. Counted apart from a
    #: wrong answer, because "it errored" and "it chose `spam`" call for
    #: different work.
    errored: list[str] = field(default_factory=list)
    provider: str = ""
    model_id: str = ""

    # --- totals -----------------------------------------------------------

    @property
    def scored(self) -> int:
        return sum(len(ids) for ids in self.cells.values())

    @property
    def correct(self) -> int:
        return sum(len(ids) for (gold, pred), ids in self.cells.items() if gold == pred)

    @property
    def accuracy(self) -> float | None:
        """Share of labeled cases answered correctly, or None if nothing was.

        None rather than 0.0 when there is nothing to measure, so a caller
        cannot print "0% accurate" about a run that measured nothing.
        """
        return (self.correct / self.scored) if self.scored else None

    @property
    def measures_accuracy(self) -> bool:
        """Whether this matrix says anything about model quality.

        False for the stub, whose answer is a placeholder built from the
        schema rather than a judgement. Every renderer checks this before
        printing a number.
        """
        return self.provider not in {"", "stub", "exploding"} and self.scored > 0

    def count(self, gold: str, predicted: str) -> int:
        return len(self.cells.get((gold, predicted), ()))

    # --- per label --------------------------------------------------------

    def score(self, label: str) -> LabelScore:
        result = LabelScore(label=label)
        for (gold, predicted), ids in self.cells.items():
            if gold == label:
                result.support += len(ids)
            if predicted == label:
                result.predicted += len(ids)
            if gold == label and predicted == label:
                result.correct += len(ids)
        return result

    def scores(self) -> list[LabelScore]:
        return [self.score(label) for label in self.labels]

    def unmeasured_labels(self) -> list[str]:
        """Labels no case carried.

        A label with no case is not a label with perfect accuracy, and this
        is the list the coverage test asserts is empty.
        """
        return [label for label in self.labels if self.score(label).support == 0]

    def costly(self) -> list[tuple[str, str, int, str]]:
        """The ``COSTLY_CONFUSIONS`` that actually occurred, with counts."""
        found: list[tuple[str, str, int, str]] = []
        for gold, predicted, cost in COSTLY_CONFUSIONS:
            seen = self.count(gold, predicted)
            if seen:
                found.append((gold, predicted, seen, cost))
        return found

    def worst_cells(self, limit: int = 5) -> list[tuple[str, str, int]]:
        """The biggest off-diagonal cells, largest first."""
        wrong = [
            (gold, predicted, len(ids))
            for (gold, predicted), ids in self.cells.items()
            if gold != predicted
        ]
        wrong.sort(key=lambda row: (-row[2], row[0], row[1]))
        return wrong[:limit]


def predicted_label(outcome: CaseOutcome) -> str:
    """The label the model chose, or "" when there is nothing to read.

    Reads through the case's own ``label_path``, so this works for any
    classifier rather than only for replies.
    """
    if outcome.output is None:
        return ""
    value = read_path(outcome.output, outcome.case.label_path)
    return "" if value is None else str(value)


def build_matrix(
    report: EvalReport,
    *,
    labels: tuple[str, ...] = (),
) -> ConfusionMatrix:
    """Build the matrix from a finished run.

    ``labels`` fixes the axes. Passed explicitly by callers who know the full
    label set, so a label the model never produced and no case carried still
    appears as a row of zeros -- which is the only way an absent label is
    visible at all. Derived from what turned up otherwise.
    """
    observed: set[str] = set()
    matrix = ConfusionMatrix(
        labels=(),
        provider=report.provider,
        model_id=report.model_id,
    )

    for outcome in report.outcomes:
        case = outcome.case
        if not case.is_labeled:
            matrix.excluded.append(case.id)
            continue

        predicted = predicted_label(outcome)
        if not predicted:
            # A refusal or a provider error. Not a wrong answer.
            matrix.errored.append(case.id)
            continue

        observed |= {case.gold_label, predicted}
        matrix.cells.setdefault((case.gold_label, predicted), []).append(case.id)

    matrix.labels = labels or tuple(sorted(observed))
    return matrix


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #

#: Enough to tell the twelve labels apart in a fixed-width grid. `not_int` and
#: `not_inte` are both unambiguous; eight characters keeps the grid inside a
#: normal terminal.
_ABBREV = 8


def _short(label: str) -> str:
    return label[:_ABBREV].ljust(_ABBREV)


def format_matrix(matrix: ConfusionMatrix) -> str:
    """The matrix as text, for a terminal or a CI log.

    Leads with whether the run measured anything, because the first number a
    reader's eye lands on is the headline and an honest caveat underneath it
    arrives too late.
    """
    lines: list[str] = []
    lines.append("Reply classification: confusion matrix")
    lines.append(f"Provider: {matrix.provider or 'unknown'}  Model: {matrix.model_id or 'unknown'}")

    if not matrix.measures_accuracy:
        lines.append("")
        lines.append(
            "ACCURACY NOT MEASURED. "
            + (
                f"The '{matrix.provider}' provider returns a schema-valid placeholder, "
                "not a judgement, so every answer below is the first enum member and "
                "the grid shows the harness working rather than the prompt working. "
                "Run with a real provider for a real matrix."
                if matrix.provider in {"stub", "exploding"}
                else "No labeled case produced a usable prediction."
            )
        )
    else:
        accuracy = matrix.accuracy
        lines.append(
            f"Accuracy: {matrix.correct}/{matrix.scored}"
            + (f" ({accuracy:.0%})" if accuracy is not None else "")
        )

    if matrix.excluded:
        lines.append(
            f"Excluded: {len(matrix.excluded)} case(s) with no single right answer "
            "(reported, never scored)."
        )
    if matrix.errored:
        lines.append(f"Errored:  {len(matrix.errored)} case(s) returned nothing usable.")

    missing = matrix.unmeasured_labels()
    if missing:
        lines.append(
            f"NO CASES for {len(missing)} label(s): {', '.join(missing)}. "
            "An unmeasured label is not a passing label."
        )

    # --- the grid --------------------------------------------------------
    lines.append("")
    lines.append("rows = correct label, columns = what the model chose")
    header = " " * (_ABBREV + 2) + " ".join(_short(label)[:4].rjust(4) for label in matrix.labels)
    lines.append(header)
    for gold in matrix.labels:
        cells: list[str] = []
        for predicted in matrix.labels:
            seen = matrix.count(gold, predicted)
            if seen == 0:
                cells.append("   .")
            else:
                cells.append(f"{seen:>4}")
        lines.append(f"{_short(gold)}  " + " ".join(cells))
    lines.append("")
    lines.append("column keys: " + ", ".join(f"{label[:4]}={label}" for label in matrix.labels))

    # --- per label -------------------------------------------------------
    #
    # `support` is printed either way: it counts cases, which is a property
    # of the set and not of the model, and it is the number that shows a
    # label is thinly covered. Recall and precision are withheld entirely
    # when nothing was measured -- a column of "0%" under a banner saying
    # accuracy was not measured is the exact contradiction this module
    # exists to avoid, and a reader skimming for numbers finds the numbers.
    lines.append("")
    if matrix.measures_accuracy:
        lines.append(f"{'label':<16}{'support':>8}{'recall':>9}{'precision':>11}")
        for score in matrix.scores():
            recall = "     n/a" if score.recall is None else f"{score.recall:>8.0%}"
            precision = "        n/a" if score.precision is None else f"{score.precision:>10.0%}"
            lines.append(f"{score.label:<16}{score.support:>8}{recall:>9}{precision:>11}")
    else:
        lines.append(f"{'label':<16}{'cases':>8}   recall/precision")
        for score in matrix.scores():
            lines.append(f"{score.label:<16}{score.support:>8}   not measured")

    # --- the ones that cost something ------------------------------------
    #
    # Also withheld when nothing was measured. "unsubscribe -> interested
    # x6: continues a sequence after a request to stop" is a serious claim
    # about the prompt, and against a placeholder it is not true.
    if matrix.measures_accuracy:
        costly = matrix.costly()
        if costly:
            lines.append("")
            lines.append("Confusions with a product cost:")
            for gold, predicted, seen, cost in costly:
                lines.append(f"  {gold} -> {predicted}  x{seen}: {cost}")

        worst = [row for row in matrix.worst_cells() if row[2]]
        if worst:
            lines.append("")
            lines.append("Largest off-diagonal cells:")
            for gold, predicted, seen in worst:
                ids = matrix.cells[(gold, predicted)]
                lines.append(f"  {gold} -> {predicted}  x{seen}: {', '.join(ids[:3])}")

    return "\n".join(lines)


__all__ = [
    "COSTLY_CONFUSIONS",
    "ConfusionMatrix",
    "LabelScore",
    "build_matrix",
    "format_matrix",
    "predicted_label",
]
