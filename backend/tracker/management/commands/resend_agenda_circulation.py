"""Send the circulated agenda again to members whose emailed copy never left.

The in-app notice is written the moment an agenda is endorsed; the email has to
reach a relay outside the building, which this host cannot do between about 5pm
and the morning. When a circulation falls in that window the queued retries
normally carry it through to daybreak — this command is for when they do not,
or when the copies were sent before the delivery state was tracked at all
(anything circulated before 17 Dec 2026 has no record either way).

    python manage.py resend_agenda_circulation MTG-2026-003
    python manage.py resend_agenda_circulation MTG-2026-003 --all --now
"""

from django.core.management.base import BaseCommand, CommandError

from tracker.models import AgendaStatus, Meeting


class Command(BaseCommand):
    help = "Queue the circulated-agenda email again for a meeting's Commission members."

    def add_arguments(self, parser):
        parser.add_argument("meeting", help="Meeting reference number (e.g. MTG-2026-003) or id.")
        parser.add_argument(
            "--all", action="store_true",
            help="Send to every recipient, not only those with no copy on record.",
        )
        parser.add_argument(
            "--now", action="store_true",
            help="Send in this process instead of queueing, and report each result.",
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="List who would be sent to, and send nothing.",
        )

    def handle(self, *args, **options):
        from tracker.email_notify import send_agenda_circulated_email
        from tracker.tasks import queue_agenda_circulation_email

        ref = options["meeting"]
        meeting = Meeting.objects.filter(reference_number=ref).first()
        if meeting is None and ref.isdigit():
            meeting = Meeting.objects.filter(pk=int(ref)).first()
        if meeting is None:
            raise CommandError(f"No meeting with reference or id {ref!r}.")
        if meeting.agenda_status != AgendaStatus.CIRCULATED:
            raise CommandError(
                f"{meeting.reference_number} is {meeting.agenda_status}, not circulated — "
                "there is no agenda to send."
            )

        receipts = meeting.circulation_receipts.select_related("recipient").order_by("recipient__username")
        if not options["all"]:
            receipts = receipts.filter(email_sent_at__isnull=True)
        receipts = list(receipts)
        if not receipts:
            self.stdout.write(self.style.SUCCESS(
                f"{meeting.reference_number}: every member already has their copy."
            ))
            return

        sent = failed = skipped = 0
        for receipt in receipts:
            user = receipt.recipient
            address = (user.email or "").strip()
            if not address:
                skipped += 1
                self.stdout.write(f"  - {user.username}: no email address on the account")
                continue
            if options["dry_run"]:
                self.stdout.write(f"  · {user.username} <{address}>")
                continue
            if options["now"]:
                if send_agenda_circulated_email(meeting, user):
                    sent += 1
                    self.stdout.write(self.style.SUCCESS(f"  ✓ {user.username} <{address}>"))
                else:
                    failed += 1
                    self.stdout.write(self.style.ERROR(
                        f"  ✗ {user.username} <{address}> — the relay could not be reached"
                    ))
            else:
                queue_agenda_circulation_email(meeting.id, user.id)
                sent += 1
                self.stdout.write(f"  → queued for {user.username} <{address}>")

        if options["dry_run"]:
            self.stdout.write(f"{meeting.reference_number}: {len(receipts)} member(s) would be sent to.")
            return
        verb = "sent" if options["now"] else "queued"
        line = f"{meeting.reference_number}: {verb} {sent}"
        if failed:
            line += f", failed {failed}"
        if skipped:
            line += f", skipped {skipped} with no address"
        self.stdout.write((self.style.ERROR if failed else self.style.SUCCESS)(line))
