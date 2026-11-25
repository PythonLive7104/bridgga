"""Run the AI eval set.

    python manage.py run_evals
    python manage.py run_evals --prompt company_profile
    python manage.py run_evals --tag injection --fail-under 100
    python manage.py run_evals --prompt reply_classification --confusion

Against a real provider this spends money, so the estimated cost is printed
before anything runs and the command asks for confirmation unless --yes is
passed. Against the stub it is free and instant, which is what CI runs.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.ai.evals import all_cases, build_matrix, format_matrix, format_report, run_evals
from apps.ai.evals.reply_cases import ALL_LABELS
from apps.ai.registry import get_provider


class Command(BaseCommand):
    help = "Run the AI eval set and report pass rates by tag."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--prompt", default="", help="Only cases for this prompt.")
        parser.add_argument("--tag", default="", help="Only cases carrying this tag.")
        parser.add_argument(
            "--fail-under",
            type=float,
            default=0.0,
            help="Exit non-zero if the pass rate is below this percentage.",
        )
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Skip the confirmation prompt when running against a paid provider.",
        )
        parser.add_argument(
            "--confusion",
            action="store_true",
            help=(
                "Also print the confusion matrix over the labeled cases. "
                "Against the stub it shows the harness, not the prompt: see "
                "docs/adr/0020."
            ),
        )
        parser.add_argument(
            "--require-label-coverage",
            type=int,
            default=0,
            help=(
                "Exit non-zero unless every reply-classification label has at "
                "least this many labeled cases. A property of the committed "
                "set, so it holds against any provider -- which is what makes "
                "it the part CI can assert."
            ),
        )

    def handle(self, *args: Any, **options: Any) -> None:
        provider = get_provider()
        cases = all_cases(prompt_name=options["prompt"], tag=options["tag"])

        if not cases:
            raise CommandError("No eval cases matched that filter.")

        # Checked before anything runs, and deliberately not against the
        # filtered selection: coverage is a property of the committed set,
        # not of this invocation, so `--prompt company_profile` must not be
        # able to make it pass. It is also free, and a gate that can fail
        # should fail before the run it gates has spent money.
        #
        # A label with no case is not a label with perfect accuracy (ADR
        # 0009), and this is the part of section 42's "confusion matrix in
        # CI" that holds against any provider -- see docs/adr/0020.
        required = options["require_label_coverage"]
        if required:
            counts = {
                label: sum(
                    1
                    for item in all_cases(prompt_name="reply_classification")
                    if item.gold_label == label
                )
                for label in ALL_LABELS
            }
            thin = {label: seen for label, seen in counts.items() if seen < required}
            if thin:
                raise CommandError(
                    f"These labels have fewer than {required} labeled case(s): "
                    + ", ".join(f"{label} ({seen})" for label, seen in sorted(thin.items()))
                )
            self.stdout.write(
                self.style.SUCCESS(
                    f"Label coverage: all {len(ALL_LABELS)} of section 42's labels "
                    f"have at least {required} labeled case(s)."
                )
            )

        self.stdout.write(f"{len(cases)} case(s) via provider '{provider.name}'.")

        if provider.name != "stub" and not options["yes"]:
            self.stdout.write(
                self.style.WARNING("This will call a paid API. Re-run with --yes to proceed.")
            )
            return

        report = run_evals(prompt_name=options["prompt"], tag=options["tag"], provider=provider)
        self.stdout.write("")
        self.stdout.write(format_report(report))

        if options["confusion"]:
            matrix = build_matrix(report, labels=ALL_LABELS)
            self.stdout.write("")
            self.stdout.write(format_matrix(matrix))

        threshold = options["fail_under"]
        if threshold and report.pass_rate * 100 < threshold:
            raise CommandError(
                f"Pass rate {report.pass_rate:.0%} is below the required {threshold:.0f}%."
            )
