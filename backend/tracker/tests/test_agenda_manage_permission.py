"""Editing a draft agenda is a permission; submitting it to the Chairman is not.

A CSU Manager was ticked for "Manage Meeting Agenda" in Role Definitions and it
changed nothing: the code read a fixed role set and the permission was seeded
into _UNENFORCED_PERMISSION_CODES, so the admin screen showed it as "Not
enforced". These tests pin both halves of the fix — the permission now grants
editing, and it still does not grant the Chairman handoff.
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from tracker.models import (
    AgendaItem, AgendaStatus, Meeting, MeetingStatus, Ministry, Profile, Role,
    RoleDefinition, Submission, SystemPermission, WorkflowStage,
)


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class AgendaManagePermissionTests(APITestCase):
    """Who may edit a draft agenda, and who may send it to the Chairman."""

    def setUp(self):
        self.ministry = Ministry.objects.create(name="ZZ Test Ministry", code="ZZTM")
        self.author = User.objects.create_user(username="zz_author", password="pw-not-real")
        Profile.objects.create(user=self.author, role=Role.PSC_OFFICER)
        self.meeting = Meeting.objects.create(
            title="ZZ Test Sitting",
            date=timezone.now().date() + timedelta(days=7),
            time="09:00",
            venue="ZZ Boardroom",
            status=MeetingStatus.SCHEDULED,
            agenda_status=AgendaStatus.DRAFT,
        )
        self.submission = self._submission("ZZ submission for the agenda")
        self.perm, _ = SystemPermission.objects.get_or_create(
            code="manage_agenda",
            defaults={"label": "Manage Meeting Agenda", "category": "secretariat"},
        )

    def _submission(self, title):
        return Submission.objects.create(
            title=title,
            received_at=timezone.now(),
            created_by=self.author,
            ministry=self.ministry,
            is_internal=False,
            current_stage=WorkflowStage.PENDING_SECRETARY_APPROVAL,
        )

    def _user(self, username, role, with_perm=False):
        user = User.objects.create_user(username=username, password="pw-not-real")
        Profile.objects.create(user=user, role=role)
        if with_perm:
            rd, _ = RoleDefinition.objects.get_or_create(role=role)
            rd.permissions.add(self.perm)
        return user

    def _create_item(self, user, submission=None):
        self.client.force_authenticate(user=user)
        return self.client.post(
            reverse("agendaitem-list"),
            {
                "meeting": self.meeting.id,
                "submission": (submission or self.submission).id,
                "sequence": 1,
            },
            format="json",
        )

    def _submit(self, user):
        self.client.force_authenticate(user=user)
        return self.client.post(
            reverse("meeting-submit-agenda-to-chairman", args=[self.meeting.id]),
            {}, format="json",
        )

    # ── the bug ──────────────────────────────────────────────────────────
    def test_csu_manager_without_permission_cannot_edit(self):
        """Unticked, a CSU Manager is still locked out — the default stands."""
        resp = self._create_item(self._user("csu_plain", Role.CSU_MANAGER))
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_csu_manager_with_permission_can_edit(self):
        """Ticked, the permission now actually does something."""
        resp = self._create_item(
            self._user("csu_perm", Role.CSU_MANAGER, with_perm=True))
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertTrue(AgendaItem.objects.filter(meeting=self.meeting).exists())

    # ── the line that must not move ──────────────────────────────────────
    def test_csu_manager_with_permission_cannot_submit_to_chairman(self):
        """Editing the agenda must not carry the Chairman handoff with it."""
        user = self._user("csu_submit", Role.CSU_MANAGER, with_perm=True)
        resp = self._submit(user)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.agenda_status, AgendaStatus.DRAFT)

    def test_secretary_can_still_submit(self):
        user = self._user("sec_submit", Role.PSC_SECRETARY)
        resp = self._submit(user)
        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.data)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.agenda_status, AgendaStatus.WITH_CHAIRMAN)

    # ── regressions on roles that already worked ─────────────────────────
    def test_senior_admin_officer_still_edits_without_the_permission(self):
        resp = self._create_item(self._user("sao", Role.SENIOR_ADMIN_OFFICER))
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)

    def test_deputy_secretary_submits_but_does_not_edit(self):
        """The Deputy's split predates this change and must survive it."""
        deputy = self._user("deputy", Role.DEPUTY_SECRETARY)
        self.assertEqual(self._create_item(deputy).status_code,
                         status.HTTP_403_FORBIDDEN)
        self.assertEqual(self._submit(deputy).status_code, status.HTTP_200_OK)

    def test_unrelated_role_cannot_edit(self):
        resp = self._create_item(self._user("officer", Role.PSC_OFFICER))
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # ── seeing the draft you are allowed to edit ─────────────────────────
    def test_csu_manager_with_permission_sees_draft_items(self):
        AgendaItem.objects.create(
            meeting=self.meeting, submission=self.submission, sequence=1)
        self.client.force_authenticate(
            user=self._user("csu_read", Role.CSU_MANAGER, with_perm=True))
        resp = self.client.get(reverse("agendaitem-list"), {"meeting": self.meeting.id})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        rows = resp.data.get("results") if isinstance(resp.data, dict) else resp.data
        self.assertEqual(len(rows), 1, "the draft item should be visible")

    def test_csu_manager_without_permission_sees_no_draft_items(self):
        AgendaItem.objects.create(
            meeting=self.meeting, submission=self.submission, sequence=1)
        self.client.force_authenticate(user=self._user("csu_blind", Role.CSU_MANAGER))
        resp = self.client.get(reverse("agendaitem-list"), {"meeting": self.meeting.id})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        rows = resp.data.get("results") if isinstance(resp.data, dict) else resp.data
        self.assertEqual(len(rows), 0, "a draft agenda must not leak without the permission")

    # ── the admin screen must stop saying "Not enforced" ──────────────────
    def test_manage_agenda_not_seeded_as_unenforced(self):
        """Role Definitions draws its warning off is_enforced, which the seed
        sets from this list. Asserting the row's flag would prove nothing —
        the model default is True, so a row created in setUp passes either
        way. The list is the thing that decides it for a real deploy;
        migration 0336 corrects rows that already exist."""
        from tracker.management.commands.seed_tracker import Command
        self.assertNotIn("manage_agenda", Command._UNENFORCED_PERMISSION_CODES)
