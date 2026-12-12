from urllib.parse import urlparse
from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist
from rest_framework import serializers

from .models import (
    AuditLog,
    CommissionTask,
    CommissionSubTask,
    CommissionTaskUpdate,
    Conversation,
    ConversationParticipant,
    Message,
    MessageAttachment,
    MessageReaction,
    Department,
    Unit,
    EmploymentType,
    FlyingMinuteSignature,
    FormCategory,
    Meeting,
    MeetingBriefingPack,
    MinuteAgendaIntake,
    MeetingTranscript,
    MeetingType,
    RecordingAudioSource,
    TranscriptSource,
    Minutes,
    MinutesComment,
    AgendaItem,
    AgendaSection,
    Ministry,
    Notification,
    Profile,
    PSCForm37Data,
    PSCFormField,
    PSCFormResponse,
    PSCFormType,
    SubmissionChecklistResponse,
    FlyingAgendaBrief,
    Role,
    RoleDefinition,
    SecurityIncident,
    SecurityNotice,
    SecurityScan,
    Submission,
    SubmissionPrivateNote,
    SystemPermission,
    WorkflowEvent,
    WorkflowStage,
    APIKey,
    SystemSetting,
    FeedbackReport,
    FeedbackComment,
    FeedbackChecklistResponse,
    Comment,
    FormSectionSignature,
    RequiredDocument,
    SubmissionChecklistItem,
    SubmissionDocument,
    TravelApprovalLetter,
    DocumentAnnotation,
    DocumentSignature,
    UserSignature,
    ODURestructureChecklist,
    ODURestructureBoardPaper,
    IPDUBoardPaper,
    RestructureSubmissionData,
    StaffChatMessage,
    StaffChatSession,
    UiTranslation,
    KnowledgeCategory,
    KnowledgeArticle,
)
from .rbac import (
    rbac_user_has_permission,
    rbac_can_access_admin_panel,
    rbac_user_can_manage_roles,
    rbac_user_can_manage_translations,
    rbac_user_can_manage_users,
    rbac_user_can_regenerate_ai_brief,
    rbac_user_can_lodge_signed_paper,
    rbac_user_can_view_audit_log,
)



def _agenda_meeting_label(meeting) -> str:
    """'PSC Meeting No. 99 of Friday 20th November 2026' — the agenda's own title."""
    from .agenda_document import meeting_label

    try:
        return meeting_label(meeting)
    except Exception:
        return meeting.reference_number or ""


class KnowledgeCategorySerializer(serializers.ModelSerializer):
    article_count = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeCategory
        fields = ("id", "title", "description", "icon_name", "display_order", "article_count")

    def get_article_count(self, obj):
        return obj.articles.count()


class KnowledgeArticleSerializer(serializers.ModelSerializer):
    category_title = serializers.CharField(source="category.title", read_only=True)
    author_username = serializers.CharField(source="created_by.username", read_only=True)

    class Meta:
        model = KnowledgeArticle
        fields = (
            "id",
            "category",
            "category_title",
            "title",
            "slug",
            "content",
            "content_type",
            "html_asset",
            "allowed_roles",
            "is_published",
            "is_internal",
            "created_at",
            "updated_at",
            "created_by",
            "author_username",
        )
        read_only_fields = ("created_at", "updated_at", "created_by")


class MinistrySerializer(serializers.ModelSerializer):
    class Meta:
        model = Ministry
        fields = ("id", "code", "name", "dg_contact_email")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # The DG's fallback address is only for the people who maintain ministries.
        from .rbac import rbac_can_mutate_ministry_department

        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not (user and user.is_authenticated and rbac_can_mutate_ministry_department(user)):
            data.pop("dg_contact_email", None)
        return data

    def validate_code(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Code is required.")
        qs = Ministry.objects.filter(code__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A ministry with this code already exists.")
        return value


class DepartmentSerializer(serializers.ModelSerializer):
    ministry_name = serializers.CharField(source="ministry.name", read_only=True)

    class Meta:
        model = Department
        fields = ("id", "ministry", "ministry_name", "code", "name", "head_position_title")


class UnitSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    ministry = serializers.IntegerField(source="department.ministry_id", read_only=True)
    ministry_name = serializers.CharField(source="department.ministry.name", read_only=True)

    class Meta:
        model = Unit
        fields = (
            "id",
            "department",
            "department_name",
            "ministry",
            "ministry_name",
            "code",
            "name",
            "routed_unit",
        )

    def validate(self, attrs):
        department = attrs.get("department") or (
            self.instance.department if self.instance else None
        )
        code = (
            attrs.get("code")
            if attrs.get("code") is not None
            else (self.instance.code if self.instance else "")
        ) or ""
        code = code.strip()
        if not department:
            raise serializers.ValidationError({"department": "Select a department for this unit."})
        if not code:
            raise serializers.ValidationError({"code": "Unit code is required."})
        qs = Unit.objects.filter(department=department, code__iexact=code)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                {"code": "A unit with this code already exists for the selected department."}
            )
        return attrs

    def validate(self, attrs):
        if "ministry" in attrs and attrs["ministry"] is None:
            raise serializers.ValidationError({"ministry": "Department must belong to a ministry."})
        ministry = attrs.get("ministry") or (self.instance.ministry if self.instance else None)
        code = (attrs.get("code") if attrs.get("code") is not None else (self.instance.code if self.instance else "") or "").strip()
        if not ministry:
            raise serializers.ValidationError({"ministry": "Select a ministry for this department."})
        if not code:
            raise serializers.ValidationError({"code": "Department code is required."})
        qs = Department.objects.filter(ministry=ministry, code__iexact=code)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                {"code": "A department with this code already exists for the selected ministry."}
            )
        return attrs


class ProfileSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    ministry = MinistrySerializer(read_only=True, allow_null=True)
    department = DepartmentSerializer(read_only=True, allow_null=True)
    unit = UnitSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Profile
        fields = (
            "username", "email", "role", "ministry", "department", "unit",
            "profile_picture", "signature", "preferred_language",
        )


class MeSerializer(serializers.ModelSerializer):
    """GET /me/ — profile plus flags for admin UI and RBAC."""

    id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    full_name = serializers.SerializerMethodField()
    first_name = serializers.CharField(source="user.first_name", read_only=True)
    last_name = serializers.CharField(source="user.last_name", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    ministry = MinistrySerializer(read_only=True, allow_null=True)
    department = DepartmentSerializer(read_only=True, allow_null=True)
    unit = UnitSerializer(read_only=True, allow_null=True)
    is_superuser = serializers.BooleanField(source="user.is_superuser", read_only=True)
    is_staff = serializers.BooleanField(source="user.is_staff", read_only=True)
    profile_picture = serializers.SerializerMethodField()
    signature = serializers.SerializerMethodField()
    session_pin_set = serializers.SerializerMethodField()
    must_change_password = serializers.BooleanField(source="force_password_change", read_only=True)
    can_manage_users    = serializers.SerializerMethodField()
    can_manage_roles    = serializers.SerializerMethodField()
    can_manage_translations = serializers.SerializerMethodField()
    can_access_admin_panel = serializers.SerializerMethodField()
    can_view_audit_log  = serializers.SerializerMethodField()
    can_regenerate_ai_brief = serializers.SerializerMethodField()
    can_lodge_signed_paper = serializers.SerializerMethodField()
    intake_receptionist_enabled = serializers.SerializerMethodField()
    intake_hr_enabled = serializers.SerializerMethodField()
    ai_package_validation_enabled = serializers.SerializerMethodField()
    ai_checklist_autofill_enabled = serializers.SerializerMethodField()
    ai_enabled = serializers.SerializerMethodField()

    class Meta:
        model = Profile
        fields = (
            "id",
            "username",
            "full_name",
            "first_name",
            "last_name",
            "email",
            "role",
            "ministry",
            "department",
            "unit",
            "profile_picture",
            "is_superuser",
            "is_staff",
            "can_manage_users",
            "can_manage_roles",
            "can_manage_translations",
            "can_access_admin_panel",
            "can_view_audit_log",
            "can_regenerate_ai_brief",
            "can_lodge_signed_paper",
            "intake_receptionist_enabled",
            "intake_hr_enabled",
            "ai_package_validation_enabled",
            "ai_checklist_autofill_enabled",
            "ai_enabled",
            "two_factor_enabled",
            "session_pin_set",
            "must_change_password",
            "signature",
            "preferred_language",
        )

    def get_full_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    def get_session_pin_set(self, obj):
        return bool(obj.session_pin)

    def get_signature(self, obj):
        from .media_urls import public_media_url

        return public_media_url(obj.signature, self.context.get("request"))

    def get_profile_picture(self, obj):
        from .media_urls import public_media_url

        return public_media_url(obj.profile_picture, self.context.get("request"))

    def get_can_manage_users(self, obj):
        return rbac_user_can_manage_users(obj.user)

    def get_can_manage_roles(self, obj):
        return rbac_user_can_manage_roles(obj.user)

    def get_can_manage_translations(self, obj):
        return rbac_user_can_manage_translations(obj.user)

    def get_can_access_admin_panel(self, obj):
        return rbac_can_access_admin_panel(obj.user)

    def get_can_view_audit_log(self, obj):
        return rbac_user_can_view_audit_log(obj.user)

    def get_can_lodge_signed_paper(self, obj):
        return rbac_user_can_lodge_signed_paper(obj.user)

    def get_can_regenerate_ai_brief(self, obj):
        return rbac_user_can_regenerate_ai_brief(obj.user)

    def get_intake_receptionist_enabled(self, obj):
        from .intake_routing import receptionist_intake_enabled

        return receptionist_intake_enabled()

    def get_intake_hr_enabled(self, obj):
        from .intake_routing import hr_intake_enabled

        return hr_intake_enabled()

    def get_ai_package_validation_enabled(self, obj):
        from .ai_settings import package_validation_enabled

        return package_validation_enabled()

    def get_ai_checklist_autofill_enabled(self, obj):
        from .ai_settings import checklist_autofill_enabled

        return checklist_autofill_enabled()

    def get_ai_enabled(self, obj):
        from .ai.claude_client import ai_enabled

        return ai_enabled()


_TASK_LINK_STAGES = frozenset(
    {
        WorkflowStage.MINUTES_DRAFTED_SIGNED,
        WorkflowStage.DECISION_ENTERED_ASSIGNED,
        WorkflowStage.UNDER_IMPLEMENTATION,
        WorkflowStage.IMPLEMENTATION_REPORT,
        WorkflowStage.APPROVED,
        WorkflowStage.REJECTED,
    }
)


class CommissionTaskSerializer(serializers.ModelSerializer):
    submission_reference_number = serializers.CharField(
        source="submission.reference_number", read_only=True, default=None,
    )
    submission_title = serializers.CharField(
        source="submission.title", read_only=True, default=None,
    )
    submission_is_internal = serializers.BooleanField(
        source="submission.is_internal", read_only=True, default=False,
    )
    assigned_manager_username = serializers.CharField(
        source="assigned_manager.username", read_only=True,
    )
    assigned_staff_username = serializers.CharField(
        source="assigned_staff.username", read_only=True,
    )
    meeting_title = serializers.CharField(
        source="meeting.title", read_only=True, default=None,
    )
    subtasks = serializers.SerializerMethodField()

    class Meta:
        model = CommissionTask
        fields = (
            "id",
            # ── Decision Register fields ──────────────────────────────────
            "decision_number",
            "meeting",
            "meeting_title",
            "decision_detail",
            "decision_outcome",
            "action_unit",
            "implementation_status",
            "way_forward",
            # ── Submission link ───────────────────────────────────────────
            "submission",
            "submission_reference_number",
            "submission_title",
            "submission_is_internal",
            "agenda_item",
            # ── Task fields ───────────────────────────────────────────────
            "title",
            "description",
            "meeting_reference",
            "meeting_date",
            "minute_reference",
            "decision_type",
            "success_criteria",
            "legal_reference",
            "status",
            "assigned_manager",
            "assigned_manager_username",
            "assigned_staff",
            "assigned_staff_username",
            "assigned_staff_m2m",
            "due_date",
            "due_date_notified",
            "completed_at",
            "completed_by",
            "subtasks",
            "ai_subtask_drafts",
            "created_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "submission_reference_number",
            "submission_title",
            "submission_is_internal",
            "meeting_title",
            "assigned_manager_username",
            "assigned_staff_username",
            "due_date_notified",
            "subtasks",
            "ai_subtask_drafts",
            "created_by",
            "created_at",
            "updated_at",
        )

    def get_subtasks(self, obj):
        qs = obj.subtasks.select_related("created_by").prefetch_related("assigned_staff").all()
        return CommissionSubTaskSerializer(qs, many=True).data

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            self.fields["submission"].read_only = True
            self.fields["agenda_item"].read_only = True

    def validate(self, attrs):
        if self.instance is None:
            sub = attrs.get("submission")
            agenda_item = attrs.get("agenda_item")
            if agenda_item is not None:
                if CommissionTask.objects.filter(agenda_item=agenda_item).exists():
                    raise serializers.ValidationError(
                        {"agenda_item": "This decision has already been allocated to a task."}
                    )
                if sub is not None and agenda_item.submission_id != sub.pk:
                    raise serializers.ValidationError(
                        {"agenda_item": "Agenda item does not belong to the linked submission."}
                    )
            # A decision recorded in signed minutes is post-decision by
            # definition, even if the submission's workflow stage was never
            # advanced — allow the link in that case.
            try:
                minutes = agenda_item.meeting.minutes if agenda_item else None
            except ObjectDoesNotExist:
                minutes = None
            from_signed_minutes = getattr(minutes, "status", "") == "signed"
            if sub and not from_signed_minutes and sub.current_stage not in _TASK_LINK_STAGES:
                raise serializers.ValidationError(
                    {
                        "submission": (
                            "Link tasks only to submissions in post-decision or implementation stages "
                            "(e.g. decision entered, under implementation, approved, rejected)."
                        )
                    }
                )
        return attrs


class CommissionTaskUpdateSerializer(serializers.ModelSerializer):
    author_username = serializers.CharField(source="author.username", read_only=True)

    class Meta:
        model = CommissionTaskUpdate
        fields = ("id", "body", "kind", "author_username", "created_at")


class CommissionTaskUpdateBodySerializer(serializers.Serializer):
    body = serializers.CharField(max_length=8000, trim_whitespace=True)


class CommissionSubTaskSerializer(serializers.ModelSerializer):
    assigned_staff_usernames = serializers.SerializerMethodField()
    created_by_username = serializers.CharField(source="created_by.username", read_only=True)
    task_title = serializers.CharField(source="task.title", read_only=True)

    class Meta:
        model = CommissionSubTask
        fields = (
            "id", "task", "task_title",
            "title", "description", "status",
            "due_date", "due_date_notified",
            "assigned_staff", "assigned_staff_usernames",
            "created_by", "created_by_username",
            "created_at", "updated_at",
        )
        read_only_fields = ("id", "due_date_notified", "created_by", "created_at", "updated_at", "created_by_username", "task_title", "assigned_staff_usernames")

    def get_assigned_staff_usernames(self, obj):
        return [u.username for u in obj.assigned_staff.all()]

    def validate(self, attrs):
        sub_due = attrs.get("due_date")
        if sub_due and self.instance:
            task = self.instance.task
        elif sub_due:
            task_id = self.initial_data.get("task")
            if task_id:
                try:
                    from .models import CommissionTask
                    task = CommissionTask.objects.get(id=task_id)
                except CommissionTask.DoesNotExist:
                    return attrs
            else:
                return attrs
        else:
            return attrs

        if task.due_date and sub_due and sub_due > task.due_date:
            raise serializers.ValidationError(
                {"due_date": "Subtask due date cannot be after the parent task due date."}
            )
        return attrs


class TaskReportSerializer(serializers.Serializer):
    """Query params for task report."""
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    status = serializers.ChoiceField(choices=["open", "in_progress", "completed", "cancelled"], required=False)
    manager_id = serializers.IntegerField(required=False)
    format = serializers.ChoiceField(choices=["json", "csv"], default="json")


class TaskReportRowSerializer(serializers.Serializer):
    """Single row in the task report output."""
    task_id = serializers.IntegerField()
    title = serializers.CharField()
    submission_ref = serializers.CharField()
    submission_title = serializers.CharField()
    manager = serializers.CharField()
    staff = serializers.ListField(child=serializers.CharField())
    status = serializers.CharField()
    due_date = serializers.DateField(allow_null=True)
    meeting_ref = serializers.CharField()
    decision_type = serializers.CharField()
    subtask_count = serializers.IntegerField()
    subtask_completed = serializers.IntegerField()
    days_overdue = serializers.IntegerField()


class AgendaSectionSerializer(serializers.ModelSerializer):
    usage = serializers.SerializerMethodField()
    digitized_form_code = serializers.CharField(
        source="digitized_form.code", read_only=True, default=None,
    )
    digitized_form_name = serializers.CharField(
        source="digitized_form.name", read_only=True, default=None,
    )

    class Meta:
        model = AgendaSection
        fields = (
            "id",
            "code",
            "label",
            "group",
            "agenda_heading",
            "approval_chain",
            "display_order",
            "is_special",
            "is_active",
            "receiver_roles",
            "digitized_form",
            "digitized_form_code",
            "digitized_form_name",
            "usage",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "created_at",
            "updated_at",
            "usage",
            "digitized_form_code",
            "digitized_form_name",
        )

    def get_usage(self, obj):
        from .agenda_sections import agenda_section_usage_counts

        return agenda_section_usage_counts(obj)

    def validate_code(self, value):
        value = (value or "").strip().lower().replace(" ", "_")
        if not value:
            raise serializers.ValidationError("Code is required.")
        return value

    def validate_digitized_form(self, form_type):
        if form_type is None:
            return form_type
        if not form_type.is_active:
            raise serializers.ValidationError("The selected form type is not active.")
        return form_type

    def validate_receiver_roles(self, value):
        if value in (None, ""):
            return []
        if not isinstance(value, list):
            raise serializers.ValidationError("receiver_roles must be a list of role codes.")
        allowed = {choice for choice, _ in Role.choices}
        cleaned = []
        for role in value:
            code = (role or "").strip()
            if not code:
                continue
            if code not in allowed:
                raise serializers.ValidationError(f"Invalid role: {code}")
            cleaned.append(code)
        return sorted(set(cleaned))

    def _sync_form_agenda_category(self, section):
        if section.digitized_form_id:
            PSCFormType.objects.filter(pk=section.digitized_form_id).update(
                agenda_category=section.code,
            )

    def create(self, validated_data):
        instance = super().create(validated_data)
        self._sync_form_agenda_category(instance)
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        self._sync_form_agenda_category(instance)
        return instance


class FormCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = FormCategory
        fields = ("id", "code", "name", "psc_forms_summary", "display_order")


class WorkflowEventSerializer(serializers.ModelSerializer):
    """System/CMS events may have actor=null; use actor_label when present."""

    actor_username = serializers.SerializerMethodField()
    has_decision_proof = serializers.SerializerMethodField()

    class Meta:
        model = WorkflowEvent
        fields = (
            "id",
            "actor_username",
            "previous_stage",
            "new_stage",
            "remarks",
            "created_at",
            "content_hash",
            "has_decision_proof",
        )

    def get_has_decision_proof(self, obj):
        return bool(obj.content_hash)

    def get_actor_username(self, obj):
        if obj.actor_id:
            return obj.actor.username
        if obj.actor_label:
            return obj.actor_label
        return "System"


class AttachedSubmissionSerializer(serializers.ModelSerializer):
    """Lightweight nested serializer for child submissions shown inside a parent."""
    class Meta:
        model = Submission
        fields = ("id", "reference_number", "title", "form_type_code", "current_stage")


class CoAssignmentSerializer(serializers.Serializer):
    """Read-only representation of a secondary analyst co-assignment."""
    id          = serializers.IntegerField(source='principal.id')
    full_name   = serializers.SerializerMethodField()
    username    = serializers.CharField(source='principal.username')
    role        = serializers.CharField()
    notes       = serializers.CharField()
    assigned_at = serializers.DateTimeField()

    def get_full_name(self, obj):
        return obj.principal.get_full_name() or obj.principal.username


class DraftDelegateSerializer(serializers.Serializer):
    """Read-only representation of the active draft-edit delegation (see
    SubmissionDraftDelegate) — a Manager/Principal-granted stand-in who holds
    the same edit and submit rights as the draft's own creator."""
    id              = serializers.IntegerField(source='delegate.id')
    full_name       = serializers.SerializerMethodField()
    username        = serializers.CharField(source='delegate.username')
    granted_by_name = serializers.SerializerMethodField()
    granted_at      = serializers.DateTimeField()
    reason          = serializers.CharField()

    def get_full_name(self, obj):
        return obj.delegate.get_full_name() or obj.delegate.username

    def get_granted_by_name(self, obj):
        if not obj.granted_by:
            return ""
        return obj.granted_by.get_full_name() or obj.granted_by.username


def _strip_ai_brief_if_ministry(data: dict, request) -> dict:
    """Never let the AI executive brief text reach a ministry-side viewer, even
    though the frontend also hides the card — the API response must not leak it."""
    from .opsc_access import is_opsc_internal

    if not request or not getattr(request, "user", None) or request.user.is_anonymous:
        return data
    if not is_opsc_internal(request.user):
        data["ai_brief_summary"] = None
    return data


def _mask_decision_if_not_served(data: dict, request, instance) -> dict:
    """A Commission outcome is not the ministry's to know until its letter is served.

    The frontend hides the badge too, but the API response must not carry the outcome
    at all — not in the stage, not in the decision date, and not in the event timeline,
    which otherwise spells it out in full.
    """
    from .decision_disclosure import PENDING_LETTER_LABEL, hide_from, is_decision_stage

    user = getattr(request, "user", None) if request else None
    if not hide_from(instance, user):
        return data

    if "current_stage" in data:
        data["current_stage"] = "forwarded_to_commission"
    if "stage_display_label" in data:
        data["stage_display_label"] = PENDING_LETTER_LABEL
    if "commission_approved_at" in data:
        data["commission_approved_at"] = None
    events = data.get("events")
    if isinstance(events, list):
        data["events"] = [
            e for e in events
            if not (isinstance(e, dict) and is_decision_stage(e.get("new_stage")))
        ]

    # The journey map is built separately from the stage field and spells the outcome
    # out under the DECISION station ("Approved by the Commission"), so it has to be
    # masked too. The matter still shows as having reached Decision — that much the
    # ministry may know — but not which way it went.
    subway = data.get("subway_map")
    if isinstance(subway, dict):
        subway["status_detail"] = PENDING_LETTER_LABEL
        if is_decision_stage(subway.get("current_stage")):
            subway["current_stage"] = "forwarded_to_commission"
        for station in subway.get("stations") or []:
            if isinstance(station, dict) and is_decision_stage(station.get("current_substage")):
                station["current_substage"] = None
    return data


def _strip_internal_allocation_if_ministry(data: dict, request) -> dict:
    """Who a submission is currently allocated to within OPSC is internal
    staffing detail — never expose it to a ministry-side viewer, even though
    the frontend also hides the column."""
    from .opsc_access import is_opsc_internal

    if not request or not getattr(request, "user", None) or request.user.is_anonymous:
        return data
    if not is_opsc_internal(request.user):
        data["assigned_to_name"] = None
        data["allocated_to_label"] = None
        data["co_assignments"] = []
    return data


class SubmissionListSerializer(serializers.ModelSerializer):
    ministry_name = serializers.CharField(source="ministry.name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    category_name = serializers.CharField(source="form_category.name", read_only=True)
    scheduled_meeting_reference = serializers.CharField(source="scheduled_meeting.reference_number", read_only=True, default=None)
    logged_by = serializers.CharField(source="created_by.username", read_only=True)
    assigned_to_name = serializers.SerializerMethodField()
    allocated_to_label = serializers.SerializerMethodField()
    with_label = serializers.SerializerMethodField()
    stage_display_label = serializers.SerializerMethodField()
    co_assignments = CoAssignmentSerializer(many=True, read_only=True)
    is_assessment_overdue = serializers.SerializerMethodField()
    estimated_meeting_date = serializers.SerializerMethodField()
    parent_reference = serializers.CharField(
        source="parent_submission.reference_number", read_only=True, default=None
    )
    attached_submissions = AttachedSubmissionSerializer(many=True, read_only=True)
    # Agenda auto-categorisation: resolved agenda section for this form type
    form_agenda_category = serializers.SerializerMethodField()

    def get_is_assessment_overdue(self, obj):
        return obj.is_assessment_overdue

    def get_estimated_meeting_date(self, obj):
        # Open meetings are loaded once per request, not once per row.
        meetings = self.context.get("_upcoming_meetings")
        if meetings is None:
            meetings = self.context["_upcoming_meetings"] = list(
                Meeting.upcoming_for_estimate().filter(submission_cutoff__isnull=False)
            )
        return obj.estimate_meeting_date(upcoming_meetings=meetings)

    def get_assigned_to_name(self, obj):
        return obj.assigned_to.get_full_name() or obj.assigned_to.username if obj.assigned_to else None

    def get_allocated_to_label(self, obj):
        """Role-aware "who has it now" label for the Submissions list —
        "Principal Samuel", "Manager ODU", "Secretary" — falling back to the
        plain assignee name (or None) for stages not covered by that logic."""
        from .subway_map import allocated_to_label

        label = allocated_to_label(obj)
        if label:
            return label
        return self.get_assigned_to_name(obj)

    def get_with_label(self, obj):
        from .subway_map import ministry_with_label

        return ministry_with_label(obj)

    def get_stage_display_label(self, obj):
        from .subway_map import stage_display_label

        return stage_display_label(obj)

    def get_form_agenda_category(self, obj):
        """Agenda section for this submission: lodge-time choice, else form type, else other."""
        if obj.agenda_category:
            return obj.agenda_category
        cache = self.context.get("_ft_agenda_cache")
        if cache is None:
            cache = dict(PSCFormType.objects.values_list("code", "agenda_category"))
            self.context["_ft_agenda_cache"] = cache
        return cache.get(obj.form_type_code) or "other"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        data = _strip_ai_brief_if_ministry(data, request)
        data = _mask_decision_if_not_served(data, request, instance)
        return _strip_internal_allocation_if_ministry(data, request)

    class Meta:
        model = Submission
        fields = (
            "id",
            "reference_number",
            "lodged_from_paper",
            "title",
            "form_type_code",
            "agenda_category",
            "form_agenda_category",
            "ministry_name",
            "department_name",
            "scheduled_meeting_reference",
            "category_name",
            "logged_by",
            "current_stage",
            "classification",
            "estimated_meeting_date",
            "received_at",
            "assessment_deadline_at",
            "is_assessment_overdue",
            "assigned_to",
            "assigned_to_name",
            "allocated_to_label",
            "with_label",
            "stage_display_label",
            "assigned_at",
            "ready_for_manager_at",
            "co_assignments",
            "is_attachment",
            "is_internal",
            "is_test",
            "follows_normal_route",
            "parent_submission",
            "parent_reference",
            "attached_submissions",
            "ai_brief_summary",
            "ai_brief_processed",
            "ai_brief_generated_at",
            "ai_brief_reviewed_at",
            "ai_brief_edited",
            "ai_quality_score",
            "ai_quality_explanation",
            "ai_quality_dimensions",
            "ai_quality_review_effort",
            "ai_quality_processed",
            "ai_quality_generated_at",
        )


class SubmissionDetailSerializer(serializers.ModelSerializer):
    ministry = MinistrySerializer(read_only=True)
    department = DepartmentSerializer(read_only=True)
    form_category = FormCategorySerializer(read_only=True)
    events = WorkflowEventSerializer(many=True, read_only=True)
    logged_by = serializers.CharField(source="created_by.username", read_only=True)
    ai_brief_can_review = serializers.SerializerMethodField()
    ai_brief_reviewed_by_name = serializers.SerializerMethodField()
    ai_brief_author_can_review = serializers.SerializerMethodField()
    ai_brief_author_reviewed_by_name = serializers.SerializerMethodField()
    ai_brief_author_review_required = serializers.SerializerMethodField()
    ai_brief_can_generate = serializers.SerializerMethodField()
    assigned_to_name = serializers.SerializerMethodField()
    allocated_to_label = serializers.SerializerMethodField()
    stage_display_label = serializers.SerializerMethodField()
    is_assessment_overdue = serializers.SerializerMethodField()
    estimated_meeting_date = serializers.SerializerMethodField()
    dg_endorsed_by_name = serializers.SerializerMethodField()
    form_type_detail = serializers.SerializerMethodField()
    parent_reference = serializers.CharField(
        source="parent_submission.reference_number", read_only=True, default=None
    )
    parent_title = serializers.CharField(
        source="parent_submission.title", read_only=True, default=None
    )
    attached_submissions = AttachedSubmissionSerializer(many=True, read_only=True)
    co_assignments = CoAssignmentSerializer(many=True, read_only=True)
    active_draft_delegate = serializers.SerializerMethodField()
    preliminary_quality_score = serializers.SerializerMethodField()
    subway_map = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    recall_deadline = serializers.SerializerMethodField()
    carryover_status = serializers.SerializerMethodField()
    on_commission_agenda = serializers.SerializerMethodField()
    agenda_placement = serializers.SerializerMethodField()

    def get_agenda_placement(self, obj):
        """Which meeting and agenda number this submission sits at.

        Staff asked to be told the agenda item a submission ended up as — it
        was only ever visible on the board-paper header, not on the submission
        itself. Reuses that header's "<section> — Item <n>" wording.
        """
        from .agenda_sections import agenda_section_label

        meeting = obj.scheduled_meeting
        if not meeting:
            return None
        item = next(
            (i for i in obj.agenda_placements.all() if i.meeting_id == meeting.id), None,
        )
        if not item:
            return None
        return {
            "agenda_item_id": item.id,
            "meeting_reference": meeting.reference_number,
            "meeting_label": _agenda_meeting_label(meeting),
            "meeting_date": meeting.date,
            "agenda_status": meeting.agenda_status,
            "section_label": agenda_section_label(item.category or ""),
            "sequence": item.sequence,
            "label": f"{agenda_section_label(item.category or '')} — Item {item.sequence}",
            "is_flying": item.is_flying,
            "raised_by": item.raised_by_label,
        }

    def get_active_draft_delegate(self, obj):
        # `.all()` (not `.filter(...)`) so this reuses the prefetched,
        # already-active-only queryset from `_submission_queryset_for`
        # instead of issuing a fresh query per submission.
        active_delegations = list(obj.draft_delegations.all())
        return DraftDelegateSerializer(active_delegations[0]).data if active_delegations else None

    def get_on_commission_agenda(self, obj):
        """Whether this submission is actually placed on a meeting's agenda
        (an AgendaItem exists) — same condition the backend enforces before
        allowing forwarded_to_commission -> commission_sitting. Lets the UI
        disable "Add to Commission Sitting" until it's true, instead of
        letting the user click it and get rejected."""
        return obj.agenda_placements.exists()

    def get_carryover_status(self, obj):
        """Late/queued status (target sitting + due dates) so HR and unit managers
        can see a submission missed a cutoff and where it is queued. Only relevant
        once a submission is heading to the Commission."""
        from .agenda_carryover import carryover_status
        from .models import WorkflowStage

        relevant = {
            WorkflowStage.SUBMITTED, WorkflowStage.MANAGER_CHECKLIST_REVIEW,
            WorkflowStage.UNDER_ASSESSMENT, WorkflowStage.PENDING_SECRETARY_APPROVAL,
            WorkflowStage.FORWARDED_TO_COMMISSION, WorkflowStage.MATTERS_ARISING,
        }
        if obj.current_stage not in relevant:
            return None
        try:
            return carryover_status(obj)
        except Exception:
            return None

    def get_can_edit(self, obj):
        """Whether the requesting user may edit this submission's content.
        Authoritative enforcement lives in the write endpoints; this flag lets
        the UI render read-only without re-encoding the rule."""
        from .transitions import can_edit_submission
        from .opsc_access import profile_role

        request = self.context.get("request")
        if not request or not getattr(request, "user", None) or request.user.is_anonymous:
            return None
        return can_edit_submission(profile_role(request.user), obj)

    def get_recall_deadline(self, obj):
        """End of the ministry's 24-hour recall window while the paper still waits at
        Submitted; None otherwise. Only shown to the ministry side."""
        from .opsc_access import is_opsc_internal
        from .recall_window import recall_deadline

        request = self.context.get("request")
        if not request or not getattr(request, "user", None) or request.user.is_anonymous:
            return None
        if is_opsc_internal(request.user):
            return None
        deadline = recall_deadline(obj)
        return deadline.isoformat() if deadline else None

    def get_subway_map(self, obj):
        from .subway_map import build_subway_map

        return build_subway_map(obj)

    def get_preliminary_quality_score(self, obj):
        from .ai.submission_quality_score import preliminary_quality_score

        return preliminary_quality_score(obj)

    def get_is_assessment_overdue(self, obj):
        return obj.is_assessment_overdue

    def get_estimated_meeting_date(self, obj):
        return obj.estimated_meeting_date

    def get_ai_brief_can_review(self, obj):
        from .brief_review import can_review_brief

        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or user.is_anonymous:
            return False
        return can_review_brief(user, obj)

    def get_ai_brief_reviewed_by_name(self, obj):
        user = obj.ai_brief_reviewed_by
        return (user.get_full_name() or user.username) if user else ""

    def _request_user(self):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or user.is_anonymous:
            return None
        return user

    def get_ai_brief_author_can_review(self, obj):
        from .brief_review import AUTHOR, author_gate_applies, can_review_brief

        user = self._request_user()
        if user is None or not author_gate_applies(obj):
            return False
        return can_review_brief(user, obj, AUTHOR)

    def get_ai_brief_author_reviewed_by_name(self, obj):
        user = obj.ai_brief_author_reviewed_by
        return (user.get_full_name() or user.username) if user else ""

    def get_ai_brief_author_review_required(self, obj):
        """True while this paper still needs the drafter's sign-off to be submitted.

        Drives the disabled Submit button, so the button cannot disagree with the
        server about whether the paper may go.
        """
        from .brief_review import AUTHOR, author_draft_stages, author_gate_applies
        from .brief_review import blocker as brief_blocker

        if not author_gate_applies(obj) or obj.current_stage not in author_draft_stages():
            return False
        return bool(brief_blocker(obj, AUTHOR))

    def get_ai_brief_can_generate(self, obj):
        from .brief_review import can_generate_brief

        user = self._request_user()
        return False if user is None else can_generate_brief(user, obj)

    def get_assigned_to_name(self, obj):
        return obj.assigned_to.get_full_name() or obj.assigned_to.username if obj.assigned_to else None

    def get_allocated_to_label(self, obj):
        """Role-aware "who has it now" label — see SubmissionListSerializer."""
        from .subway_map import allocated_to_label

        label = allocated_to_label(obj)
        if label:
            return label
        return self.get_assigned_to_name(obj)

    def get_stage_display_label(self, obj):
        from .subway_map import stage_display_label

        return stage_display_label(obj)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        data = _strip_ai_brief_if_ministry(data, request)
        data = _strip_internal_allocation_if_ministry(data, request)
        data = _mask_decision_if_not_served(data, request, instance)

        from .opsc_access import is_opsc_internal

        if request and getattr(request, "user", None) and not request.user.is_anonymous:
            if not is_opsc_internal(request.user):
                data["assigned_to"] = None
        return data

    def get_dg_endorsed_by_name(self, obj):
        return obj.dg_endorsed_by.username if obj.dg_endorsed_by else None

    def get_form_type_detail(self, obj):
        ft = None
        if obj.form_type_code:
            try:
                ft = PSCFormType.objects.select_related('checklist_form_type').get(
                    code=obj.form_type_code
                )
            except PSCFormType.DoesNotExist:
                pass

        # Fall back to the agenda section's configured digitized form
        if ft is None and obj.agenda_category:
            from .models import AgendaSection
            try:
                section = AgendaSection.objects.select_related(
                    'digitized_form__checklist_form_type'
                ).get(code=obj.agenda_category)
                if section.digitized_form:
                    ft = section.digitized_form
            except AgendaSection.DoesNotExist:
                pass

        if ft is None:
            return None

        cft = ft.checklist_form_type
        return {
            'id': ft.id,
            'code': ft.code,
            'name': ft.name,
            'is_digitized': ft.is_digitized,
            'digitized_form_key': ft.digitized_form_key,
            'agenda_category': ft.agenda_category,
            'checklist_form_type': {
                'id': cft.id,
                'code': cft.code,
                'name': cft.name,
            } if cft else None,
        }

    class Meta:
        model = Submission
        fields = (
            "id",
            "reference_number",
            "applicant_email",
            "applicant_tracking_code",
            "lodged_from_paper",
            "paper_signed_on",
            "paper_lodged_at",
            "title",
            "form_type_code",
            "agenda_category",
            "form_type_detail",
            "ministry",
            "department",
            "routed_unit",
            "form_category",
            "current_stage",
            "classification",
            "dg_endorsed_by",
            "dg_endorsed_by_name",
            "dg_endorsed_at",
            "dg_approval_name",
            "dg_approval_date",
            "dg_approval_method",
            "received_at",
            "registered_at",
            "assessment_started_at",
            "assessment_deadline_at",
            "closing_deadline_at",
            "scheduled_meeting",
            "carryover_status",
            "on_commission_agenda",
            "agenda_placement",
            "implementation_status",
            "implementation_due_date",
            "commission_approved_at",
            "implementation_completed_at",
            "notes",
            "logged_by",
            "created_by",
            "assigned_to",
            "assigned_to_name",
            "allocated_to_label",
            "stage_display_label",
            "assigned_at",
            "created_at",
            "updated_at",
            "events",
            "is_assessment_overdue",
            "estimated_meeting_date",
            "is_attachment",
            "is_internal",
            "is_test",
            "follows_normal_route",
            "ready_for_manager_at",
            "assessment_html",
            "secretary_only",
            "requires_travel_letter",
            "travel_endorsers",
            "notify_emails",
            "parent_submission",
            "parent_reference",
            "parent_title",
            "attached_submissions",
            "co_assignments",
            "active_draft_delegate",
            "ai_brief_summary",
            "ai_brief_processed",
            "ai_brief_generated_at",
            "ai_brief_reviewed_at",
            "ai_brief_edited",
            "ai_brief_can_review",
            "ai_brief_reviewed_by_name",
            "ai_brief_author_reviewed_at",
            "ai_brief_author_edited",
            "ai_brief_author_can_review",
            "ai_brief_author_reviewed_by_name",
            "ai_brief_author_review_required",
            "ai_brief_can_generate",
            "ai_quality_score",
            "ai_quality_explanation",
            "ai_quality_dimensions",
            "ai_quality_review_effort",
            "ai_quality_processed",
            "ai_quality_generated_at",
            "preliminary_quality_score",
            "subway_map",
            "can_edit",
            "recall_deadline",
            "ai_package_gaps",
            "ai_package_ready",
            "ai_package_summary",
            "ai_package_processed",
            "ai_package_generated_at",
            "ai_transition_guidance",
            "ai_clarification_bilingual",
            "ai_policy_observations",
            "ai_policy_confidence",
            "ai_policy_summary",
            "ai_policy_processed",
            "ai_policy_generated_at",
        )
        read_only_fields = (
            "dg_approval_name",
            "dg_approval_date",
            "dg_approval_method",
            "subway_map",
            "applicant_tracking_code",
            "lodged_from_paper",
            "paper_signed_on",
            "paper_lodged_at",
            "commission_approved_at",
            "implementation_completed_at",
            "ai_policy_observations",
            "ai_policy_confidence",
            "ai_policy_summary",
            "ai_policy_processed",
            "ai_policy_generated_at",
            "ai_brief_summary",
            "ai_brief_processed",
            "ai_brief_generated_at",
            "ai_brief_reviewed_at",
            "ai_brief_edited",
            "ai_brief_author_reviewed_at",
            "ai_brief_author_edited",
            "ai_quality_score",
            "ai_quality_explanation",
            "ai_quality_dimensions",
            "ai_quality_review_effort",
            "ai_quality_processed",
            "ai_quality_generated_at",
            "preliminary_quality_score",
            "ai_package_gaps",
            "ai_package_ready",
            "ai_package_summary",
            "ai_package_processed",
            "ai_package_generated_at",
            "ai_transition_guidance",
            "ai_clarification_bilingual",
        )


class SubmissionDocumentSerializer(serializers.ModelSerializer):
    uploaded_by_username = serializers.CharField(source='uploaded_by.username', read_only=True)
    file_size = serializers.SerializerMethodField()
    content_type = serializers.SerializerMethodField()
    ocr_status_display = serializers.CharField(source='get_ocr_status_display', read_only=True)
    document_type_display = serializers.CharField(
        source='get_document_type_display', read_only=True,
    )
    version_count = serializers.SerializerMethodField()

    def get_version_count(self, obj):
        """Superseded versions on record (0 = never replaced)."""
        return obj.versions.count()

    def get_file_size(self, obj):
        try:
            return obj.file.size
        except Exception:
            return None

    def get_content_type(self, obj):
        name = obj.original_name.lower()
        if name.endswith('.pdf'):
            return 'application/pdf'
        if name.endswith(('.doc', '.docx')):
            return 'application/msword'
        if name.endswith(('.xls', '.xlsx')):
            return 'application/vnd.ms-excel'
        return 'application/octet-stream'

    class Meta:
        model = SubmissionDocument
        fields = (
            'id', 'original_name', 'description', 'note', 'uploaded_by_username',
            'uploaded_at', 'file_size', 'content_type',
            'version_num', 'version_count', 'archived_at',
            'required_document',
            'ocr_status', 'ocr_status_display', 'extracted_text', 'extracted_facts',
            'ocr_error', 'ocr_processed_at',
            'document_type', 'document_type_display', 'document_type_confidence',
            'document_type_note', 'document_classified_at',
            'ai_annotation_suggestions', 'ai_redaction_spans',
            'ai_summary', 'pack_source', 'page_range', 'pack_status', 'pack_error',
        )
        read_only_fields = fields


class MeetingBriefingPackSerializer(serializers.ModelSerializer):
    meeting_reference = serializers.CharField(
        source='meeting.reference_number', read_only=True,
    )
    meeting_title = serializers.CharField(source='meeting.title', read_only=True)
    downloads = serializers.SerializerMethodField()

    class Meta:
        model = MeetingBriefingPack
        fields = (
            'id', 'meeting', 'meeting_reference', 'meeting_title', 'status',
            'error_message', 'narrative_markdown', 'pack_data',
            'created_at', 'completed_at', 'downloads',
        )
        read_only_fields = fields

    def get_downloads(self, obj):
        if obj.status != MeetingBriefingPack.Status.READY:
            return None
        base = f"/api/meetings/briefing-packs/{obj.id}/download/"
        return {'html': f"{base}?format=html"}


class UserSignatureSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    def get_image_url(self, obj):
        from .media_urls import public_media_url

        return public_media_url(obj.image, self.context.get("request"))

    class Meta:
        model = UserSignature
        fields = ('id', 'image_url', 'created_at', 'updated_at')


class DocumentSignatureSerializer(serializers.ModelSerializer):
    signed_by_username  = serializers.CharField(source='signed_by.username',   read_only=True)
    signed_by_full_name = serializers.SerializerMethodField()

    def get_signed_by_full_name(self, obj):
        return obj.signed_by.get_full_name() or obj.signed_by.username

    class Meta:
        model = DocumentSignature
        fields = (
            'id', 'document', 'signed_by', 'signed_by_username', 'signed_by_full_name',
            'page_number', 'position_x', 'position_y', 'sig_scale',
            'snapshot', 'signed_date', 'created_at', 'updated_at', 'auth_method',
        )
        read_only_fields = ('id', 'signed_by', 'signed_by_username', 'signed_by_full_name',
                            'created_at', 'updated_at', 'auth_method')

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        if instance.snapshot:
            rep['snapshot'] = instance.snapshot.url
        return rep


class FormSectionSignatureSerializer(serializers.ModelSerializer):
    signed_by_username = serializers.CharField(source="signed_by.username", read_only=True)

    class Meta:
        model = FormSectionSignature
        fields = (
            "id",
            "submission",
            "section_key",
            "signed_by",
            "signed_by_username",
            "signer_name",
            "signed_at",
            "approved",
            "remarks",
            "signature_image",
            "auth_method",
        )
        read_only_fields = fields


class TravelApprovalLetterSerializer(serializers.ModelSerializer):
    class Meta:
        model = TravelApprovalLetter
        fields = (
            "id",
            "submission",
            "subject",
            "body_text",
            "body_html",
            "issued_at",
            "issued_by",
        )
        read_only_fields = fields


class DocumentAnnotationSerializer(serializers.ModelSerializer):
    annotated_by_username = serializers.CharField(source='annotated_by.username', read_only=True)

    class Meta:
        model = DocumentAnnotation
        fields = (
            'id', 'document', 'annotated_by', 'annotated_by_username',
            'page_number', 'fabric_json', 'snapshot', 'note',
            'created_at', 'updated_at',
        )
        read_only_fields = ('id', 'annotated_by', 'annotated_by_username', 'created_at', 'updated_at')

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        if instance.snapshot:
            rep['snapshot'] = instance.snapshot.url
        return rep


class RequiredDocumentSerializer(serializers.ModelSerializer):
    form_type_code = serializers.CharField(source='form_type.code', read_only=True, default=None)
    form_category_name = serializers.CharField(source='form_category.name', read_only=True, default=None)
    required_form_code = serializers.CharField(source='required_form.code', read_only=True, default=None)
    required_form_name = serializers.CharField(source='required_form.name', read_only=True, default=None)

    class Meta:
        model = RequiredDocument
        fields = (
            'id', 'form_type', 'form_type_code',
            'form_category', 'form_category_name',
            'required_form', 'required_form_code', 'required_form_name',
            'name', 'description', 'order', 'is_active',
            'expected_document_type', 'ministry_only',
        )


class ChecklistItemSerializer(serializers.ModelSerializer):
    document_name = serializers.CharField(source='document.name', read_only=True)
    document_description = serializers.CharField(source='document.description', read_only=True)
    checked_by_username = serializers.CharField(source='checked_by.username', read_only=True)
    required_form_id = serializers.IntegerField(source='document.required_form_id', read_only=True, default=None)
    required_form_code = serializers.CharField(source='document.required_form.code', read_only=True, default=None)
    required_form_name = serializers.CharField(source='document.required_form.name', read_only=True, default=None)
    mandatory_for_stage = serializers.CharField(source='document.mandatory_for_stage', read_only=True, default=None)

    class Meta:
        model = SubmissionChecklistItem
        fields = ('id', 'document', 'document_name', 'document_description',
                  'is_present', 'notes', 'checked_by_username', 'checked_at',
                  'required_form_id', 'required_form_code', 'required_form_name',
                  'mandatory_for_stage', 'content_mismatch')
        read_only_fields = ('document', 'checked_by_username', 'checked_at')

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # The DG signs on paper and HR must upload the signed letter before a ministry
        # paper goes to PSC (enforced in SubmissionViewSet.transition), so show that slot
        # as required while the paper is with HR. The stored flag stays blank so the
        # OPSC-side checklist gates are unchanged.
        sub = instance.submission
        if (
            not data.get('mandatory_for_stage')
            and sub.current_stage in (WorkflowStage.DRAFT, WorkflowStage.RETURNED_FOR_CLARIFICATION)
            and not sub.is_internal
            and not sub.secretary_only
            and not sub.lodged_from_paper
        ):
            from .ai.signature_check import is_dg_slot

            if is_dg_slot(instance.document):
                data['mandatory_for_stage'] = sub.current_stage
        return data


def ministry_email_domains(ministry_id):
    """Email domains observed on this ministry's existing verified accounts
    (any active Profile linked to it) — used to bound the ad-hoc notify_emails
    list to the submitting organization, since those addresses are otherwise
    free-text and unverified."""
    from .models import Profile

    if not ministry_id:
        return set()
    emails = (
        Profile.objects.filter(ministry_id=ministry_id, user__is_active=True)
        .exclude(user__email="")
        .values_list("user__email", flat=True)
    )
    return {e.rsplit("@", 1)[-1].lower() for e in emails if "@" in e}


def assert_notify_emails_match_ministry(ministry_id, emails, field_name="notify_emails"):
    """Raise a ValidationError if any email's domain isn't one used by
    this ministry's existing accounts. Fails closed if no domain can be
    inferred (no verified accounts yet for this ministry). Used for both
    notify_emails and applicant_email — field_name controls which key the
    error is attached to."""
    if not emails:
        return
    domains = ministry_email_domains(ministry_id)
    if not domains:
        raise serializers.ValidationError({
            field_name: "Can't verify additional recipients for this ministry yet — "
                        "contact PSC IT to add them, or leave this list empty.",
        })
    bad = [e for e in emails if e.rsplit("@", 1)[-1].lower() not in domains]
    if bad:
        allowed = ", ".join(sorted(f"@{d}" for d in domains))
        raise serializers.ValidationError({
            field_name: f"These addresses aren't in your ministry's domain ({allowed}): "
                        f"{', '.join(bad)}.",
        })


class SubmissionPrivateNoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubmissionPrivateNote
        fields = ("id", "submission", "body", "updated_at")
        read_only_fields = ("id", "submission", "updated_at")


# A submission is "settled" once the Commission has ruled on it or it has left
# the pipeline. Until then its title is taken, so a second submission with the
# same title from the same ministry/unit is a double entry rather than a new
# matter. The deferred / tabled / sent-back stages are deliberately absent —
# those submissions are still in flight.
_SETTLED_STAGES = frozenset({
    WorkflowStage.APPROVED,
    WorkflowStage.NOTED,
    WorkflowStage.NOT_APPROVED,
    WorkflowStage.REJECTED,
    WorkflowStage.RETURNED,
    WorkflowStage.RECALLED,
    WorkflowStage.MINUTES_DRAFTED_SIGNED,
    WorkflowStage.DECISION_ENTERED_ASSIGNED,
    WorkflowStage.UNDER_IMPLEMENTATION,
    WorkflowStage.IMPLEMENTATION_REPORT,
})


def assert_title_not_duplicate(title, *, ministry_id, unit_id, is_test, exclude_pk=None):
    """Reject a second still-open submission with the same title from the same
    ministry — or, for OPSC-internal papers, the same unit.

    Staff in training lodged the same paper twice without noticing. Scoping the
    block to still-open submissions keeps legitimate repeats working: once the
    first "Monthly report" has been decided, the next one goes through.
    """
    cleaned = (title or "").strip()
    if not cleaned or ministry_id is None:
        return
    qs = Submission.objects.filter(
        title__iexact=cleaned,
        ministry_id=ministry_id,
        unit_id=unit_id,
        is_attachment=False,
        is_test=is_test,
    ).exclude(current_stage__in=_SETTLED_STAGES)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    clash = qs.only("reference_number").first()
    if clash:
        label = clash.reference_number or "Another draft"
        raise serializers.ValidationError({
            "title": (
                f"{label} already uses this title and is still open. Open that "
                "submission instead, or give this one a title that tells the two apart."
            ),
        })


class SubmissionWriteSerializer(serializers.ModelSerializer):
    # Ministry is required for external submissions but auto-resolved for internal
    # (CSU/ODU) submissions on the backend, so we make it optional here.
    ministry = serializers.PrimaryKeyRelatedField(
        queryset=Ministry.objects.all(),
        required=False,
        allow_null=True,
    )
    unit = serializers.PrimaryKeyRelatedField(
        queryset=Unit.objects.select_related("department__ministry").all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Submission
        fields = (
            "id",
            "title",
            "form_category",
            "form_type_code",
            "agenda_category",
            "ministry",
            "department",
            "unit",
            "routed_unit",
            "classification",
            "received_at",
            "registered_at",
            "closing_deadline_at",
            "scheduled_meeting",
            "notes",
            "parent_submission",
            "is_attachment",
            "is_internal",
            "is_test",
            "follows_normal_route",
            "travel_endorsers",
            "notify_emails",
            "applicant_email",
        )
        read_only_fields = ("id", "is_internal", "follows_normal_route", "secretary_only", "requires_travel_letter")

    def validate_notify_emails(self, value):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.core.validators import validate_email

        if not isinstance(value, list):
            raise serializers.ValidationError("notify_emails must be a list of email addresses.")
        cleaned = []
        seen = set()
        for raw in value:
            email = (raw or "").strip().lower()
            if not email:
                continue
            try:
                validate_email(email)
            except DjangoValidationError:
                raise serializers.ValidationError(f"'{raw}' is not a valid email address.")
            if email not in seen:
                seen.add(email)
                cleaned.append(email)
        if len(cleaned) > 8:
            raise serializers.ValidationError("You can add up to 8 additional email addresses.")
        return cleaned

    def validate_applicant_email(self, value):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.core.validators import validate_email

        email = (value or "").strip().lower()
        if not email:
            return ""
        try:
            validate_email(email)
        except DjangoValidationError:
            raise serializers.ValidationError(f"'{value}' is not a valid email address.")
        return email

    def validate(self, attrs):
        unit = attrs.get("unit")
        if unit:
            attrs["department"] = unit.department
            attrs["ministry"] = unit.department.ministry
            if unit.routed_unit and not attrs.get("routed_unit"):
                attrs["routed_unit"] = unit.routed_unit

        if "notify_emails" in attrs:
            ministry = attrs.get("ministry") or (self.instance.ministry if self.instance else None)
            # If ministry isn't known yet (e.g. the ministry_hr create path, where it's
            # resolved server-side after validation), the view's perform_create asserts
            # this instead — skip here rather than block on an incomplete picture.
            if ministry:
                assert_notify_emails_match_ministry(ministry.id, attrs["notify_emails"])

        if attrs.get("applicant_email"):
            ministry = attrs.get("ministry") or (self.instance.ministry if self.instance else None)
            # Same "resolved later" caveat as notify_emails above — perform_create
            # asserts this instead when ministry isn't known yet at validate()-time.
            if ministry:
                assert_notify_emails_match_ministry(
                    ministry.id, [attrs["applicant_email"]], field_name="applicant_email",
                )

        request = self.context.get("request")
        if not request or not getattr(request, "user", None):
            return attrs
        try:
            profile = request.user.psc_profile
            role = profile.role
        except Exception:
            return attrs
        from .compliance_forms import assert_compliance_may_use_form_type

        form_type_code = attrs.get("form_type_code") or ""
        if form_type_code.startswith("COMP-"):
            # Compliance submissions are created directly in SCDMS by Compliance staff.
            # Raises PermissionDenied for non-compliance roles or disallowed PSA forms.
            assert_compliance_may_use_form_type(role, form_type_code)
        from .travel_forms import assert_may_create_secretary_travel_form, normalize_form_type_code

        code = normalize_form_type_code(form_type_code)
        if code:
            attrs["form_type_code"] = code
            assert_may_create_secretary_travel_form(profile, code)

        agenda_code = (attrs.get("agenda_category") or "").strip()
        if agenda_code:
            from .agenda_sections import apply_agenda_section_defaults, validate_agenda_section_code

            try:
                attrs["agenda_category"] = validate_agenda_section_code(agenda_code)
                apply_agenda_section_defaults(attrs)
            except ValueError as exc:
                raise serializers.ValidationError({"agenda_category": str(exc)}) from exc

        # Block a duplicate title (an attachment legitimately repeats its form's
        # name, so those are exempt). The ministry/unit the submission belongs to
        # is only resolved server-side after validation on the internal and
        # ministry_hr create paths, so fall back to the creator's own org — the
        # same "resolved later" caveat as notify_emails above.
        if "title" in attrs and not (attrs.get("is_attachment") or getattr(self.instance, "is_attachment", False)):
            ministry = attrs.get("ministry") or (self.instance.ministry if self.instance else None)
            unit = attrs.get("unit") or (self.instance.unit if self.instance else None)
            ministry_id = ministry.id if ministry else None
            unit_id = unit.id if unit else None
            if ministry_id is None:
                from .opsc_access import MINISTRY_SIDE_ROLES

                if role in MINISTRY_SIDE_ROLES:
                    ministry_id, unit_id = profile.ministry_id, unit_id or profile.unit_id
                else:
                    from .org_structure import resolve_opsc_submission_org

                    try:
                        org = resolve_opsc_submission_org(profile)
                    except ValueError:
                        org = None  # the view rejects this create anyway
                    if org:
                        ministry_id = org["ministry_id"]
                        unit_id = unit_id or org.get("unit_id")
            assert_title_not_duplicate(
                attrs["title"],
                ministry_id=ministry_id,
                unit_id=unit_id,
                is_test=bool(attrs.get("is_test") or getattr(self.instance, "is_test", False)),
                exclude_pk=self.instance.pk if self.instance else None,
            )
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        user = request.user
        return Submission.objects.create(created_by=user, **validated_data)


class PSCFormFieldSerializer(serializers.ModelSerializer):
    class Meta:
        model = PSCFormField
        fields = ('id', 'form_type', 'label', 'field_key', 'field_type',
                  'placeholder', 'help_text', 'choices', 'is_required', 'display_order',
                  'start_new_page')
        read_only_fields = ('form_type',)


class PSCFormResponseSerializer(serializers.ModelSerializer):
    class Meta:
        model = PSCFormResponse
        fields = ('id', 'submission', 'form_type', 'data', 'created_at', 'updated_at')
        read_only_fields = ('submission', 'form_type', 'created_at', 'updated_at')


class PSCFormTypeSerializer(serializers.ModelSerializer):
    form_category_name = serializers.CharField(source='form_category.name', read_only=True)
    agenda_category_display = serializers.SerializerMethodField()

    class Meta:
        model = PSCFormType
        fields = ('id', 'code', 'name', 'description', 'form_category',
                  'form_category_name', 'is_digitized', 'digitized_form_key',
                  'is_checklist', 'checklist_form_type',
                  'routed_unit', 'assessment_deadline_days',
                  'is_active', 'display_order', 'agenda_category', 'agenda_category_display',
                  'approval_chain')

    def get_agenda_category_display(self, obj):
        from .agenda_sections import agenda_section_label
        return agenda_section_label(obj.agenda_category or "")

    def validate_agenda_category(self, value):
        from rest_framework.exceptions import ValidationError

        from .agenda_sections import validate_agenda_section_code

        code = (value or "").strip()
        if not code:
            return ""
        try:
            return validate_agenda_section_code(code, allow_inactive=True)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc


class TransitionSerializer(serializers.Serializer):
    new_stage = serializers.ChoiceField(choices=WorkflowStage.choices)
    remarks = serializers.CharField(required=False, allow_blank=True)
    remarks_html = serializers.CharField(
        required=False, allow_blank=True,
        help_text="Rich-text remarks from the note editor. When present, the "
                   "server derives `remarks` (plain text) from this and ignores "
                   "any plain `remarks` sent alongside it.",
    )
    acknowledge_gaps = serializers.BooleanField(required=False, default=False)
    acknowledge_no_form_type = serializers.BooleanField(required=False, default=False)
    # HR attests the DG signed the paper (ministry papers, Draft -> Submitted).
    dg_approval_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    dg_approval_date = serializers.DateField(required=False, allow_null=True)
    # The Secretary may name the unit when forwarding a ministry paper to a Manager;
    # blank means "the unit the form type belongs to".
    routed_unit = serializers.CharField(required=False, allow_blank=True, max_length=16)


class UserProfileSerializer(serializers.ModelSerializer):
    """Full user record (User + Profile) for admin listing."""
    role            = serializers.SerializerMethodField()
    ministry_id     = serializers.SerializerMethodField()
    ministry_name   = serializers.SerializerMethodField()
    department_id   = serializers.SerializerMethodField()
    department_name = serializers.SerializerMethodField()
    unit_id         = serializers.SerializerMethodField()
    unit_name       = serializers.SerializerMethodField()
    # Security — lockout info injected from view context (batch-loaded, no N+1)
    is_locked       = serializers.SerializerMethodField()
    hard_locked     = serializers.SerializerMethodField()
    failed_attempts = serializers.SerializerMethodField()
    two_factor_enabled = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id", "username", "email", "first_name", "last_name", "is_active", "date_joined",
            "role", "ministry_id", "ministry_name", "department_id", "department_name",
            "unit_id", "unit_name",
            "is_locked", "hard_locked", "failed_attempts", "two_factor_enabled",
        )

    def _profile(self, obj):
        try:
            return obj.psc_profile
        except Profile.DoesNotExist:
            return None

    def get_role(self, obj):
        p = self._profile(obj)
        return p.role if p else None

    def get_ministry_id(self, obj):
        p = self._profile(obj)
        return p.ministry_id if p else None

    def get_ministry_name(self, obj):
        p = self._profile(obj)
        return p.ministry.name if p and p.ministry else None

    def get_department_id(self, obj):
        p = self._profile(obj)
        return p.department_id if p else None

    def get_department_name(self, obj):
        p = self._profile(obj)
        return p.department.name if p and p.department else None

    def get_unit_id(self, obj):
        p = self._profile(obj)
        return p.unit_id if p else None

    def get_unit_name(self, obj):
        p = self._profile(obj)
        return p.unit.name if p and p.unit else None

    def get_is_locked(self, obj):
        """True if axes has locked this username out, or it is permanently locked."""
        if obj.username in self.context.get("locked_usernames", set()):
            return True
        p = self._profile(obj)
        return bool(p and p.hard_locked)

    def get_hard_locked(self, obj):
        """True if the account is permanently locked (superuser unlock only)."""
        p = self._profile(obj)
        return bool(p and p.hard_locked)

    def get_failed_attempts(self, obj):
        """Number of consecutive failed attempts recorded by axes."""
        return self.context.get("attempts_map", {}).get(obj.username, 0)

    def get_two_factor_enabled(self, obj):
        p = self._profile(obj)
        return p.two_factor_enabled if p else False


# ── User Feedback Serializers ─────────────────────────────────────────────────

class FeedbackCommentSerializer(serializers.ModelSerializer):
    author_username = serializers.ReadOnlyField(source="author.username")

    class Meta:
        model = FeedbackComment
        fields = (
            "id", "report", "author", "author_username", "body", "image", "is_internal",
            "created_at",
            "ai_summary", "ai_severity", "ai_category", "ai_translated_text",
            "ai_processed",
        )
        read_only_fields = (
            "id", "author", "created_at",
            "ai_summary", "ai_severity", "ai_category", "ai_translated_text",
            "ai_processed",
        )

    MAX_IMAGE_BYTES = 8 * 1024 * 1024

    def validate_image(self, value):
        if value is None:
            return value
        from .file_validation import FileValidationError, validate_upload

        if value.size > self.MAX_IMAGE_BYTES:
            raise serializers.ValidationError("Image is too large (maximum 8 MB).")
        try:
            validate_upload(value, kind="image")
        except FileValidationError as exc:
            raise serializers.ValidationError(str(exc))
        return value

    def validate(self, attrs):
        if not (attrs.get("body") or "").strip() and not attrs.get("image"):
            raise serializers.ValidationError("Write a note or attach an image.")
        return attrs

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        rep["image"] = instance.image.url if instance.image else None
        return rep


# ── Collaboration: Comments (A7) ──────────────────────────────────────────────

class CommentSerializer(serializers.ModelSerializer):
    """Polymorphic discussion comment. `target` is supplied by the view, not the client."""

    author_username = serializers.ReadOnlyField(source="author.username")
    author_name = serializers.SerializerMethodField()
    author_role_label = serializers.SerializerMethodField()
    author_picture = serializers.SerializerMethodField()
    is_author = serializers.SerializerMethodField()
    can_moderate = serializers.SerializerMethodField()
    reply_count = serializers.IntegerField(source="replies.count", read_only=True)

    class Meta:
        model = Comment
        fields = (
            "id", "body", "is_internal", "parent", "field_key",
            "resolved_at", "resolved_by_name",
            "author", "author_username", "author_name", "author_role_label", "author_picture",
            "is_author", "can_moderate",
            "edited_at", "edit_count", "is_deleted", "reply_count",
            "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "author", "edited_at", "edit_count",
            "is_deleted", "created_at", "updated_at", "field_key", "resolved_at",
        )

    resolved_by_name = serializers.SerializerMethodField()

    def get_resolved_by_name(self, obj):
        u = obj.resolved_by
        return (u.get_full_name() or u.username) if u else ""

    def _profile(self, user):
        return getattr(user, "psc_profile", None)

    def get_author_name(self, obj):
        return obj.author.get_full_name() or obj.author.username

    def get_author_role_label(self, obj):
        p = self._profile(obj.author)
        if not p:
            return ""
        try:
            return p.get_role_display()
        except Exception:
            return p.role or ""

    def get_author_picture(self, obj):
        from .media_urls import public_media_url

        p = self._profile(obj.author)
        if not p or not p.profile_picture:
            return None
        return public_media_url(p.profile_picture, self.context.get("request"))

    def get_is_author(self, obj):
        request = self.context.get("request")
        return bool(request and obj.author_id == request.user.id)

    def get_can_moderate(self, obj):
        request = self.context.get("request")
        if not request:
            return False
        u = request.user
        return bool(obj.author_id == u.id or u.is_superuser or u.is_staff)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Tombstone soft-deleted comments — keep the thread structure, drop the content.
        if instance.is_deleted:
            data["body"] = ""
            data["author_name"] = ""
            data["author_username"] = ""
            data["author_picture"] = None
            data["author_role_label"] = ""
        return data


class FeedbackReportSerializer(serializers.ModelSerializer):
    created_by_username = serializers.ReadOnlyField(source="created_by.username")
    assigned_to_username = serializers.ReadOnlyField(source="assigned_to.username")
    comment_count = serializers.IntegerField(source="comments.count", read_only=True)

    class Meta:
        model = FeedbackReport
        fields = (
            "id", "title", "description", "feedback_type", "severity", "status",
            "screenshot", "annotated_screenshot", "page_url", "module_name",
            "browser_info", "viewport_size", "system_version",
            "created_by", "created_by_username", "assigned_to", "assigned_to_username",
            "created_at", "updated_at", "resolved_at", "comment_count",
        )
        read_only_fields = ("id", "created_by", "created_at", "updated_at", "resolved_at")

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        # Return path-only URLs for media fields so the browser resolves them
        # relative to the current origin — avoids Host-header port-stripping issues.
        if instance.screenshot:
            rep["screenshot"] = instance.screenshot.url
        if instance.annotated_screenshot:
            rep["annotated_screenshot"] = instance.annotated_screenshot.url
        return rep

    def create(self, validated_data):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            validated_data["created_by"] = request.user
        return super().create(validated_data)


class FeedbackReportDetailSerializer(FeedbackReportSerializer):
    comments = FeedbackCommentSerializer(many=True, read_only=True)

    class Meta(FeedbackReportSerializer.Meta):
        fields = FeedbackReportSerializer.Meta.fields + ("comments",)


class FeedbackChecklistResponseSerializer(serializers.ModelSerializer):
    username = serializers.ReadOnlyField(source="user.username")

    class Meta:
        model = FeedbackChecklistResponse
        fields = (
            "id", "user", "username", "unit", "section_id", "section_title",
            "item_id", "item_text", "rating", "comment", "screenshot",
            "created_at", "updated_at",
        )
        read_only_fields = ("id", "user", "created_at", "updated_at")

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        if instance.screenshot:
            rep["screenshot"] = instance.screenshot.url
        return rep


class UserAdminUpdateSerializer(serializers.Serializer):
    """Update User fields + Profile role/ministry/department."""
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    role = serializers.ChoiceField(choices=Role.choices)
    ministry_id = serializers.IntegerField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    unit_id = serializers.IntegerField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        unit_id = attrs.get("unit_id")
        department_id = attrs.get("department_id")
        if unit_id is not None and unit_id != "":
            try:
                unit = Unit.objects.select_related("department").get(pk=unit_id)
            except Unit.DoesNotExist:
                raise serializers.ValidationError({"unit_id": "Unit not found."})
            if department_id and unit.department_id != department_id:
                raise serializers.ValidationError(
                    {"unit_id": "Unit must belong to the selected department."}
                )
            attrs["department_id"] = unit.department_id
            if unit.department.ministry_id:
                attrs["ministry_id"] = unit.department.ministry_id
        return attrs

    def validate_username(self, value):
        user = self.instance
        if User.objects.exclude(pk=user.pk).filter(username=value).exists():
            raise serializers.ValidationError("Username already taken.")
        return value

    def update(self, instance, validated_data):
        instance.username = validated_data.get("username", instance.username)
        instance.email = validated_data.get("email", instance.email) or ""
        if "first_name" in validated_data:
            instance.first_name = validated_data["first_name"] or ""
        if "last_name" in validated_data:
            instance.last_name = validated_data["last_name"] or ""
        if "is_active" in validated_data:
            instance.is_active = validated_data["is_active"]
        instance.save()

        try:
            profile = instance.psc_profile
        except Profile.DoesNotExist:
            profile = Profile(user=instance)

        profile.role = validated_data["role"]
        profile.ministry_id = validated_data.get("ministry_id")
        profile.department_id = validated_data.get("department_id")
        if "unit_id" in validated_data:
            profile.unit_id = validated_data.get("unit_id")
        profile.save()
        return instance


class FlyingAgendaBriefSerializer(serializers.ModelSerializer):
    """The short brief a responsible unit files for a flying agenda item."""

    is_complete = serializers.BooleanField(read_only=True)
    completed_by_name = serializers.SerializerMethodField()

    def get_completed_by_name(self, obj):
        if not obj.completed_by_id:
            return ""
        return obj.completed_by.get_full_name() or obj.completed_by.username

    class Meta:
        model = FlyingAgendaBrief
        fields = (
            "subject", "background", "recommendation",
            "is_complete", "completed_at", "completed_by_name", "updated_at",
        )
        read_only_fields = ("completed_at", "updated_at")


class AgendaItemSerializer(serializers.ModelSerializer):
    submission_reference = serializers.CharField(source="submission.reference_number", read_only=True)
    submission_title     = serializers.CharField(source="submission.title", read_only=True)
    submission_ministry  = serializers.SerializerMethodField()
    category_display     = serializers.SerializerMethodField()
    form_type_display    = serializers.SerializerMethodField()
    lodged_from_paper    = serializers.BooleanField(source="submission.lodged_from_paper", read_only=True)
    responsible_unit     = serializers.CharField(source="submission.routed_unit", read_only=True)
    flying_brief         = serializers.SerializerMethodField()
    matters_arising_label        = serializers.SerializerMethodField()
    matters_arising_agenda_label = serializers.SerializerMethodField()
    live_outcome         = serializers.SerializerMethodField()
    live_outcome_label   = serializers.SerializerMethodField()
    live_outcome_at      = serializers.SerializerMethodField()

    def _arising(self, obj):
        cache = self.context.setdefault("_arising_cache", {})
        if obj.pk not in cache:
            from .agenda_document import derive_matters_arising

            cache[obj.pk] = derive_matters_arising(obj) if obj.category == "matters_arising" else ("", "")
        return cache[obj.pk]

    def get_matters_arising_label(self, obj):
        return self._arising(obj)[0]

    def get_matters_arising_agenda_label(self, obj):
        return self._arising(obj)[1]

    # The outcome only reaches the Sitting Pack when the meeting has live
    # outcomes switched on, so real sittings behave exactly as before.
    def get_live_outcome(self, obj):
        return obj.live_outcome if obj.meeting.show_live_outcomes else ""

    def get_live_outcome_label(self, obj):
        return obj.get_live_outcome_display() if obj.meeting.show_live_outcomes and obj.live_outcome else ""

    def get_live_outcome_at(self, obj):
        if not obj.meeting.show_live_outcomes or not obj.live_outcome_at:
            return None
        return obj.live_outcome_at.isoformat()

    def get_flying_brief(self, obj):
        if not obj.is_flying:
            return None
        brief = getattr(obj, "flying_brief", None)
        return FlyingAgendaBriefSerializer(brief).data if brief else None

    def get_submission_ministry(self, obj):
        return obj.submission.ministry.name if obj.submission.ministry else ""

    def get_category_display(self, obj):
        from .agenda_sections import agenda_section_label
        return agenda_section_label(obj.category or "")

    def get_form_type_display(self, obj):
        from .models import PSCFormType
        if not obj.form_type_code:
            return ""
        ft = PSCFormType.objects.filter(code=obj.form_type_code).first()
        return ft.name if ft else obj.form_type_code

    def validate_category(self, value):
        from rest_framework.exceptions import ValidationError

        from .agenda_sections import validate_agenda_section_code

        code = (value or "").strip()
        if not code:
            return ""
        try:
            return validate_agenda_section_code(code, allow_inactive=True)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    class Meta:
        model = AgendaItem
        fields = (
            "id", "meeting", "submission", "submission_reference", "submission_title",
            "submission_ministry", "sequence", "category", "category_display",
            "form_type_code", "form_type_display",
            "matters_arising_agenda_no", "matters_arising_meeting_ref",
            "agenda_blurb", "agenda_blurb_processed", "lodged_from_paper",
            "is_flying", "raised_by_label", "responsible_unit", "flying_brief",
            "live_outcome", "live_outcome_label", "live_outcome_at",
            "agenda_no", "matters_arising_label", "matters_arising_agenda_label",
        )
        read_only_fields = (
            "agenda_blurb", "agenda_blurb_processed", "form_type_code",
            "is_flying", "raised_by_label", "agenda_no",
        )


class MeetingSerializer(serializers.ModelSerializer):
    agenda_items = serializers.SerializerMethodField()
    agenda_count = serializers.SerializerMethodField()
    agenda_readiness = serializers.SerializerMethodField()
    decisions_count = serializers.SerializerMethodField()
    agenda_approved_by_name = serializers.SerializerMethodField()
    flying_minute_signatures = serializers.SerializerMethodField()
    # Effective submission deadline: manual cutoff if set, else auto 3-day rule
    effective_cutoff = serializers.DateTimeField(read_only=True)

    def get_agenda_items(self, obj):
        """Draft/with_chairman agenda item content (submission titles,
        ministries, blurbs) must not reach Commissioners or read-only OPSC
        viewers before it's circulated — see agenda_content_visible_to().
        This field used to bind straight to obj.agenda_items.all() with no
        role check at all, so any authenticated user's /meetings/ response
        carried the full draft agenda regardless of who was asking.
        agenda_count/agenda_readiness (item count only, no content) are
        deliberately left visible to everyone."""
        from .opsc_access import agenda_content_visible_to

        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None
        if not agenda_content_visible_to(user, obj.agenda_status):
            return []
        # obj.agenda_items.all() reuses the prefetch_related manager (see
        # _agenda_item_count below) instead of issuing a fresh query.
        return AgendaItemSerializer(obj.agenda_items.all(), many=True, context=self.context).data

    def get_agenda_approved_by_name(self, obj):
        return obj.agenda_approved_by.username if obj.agenda_approved_by else None

    def _agenda_item_count(self, obj):
        # len() on the already-`prefetch_related`d manager (MeetingViewSet.queryset)
        # reuses the cached rows instead of issuing a fresh COUNT(*) — obj.agenda_items
        # .count() always hits the DB even when the same rows are already loaded.
        return len(obj.agenda_items.all())

    def get_agenda_count(self, obj):
        return self._agenda_item_count(obj)

    def get_agenda_readiness(self, obj):
        # Chairman's "enough agenda to convene?" signal.
        return obj.agenda_readiness(count=self._agenda_item_count(obj))

    def get_flying_minute_signatures(self, obj):
        if obj.type != MeetingType.FLYING_MINUTE:
            return []
        sigs = obj.flying_minute_signatures.select_related("member").all()
        return FlyingMinuteSignatureSerializer(sigs, many=True).data

    class Meta:
        model = Meeting
        fields = (
            "id",
            "reference_number",
            "title",
            "psc_meeting_number",
            "date",
            "time",
            "venue",
            "type",
            "status",
            "notes",
            "recording_audio_source",
            "submission_cutoff",
            "effective_cutoff",
            "max_items",
            "min_items",
            "agenda_status",
            "show_live_outcomes",
            "agenda_approved_by",
            "agenda_approved_by_name",
            "agenda_approved_at",
            "agenda_items",
            "agenda_count",
            "agenda_readiness",
            "decisions_count",
            "flying_minute_signatures",
        )

    def get_decisions_count(self, obj):
        # Count submissions in this meeting that are in a post-sitting stage
        return obj.agenda_items.filter(
            submission__current_stage__in=[
                WorkflowStage.APPROVED,
                WorkflowStage.REJECTED,
                WorkflowStage.RETURNED,
                WorkflowStage.MINUTES_DRAFTED_SIGNED,
                WorkflowStage.DECISION_ENTERED_ASSIGNED,
                WorkflowStage.UNDER_IMPLEMENTATION,
                WorkflowStage.IMPLEMENTATION_REPORT,
            ]
        ).count()


class SetPasswordSerializer(serializers.Serializer):
    """Admin-initiated password reset (no old-password required)."""
    password = serializers.CharField(min_length=8, write_only=True)


class TOTPVerifySerializer(serializers.Serializer):
    """Verify a 6-digit TOTP code (Microsoft Authenticator).
    In DEMO_MODE, accepts push_approved=true to simulate push notification."""
    username = serializers.CharField()
    code = serializers.CharField(min_length=6, max_length=6, required=False)
    push_approved = serializers.BooleanField(default=False, required=False)

    def validate(self, attrs):
        from django.conf import settings
        try:
            user = User.objects.get(username=attrs["username"])
        except User.DoesNotExist:
            raise serializers.ValidationError("Invalid credentials.")

        from .totp import verify_totp_code, generate_totp
        profile = getattr(user, 'psc_profile', None)
        if not profile or not profile.totp_secret:
            raise serializers.ValidationError("2FA not configured for this account.")

        # Demo mode: push notification simulation
        if settings.DEMO_MODE and attrs.get("push_approved"):
            code = generate_totp(profile.totp_secret)
            if not verify_totp_code(profile.totp_secret, code):
                raise serializers.ValidationError("Push approval failed.")
            attrs["user"] = user
            attrs["via_push_demo"] = True
            return attrs

        # Normal TOTP code verification
        code = attrs.get("code")
        if not code:
            raise serializers.ValidationError("Verification code is required.")
        if not verify_totp_code(profile.totp_secret, code):
            raise serializers.ValidationError("Invalid verification code.")

        attrs["user"] = user
        attrs["via_push_demo"] = False
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    """Request a password reset link by email."""

    email = serializers.EmailField()

    def validate_email(self, value):
        return (value or "").strip().lower()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Confirm password reset with token + new password."""
    token = serializers.CharField()
    password = serializers.CharField(min_length=8, write_only=True)

    def validate_token(self, value):
        from .models import PasswordResetToken
        try:
            rt = PasswordResetToken.objects.get(token=value)
        except PasswordResetToken.DoesNotExist:
            raise serializers.ValidationError("Invalid or expired reset link.")
        if not rt.is_valid():
            raise serializers.ValidationError("This reset link has expired.")
        return rt

    def validate_password(self, value):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .validators import validate_complexity

        try:
            validate_complexity(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value

    def save(self):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .validators import record_password, validate_history

        rt = self.validated_data["token"]
        user = rt.user
        password = self.validated_data["password"]
        try:
            validate_history(password, user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        record_password(user)
        user.set_password(password)
        user.save(update_fields=["password"])
        rt.used = True
        rt.save(update_fields=["used"])
        return user


class PinResetRequestSerializer(serializers.Serializer):
    """Request a session-PIN reset link by email."""

    email = serializers.EmailField()

    def validate_email(self, value):
        return (value or "").strip().lower()


class PinResetConfirmSerializer(serializers.Serializer):
    """Confirm PIN reset with token + new PIN."""
    token = serializers.CharField()
    pin = serializers.CharField(write_only=True)

    def validate_token(self, value):
        from .models import PinResetToken
        try:
            rt = PinResetToken.objects.get(token=value)
        except PinResetToken.DoesNotExist:
            raise serializers.ValidationError("Invalid or expired reset link.")
        if not rt.is_valid():
            raise serializers.ValidationError("This reset link has expired.")
        return rt

    def validate_pin(self, value):
        if not value.isdigit() or not (4 <= len(value) <= 6):
            raise serializers.ValidationError("PIN must be 4-6 digits.")
        return value

    def save(self):
        from django.contrib.auth.hashers import make_password
        from django.utils import timezone as _tz

        from .models import TrustedSession

        rt = self.validated_data["token"]
        user = rt.user
        pin = self.validated_data["pin"]

        profile = user.psc_profile
        profile.session_pin = make_password(pin)
        profile.session_pin_set_at = _tz.now()
        profile.save(update_fields=["session_pin", "session_pin_set_at"])

        # The device trust tied to the old (forgotten) PIN is no longer
        # meaningful — require a full password/TOTP login next time rather
        # than silently re-trusting whichever device requested this reset.
        TrustedSession.objects.filter(user=user, is_active=True).update(is_active=False)

        rt.used = True
        rt.save(update_fields=["used"])
        return user


class SystemPermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemPermission
        fields = ("id", "code", "label", "description", "category", "is_builtin", "is_enforced")

    def validate_code(self, value):
        qs = SystemPermission.objects.filter(code=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A permission with this code already exists.")
        return value


class RoleDefinitionSerializer(serializers.ModelSerializer):
    role_label   = serializers.CharField(source="get_role_display", read_only=True)
    permissions  = SystemPermissionSerializer(many=True, read_only=True)
    user_count   = serializers.SerializerMethodField()
    agenda_section_ids = serializers.SerializerMethodField()

    def get_user_count(self, obj):
        return Profile.objects.filter(role=obj.role).count()

    def get_agenda_section_ids(self, obj):
        from .agenda_sections import agenda_section_ids_for_role

        return agenda_section_ids_for_role(obj.role)

    class Meta:
        model = RoleDefinition
        fields = (
            "id",
            "role",
            "role_label",
            "description",
            "is_builtin",
            "permissions",
            "user_count",
            "agenda_section_ids",
        )


class RoleDefinitionWriteSerializer(serializers.Serializer):
    """Update description, permissions, and agenda-section routing for a role."""
    description    = serializers.CharField(required=False, allow_blank=True)
    permission_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, allow_empty=True
    )
    agenda_section_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True,
        help_text="Agenda sections that notify this role when a submission is lodged.",
    )

    def validate_agenda_section_ids(self, value):
        if value is None:
            return value
        ids = list({int(pk) for pk in value})
        found = set(
            AgendaSection.objects.filter(id__in=ids).values_list("id", flat=True)
        )
        missing = set(ids) - found
        if missing:
            raise serializers.ValidationError(
                f"Unknown agenda section id(s): {sorted(missing)}"
            )
        return ids

    def update(self, instance, validated_data):
        if "description" in validated_data:
            instance.description = validated_data["description"]
            instance.save(update_fields=["description"])
        if "permission_ids" in validated_data:
            instance.permissions.set(validated_data["permission_ids"])
        if "agenda_section_ids" in validated_data:
            from .agenda_sections import sync_role_receiver_agenda_sections

            sync_role_receiver_agenda_sections(
                instance.role,
                validated_data["agenda_section_ids"],
            )
        return instance


class RegisterSerializer(serializers.Serializer):
    """Development convenience — disable or protect in production."""

    username = serializers.CharField()
    password = serializers.CharField(write_only=True, min_length=8)
    email = serializers.EmailField(required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    role = serializers.ChoiceField(choices=Role.choices)
    ministry_id = serializers.IntegerField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    unit_id = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, attrs):
        if User.objects.filter(username=attrs["username"]).exists():
            raise serializers.ValidationError({"username": "Username already taken."})
        unit_id = attrs.get("unit_id")
        if unit_id:
            try:
                unit = Unit.objects.select_related("department__ministry").get(pk=unit_id)
            except Unit.DoesNotExist:
                raise serializers.ValidationError({"unit_id": "Unit not found."})
            attrs["department_id"] = unit.department_id
            attrs["ministry_id"] = unit.department.ministry_id
        return attrs

    def create(self, validated_data):
        ministry_id = validated_data.pop("ministry_id", None)
        department_id = validated_data.pop("department_id", None)
        unit_id = validated_data.pop("unit_id", None)
        role = validated_data.pop("role")
        password = validated_data.pop("password")
        email = validated_data.pop("email", "") or ""
        first_name = validated_data.pop("first_name", "") or ""
        last_name = validated_data.pop("last_name", "") or ""
        user = User.objects.create_user(
            username=validated_data["username"],
            password=password,
            email=email,
            first_name=first_name,
            last_name=last_name,
        )
        profile_kwargs = {"user": user, "role": role}
        if ministry_id:
            profile_kwargs["ministry_id"] = ministry_id
        if department_id:
            profile_kwargs["department_id"] = department_id
        if unit_id:
            profile_kwargs["unit_id"] = unit_id
        # New accounts must rotate their initial/admin-set password after first sign-in.
        profile_kwargs["force_password_change"] = True
        Profile.objects.create(**profile_kwargs)
        return user


class APIKeySerializer(serializers.ModelSerializer):
    user_username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = APIKey
        fields = ("id", "name", "key", "user", "user_username", "is_active", "last_used_at", "created_at")
        read_only_fields = ("key", "last_used_at", "created_at")


class SystemSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemSetting
        fields = ("id", "key", "value", "description", "updated_at")
        read_only_fields = ("updated_at",)

    # Secret settings: never return the raw value, only a "configured" flag.
    SECRET_KEYS = {"SMTP_PASSWORD", "GEMINI_API_KEY"}

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.key in self.SECRET_KEYS:
            configured = bool((data.get("value") or "").strip())
            data["value"] = ""
            data["configured"] = configured
        return data


class EmailTemplateSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source="get_category_display", read_only=True)
    placeholder_list = serializers.SerializerMethodField()

    class Meta:
        from .models import EmailTemplate

        model = EmailTemplate
        fields = (
            "slug",
            "name",
            "category",
            "category_label",
            "description",
            "placeholders",
            "placeholder_list",
            "subject_template",
            "body_text_template",
            "body_html_template",
            "is_active",
            "is_system",
            "is_content_customized",
            "updated_at",
            "created_at",
        )
        read_only_fields = ("slug", "is_system", "is_content_customized", "created_at", "updated_at")

    def get_placeholder_list(self, obj):
        if not obj.placeholders:
            return []
        return [p.strip() for p in obj.placeholders.split(",") if p.strip()]


class LetterTemplateSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source="get_category_display", read_only=True)
    placeholder_list = serializers.SerializerMethodField()

    class Meta:
        from .models import LetterTemplate

        model = LetterTemplate
        fields = (
            "form_type_code",
            "name",
            "category",
            "category_label",
            "description",
            "placeholders",
            "placeholder_list",
            "subject_template",
            "body_text_template",
            "is_active",
            "is_system",
            "updated_at",
            "created_at",
        )
        read_only_fields = ("form_type_code", "is_system", "created_at", "updated_at")

    def get_placeholder_list(self, obj):
        if not obj.placeholders:
            return []
        return [p.strip() for p in obj.placeholders.split(",") if p.strip()]


# ── Security feature serializers (NCSS 2030 / ISO 27001) ─────────────────────

class AuditLogSerializer(serializers.ModelSerializer):
    """Read-only audit trail — admin eyes only."""

    class Meta:
        model = AuditLog
        fields = (
            "id",
            "actor_username",
            "action",
            "resource_type",
            "resource_id",
            "resource_label",
            "description",
            "ip_address",
            "timestamp",
            "extra_data",
        )
        read_only_fields = fields


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = (
            "id",
            "recipient",
            "submission",
            "channel",
            "title",
            "body",
            "link",
            "is_read",
            "emailed",
            "category",
            "severity",
            "created_at",
        )
        read_only_fields = ("id", "created_at", "category", "severity")


class SecurityIncidentSerializer(serializers.ModelSerializer):
    """Any authenticated user can raise; admin manages status & assignment."""

    reported_by_username = serializers.CharField(
        source="reported_by.username", read_only=True, default=None
    )
    assigned_to_username = serializers.CharField(
        source="assigned_to.username", read_only=True, default=None
    )

    class Meta:
        model = SecurityIncident
        fields = (
            "id",
            "title",
            "description",
            "category",
            "severity",
            "status",
            "reported_by",
            "reported_by_username",
            "assigned_to",
            "assigned_to_username",
            "affected_systems",
            "resolution_notes",
            "created_at",
            "updated_at",
            "resolved_at",
        )
        read_only_fields = ("id", "reported_by", "created_at", "updated_at")


class SecurityNoticeSerializer(serializers.ModelSerializer):
    """Security notice broadcast to all users. Admin-only write."""

    created_by_username = serializers.CharField(
        source="created_by.username", read_only=True, default=None
    )
    is_live = serializers.SerializerMethodField()

    class Meta:
        model = SecurityNotice
        fields = (
            "id",
            "title",
            "message",
            "notice_type",
            "is_active",
            "is_live",
            "created_by",
            "created_by_username",
            "created_at",
            "updated_at",
            "expires_at",
        )
        read_only_fields = ("id", "created_by", "created_at", "updated_at", "is_live")

    def get_is_live(self, obj):
        return obj.is_live()


class SecurityScanSerializer(serializers.ModelSerializer):
    """Latest SAST + dependency scan result — admin read / trigger only."""

    triggered_by_username = serializers.CharField(
        source="triggered_by.username", read_only=True, default=None
    )

    class Meta:
        model = SecurityScan
        fields = (
            "id",
            "scan_type",
            "started_at",
            "completed_at",
            "triggered_by_username",
            "status",
            "dependency_results",
            "sast_results",
            "summary",
            "error_message",
        )
        read_only_fields = fields


class MinutesCommentSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.username", read_only=True)

    class Meta:
        model = MinutesComment
        fields = ("id", "minutes", "author", "author_name", "body", "created_at")
        read_only_fields = ("id", "minutes", "author", "author_name", "created_at")


class MinutesSerializer(serializers.ModelSerializer):
    meeting_title = serializers.CharField(source="meeting.title", read_only=True)
    meeting_reference = serializers.CharField(source="meeting.reference_number", read_only=True)
    meeting_date = serializers.DateField(source="meeting.date", read_only=True)
    signed_by_name = serializers.SerializerMethodField()
    signed_uploaded_by_name = serializers.SerializerMethodField()
    agenda_adopted_by_name = serializers.SerializerMethodField()
    created_by_name = serializers.CharField(source="created_by.username", read_only=True)
    submitted_for_review_by_name = serializers.SerializerMethodField()
    secretary_reviewed_by_name = serializers.SerializerMethodField()
    chairman_reviewed_by_name = serializers.SerializerMethodField()
    compliance_reviewed_by_name = serializers.SerializerMethodField()
    review_state = serializers.SerializerMethodField()
    returned_by_name = serializers.SerializerMethodField()
    tasks_allocated_by_name = serializers.SerializerMethodField()
    unsigned_actioning_allowed_by_name = serializers.SerializerMethodField()
    held_decisions = serializers.SerializerMethodField()
    comments = MinutesCommentSerializer(many=True, read_only=True)

    class Meta:
        model = Minutes
        fields = (
            "id", "meeting", "meeting_title", "meeting_reference", "meeting_date",
            "status", "content", "pdf_version",
            "signed_document", "signed_uploaded_by", "signed_uploaded_by_name",
            "signed_by", "signed_by_name", "signed_at",
            "agenda_adopted_by", "agenda_adopted_by_name", "agenda_adopted_at",
            "circulated_at", "minutes_due_at",
            "submitted_for_review_by", "submitted_for_review_by_name", "submitted_for_review_at", "review_due_at",
            "secretary_reviewed_by", "secretary_reviewed_by_name", "secretary_reviewed_at",
            "chairman_reviewed_by", "chairman_reviewed_by_name", "chairman_reviewed_at",
            "compliance_reviewed_by", "compliance_reviewed_by_name", "compliance_reviewed_at",
            "draft_review_due_at", "review_state",
            "commissioner_circulated_at", "commissioner_review_due_at",
            "returned_by", "returned_by_name", "returned_at",
            "tasks_allocated_by", "tasks_allocated_by_name", "tasks_allocated_at",
            "unsigned_actioning_allowed_by_name", "unsigned_actioning_allowed_at", "unsigned_actioning_note",
            "held_decisions", "signature_check",
            "comments",
            "created_by", "created_by_name",
            "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "created_at", "updated_at", "created_by",
            "signed_document", "signed_uploaded_by",
            "agenda_adopted_by", "agenda_adopted_at",
            "submitted_for_review_by", "submitted_for_review_at", "review_due_at",
            "secretary_reviewed_by", "secretary_reviewed_at",
            "chairman_reviewed_by", "chairman_reviewed_at",
            "compliance_reviewed_by", "compliance_reviewed_at",
            "draft_review_due_at",
            "commissioner_circulated_at", "commissioner_review_due_at",
            "returned_by", "returned_at",
            "tasks_allocated_by", "tasks_allocated_at",
            "unsigned_actioning_allowed_at", "unsigned_actioning_note", "signature_check",
        )

    def get_unsigned_actioning_allowed_by_name(self, obj):
        return obj.unsigned_actioning_allowed_by.username if obj.unsigned_actioning_allowed_by else None

    def get_held_decisions(self, obj):
        """Active holds. Reasons can be sensitive, so only those who decide
        about actioning see them."""
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return []
        role = getattr(getattr(user, "psc_profile", None), "role", None)
        if not (user.is_superuser or role in {"psc_secretary", "psc_admin"} or rbac_user_has_permission(user, "allocate_decision")):
            return []
        return [
            {
                "agenda_item_id": h.agenda_item_id,
                "reason": h.reason,
                "held_by_name": h.held_by.username,
                "held_at": h.held_at,
            }
            for h in obj.decision_holds.filter(released_at__isnull=True).select_related("held_by")
        ]

    def get_submitted_for_review_by_name(self, obj):
        return obj.submitted_for_review_by.username if obj.submitted_for_review_by else None

    def get_secretary_reviewed_by_name(self, obj):
        return obj.secretary_reviewed_by.username if obj.secretary_reviewed_by else None

    def get_chairman_reviewed_by_name(self, obj):
        return obj.chairman_reviewed_by.username if obj.chairman_reviewed_by else None

    def get_compliance_reviewed_by_name(self, obj):
        return obj.compliance_reviewed_by.username if obj.compliance_reviewed_by else None

    def get_review_state(self, obj):
        """Who still has to approve, and how long each stage was given — so the
        UI can say what it is waiting on without re-deriving the rules."""
        from . import minutes_review as mr

        return {
            "compliance_required": mr.requires_compliance_review(obj),
            "pending_reviewers": mr.pending_reviewers(obj),
            "draft_review_days": mr.draft_review_days(),
            "secretariat_review_days": mr.secretariat_review_days(),
            "commissioner_review_days": mr.commissioner_review_days(),
        }

    def get_returned_by_name(self, obj):
        return obj.returned_by.username if obj.returned_by else None

    def get_tasks_allocated_by_name(self, obj):
        return obj.tasks_allocated_by.username if obj.tasks_allocated_by else None

    def get_signed_by_name(self, obj):
        return obj.signed_by.username if obj.signed_by else None

    def get_agenda_adopted_by_name(self, obj):
        return obj.agenda_adopted_by.username if obj.agenda_adopted_by else None

    def get_signed_uploaded_by_name(self, obj):
        return obj.signed_uploaded_by.username if obj.signed_uploaded_by else None

    def _request_user(self):
        from django.contrib.auth.models import AnonymousUser

        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return user
        # No request context — treat as uncleared so unit items never leak.
        return AnonymousUser()

    def to_representation(self, instance):
        from .minutes_access import redact_content

        data = super().to_representation(instance)
        content, fully_cleared = redact_content(instance, self._request_user())
        data["content"] = content
        # The same rows and signature table the PDF prints, for the on-screen view.
        from .minutes_pdf import print_layout

        data["print_layout"] = print_layout(instance, content)
        if not fully_cleared:
            # The stored PDFs hold the full minutes; only fully-cleared users get them.
            data["pdf_version"] = None
            data["signed_document"] = None
            data["signature_check"] = {}
        elif instance.signed_document:
            # Never the /media/ address: nginx denies /media/minutes/ and the
            # scan is only streamed by the authenticated signed-document action.
            request = self.context.get("request")
            path = f"/api/minutes/{instance.id}/signed-document/"
            data["signed_document"] = request.build_absolute_uri(path) if request else path
        return data


class MinuteAgendaIntakeSerializer(serializers.ModelSerializer):
    agenda_item_id = serializers.IntegerField(source="agenda_item.id", read_only=True)
    sequence = serializers.IntegerField(source="agenda_item.sequence", read_only=True)
    category = serializers.CharField(source="agenda_item.category", read_only=True)
    category_display = serializers.SerializerMethodField()
    submission_ref = serializers.SerializerMethodField()
    submission_id = serializers.IntegerField(
        source="agenda_item.submission_id", read_only=True, default=None,
    )

    def get_category_display(self, obj):
        from .agenda_sections import agenda_section_label
        return agenda_section_label(obj.agenda_item.category or "")
    has_formatted = serializers.SerializerMethodField()
    live_outcome = serializers.CharField(source="agenda_item.live_outcome", read_only=True)

    class Meta:
        model = MinuteAgendaIntake
        fields = (
            "id",
            "live_outcome",
            "agenda_item_id",
            "sequence",
            "category",
            "category_display",
            "submission_ref",
            "submission_id",
            "agenda_title",
            "agenda_description",
            "discussion_notes",
            "decision_text",
            "action_officer",
            "decision_number",
            "formatted_discussion",
            "formatted_decision",
            "formatted_decision_type",
            "formatted_action_items",
            "formatted_at",
            "has_formatted",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "formatted_discussion",
            "formatted_decision",
            "formatted_decision_type",
            "formatted_action_items",
            "formatted_at",
            "has_formatted",
            "updated_at",
        )

    def get_submission_ref(self, obj):
        sub = obj.agenda_item.submission
        return getattr(sub, "reference_number", "") if sub else ""

    def get_has_formatted(self, obj):
        return bool(obj.formatted_at and (obj.formatted_discussion or obj.formatted_decision))


class MinuteAgendaIntakeWriteSerializer(serializers.Serializer):
    agenda_item_id = serializers.IntegerField()
    discussion_notes = serializers.CharField(required=False, allow_blank=True)
    decision_text = serializers.CharField(required=False, allow_blank=True)
    action_officer = serializers.CharField(required=False, allow_blank=True, max_length=255)
    decision_number = serializers.CharField(required=False, allow_blank=True, max_length=64)


class MinuteAgendaIntakeBulkSerializer(serializers.Serializer):
    items = MinuteAgendaIntakeWriteSerializer(many=True, required=False)
    attendance = serializers.DictField(required=False)


class FlyingMinuteSignatureSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source="member.username", read_only=True)

    class Meta:
        model = FlyingMinuteSignature
        fields = ("id", "meeting", "member", "member_name", "decision", "signed_at", "remarks", "auth_method")
        read_only_fields = ("id", "signed_at", "auth_method")


class MeetingTranscriptSerializer(serializers.ModelSerializer):
    class Meta:
        model = MeetingTranscript
        fields = (
            "id",
            "meeting",
            "source",
            "raw_text",
            "structured_data",
            "audio_file",
            "ai_processed",
            "transcription_status",
            "transcription_error",
            "processed_at",
            "created_at",
        )
        read_only_fields = (
            "id",
            "created_at",
            "processed_at",
            "ai_processed",
            "transcription_status",
            "transcription_error",
        )


class MeetingTranscriptPatchSerializer(serializers.Serializer):
    """Manual Zoom/Teams transcript paste before AI minutes drafting."""
    raw_text = serializers.CharField(required=True, allow_blank=False)
    source = serializers.ChoiceField(
        choices=TranscriptSource.choices,
        default=TranscriptSource.MANUAL_PASTE,
        required=False,
    )


class MinutesGenerateSerializer(serializers.Serializer):
    """Trigger AI minutes generation from transcript."""
    meeting_id = serializers.IntegerField()


class TranscriptGenerateSerializer(serializers.Serializer):
    """Trigger AI transcription of a meeting recording."""
    meeting_id = serializers.IntegerField()


class DecisionExtractSerializer(serializers.Serializer):
    """Extract decisions from minutes content."""
    meeting_id = serializers.IntegerField()


class ActionItemsExtractSerializer(serializers.Serializer):
    """Extract structured action register from minutes (C4)."""
    meeting_id = serializers.IntegerField()
    minutes_text = serializers.CharField(required=False, allow_blank=True)


class DeadlineReminderDraftSerializer(serializers.ModelSerializer):
    submission_reference = serializers.CharField(
        source='submission.reference_number', read_only=True,
    )
    submission_title = serializers.CharField(source='submission.title', read_only=True)
    ministry_name = serializers.CharField(source='ministry.name', read_only=True, allow_null=True)

    class Meta:
        from .models import DeadlineReminderDraft

        model = DeadlineReminderDraft
        fields = (
            'id', 'submission', 'submission_reference', 'submission_title',
            'recipient_user', 'recipient_email', 'recipient_name', 'recipient_role',
            'ministry', 'ministry_name', 'stage', 'deadline_at',
            'outstanding_summary', 'consequence_note', 'subject', 'body',
            'subject_bi', 'body_bi',
            'status', 'drafted_at', 'sent_at',
        )
        read_only_fields = (
            'submission_reference', 'submission_title', 'ministry_name',
            'drafted_at', 'sent_at', 'submission', 'recipient_user', 'ministry',
            'stage', 'deadline_at', 'recipient_email', 'recipient_name', 'recipient_role',
            'subject_bi', 'body_bi',
        )


class SessionPinSetupSerializer(serializers.Serializer):
    """Set or change the user's 4-6 digit session PIN."""
    pin = serializers.CharField(min_length=4, max_length=6, write_only=True)
    current_password = serializers.CharField(write_only=True, required=False,
        help_text="Required when changing an existing PIN.")

    def validate_pin(self, value):
        if not value.isdigit():
            raise serializers.ValidationError("PIN must contain only digits (0-9).")
        return value


class SessionPinVerifySerializer(serializers.Serializer):
    """Verify the session PIN to obtain JWT tokens within a trusted window.
    Rate-limited to 5 attempts/min/IP via SessionPinVerifyThrottle."""
    username = serializers.CharField()
    pin = serializers.CharField(min_length=4, max_length=6, write_only=True)

    def validate(self, attrs):
        from django.contrib.auth.models import User
        try:
            user = User.objects.get(username__iexact=attrs["username"])
        except User.DoesNotExist:
            raise serializers.ValidationError("Invalid credentials.")

        profile = getattr(user, 'psc_profile', None)
        if not profile or not profile.session_pin:
            raise serializers.ValidationError("Session PIN not configured.")

        from django.contrib.auth.hashers import check_password
        if not check_password(attrs["pin"], profile.session_pin):
            raise serializers.ValidationError("Invalid PIN.", code="invalid_pin")

        # Verify a trusted session exists and is valid
        from .models import TrustedSession
        ts = TrustedSession.valid_for(user)
        if not ts:
            raise serializers.ValidationError(
                "Your sign-in has expired on this device (this happens after a PIN reset or at the "
                "end of the day). Please sign in again with your password.",
                code="trusted_session_expired",
            )

        attrs["user"] = user
        attrs["trusted_session"] = ts
        return attrs


class PSCForm37DataSerializer(serializers.ModelSerializer):
    employment_type_display = serializers.CharField(
        source="get_employment_type_display", read_only=True
    )

    class Meta:
        model = PSCForm37Data
        fields = [
            "id",
            "proposed_employee_name",
            "is_established_post",
            "post_title",
            "post_number",
            "post_level",
            "reasons_for_employment",
            "how_selected",
            "employment_type",
            "employment_type_display",
            "period_from",
            "period_to",
            "salary_vt",
            "salary_scale",
            "director_name",
            "director_department",
            "director_date",
            "dg_name",
            "dg_ministry",
            "dg_date",
            "approved",
            "secretary_name",
            "secretary_date",
            "ministry_advised_date",
            "job_offer_letter_date",
            "agreement_service_date",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


# ── ODU Restructure Checklist ─────────────────────────────────────────────────

class ODUChecklistSerializer(serializers.ModelSerializer):
    """Full read/write serializer for the ODU Restructure Checklist."""

    items_answered = serializers.IntegerField(read_only=True)
    items_yes      = serializers.IntegerField(read_only=True)
    status_display         = serializers.CharField(source="get_status_display", read_only=True)
    submission_type_display = serializers.CharField(source="get_submission_type_display", read_only=True)
    recommendation_display  = serializers.CharField(source="get_recommendation_display", read_only=True)
    created_by_name = serializers.SerializerMethodField()

    def get_created_by_name(self, obj):
        u = obj.created_by
        full = f"{u.first_name} {u.last_name}".strip()
        return full or u.username

    class Meta:
        model  = ODURestructureChecklist
        fields = [
            "id", "submission",
            "status", "status_display",
            # Section A
            "ministry_department", "division_unit", "submission_type",
            "submission_type_display", "odu_officer_assigned", "manager_odu",
            # Section B
            "b1_cover_letter", "b2_org_chart", "b3_positions_list",
            "b4_jds_attached", "b5_rationale_stated",
            "b6_mandate_alignment", "b7_reporting_lines",
            "b8_no_duplication", "b9_span_of_control",
            "b10_job_purpose_linked", "b11_kra_kta_kpi",
            "b12_competencies", "b13_qual_experience",
            "b14_cost_analysis", "b15_grt_mapping", "b16_consultation",
            "b17_odu_analysis", "b18_feedback_provided",
            "b19_final_docs_ready", "b20_manager_final_check",
            # Progress
            "items_answered", "items_yes",
            # Section C
            "recommendation", "recommendation_display", "officer_comments",
            # Section D
            "verifying_officer_name", "verifying_officer_date",
            "manager_verifier_name", "manager_verifier_date",
            # Meta
            "created_by", "created_by_name", "submitted_at",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "created_by", "created_by_name",
            "items_answered", "items_yes",
            "status_display", "submission_type_display", "recommendation_display",
            "submitted_at", "created_at", "updated_at",
        ]


# ── ODU Restructure Board Paper ───────────────────────────────────────────────

class ODUBoardPaperSerializer(serializers.ModelSerializer):
    """Full read/write serializer for the ODU Restructure Board Paper —
    the Commission-facing submission ODU prepares after their assessment."""

    created_by_name = serializers.SerializerMethodField()
    submitted_for_review_by_name = serializers.SerializerMethodField()
    manager_approved_by_name = serializers.SerializerMethodField()
    secretary_approved_by_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    # Header fields that used to be hand-typed (meeting_number, item_number,
    # submitted_by, date_submitted_to_pscb) are now computed from real data —
    # the submission's actual agenda placement, and the Secretary who signed
    # off — instead of stored free text a drafter had to guess at before any
    # of it existed. See get_meeting_reference/get_agenda_item_number below;
    # "Submitted By" and "submitted to PSCB" reuse secretary_approved_by_name
    # and submitted_for_review_at above, which already carry this.
    meeting_reference = serializers.SerializerMethodField()
    meeting_date = serializers.SerializerMethodField()
    agenda_item_number = serializers.SerializerMethodField()

    def _user_name(self, u):
        if not u:
            return ""
        full = f"{u.first_name} {u.last_name}".strip()
        return full or u.username

    def get_created_by_name(self, obj):
        return self._user_name(obj.created_by)

    def get_submitted_for_review_by_name(self, obj):
        return self._user_name(obj.submitted_for_review_by)

    def get_manager_approved_by_name(self, obj):
        return self._user_name(obj.manager_approved_by)

    def get_secretary_approved_by_name(self, obj):
        return self._user_name(obj.secretary_approved_by)

    returned_by_name = serializers.SerializerMethodField()

    def get_returned_by_name(self, obj):
        return self._user_name(obj.returned_by)

    def get_meeting_reference(self, obj):
        meeting = obj.submission.scheduled_meeting
        return meeting.reference_number if meeting else None

    def get_meeting_date(self, obj):
        meeting = obj.submission.scheduled_meeting
        return meeting.date if meeting else None

    def get_agenda_item_number(self, obj):
        meeting = obj.submission.scheduled_meeting
        if not meeting:
            return None
        item = obj.submission.agenda_placements.filter(meeting=meeting).first()
        if not item:
            return None
        from .agenda_sections import agenda_section_label
        return f"{agenda_section_label(item.category)} — Item {item.sequence}"

    analysis_documents = serializers.SerializerMethodField()
    gaps = serializers.SerializerMethodField()

    def get_analysis_documents(self, obj):
        """The three attached analyses: which slot, and the file in it (if any)."""
        from .models import RequiredDocument, SubmissionDocument
        from .odu_paper_gate import ANALYSES, paper_needs_analyses

        out = []
        if not paper_needs_analyses(obj.submission):
            return out
        for doc_name, field, label in ANALYSES:
            slot = RequiredDocument.objects.filter(name=doc_name, opsc_supplied=True, is_active=True).first()
            file = (
                SubmissionDocument.objects.filter(
                    submission=obj.submission, required_document=slot, archived_at__isnull=True,
                ).order_by("-uploaded_at").first()
                if slot else None
            )
            out.append({
                "key": field.replace("_summary", ""),
                "label": label,
                "required_document_id": slot.id if slot else None,
                "document_id": file.id if file else None,
                "file_name": file.original_name if file else "",
                "uploaded_at": file.uploaded_at if file else None,
            })
        return out

    def get_gaps(self, obj):
        from .odu_paper_gate import paper_gaps

        return paper_gaps(obj)

    class Meta:
        model  = ODURestructureBoardPaper
        fields = [
            "id", "submission",
            "status", "status_display",
            "submitted_for_review_at", "submitted_for_review_by_name",
            "manager_approved_at", "manager_approved_by_name",
            "secretary_approved_at", "secretary_approved_by_name",
            "returned_at", "returned_by_name", "return_note",
            # Header
            "meeting_reference", "meeting_date", "agenda_item_number",
            "action_officer", "psc_file", "prepared_by",
            "date_submitted_to_psc_by_ministry",
            # Body
            "subject", "background", "issues", "discussions", "odu_assessment",
            "dsspac_summary", "grt_summary", "finance_summary",
            "analysis_documents", "gaps",
            "ai_draft", "ai_draft_state", "ai_draft_error", "ai_draft_at",
            # Costing
            "costing_rows", "costing_notes",
            # Meta
            "created_by", "created_by_name", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "status", "status_display", "created_by", "created_by_name",
            "created_at", "updated_at",
            "submitted_for_review_at", "submitted_for_review_by_name",
            "manager_approved_at", "manager_approved_by_name",
            "secretary_approved_at", "secretary_approved_by_name",
            "returned_at", "returned_by_name", "return_note",
            "meeting_reference", "meeting_date", "agenda_item_number",
            "analysis_documents", "gaps",
            "ai_draft", "ai_draft_state", "ai_draft_error", "ai_draft_at",
        ]


# ── IPDU Board Paper ────────────────────────────────────────────────────────────

class IPDUBoardPaperSerializer(serializers.ModelSerializer):
    """Read/write serializer for the IPDU Board Paper content — the
    Commission-facing Task Force / Allowance Payment submission Manager IPDU
    prepares. No status/approval-chain fields: this is just content, editable
    while the parent Submission is in Draft; the Submission's own workflow
    transitions (Submit, then the Secretary's approve/return) drive the
    actual hand-off — see IPDUBoardPaperViewSet's docstring.

    meeting_number/item_number/submitted_by/date_submitted_to_pscb used to be
    hand-typed header fields. They're now computed instead: the submission
    isn't on any agenda while this is being drafted, so meeting/item can only
    be known once it's actually placed; "Submitted By" is institutionally
    always the Secretary, not a per-paper fact; and "submitted to PSCB" is
    exactly when the submission itself left Draft (there's no board-paper-
    level submit step here, unlike ODU's)."""

    created_by_name = serializers.SerializerMethodField()
    meeting_reference = serializers.SerializerMethodField()
    meeting_date = serializers.SerializerMethodField()
    agenda_item_number = serializers.SerializerMethodField()
    date_submitted_to_pscb = serializers.SerializerMethodField()

    def get_created_by_name(self, obj):
        if not obj.created_by:
            return ""
        full = f"{obj.created_by.first_name} {obj.created_by.last_name}".strip()
        return full or obj.created_by.username

    def get_meeting_reference(self, obj):
        meeting = obj.submission.scheduled_meeting
        return meeting.reference_number if meeting else None

    def get_meeting_date(self, obj):
        meeting = obj.submission.scheduled_meeting
        return meeting.date if meeting else None

    def get_agenda_item_number(self, obj):
        meeting = obj.submission.scheduled_meeting
        if not meeting:
            return None
        item = obj.submission.agenda_placements.filter(meeting=meeting).first()
        if not item:
            return None
        from .agenda_sections import agenda_section_label
        return f"{agenda_section_label(item.category)} — Item {item.sequence}"

    def get_date_submitted_to_pscb(self, obj):
        from .models import WorkflowStage

        event = (
            obj.submission.stage_events
            .exclude(stage=WorkflowStage.DRAFT)
            .order_by("occurred_at")
            .first()
        )
        return event.occurred_at if event else None

    class Meta:
        model  = IPDUBoardPaper
        fields = [
            "id", "submission",
            # Header
            "meeting_reference", "meeting_date", "agenda_item_number",
            "date_submitted_to_pscb",
            "action_officer", "psc_file", "prepared_by",
            # Body
            "subject", "background", "issues", "discussions", "recommendation",
            # Deliverables / allowance table
            "deliverable_rows",
            # Meta
            "created_by", "created_by_name", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "created_by", "created_by_name", "created_at", "updated_at",
            "meeting_reference", "meeting_date", "agenda_item_number",
            "date_submitted_to_pscb",
        ]


# ── Organisation Restructure Submission Data ──────────────────────────────────

class RestructureSubmissionDataSerializer(serializers.ModelSerializer):
    """Serializer for the Section 3.1 Organisation Restructure template data."""

    class Meta:
        model  = RestructureSubmissionData
        fields = [
            "id",
            # Cover
            "subject_title",
            # Section 1
            "background",
            # Section 2
            "proposal",
            # Section 3
            "costing_rows",
            "costing_notes",
            # Section 4
            "implementation_plan",
            # Section 5
            "recommendation",
            # Director
            "director_name",
            "director_date",
            # Attachments
            "attach_current_org_chart",
            "attach_proposed_org_chart",
            "attach_job_descriptions",
            "attach_other",
            "attach_other_description",
            # DG endorsement
            "dg_endorses",
            "dg_name",
            "dg_date",
            # Meta
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_costing_rows(self, value):
        """Ensure each row has the expected keys; fill missing ones with ''."""
        EXPECTED = [
            "current_post_no", "current_title", "current_level", "current_salary",
            "proposed_post_no", "proposed_title", "proposed_level",
            "proposed_salary", "salary_difference",
        ]
        if not isinstance(value, list):
            raise serializers.ValidationError("costing_rows must be a list.")
        cleaned = []
        for row in value:
            if not isinstance(row, dict):
                raise serializers.ValidationError("Each costing row must be an object.")
            cleaned.append({k: row.get(k, "") for k in EXPECTED})
        return cleaned


class StaffChatMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffChatMessage
        fields = ("id", "role", "content", "created_at")
        read_only_fields = fields


class StaffChatSessionListSerializer(serializers.ModelSerializer):
    message_count = serializers.SerializerMethodField()
    last_preview = serializers.SerializerMethodField()

    class Meta:
        model = StaffChatSession
        fields = ("id", "title", "created_at", "updated_at", "message_count", "last_preview")
        read_only_fields = ("id", "created_at", "updated_at", "message_count", "last_preview")

    def get_message_count(self, obj):
        return obj.messages.count()

    def get_last_preview(self, obj):
        last = obj.messages.order_by("-created_at").first()
        if not last:
            return ""
        text = last.content or ""
        return text[:120] + ("…" if len(text) > 120 else "")


class StaffChatSessionDetailSerializer(serializers.ModelSerializer):
    messages = StaffChatMessageSerializer(many=True, read_only=True)

    class Meta:
        model = StaffChatSession
        fields = ("id", "title", "created_at", "updated_at", "messages")
        read_only_fields = fields


class StaffChatSendSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=8000, trim_whitespace=True)
    session_id = serializers.IntegerField(required=False, allow_null=True)

    def validate_message(self, value):
        if not value or not value.strip():
            raise serializers.ValidationError("Message cannot be empty.")
        return value.strip()


class UiTranslationSerializer(serializers.ModelSerializer):
    updated_by_username = serializers.CharField(source="updated_by.username", read_only=True)

    class Meta:
        model = UiTranslation
        fields = (
            "id",
            "key",
            "namespace",
            "text_en",
            "text_fr",
            "text_bi",
            "is_customized",
            "updated_at",
            "updated_by",
            "updated_by_username",
        )
        read_only_fields = ("namespace", "updated_at", "updated_by", "updated_by_username")

    def validate_key(self, value):
        key = (value or "").strip()
        if not key:
            raise serializers.ValidationError("Key is required.")
        if " " in key:
            raise serializers.ValidationError("Use dot notation (e.g. nav.dashboard), not spaces.")
        return key


# ═══════════════════════════════════════════════════════════════════════════════
# ── P1–P4 New Serializers ──────────────────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

class AiDuplicateResultSerializer(serializers.Serializer):
    """Read-only view of A4 duplicate detection results on a Submission."""
    ai_duplicate_processed = serializers.BooleanField(read_only=True)
    ai_duplicate_is_duplicate = serializers.BooleanField(read_only=True, allow_null=True)
    ai_duplicate_confidence = serializers.IntegerField(read_only=True, allow_null=True)
    ai_duplicate_similar_cases = serializers.JSONField(read_only=True, allow_null=True)
    ai_duplicate_recommendation = serializers.CharField(read_only=True)
    ai_duplicate_generated_at = serializers.DateTimeField(read_only=True, allow_null=True)


class AiRiskResultSerializer(serializers.Serializer):
    """Read-only view of B2 risk assessment results on a Submission."""
    ai_risk_processed = serializers.BooleanField(read_only=True)
    ai_risk_score = serializers.IntegerField(read_only=True, allow_null=True)
    ai_risk_level = serializers.CharField(read_only=True)
    ai_risk_factors = serializers.JSONField(read_only=True, allow_null=True)
    ai_risk_mitigation = serializers.JSONField(read_only=True, allow_null=True)
    ai_risk_recommendation = serializers.CharField(read_only=True)
    ai_risk_generated_at = serializers.DateTimeField(read_only=True, allow_null=True)


class AiOutcomeResultSerializer(serializers.Serializer):
    """Read-only view of B3 recommended outcome results on a Submission."""
    ai_outcome_processed = serializers.BooleanField(read_only=True)
    ai_outcome_recommendation = serializers.CharField(read_only=True)
    ai_outcome_confidence = serializers.IntegerField(read_only=True, allow_null=True)
    ai_outcome_rationale = serializers.CharField(read_only=True)
    ai_outcome_conditions = serializers.JSONField(read_only=True, allow_null=True)
    ai_outcome_precedents = serializers.JSONField(read_only=True, allow_null=True)
    ai_outcome_legal_basis = serializers.CharField(read_only=True)
    ai_outcome_generated_at = serializers.DateTimeField(read_only=True, allow_null=True)


class AiNoaResultSerializer(serializers.Serializer):
    """Read-only view of B5 Notice of Allegation results on a Submission."""
    ai_noa_processed = serializers.BooleanField(read_only=True)
    ai_noa_subject = serializers.CharField(read_only=True)
    ai_noa_content = serializers.CharField(read_only=True)
    ai_noa_key_points = serializers.JSONField(read_only=True, allow_null=True)
    ai_noa_generated_at = serializers.DateTimeField(read_only=True, allow_null=True)


class AiLetterResultSerializer(serializers.Serializer):
    """Read-only view of F3 Outcome Letter results on a Submission."""
    ai_letter_processed = serializers.BooleanField(read_only=True)
    ai_letter_subject = serializers.CharField(read_only=True)
    ai_letter_content = serializers.CharField(read_only=True)
    ai_letter_action_items = serializers.JSONField(read_only=True, allow_null=True)
    ai_letter_generated_at = serializers.DateTimeField(read_only=True, allow_null=True)


class WebPushSubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        from .models import WebPushSubscription
        model = WebPushSubscription
        fields = ("id", "endpoint", "p256dh_key", "auth_key", "user_agent", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")


class DecisionServiceSerializer(serializers.ModelSerializer):
    served_by_name = serializers.SerializerMethodField()
    acknowledged_by_name = serializers.SerializerMethodField()
    outcome_label = serializers.SerializerMethodField()
    has_pdf = serializers.SerializerMethodField()

    def get_served_by_name(self, obj):
        return obj.served_by.get_full_name() or obj.served_by.username

    def get_acknowledged_by_name(self, obj):
        if not obj.acknowledged_by_id:
            return None
        return obj.acknowledged_by.get_full_name() or obj.acknowledged_by.username

    def get_outcome_label(self, obj):
        from .models import WorkflowStage
        return dict(WorkflowStage.choices).get(obj.decision_outcome, obj.decision_outcome)

    def get_has_pdf(self, obj):
        return bool(obj.letter_pdf)

    class Meta:
        from .models import DecisionService
        model = DecisionService
        fields = (
            "id", "decision_outcome", "outcome_label",
            "letter_subject", "letter_body", "content_hash", "has_pdf",
            "served_by_name", "served_at",
            "acknowledged_by_name", "acknowledged_at", "acknowledgement_note",
            "superseded", "reminder_count", "last_reminder_at",
        )
        read_only_fields = fields


class DecisionLetterSerializer(serializers.ModelSerializer):
    status_label = serializers.SerializerMethodField()
    prepared_by_name = serializers.SerializerMethodField()
    signed_by_name = serializers.SerializerMethodField()
    picked_up_by_name = serializers.SerializerMethodField()
    submission_ref = serializers.SerializerMethodField()
    task_title = serializers.CharField(source="commission_task.title", read_only=True)
    has_document = serializers.SerializerMethodField()
    has_signed_scan = serializers.SerializerMethodField()
    ministry_name = serializers.SerializerMethodField()
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)

    def _name(self, user):
        return (user.get_full_name() or user.username) if user else None

    def get_ministry_name(self, obj):
        from .decision_service import letter_target

        ministry, _dept = letter_target(obj)
        return ministry.name if ministry else None

    def validate(self, attrs):
        ministry, department = attrs.get("ministry"), attrs.get("department")
        if department is not None and ministry is None:
            raise serializers.ValidationError({"ministry": "Choose the ministry as well as the department."})
        if department is not None and ministry is not None and department.ministry_id != ministry.id:
            raise serializers.ValidationError({"department": "That department does not belong to this ministry."})
        return attrs

    def get_status_label(self, obj):
        return obj.get_status_display()

    def get_prepared_by_name(self, obj):
        return self._name(obj.prepared_by)

    def get_signed_by_name(self, obj):
        return self._name(obj.signed_by)

    def get_picked_up_by_name(self, obj):
        return self._name(obj.picked_up_by)

    def get_submission_ref(self, obj):
        return obj.submission.reference_number if obj.submission_id else None

    def get_has_document(self, obj):
        return bool(obj.document)

    def get_has_signed_scan(self, obj):
        return bool(obj.signed_scan)

    class Meta:
        from .models import DecisionLetter
        model = DecisionLetter
        fields = (
            "id", "commission_task", "task_title", "submission", "submission_ref",
            "ministry", "ministry_name", "department", "department_name",
            "subject", "body_text", "status", "status_label",
            "has_document", "has_signed_scan",
            "prepared_by", "prepared_by_name", "prepared_at",
            "signed_by", "signed_by_name", "signed_at",
            "pickup_notified_at",
            "picked_up_by", "picked_up_by_name", "picked_up_at", "pickup_note",
            "created_by", "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "status", "submission", "prepared_by", "prepared_at",
            "signed_by", "signed_at", "pickup_notified_at",
            "picked_up_by", "picked_up_at", "created_by", "created_at", "updated_at",
        )


class AgendaDeferralSerializer(serializers.ModelSerializer):
    type_label = serializers.SerializerMethodField()
    submission_ref = serializers.SerializerMethodField()
    submission_title = serializers.CharField(source="submission.title", read_only=True)
    deferred_by_name = serializers.SerializerMethodField()
    from_meeting_ref = serializers.CharField(source="from_meeting.reference_number", read_only=True, allow_null=True)
    to_meeting_ref = serializers.CharField(source="to_meeting.reference_number", read_only=True, allow_null=True)
    current_stage = serializers.CharField(source="submission.current_stage", read_only=True)
    deferral_count = serializers.SerializerMethodField()

    def get_type_label(self, obj):
        return obj.get_deferral_type_display()

    def get_submission_ref(self, obj):
        return obj.submission.reference_number if obj.submission_id else None

    def get_deferred_by_name(self, obj):
        u = obj.deferred_by
        return (u.get_full_name() or u.username) if u else None

    def get_deferral_count(self, obj):
        # Total deferrals recorded for this submission (gives "deferred N times").
        return obj.submission.agenda_deferrals.count() if obj.submission_id else 1

    class Meta:
        from .models import AgendaDeferral
        model = AgendaDeferral
        fields = (
            "id", "submission", "submission_ref", "submission_title", "current_stage",
            "agenda_item", "from_meeting", "from_meeting_ref",
            "to_meeting", "to_meeting_ref",
            "deferral_type", "type_label", "reason",
            "deferred_by", "deferred_by_name", "deferred_at",
            "resolved", "resolved_at", "deferral_count",
        )
        read_only_fields = fields


class DocumentVersionSerializer(serializers.ModelSerializer):
    uploaded_by_username = serializers.CharField(source="uploaded_by.username", read_only=True, allow_null=True)
    file_size = serializers.SerializerMethodField()

    def get_file_size(self, obj):
        try:
            return obj.file.size
        except Exception:
            return None

    class Meta:
        from .models import DocumentVersion
        model = DocumentVersion
        fields = (
            "id", "document", "version_num", "filename", "file_size",
            "uploaded_by", "uploaded_by_username", "uploaded_at", "notes", "is_current",
        )
        read_only_fields = fields


class ChecklistFormFieldSerializer(serializers.ModelSerializer):
    class Meta:
        model = PSCFormField
        fields = (
            "id", "field_key", "label", "field_type", "placeholder",
            "help_text", "choices", "is_required", "display_order", "start_new_page",
        )


class ChecklistFormTypeSerializer(serializers.ModelSerializer):
    fields = ChecklistFormFieldSerializer(many=True, read_only=True)

    class Meta:
        model = PSCFormType
        fields = ("id", "code", "name", "description", "fields")


class SubmissionChecklistResponseSerializer(serializers.ModelSerializer):
    checklist_form_type_detail = ChecklistFormTypeSerializer(
        source='checklist_form_type', read_only=True
    )
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)

    class Meta:
        model = SubmissionChecklistResponse
        fields = (
            "id", "submission", "checklist_form_type", "checklist_form_type_detail",
            "data", "status", "manager_comments",
            "created_by", "created_by_username",
            "submitted_at", "approved_at", "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "created_by", "created_by_username",
            "submitted_at", "approved_at", "created_at", "updated_at",
        )


# ── Instant chat (Phase 1) ───────────────────────────────────────────────────

class ChatUserSerializer(serializers.Serializer):
    """Minimal public profile used wherever a chat participant is shown."""

    id = serializers.IntegerField()
    username = serializers.CharField()
    name = serializers.CharField()
    role_label = serializers.CharField()
    picture = serializers.CharField(allow_null=True)


class MessageAttachmentSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = MessageAttachment
        fields = ("id", "url", "original_name", "content_type", "size")

    def get_url(self, obj):
        # Deliberately not served from /media/ directly — attachments are
        # private conversation content. See chat_views.attachment_download,
        # which checks the requester is actually a participant first.
        request = self.context.get("request")
        path = f"/api/chat/attachments/{obj.id}/"
        return request.build_absolute_uri(path) if request else path


class MessageReactionSerializer(serializers.ModelSerializer):
    user = serializers.IntegerField(source="user_id")

    class Meta:
        model = MessageReaction
        fields = ("user", "emoji")


class MessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.SerializerMethodField()
    reply_to_preview = serializers.SerializerMethodField()
    attachments = MessageAttachmentSerializer(many=True, read_only=True)
    reactions = MessageReactionSerializer(many=True, read_only=True)

    class Meta:
        model = Message
        fields = (
            "id", "conversation", "sender", "sender_name", "body", "created_at",
            "reply_to", "reply_to_preview", "edited_at", "is_deleted",
            "attachments", "reactions",
        )
        read_only_fields = (
            "id", "sender", "sender_name", "created_at", "edited_at", "is_deleted",
            "reply_to_preview", "attachments", "reactions",
        )

    def get_sender_name(self, obj):
        return (obj.sender.get_full_name() or "").strip() or obj.sender.username

    def get_reply_to_preview(self, obj):
        if not obj.reply_to_id:
            return None
        parent = obj.reply_to
        return {
            "id": parent.id,
            "sender_name": self.get_sender_name(parent),
            "body": "" if parent.is_deleted else parent.body,
            "is_deleted": parent.is_deleted,
        }


class ConversationSerializer(serializers.ModelSerializer):
    """Conversation-list row: display identity + last message + unread count,
    all resolved relative to the requesting user (passed in via context)."""

    display_name = serializers.SerializerMethodField()
    picture = serializers.SerializerMethodField()
    participant_ids = serializers.SerializerMethodField()
    participants = serializers.SerializerMethodField()
    last_message = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    online = serializers.SerializerMethodField()
    muted = serializers.SerializerMethodField()
    hidden = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = (
            "id", "is_group", "name", "display_name", "picture",
            "participant_ids", "participants", "last_message", "unread_count", "updated_at",
            "online", "muted", "hidden",
        )

    def _own_membership(self, obj):
        request = self.context.get("request")
        if not request:
            return None
        return next((p for p in obj.participants.all() if p.user_id == request.user.id), None)

    def _other_participant(self, obj):
        request = self.context.get("request")
        if not request or obj.is_group:
            return None
        for p in obj.participants.all():
            if p.user_id != request.user.id:
                return p
        return None

    def get_display_name(self, obj):
        if obj.is_group:
            # Empty string when unnamed — the frontend applies its own
            # translated "Group chat" fallback rather than baking English
            # text into the API response.
            return obj.name
        other = self._other_participant(obj)
        if not other:
            return obj.name or "Conversation"
        return (other.user.get_full_name() or "").strip() or other.user.username

    def get_picture(self, obj):
        if obj.is_group:
            return None
        from .media_urls import public_media_url
        other = self._other_participant(obj)
        if not other:
            return None
        profile = getattr(other.user, "psc_profile", None)
        if not profile or not profile.profile_picture:
            return None
        return public_media_url(profile.profile_picture, self.context.get("request"))

    def get_participant_ids(self, obj):
        return [p.user_id for p in obj.participants.all()]

    def get_participants(self, obj):
        """Minimal per-participant info (id/name/picture) for the @mention
        picker in group chats — deliberately scoped to just this
        conversation's own members, not a general user search."""
        from .media_urls import public_media_url
        request = self.context.get("request")
        out = []
        for p in obj.participants.all():
            u = p.user
            profile = getattr(u, "psc_profile", None)
            picture = (
                public_media_url(profile.profile_picture, request)
                if profile and profile.profile_picture else None
            )
            out.append({
                "id": u.id,
                "name": (u.get_full_name() or "").strip() or u.username,
                "picture": picture,
            })
        return out

    def get_online(self, obj):
        if obj.is_group:
            return None
        from .chat_consumers import is_user_online
        other = self._other_participant(obj)
        return is_user_online(other.user_id) if other else None

    def get_last_message(self, obj):
        messages = sorted(obj.messages.all(), key=lambda m: m.created_at)
        last = messages[-1] if messages else None
        if not last:
            return None
        return {
            "id": last.id,
            "sender": last.sender_id,
            "sender_name": (last.sender.get_full_name() or "").strip() or last.sender.username,
            "body": "" if last.is_deleted else last.body,
            "is_deleted": last.is_deleted,
            "created_at": last.created_at,
        }

    def get_unread_count(self, obj):
        request = self.context.get("request")
        if not request:
            return 0
        membership = self._own_membership(obj)
        if not membership:
            return 0
        others = [m for m in obj.messages.all() if m.sender_id != request.user.id]
        if membership.last_read_at:
            others = [m for m in others if m.created_at > membership.last_read_at]
        return len(others)

    def get_muted(self, obj):
        membership = self._own_membership(obj)
        return bool(membership and membership.muted)

    def get_hidden(self, obj):
        """True once this user has "deleted" the conversation and nothing
        new has happened since — the frontend filters these out of the
        list. Comparing timestamps live (rather than clearing the flag on
        delete) means a message that arrives afterward makes the thread
        reappear on its own, with no separate "undelete" path needed."""
        membership = self._own_membership(obj)
        if not membership or not membership.deleted_at:
            return False
        return obj.updated_at <= membership.deleted_at
