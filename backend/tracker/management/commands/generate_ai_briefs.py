"""Generate the AI executive brief for every paper that has not got one.

Two things stop a brief, and both are answered here rather than one paper at a
time in the UI:

* **Names SCDMS could not hide.** The outbound check refuses anything that
  still reads like a person's name. On scanned PSC forms most of what it
  catches is not a person at all — "Highest Qualification", "Messenger
  Driver", "Salary Grade" — and adding those to 'Names to mask' would be
  actively wrong: every word of a listed name is dropped from the ordinary-word
  vocabulary, so masking a job title makes the detector fire on far more papers
  and blanks those words out of the briefs. So the blockers are classified
  first (``privacy.classify_candidates``): real names go to 'Names to mask',
  form labels and job titles go to 'Words that are not names'.
* **The AI service was unreachable.** Outbound connections from this host are
  cut from about 5pm until the morning, which is how a dozen papers ended up
  holding "[Errno 101] Network is unreachable" instead of a brief. Those need
  nothing but a retry inside working hours.

    python manage.py generate_ai_briefs --dry-run     # what it would change
    python manage.py generate_ai_briefs               # clear blockers, generate
    python manage.py generate_ai_briefs --all --queue # everything, via Celery
"""

from django.core.management.base import BaseCommand

from tracker.models import Submission


FAILURE_MARKERS = (
    "could not be generated",
    "not generated",
    "Not sent to the AI service",
)


def _looks_failed(summary: str) -> bool:
    return any(marker in (summary or "") for marker in FAILURE_MARKERS)


class Command(BaseCommand):
    help = "Generate missing or failed AI briefs, clearing the name blockers first."

    def add_arguments(self, parser):
        parser.add_argument(
            "--all", action="store_true",
            help="Every non-test paper, not only those missing a brief or holding an error.",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Report the blockers and how each would be classified; change nothing.",
        )
        parser.add_argument(
            "--queue", action="store_true",
            help="Hand each brief to Celery instead of generating it here.",
        )
        parser.add_argument(
            "--no-add-names", action="store_true",
            help="Clear the form-label blockers only; leave real names for a human.",
        )
        parser.add_argument(
            "--no-tidy", action="store_true",
            help="Leave 'Names to mask' as it is. By default the form labels already in it are "
                 "moved to 'Words that are not names', which is what unblocks most papers.",
        )
        parser.add_argument("--limit", type=int, default=0, help="Stop after this many papers.")
        parser.add_argument(
            "--min-papers", type=int, default=3,
            help="A capitalised word recurring across this many papers is a label, not a name (default 3).",
        )
        parser.add_argument("--reference", action="append", default=[], help="Only these reference numbers.")

    def handle(self, *args, **options):
        from tracker.ai import privacy
        from tracker.tasks import (
            SUBMISSION_BRIEF_INSTRUCTION, build_submission_brief_context,
            generate_submission_brief, queue_submission_brief,
        )

        dry = options["dry_run"]
        papers = Submission.objects.filter(is_test=False).order_by("reference_number")
        if options["reference"]:
            papers = papers.filter(reference_number__in=options["reference"])
        papers = list(papers)
        if not options["all"] and not options["reference"]:
            papers = [
                p for p in papers
                if not p.ai_brief_processed or not (p.ai_brief_summary or "").strip()
                or _looks_failed(p.ai_brief_summary)
            ]
        if options["limit"]:
            papers = papers[: options["limit"]]
        if not papers:
            self.stdout.write(self.style.SUCCESS("Every paper already has a brief."))
            return

        self.stdout.write(f"Papers to work on: {len(papers)}")
        if not privacy.ai_master_enabled():
            self.stdout.write(self.style.WARNING(
                "AI is switched off (AI_ENABLED) — briefs would only record that. Stopping."
            ))
            return

        # One pass to read the papers, so the classifier can judge a candidate
        # against the whole corpus rather than the paper it appears on.
        contexts: dict[int, str] = {}
        blockers: dict[int, list[str]] = {}
        for paper in papers:
            context = build_submission_brief_context(paper)
            contexts[paper.id] = context
            blockers[paper.id] = privacy.blocked_name_candidates(
                SUBMISSION_BRIEF_INSTRUCTION, f"Submission context:\n\n{context}",
            )

        # The list of names is tidied first: while a form label sits in it, every
        # word of that label is struck out of the ordinary-word vocabulary, so the
        # detector keeps flagging those words on other papers.
        if not options["no_tidy"]:
            tidy = privacy.tidy_extra_names(corpus=contexts.values(), min_papers=options["min_papers"])
            if tidy["move_to_vocabulary"] or tidy["trimmed"]:
                self.stdout.write("")
                self.stdout.write(self.style.MIGRATE_HEADING("Tidying 'Names to mask':"))
                for phrase in tidy["move_to_vocabulary"]:
                    self.stdout.write(f"    → not a name, moving to the vocabulary: {phrase}")
                for phrase in tidy["trimmed"]:
                    self.stdout.write(f"    → trimming the labels off: {phrase}")
                if not dry:
                    privacy.replace_extra_names(tidy["keep"])
                    privacy.add_extra_vocabulary(tidy["move_to_vocabulary"])
                    self.stdout.write(self.style.SUCCESS(
                        f"  Kept {len(tidy['keep'])} name(s); moved {len(tidy['move_to_vocabulary'])} "
                        "label(s) out of the mask list."
                    ))
                    # The vocabulary has changed, so what still blocks each paper has too.
                    blockers = {
                        paper.id: privacy.blocked_name_candidates(
                            SUBMISSION_BRIEF_INSTRUCTION, f"Submission context:\n\n{contexts[paper.id]}",
                        )
                        for paper in papers
                    }

        all_candidates: list[str] = []
        for found in blockers.values():
            for candidate in found:
                if candidate not in all_candidates:
                    all_candidates.append(candidate)

        names, not_names = privacy.classify_candidates(
            all_candidates, corpus=contexts.values(), min_papers=options["min_papers"],
        )
        if options["no_add_names"]:
            names = []

        self.stdout.write("")
        self.stdout.write(f"Blockers found: {len(all_candidates)}")
        if not_names:
            self.stdout.write(self.style.MIGRATE_HEADING("  Not names (form labels, job titles):"))
            for phrase in not_names:
                self.stdout.write(f"    · {phrase}")
        if names:
            self.stdout.write(self.style.MIGRATE_HEADING("  To mask as names:"))
            for phrase in names:
                self.stdout.write(f"    · {phrase}")
        if options["no_add_names"] and any(blockers.values()):
            self.stdout.write("  (--no-add-names: nothing will be added to 'Names to mask')")

        if dry:
            still_blocked = sum(1 for found in blockers.values() if found)
            self.stdout.write("")
            self.stdout.write(
                f"Dry run: {still_blocked} paper(s) are blocked, "
                f"{len(papers) - still_blocked} would generate as they are. Nothing was changed."
            )
            return

        if not_names:
            added = privacy.add_extra_vocabulary(not_names)
            self.stdout.write(self.style.SUCCESS(f"Added {len(added)} phrase(s) to 'Words that are not names'."))
        if names:
            added = privacy.add_extra_names(names)
            self.stdout.write(self.style.SUCCESS(f"Added {len(added)} name(s) to 'Names to mask'."))

        generated = blocked = failed = queued = 0
        self.stdout.write("")
        for paper in papers:
            left = privacy.blocked_name_candidates(
                SUBMISSION_BRIEF_INSTRUCTION,
                f"Submission context:\n\n{build_submission_brief_context(paper)}",
            )
            if left and privacy.block_unmasked_enabled():
                blocked += 1
                self.stdout.write(self.style.WARNING(
                    f"  ! {paper.reference_number}: still blocked by {', '.join(left[:3])}"
                ))
                continue
            if options["queue"]:
                queue_submission_brief(paper.id, force=True)
                queued += 1
                self.stdout.write(f"  → {paper.reference_number}: queued")
                continue
            generate_submission_brief(paper.id, force=True)
            paper.refresh_from_db(fields=["ai_brief_summary", "ai_brief_processed"])
            if _looks_failed(paper.ai_brief_summary):
                failed += 1
                self.stdout.write(self.style.ERROR(
                    f"  ✗ {paper.reference_number}: {(paper.ai_brief_summary or '')[:110]}"
                ))
            else:
                generated += 1
                self.stdout.write(self.style.SUCCESS(f"  ✓ {paper.reference_number}"))

        self.stdout.write("")
        parts = []
        if generated:
            parts.append(f"generated {generated}")
        if queued:
            parts.append(f"queued {queued}")
        if blocked:
            parts.append(f"still blocked {blocked}")
        if failed:
            parts.append(f"failed {failed}")
        line = ", ".join(parts) or "nothing to do"
        self.stdout.write((self.style.ERROR if (failed or blocked) else self.style.SUCCESS)(line))
        if failed:
            self.stdout.write(
                "A failure naming the network is the evening block on outbound connections — "
                "run this again inside working hours."
            )
