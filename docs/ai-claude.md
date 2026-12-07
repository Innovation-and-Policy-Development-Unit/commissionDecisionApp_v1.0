# AI features — Gemini

Server-side AI uses **Google Gemini** (Google AI Studio, paid tier — see the note in `config/settings.py` on data terms) for text/reasoning. There is
no audio transcription: transcripts are pasted in, and no meeting audio leaves the server.

## Configuration

```env
GEMINI_API_KEY=AIza...
GEMINI_MODEL_HAIKU=gemini-3.5-flash-lite
GEMINI_MODEL_SONNET=gemini-3.8-flash

```

Install: `pip install google-genai` (see `backend/requirements.txt`).

Code: `backend/tracker/ai/claude_client.py` (Gemini wrapper — filename is a historical carry-over
from the previous Claude integration).
Model tiers: `backend/tracker/ai/feature_registry.py`

## Implemented today (Celery)

| Feature | Task | Model |
|---------|------|-------|
| Feedback triage | `process_feedback_with_ai` | Fast tier |
| Secretary executive brief | `generate_submission_brief` | Quality tier |
| OCR + key facts (E1) | `extract_document_facts` | Quality tier |
| Deadline reminder drafts (F2) | `draft_submission_deadline_reminders` | Fast tier |
| Minutes draft from transcript | `draft_minutes_from_transcript` | Quality tier |
| Decision extraction | `extract_decisions_from_minutes` | Fast tier |
| Action register (C4) | `extract_action_items_from_minutes` | Fast tier |
| Staff Assistant | `staff_chat_views` | Quality tier |

## Minutes from a transcript

1. Paste the transcript (Zoom or other text) into the Minutes Editor.
2. **Generate minutes** → `draft_minutes_from_transcript` (quality tier).
3. Secretariat reviews the draft.

`GET /meetings/{id}/claude-prompt/`
remains for the manual "paste into Claude.ai yourself" copy-out — a separate, zero-cost path
unrelated to the API integration above, intentionally left as-is.

## Adding a roadmap feature

1. Add prompt + schema in a task or view.
2. Call `complete_json(..., tier=get_model_tier("slug"))`.
3. Persist on models; gate with `ai_enabled()` / permissions.
