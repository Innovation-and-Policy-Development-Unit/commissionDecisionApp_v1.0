"""AI outbound log: what each AI request sent to the external provider (after
masking), and a preview of what any text would look like when sent.

Admins only (same permission as System configuration)."""

from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .ai import privacy
from .models import AIOutboundRecord
from .views import HasManageRoles

_LIST_FIELDS = ("id", "created_at", "feature", "model_id", "status", "reason", "images_count", "masked_counts")
_DETAIL_FIELDS = _LIST_FIELDS + ("system_text", "user_text", "reply_text")


def _settings_summary() -> dict:
    return {
        "dry_run": privacy.dry_run_enabled(),
        "masking": privacy.mask_enabled(),
        "block_unmasked_names": privacy.block_unmasked_enabled(),
        "block_sensitive_cases": privacy.block_sensitive_enabled(),
        "send_images": privacy.images_allowed(),
        "logging": privacy.log_outbound_enabled(),
    }


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, HasManageRoles])
def ai_outbound_list(request):
    qs = AIOutboundRecord.objects.all()
    status_filter = request.query_params.get("status")
    if status_filter:
        qs = qs.filter(status=status_filter)
    try:
        limit = max(1, min(int(request.query_params.get("limit", 50)), 200))
    except ValueError:
        limit = 50
    return Response({
        "settings": _settings_summary(),
        "count": qs.count(),
        "results": list(qs.values(*_LIST_FIELDS)[:limit]),
    })


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, HasManageRoles])
def ai_outbound_detail(request, pk):
    row = AIOutboundRecord.objects.filter(pk=pk).values(*_DETAIL_FIELDS).first()
    if row is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(row)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated, HasManageRoles])
def ai_outbound_preview(request):
    """Show what this text would look like when sent. Nothing is sent or stored."""
    text = str(request.data.get("text") or "")
    if len(text) > 50_000:
        return Response({"detail": "Text is too long to preview (50,000 characters at most)."},
                        status=status.HTTP_400_BAD_REQUEST)
    return Response(privacy.preview(text))
