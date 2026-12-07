# SCDMS — Submission & Commission Decision Management System

A full-stack web application for the **Public Service Commission (PSC) of Vanuatu** that manages the complete lifecycle of personnel and organisational decisions: ministry submission → DG approval → PSC intake (Secretary first, then the responsible OPSC unit) → unit checklist review and assessment → Commission sitting → formal minutes and Commission decision → decision letter → post-decision task allocation and implementation tracking.

It also runs the Commission's agenda and minutes process end to end (including flying agenda items, live outcomes and a Commissioner minute-review tracker), ODU, IPDU and VIPAM paper pipelines, travel and compliance forms, AI assistance with built-in privacy controls, staff chat, encrypted cloud backups, and a full BI/reporting layer.

---

## Table of Contents

1. [Tech Stack](#tech-stack)
2. [Architecture Overview](#architecture-overview)
3. [Project Structure](#project-structure)
4. [Feature Tour](#feature-tour)
5. [AI Features & Data Privacy](#ai-features--data-privacy)
6. [User Roles](#user-roles)
7. [Submission Workflow Stages](#submission-workflow-stages)
8. [Commission Agenda & Minutes Workflow](#commission-agenda--minutes-workflow)
9. [Authentication & Security](#authentication--security)
10. [Email (Brevo SMTP)](#email-brevo-smtp)
11. [Backups](#backups)
12. [Data Model](#data-model)
13. [API Reference](#api-reference)
14. [Dynamic Form Builder](#dynamic-form-builder)
15. [Environment Variables](#environment-variables)
16. [Running with Docker](#running-with-docker)
17. [Development Setup](#development-setup)
18. [Management Commands](#management-commands)
19. [Database Migrations](#database-migrations)
20. [Frontend Routes](#frontend-routes)
21. [Further Documentation](#further-documentation)

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend framework | Django `>=5.0,<7` + Django REST Framework `>=3.14` |
| App server | Gunicorn with Uvicorn workers (ASGI) |
| Real-time | Django Channels 4 + channels-redis (WebSockets for chat and submission presence) |
| Frontend framework | React 18.2 + Vite 6 + React Router 7 + TanStack Query 5 |
| PWA | vite-plugin-pwa (checks for new versions regularly; deferred updates apply at sign-out) |
| Database | PostgreSQL 16 |
| Cache / broker | Redis 7 (Celery broker/result backend on db 0, Django cache on db 1) |
| Task queue | Celery `>=5.3,<5.6` (kept below 5.6 for redis-py 4.6.0) + django-celery-beat (DB-backed schedule) |
| Container runtime | Docker + Docker Compose |
| Authentication | JWT (simplejwt) in HttpOnly cookies + emailed one-time login code + optional TOTP (pyotp) + session PIN + brute-force lockout (django-axes, django-ratelimit) |
| Styling | Tailwind CSS 3, theme tokens with eight appearance presets |
| Charts | Recharts |
| Calendar | FullCalendar 6 |
| Document annotation / signing | Fabric.js 7 + PDF.js 6 + react-cropper |
| Rich text | TipTap 3 |
| PDF generation | WeasyPrint + Jinja2 (Carlito font for all PDF exports) |
| AI features | Google Gemini (`google-genai`) through a single client with privacy masking |
| Report/notebook generation | pandas, Jupyter/nbclient, Quarto, python-pptx |
| OCR / PDF processing | PyMuPDF, pypdf, pytesseract |
| Transactional email | Plain SMTP via `DynamicEmailBackend`: **Brevo** relay in production, Mailpit catcher in development |
| Cloud backups | Microsoft 365 OneDrive and Google Drive, encrypted on the server before upload (`cryptography` / Fernet) |
| Web push | pywebpush |
| API schema | drf-spectacular (OpenAPI 3) |
| Health checks | django-health-check (`/health/` for containers, `/api/health/` public probe) |
| Security tooling | bandit, pip-audit (weekly scheduled scan), nh3 + DOMPurify (HTML sanitisation), python-magic (upload content-type checks) |
| i18n | i18next / react-i18next (English, French, Bislama) |
| Monitoring | Sentry (optional), structured JSON logging |

---

## Architecture Overview

```
                        ┌─────────────────────────────────┐
                        │           Browser / PWA          │
                        │   React 18  ·  Vite  ·  Tailwind │
                        └────────────────┬────────────────┘
                                         │ HTTPS + WSS
                        ┌────────────────▼────────────────┐
                        │         Nginx (web service)      │
                        │  Serves React build, strict CSP, │
                        │  proxies /api/* and /ws/*        │
                        └────────────────┬────────────────┘
                                         │ HTTP (internal)
                ┌────────────────────────▼─────────────────────────┐
                │      Django / DRF / Channels (backend, ASGI)      │
                │  JWT-cookie auth · RBAC · Workflow engine · API   │
                │  WebSockets: chat, submission presence            │
                └──────┬─────────────────────┬──────────────────────┘
                       │                     │
          ┌────────────▼────────┐   ┌────────▼──────────┐
          │   PostgreSQL 16     │   │     Redis 7        │
          │   Primary data store│   │  Celery broker,    │
          └─────────────────────┘   │  cache, channels   │
                                    └────────┬───────────┘
                               ┌─────────────▼──────────────┐
                               │  Celery Worker + Beat       │
                               │  AI jobs, email, reminders, │
                               │  backups, security scans    │
                               └─────────────┬──────────────┘
                                             │ outbound only
                       Gemini · Brevo SMTP · Google Drive · Microsoft 365 OneDrive
```

**Network segmentation** (`docker-compose.yml`): two isolated bridge networks. `internal` carries `db` and `redis` and is marked `internal: true` — no outbound internet access, even if a container on it were compromised. `app` carries `web` ↔ `backend` and gives `celery_worker` its outbound path (AI providers, SMTP relay, cloud backup). Only `web` is published to the host.

**Production overlay** (`docker-compose.prod.yml`): adds TLS on `web` (Let's Encrypt certificates issued on the host with `certbot` + DNS-01, mounted read-only), switches nginx to `frontend/nginx-docker-ssl.conf` (production domain: `scdms.psc.gov.vu`), and forces `AUTO_SEED=0` so production never reseeds demo data. nginx logs request timings (`docs/request-timing.md`).

**Locale bundles**: the backend's Docker build context is `./backend` only, so it can't see `frontend/src/i18n/locales/`. `backend/tracker/i18n_utils.py` reads the `backend/locale_bundles/` copy instead. `scripts/deploy.sh` regenerates it via `scripts/sync-locale-bundles.sh`; if you rebuild by hand, run that script first and commit the result, or new UI text won't reach server-generated content.

---

## Project Structure

### Backend (`backend/`)

```
backend/
├── config/
│   ├── settings.py          # Django settings (12-factor, env-driven)
│   ├── urls.py              # Root URL conf — /api/, /admin/, /health/, /api/health/
│   ├── asgi.py / routing.py # ASGI app + WebSocket routes (ws/chat/, ws/submissions/<id>/presence/)
│   ├── celery.py            # Celery app init and task autodiscovery
├── tracker/                 # Main application — ~106 models
│   ├── models.py            # All models + shared workflow enums
│   ├── serializers.py / views.py / views_internal.py / urls.py
│   ├── transitions.py       # Submission workflow state machine: allowed transitions per role
│   ├── intake_routing.py    # Ministry papers go to the Secretary first, then the unit Manager
│   ├── submit_gate.py       # What blocks HR from submitting (documents, form, fresh clean validation)
│   ├── recall_window.py     # 24-hour ministry recall window
│   ├── duplicate_check.py   # Flags possible repeat submissions for the same officer
│   ├── dg_approval.py / dg_approval_views.py  # DG approves a paper via a single-use emailed link
│   ├── decision_disclosure.py # No decision reaches a ministry before its letter does
│   ├── decision_allocation.py / task_progress.py / action_officer.py  # Post-decision tasks
│   ├── flying_agenda.py     # Extra matters raised during a sitting
│   ├── agenda_document.py / agenda_sections.py / agenda_carryover.py / pack_split.py / sitting_pack.py
│   ├── minute_intake.py / minute_attendance.py / minutes_review.py / minutes_commissioner_review.py / minutes_pdf.py
│   ├── minutes_access.py    # Server-side redaction of minutes content by OPSC unit
│   ├── brief_review.py      # AI brief sign-off by the responsible unit
│   ├── odu_checklist_rules.py / odu_checklist_prefill.py / odu_consolidation.py / odu_paper_gate.py
│   ├── ipdu_rules.py / hr_internal.py / compliance_forms.py
│   ├── travel_forms.py / travel_letter.py / travel_signatures.py
│   ├── holidays.py          # Vanuatu public holidays incl. in-lieu days; single source for working-day maths
│   ├── chat_views.py / chat_consumers.py / submission_presence*.py / ws_auth.py  # Real-time features
│   ├── appearance_views.py  # Per-user and organisation appearance settings
│   ├── ai/                  # All AI features, the Gemini client and the privacy layer (see below)
│   ├── backup_restore.py / backup_groups.py / backup_crypto.py / google_drive_backup.py / onedrive_backup.py
│   ├── audit.py / audit_integrity.py  # Hash-chained audit log
│   ├── security_scan.py / file_validation.py / media_access.py / throttles.py / middleware.py
│   ├── email_backend.py / email_dispatch.py / email_notify.py / email_templates.py / email_scheduler.py
│   ├── intelligence_views.py / smart_report_views.py / report_template_views.py
│   ├── automation_views.py / rules_views.py   # "Act" automation engine + "Watch" flag engine
│   ├── integrity_sweep.py / subway_map.py / mentions.py / opsc_access.py / read_only_roles.py
│   ├── letters/             # Templated official letters
│   ├── decision_service.py / decision_proof.py  # Tamper-evident, hashed decision snapshots
│   ├── logout_scheduler.py  # Session-cap force-logout (5 pm / trust window)
│   ├── tasks.py             # Celery tasks
│   ├── management/commands/ # See Management Commands
│   ├── migrations/          # 0001 … 0331
│   └── templates/           # HTML email + PDF templates
├── locale_bundles/          # Copy of frontend i18n JSON for server-side rendering
├── manage.py / requirements.txt / Dockerfile / docker-entrypoint.sh
```

### Frontend (`frontend/`)

```
frontend/
├── src/
│   ├── api/client.js         # Axios instance: cookie auth (X-Auth-Mode: cookie), refresh-and-retry on 401
│   ├── context/              # Auth, Chat, Theme (+ appearancePresets), Toast, Confirm
│   ├── router/index.jsx      # All routes, public + protected
│   ├── components/
│   │   ├── auth/RequireAuth.jsx   # Gates: authenticated → not locked → password set → PIN set → in
│   │   ├── layout/                # Layout, Header (settings panel: language, shortcuts, appearance), Sidebar
│   │   └── shared/                # DynamicFormRenderer, MultiPageFormRenderer, PageHeader, StatCard, skeletons…
│   ├── pages/
│   │   ├── auth/        # Login, email code, 2FA, TOTP setup, PIN setup, lock screen, password/PIN reset
│   │   ├── psc/         # Submissions, dashboards, reports, intelligence, knowledge base, guides
│   │   ├── secretariat/ # Meetings, agenda, minutes, minute intake, decisions, tasks, implementation report
│   │   ├── admin/       # Users/roles, form builder, system config, email, security, backups, translations
│   │   ├── chat/        # Staff chat
│   │   ├── odu/ ipdu/   # ODU checklist + papers, IPDU board paper
│   │   ├── meeting/     # Meeting room hub, meeting capture
│   │   ├── feedback/    # Feedback checklist
│   │   └── public/      # Submission tracking, DG approval page
│   ├── hooks/ / utils/ / constants/ / i18n/
│   └── App.jsx
├── public/ / index.html / vite.config.js / tailwind.config.js
├── nginx-docker.conf / nginx-docker-ssl.conf / app-locations.conf / Dockerfile
```

> `pages/pages/` and `pages/ministry/` hold a few leftovers from the original admin-template starter kit; anything not imported by the router is not part of the live application.

---

## Feature Tour

### Submissions (ministry ↔ PSC ↔ Commission)

A ministry HR officer drafts a submission against a digitized PSC form, uploads the required documents, and runs **Validate package**: an AI completeness check that also includes the policy scan. **Submit to PSC** stays disabled until the package is complete: every required document is uploaded, the digitized form is filled in, and a validation of the *current* package came back clean (`submit_gate.py`). The DG-signed letter is a required document for ministry papers.

- **DG approval**: the separate DG endorsement stage was removed. HR can either upload the DG-signed letter or email the DG a single-use approval link (`/dg-approval/:token`). The DG sees the paper and its files, gets an AI summary, and approves with their session PIN or returns it with a note. Links are hashed, expire after 7 days, and are cancelled on resend, recall, return, approval or five wrong PINs. The feature is off by default (`DG_EMAIL_APPROVAL_ENABLED`), with reminders and follow-ups to HR.
- **24-hour recall window**: ministry papers wait out a recall window before PSC picks them up (it ends early at the sitting's due date). Training ministry (PRAC) papers skip it.
- **Intake**: ministry submissions go to the **Secretary first**, who forwards them to the responsible unit Manager. The Secretary and Manager are warned about **possible repeat submissions** for the same officer, found from form answers and signed letters.
- **Unit review**: Manager checklist review → Principal/Senior assessment → Secretary approval gate → forwarded to the Commission. Compliance Senior drafts clear Principal review before reaching the Manager, and VIPAM has its own Senior review step.
- **Review comments**: field-level comments on digitized forms and comments on each uploaded document.
- **Combined-scan split**: one scanned PDF can be split into the required documents.
- **Bulk actions**, draft autosave, undo toasts, Ctrl+K page jump, and a welcome tour.
- **Tracking code**: every submission gets a hard-to-guess tracking code (separate from the reference number). It is shown prominently to staff and can be emailed to the affected employee for anonymous status lookup at `/track`.
- **Printable PDF export** of a submission, including the AI brief/assessment, status timeline and any ODU/IPDU Commission paper content.
- **Live presence**: who else is viewing a submission, pushed over WebSockets.
- Test submissions are blocked from reaching the Commission.

### Commission Agenda, Sittings & Minutes

The full sitting lifecycle (see [Commission Agenda & Minutes Workflow](#commission-agenda--minutes-workflow)):

- **Agenda in the Commission's own layout**, with permanent agenda numbers, automatic Matters Arising, a link to the prior sitting's minutes for Confirmation of Previous Minutes, and one PDF per item.
- **Agenda circulation** with a confirm modal, read tracking and per-member language. A sitting can't launch until its agenda has been circulated. The Chairman is notified when the Secretary submits an agenda for endorsement.
- **Flying agenda**: the Secretary opens a per-meeting window. Manager CSU can then add matters the Commission raises during the sitting, which creates a shell submission routed to the right unit, and that unit's Manager files a short brief.
- **Live outcomes**: Manager CSU records each item's outcome during the sitting, and Commissioners see it in the Sitting Pack.
- **Sitting Pack / Meeting Mode** for Commissioners, with sitting history, an Ask AI tab (review card + per-paper case chat), private notes, and a "My Notes" page that also lists the submission documents.
- **Minute intake** (requires the sitting to have launched): attendance panel, real decision numbers, Action Officer matching, and AI formatting of transcripts or plain-English notes. Transcripts are pasted in; there is no audio transcription, so no meeting audio leaves the server.
- **Minutes PDF** laid out like the Commission's signed minutes, with a print-style view.
- **Commissioner review tracker** with daily reminders and configurable deadlines (defaults: 1 working day for the draft and Secretariat reviews, 3 for Commissioners). Manager Compliance is also a reviewer.
- **Signed scan upload** (Secretary, Senior Admin Officer or CSU) with a progress bar, re-upload, sign-in-protected access, and an **AI signature check** that shows who signed.
- A sitting can be marked **Completed**. Commission members are notified when a sitting is scheduled or rescheduled.

### Decisions & Post-Decision Implementation

- **Allocation review**: rule-based plus AI suggestions for which manager gets each decision, bulk allocation, and "View submission" from tasks. Manager CSU can allocate through the `allocate_decision` permission.
- **Holds**: the Secretary can hold a single decision (reason required, history kept). A held decision creates no task, its paper doesn't advance, no outcome letter goes out, and the AI never sees it. The Secretary can also allow actioning **before the minutes are signed** (reason required and recorded).
- **Decision letters**: addressable to a particular ministry and department. **No decision reaches a ministry before its letter does**, and decisions whose letter hasn't been served are chased.
- **Task progress** is logged, synced and notified. Tasks support sub-tasks and status updates.
- **Decision Implementation Report** for the Secretary: open decisions plus those completed since the last sitting, by unit, with the latest progress note. Available on screen, as an A4 landscape PDF and as a print copy.
- Decisions are recorded as tamper-evident SHA-256-hashed snapshots (`decision_proof.py`).

### ODU Workflow

- **Restructure / establishment variation** (`ORG-3.1`, `PSC 2-1`): the ODU 20-item checklist is auto-derived from the ministry's form data and documents. ODU restructure analyses and an AI first draft of the Commission paper are available.
- **Business Plans, Corporate Plans and Annual Reports**: the DG cover letter and the plan/report are required documents, and each gets an automatic AI review for ODU. Ministry plans end at ODU as **Noted** (ODU only acknowledges receipt). ODU then sends **one consolidated paper per type** to the Commission, which AI drafts from the plan summaries. The ODU coverage screen shows each plan's AI summary with summarise/regenerate.
- **Anomalies**: a submission paper plus three documents from the ministry, then ODU's own Commission paper.
- **Organisation Performance Assessment Feedback Report** and **ODU overseas travel report**: internal papers on ODU's general template, with an AI first draft of the template text.

### IPDU Board Papers

Task Force governance and Allowance Payment submissions. The Manager IPDU authors the board paper directly and sends it straight to the Secretary.

### VIPAM & HR Unit

- Ministry training submissions (PSC 5-1, 5-2) route to VIPAM, which has its own approval ladder and a **VIPAM Submission Paper** (raised by VIPAM, not lodged by ministries) with a Senior review step.
- Direct Appointment always belongs to the HR Unit, whichever unit raised it.
- The **SEO Performance Agreement Progress Report** is an OPSC-internal paper authored by the HR Unit, with its own digitized form.

### Travel Forms

PSC Form 4.4 (domestic travel allowance) and 4.5/4.6 (overseas travel). Routing depends on who initiates it but always goes through ODU → Secretary, and an official travel approval letter is generated on completion.

### Compliance Module

OPSC-internal `COMP-*` submission types initiated by the Compliance unit. They are routed to the Secretary Approval Gate. Managers and Principals can grant and revoke **draft-edit delegation** (`psc_admin` can too), and Compliance self-submissions can have comment-only collaborators. Compliance and discipline cases are never sent to external AI.

### Intelligence, Analytics & Reporting

A BI/data-explorer layer: custom dashboards with tiles, filters, tabs and tags; a query engine with saved explorations; the Smart Report engine; admin-managed report templates; and dashboard surfaces merged into tabbed areas (Executive, Workload, Ministry Performance, Pending Decisions, Implementation, Annual Report). Report domains include pilot adoption, stage flow and integrity. The PSC dashboard uses live data, with an Outlook-style briefing card.

### Automations, Alert Rules & Flag Monitor

**Watch** (`SubmissionRule` / `SubmissionFlag`) raises flags on the Flag Monitor page. **Act** (`Automation` / `AutomationRun`) runs actions on a match, dispatched off the request transaction.

### Staff Chat

Messenger-style real-time chat over WebSockets: 1:1 and group conversations, typing indicators, read receipts, presence, replies, edits/deletes, reactions, attachments with image previews, paste and drag-drop, an emoji picker and lightbox, @mentions, search, filters, mute, mark-all-read, and per-conversation delete.

### Notifications

In-app, email and browser web-push. The notification bell has an unread filter and an optional chime (on/off and volume), and chasers are quieter. Each notification row stores its kind.

### Appearance & UX

An Appearance panel with eight themes, colour mode (light/dark/System), density, corner style, font and font size. Language and keyboard shortcuts live in the header settings panel. Other polish includes skeleton loaders, soft motion and route transitions, empty states, translatable page titles, WCAG AA contrast fixes, and a dark sign-in background shared by the login, track, reset-password, PIN and lock screens.

### Commission Calendar & Public Holidays

A FullCalendar view of sittings and deadlines. Vanuatu public holidays are seeded, including in-lieu days when a holiday falls at a weekend, and are the single source for all working-day calculations (`holidays.py`, `seed_public_holidays`).

### Knowledge Base & Guides

Role-based user guides (HR manager, unit manager, secretary — also at `/guide/*`), a wiki-style article system with an admin editor, and knowledge RAG for the regulations chatbot.

### Audit Trail & Integrity

A browsable `AuditLog` UI. The audit log is **hash-chained** for tamper evidence (`verify_audit_log_integrity`). A daily rule-based integrity sweep flags structurally invalid submissions.

### Feedback System

In-app bug/feedback reporting with severity/status/type, internal notes (paste or attach a screenshot), async AI-assisted analysis, and a periodic feedback-checklist rating flow.

### Public Pages

- `/track`: status lookup by tracking code alone. It returns only unit, role title and current stage — never names, documents, comments or staff identity.
- `/dg-approval/:token`: DG approval page (throttled, uncached, ignores any login header).
- `/api/health/`: public uptime probe.

### Training & Practice Data

Seed commands create practice data for training: OPSC staff training, Commissioner training sittings, Manager CSU minute-taking and signing exercises, and decision-task practice. `purge_pilot_data` removes it. See [Management Commands](#management-commands) and `docs/training/`.

---

## AI Features & Data Privacy

All AI calls go through `tracker/ai/claude_client.py` (named for the original provider; it now calls **Google Gemini**), and none run synchronously on page load. Features are tiered "haiku" (fast) or "sonnet" (stronger) in `ai/feature_registry.py`, which map to `GEMINI_MODEL_HAIKU` / `GEMINI_MODEL_SONNET`. Formal output is labelled as an AI draft for human verification, and `AIGenerationLog` plus the AI Reliability page track results.

Implemented features include: package validation with policy guardrail, checklist autofill, document classification and extraction (with OCR of pages that have no text layer), duplicate detection, quality score, DG signature hint, AI brief (which the responsible unit must sign off before hand-back; hand-backs wait while it is being written), risk assessment and recommended outcome, Commissioner "Review and recommend" card and per-paper case chat, meeting briefing pack, agenda blurbs, minute-intake formatting and transcript refinement, minutes signature check, task-allocation suggestions, implementation sub-tasks, ODU paper/template drafts and plan digests, annual-report review, outcome letters, bilingual communications, redaction preview, smart search, smart-report interpretation, and staff/status/regulations chatbots.

**Privacy controls** (`ai/privacy.py`), added after DCDT raised data sovereignty:

- Names (user accounts and people in forms), emails, phone numbers and ID numbers are replaced with tokens like `[PERSON_1]` before sending and restored in the reply. This covers text, JSON and chat paths.
- **Compliance, discipline, health and medical cases are refused outright**, whichever feature asks: the client checks every submission the calling code is working on (not only the text), and also blocks any outgoing text that mentions one of their reference numbers.
- Document images are not sent unless an admin enables it (off by default).
- Admin switches (`SystemSetting`): `AI_ENABLED`, `AI_MASK_PERSONAL_DATA`, `AI_SEND_DOCUMENT_IMAGES`, `AI_BLOCK_SENSITIVE_CASES`, `AI_DISABLED_FEATURES`. The per-feature switch is enforced inside the client for every feature: list a registry slug, a module name (`case_chat`) or `module.function` (`tasks.generate_dg_brief`), comma-separated.
- Held decisions are never shown to the AI.
- There is no audio transcription (the OpenAI Whisper path was removed), so no meeting audio is sent anywhere.

See `docs/ai-claude.md` and `tracker/ai/AI_STANDARDS.md`.

---

## User Roles

Roles are defined in `tracker/models.py` as `Role(TextChoices)` (35 total) and assigned via `Profile`.

### PSC Internal

| Role key | Display name |
|---|---|
| `psc_admin` | PSC Administrator |
| `receptionist` | Receptionist |
| `psc_officer` | PSC Officer |
| `psc_secretary` | PSC Secretary |
| `deputy_secretary` | Deputy Secretary (view-only) |
| `senior_admin_officer` | Senior Administration Officer (minute-taker; can create and edit minutes) |
| `psc_commissioner` | PSC Commissioner |
| `chairperson` | Chairman |

### Post-Decision Execution

| Role key | Display name |
|---|---|
| `psc_manager` | OPSC Manager |
| `principal_officer` | Principal Officer |
| `senior_officer` | Senior Officer |

### Ministry-Side

| Role key | Display name |
|---|---|
| `head_of_agency` | Head of Agency (DG/Director) |
| `ministry_hr` | Ministry HR Officer |
| `dept_admin` | Department Admin Officer |
| `traveller` | Public Servant (Travel) |

### OPSC Unit Managers

| Role key | Display name |
|---|---|
| `vipam_manager` | VIPAM Manager |
| `hr_unit_manager` | HR Unit Manager |
| `odu_manager` | ODU Manager |
| `compliance_manager` | Compliance Manager |
| `compliance_senior` | Compliance Senior Officer |
| `csu_manager` | CSU Manager (live outcomes, flying agenda items, allocation, signed scans) |
| `ipdu_manager` | Manager IPDU |

### OPSC Unit Principals

| Role key | Display name |
|---|---|
| `vipam_principal` | VIPAM Principal |
| `hr_unit_principal` | HR Unit Principal |
| `odu_principal` | ODU Principal |
| `compliance_principal` | Compliance Principal |

### OPSC Unit Seniors

| Role key | Display name |
|---|---|
| `vipam_senior` | VIPAM Senior Officer |
| `hr_unit_senior` | HR Unit Senior Officer |
| `odu_senior` | ODU Senior Officer |
| `csu_senior` | CSU Senior Officer |

### Other

| Role key | Display name |
|---|---|
| `secretary_opsc` | Secretary, OPSC |
| `dg_director` | DG / Director (Ministry) |
| `commission_member` | Commission Member |
| `panel_member` | Investigation Panel Member |
| `hrmis_reviewer` | Manager HRMIS (read-only reviewer) |

Write actions visible to Commissioners are restricted to authorised roles, and read-only roles are enforced in `read_only_roles.py`.

---

## Submission Workflow Stages

Stage transitions are validated in `tracker/transitions.py`. `WorkflowStage` has 36 values, and `subway_map.py` collapses them into 5 ministry-facing "stations".

```
Ministry side
─────────────
  draft  (HR prepares; DG approves by signed letter or emailed link)
    ├─► pending_manager_approval / pending_second_approval
    ├─► pending_principal_review / pending_senior_review   (internal Compliance / VIPAM drafts)
    └─► submitted   (24-hour recall window)
          └─► received_by_psc   (Secretary first)
                ├─► returned_for_clarification ──► resubmitted
                └─► registered_routed   (forwarded to the unit Manager)
                      └─► manager_checklist_review        ← Unit Manager
                            └─► under_assessment            ← Unit Principal / Senior / Manager
                                  ├─► pending_secretary_approval
                                  ├─► compliance_under_review
                                  ├─► deferred / tabled
                                  ├─► awaiting_legal_advice / awaiting_cabinet_decision
                                  ├─► secretary_review            (internal/OPSC-only submissions)
                                  └─► forwarded_to_commission
                                        └─► commission_sitting
                                              ├─► matters_arising
                                              ├─► approved ──► minutes_drafted_signed
                                              │                    └─► decision_entered_assigned
                                              │                          └─► under_implementation
                                              │                                └─► implementation_report
                                              ├─► noted / not_approved / rejected / returned
                                              └─► deferred_back_to_hr / deferred_back_to_unit
```

A submission can be `recalled` by the originating ministry. `pending_dg_endorsement` and `dg_approved` remain in the enum for historical records, but the DG endorsement stage has been removed from the live workflow. Returns can stay at "submitted" where the workflow requires it (VIPAM).

---

## Commission Agenda & Minutes Workflow

`Minutes.status` (`MinutesStatus`):

```
draft
  └─► pending_secretariat_review   (Secretary + Chairman, default 1 working day)
        └─► reviewed
              └─► circulated_to_commissioners   (default 3 working days, daily reminders)
                    └─► returned
                          └─► awaiting_signature  (printed for wet-ink signature)
                                └─► signed       (scan uploaded, AI signature check)
```

1. **Draft**: the minute-taker drafts from `MinuteAgendaIntake` per-item notes, with attendance, decision numbers and Action Officers, then submits for review.
2. **Secretary & Chairman review**: both approve independently.
3. **Circulated to Commissioners**: comments (`MinutesComment`) are tracked per Commissioner, with daily reminders until each one returns the minutes.
4. **Awaiting signature**: wet-ink signing pending a Vanuatu digital-signature law. A PIN-confirmed in-app `sign` action also exists.
5. **Signed**: the signed scan is uploaded, checked by AI for signatures, and stored behind sign-in.
6. **Task allocation**: a separate, explicit step through Allocation review (or allowed early from unsigned minutes). It respects holds and never re-allocates on a late scan upload.

Review deadlines are configurable via `MINUTES_DRAFT_REVIEW_DAYS`, `MINUTES_SECRETARIAT_REVIEW_DAYS` and `MINUTES_COMMISSIONER_REVIEW_DAYS` (`SystemSetting`). All deadlines use the public-holiday-aware working-day calendar.

**Agenda side**: `AgendaStatus` is `draft → with_chairman → circulated`. Content of draft and `with_chairman` agendas is restricted to the Secretariat and the Chairman, and agenda adoption is recorded in the minutes. Late-ready submissions carry over to the next eligible sitting (`agenda_carryover.py`). Flying agenda items are appended after the endorsed items, in the order they were raised.

---

## Authentication & Security

### Sign-in

- Username **or email address** plus password, with a Caps Lock hint and leftover tokens from deleted or deactivated accounts ignored.
- **Emailed one-time code** after a correct password (`LOGIN_EMAIL_OTP_REQUIRED`): 6 digits, 10-minute expiry, single use, 5 attempts, 60 s resend. It takes precedence over TOTP, which remains available but dormant while it is on.
- **Mandatory session PIN** (4–6 digits): set on first login. After inactivity (per-user, default 15 min) the app locks to `/auth/lock`. **Forgot PIN** resets by email.
- **Trusted sessions** are capped at `min(now + SESSION_TRUST_HOURS, 17:00 Pacific/Efate)`. A Celery Beat job force-logs-out past the cutoff, and the cap also applies to PSC Administrators.

### Tokens

- JWT access (default 30 min) and refresh (default 7 days, rotated and blacklisted).
- **HttpOnly cookies**: browser requests sending `X-Auth-Mode: cookie` get their tokens in HttpOnly cookies (`AuthCookieMiddleware` / `CookieJWTAuthentication`), with a CSRF check on cookie-authenticated writes. The frontend stores no tokens in `localStorage`. WebSockets authenticate from the cookie with an Origin check. Bearer headers still work for API clients.

### Brute-force & rate limiting

- `django-axes` locks out by username + IP (limits in `tracker/axes_config.py`, `AXES_FAILURE_LIMIT` / `AXES_COOLOFF_HOURS`), with per-account sign-in limits and an application-level temp/hard lockout on `Profile`. Users are emailed when a super admin bulk-unlocks lockouts.

### Web hardening

- Strict Content-Security-Policy on the app page (no inline scripts), HSTS and the other security headers on every response.
- Uploads are checked by real content type (`python-magic`). Submission documents and signed-minutes scans are only reachable when signed in (`media_access.py`). Backup restore uploads are validated and gated, and `SECRET_KEY` has no hard-coded fallback.
- **Weekly scheduled vulnerability scan** (bandit + pip-audit, Sunday 03:00 Vanuatu time), with results on the Security page.

### Audit & integrity

- Hash-chained `AuditLog` (`content_hash = sha256(prev_hash + content)`), verifiable with `verify_audit_log_integrity`.
- Hashed decision snapshots and a daily integrity sweep.

### RBAC

`SystemPermission` + `RoleDefinition` with `HasProfilePermission` on endpoints. `minutes_access.py` redacts minutes by OPSC unit, and `opsc_access.py` separates ministry-side from OPSC-internal visibility.

---

## Email (Brevo SMTP)

All email — notifications, one-time login codes, DG approval links, temporary passwords — is sent over **plain SMTP** through `tracker.email_backend.DynamicEmailBackend`. **Resend has been removed**: the Resend backend, SDK, compose variables and `send_resend_test` command are gone, and production now relays through **[Brevo](https://www.brevo.com)** (free plan: 300 emails/day, counting login codes).

- Configure it in **Administration → System config → Email Server (SMTP)**: host `smtp-relay.brevo.com`, port `587` (or `2525` if blocked), TLS on, SSL off, the Brevo SMTP login as user, and an **SMTP key** as the password. Once an SMTP password is saved there, it overrides `SMTP_*` in `.env`.
- The sending domain must be authenticated in Brevo (SPF/DKIM records published by DCDT for `psc.gov.vu`).
- **Mailpit is not a relay.** If production points at it, the backend logs `EMAIL_GOES_NOWHERE`, the admin email screen shows a warning, the diagnostics report `mail_goes_nowhere: true`, and `send_test_email` refuses to run.
- Test from the admin screen, or run `python manage.py send_test_email you@example.com`.
- Email templates are shared and admin-editable. Reseed migrations no longer wipe admin customisations.

Full setup and cutover steps: **[docs/email-brevo.md](docs/email-brevo.md)**.

---

## Backups

- Manual and scheduled (`BACKUP_SCHEDULE`, Celery Beat) backups as zip + media. Admins choose what a manual backup contains.
- **Cloud copies to Microsoft 365 OneDrive and/or Google Drive**. Each one is **encrypted on the server first** (`BACKUP_ENCRYPTION_KEY`, Fernet, `*.zip.enc`), and nothing is uploaded if the key is missing. Drive-side retention applies, upload status shows in the admin UI, failed uploads are retried, and deleting a backup also deletes its cloud copy.
- Restore accepts uploaded backups (including rows without a `pk`). Decrypt a cloud copy with `python manage.py decrypt_backup <file>.zip.enc restored.zip --key-file key.txt`.

See `docs/deployment-backup-encryption.md`, `docs/deployment-onedrive-backup.md` and `docs/deployment-google-drive-backup.md`.

---

## Data Model

`backend/tracker/models.py` defines roughly **106 models**:

| Area | Representative models |
|---|---|
| Org structure | `Ministry`, `Department`, `Unit` |
| Forms / agenda config | `AgendaSection`, `FormCategory`, `PSCFormType`, `PSCFormField`, `PSCFormResponse`, `RequiredDocument`, `PublicHoliday` |
| Meetings / Agenda / Minutes | `Meeting`, `AgendaItem` (incl. flying items), `MeetingOtherMatter`, `AgendaDeferral`, `SittingPackSession`, `SubmissionPresence`, `SubmissionPrivateNote`, `Minutes`, `MinutesComment`, `MinuteAgendaIntake`, `MeetingTranscript`, `MeetingBriefingPack` |
| Security / Auth | `Profile`, `TrustedSession`, `PasswordResetToken`, `APIKey`, `PasswordHistory`, `AuditLog` (hash-chained), `AIGenerationLog`, `IntegrityFlag`, `SecurityIncident`, `SecurityScan`, `SecurityNotice`, `SystemPermission`, `RoleDefinition` |
| Submissions | `Submission`, `SubmissionStageEvent`, `SubmissionCoAssignment`, `SubmissionDocument`, `DocumentSignature`, `DocumentAnnotation`, `SubmissionChecklistItem`/`Response`, DG approval tokens, review comments |
| Tasks / Decisions | `CommissionTask`, `CommissionTaskUpdate`, `CommissionSubTask`, `DecisionLetter`, `DecisionService`, `DecisionRegisterReport`, `ImplementationDashboardReport`, `AnnualReport`, `WorkflowEvent` |
| ODU / IPDU / Travel | `RestructureSubmissionData`, `ODURestructureChecklist`, `ODURestructureBoardPaper`, `IPDUBoardPaper`, `TravelApprovalLetter`, `FormSectionSignature` |
| Intelligence / Reporting | `Dashboard`, `IntelligenceReport`, `SavedExploration`, `ReportTemplate`, `SmartReport`, `SubmissionRule`, `SubmissionFlag`, `Automation`, `AutomationRun` |
| Chat | Conversations, messages, attachments, reactions |
| Knowledge / Feedback | `KnowledgeCategory`, `KnowledgeArticle`, `FeedbackReport`, `FeedbackComment`, `FeedbackChecklistResponse` |
| Notifications | `Notification`, `Comment`, `Mention`, `WebPushSubscription`, `DeadlineReminderDraft` |
| Misc infra | `UiTranslation`, `DocumentVersion`, `SystemSetting`, `EmailTemplate`, `LetterTemplate`, `ReferenceCounter`, `StaffChatSession` |

---

## API Reference

All endpoints are prefixed with `/api/`. Browser clients authenticate with HttpOnly cookies, and API clients with `Authorization: Bearer <token>` or an API key. This is a representative index — see the live OpenAPI schema (drf-spectacular), `tracker/urls.py` and `docs/SCDMS_API_DOCUMENTATION.md`.

### Auth & Session

| Method | Endpoint | Description |
|---|---|---|
| POST | `/auth/token/` | Login (username or email) — may return `email_otp_required`, `two_factor_required`, `pin_required` or `must_change_password` |
| POST | `/auth/email-otp/verify/` | Verify the emailed one-time code |
| POST | `/auth/token/refresh/`, `/auth/logout/` | Refresh / logout (cookie or body) |
| GET | `/me/` | Current user + profile |
| POST | `/auth/password-reset/request/` \| `/confirm/` | Password reset |
| POST | `/auth/totp/setup/` \| `/verify-setup/` \| `/verify/` \| `/disable/` | TOTP lifecycle |
| POST | `/auth/session-pin/setup/`, `/auth/session-pin/verify/`, `/auth/verify-pin/` | Session PIN |
| POST | `/auth/pin-reset/request/` \| `/confirm/` | Forgot PIN |

### Submissions

| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/submissions/` | List / create |
| GET/PATCH | `/submissions/{id}/` | Detail / update |
| POST | `/submissions/{id}/transition/`, `/assign/` | Workflow actions |
| POST | `/submissions/bulk-action/` | Bulk actions |
| GET/POST | `/submissions/{id}/case-chat/` | Per-paper AI case chat |
| GET/POST | `/submission-checklists/`, `/document-versions/` | Checklists, document versions |

### DG Approval & Public

| Method | Endpoint | Description |
|---|---|---|
| GET | `/dg-approval/{token}/`, `/dg-approval/{token}/documents/{doc_id}/` | DG approval page data and files |
| POST | `/dg-approval/{token}/decide/` | Approve (PIN) or return (comment) |
| GET | `/track/{tracking_code}/` | Public status lookup |
| GET | `/api/health/` | Public uptime probe |

### Meetings, Agenda & Minutes

| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/meetings/`, `/agenda-items/`, `/agenda-deferrals/`, `/agenda-sections/` | Sittings and agenda |
| POST | `/meetings/{id}/flying-agenda/`, `/meetings/{id}/flying-agenda/items/` | Flying agenda window and items |
| GET | `/meetings/{id}/my-notes/` | Commissioner notes |
| GET/POST | `/minutes/` + actions (`submit-for-review`, `secretariat-approve`, `circulate-to-commissioners`, `return-to-secretariat`, `mark-for-signature`, `upload-signed`, `sign`, `allocate-tasks`) | Minutes chain |
| GET/POST | `/transcripts/` | Sitting transcripts |

### Decisions & Tasks

| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/commission-tasks/` | Post-decision tasks |
| GET | `/commission-tasks/implementation-report/` | Decision Implementation Report (JSON/PDF) |
| GET/POST | `/decision-letters/` | Decision letters |

### Chat, Appearance & Notifications

| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/chat/conversations/`, `/chat/users/`, `/chat/attachments/{id}/` | Staff chat (plus `ws/chat/`) |
| GET/PUT | `/appearance/me/`, `/appearance/org/` | Appearance settings |
| GET/POST | `/notifications/`, `/push-subscriptions/` | Notifications, web push |

### Other Modules

| Area | Endpoints |
|---|---|
| ODU / IPDU | `/odu-checklists/`, `/odu-board-papers/`, `/ipdu-board-papers/` |
| Reporting | `/smart-reports/`, `/report-templates/`, `/daily-brief/`, intelligence query/dashboards |
| Admin | `/users/`, `/permissions/`, `/role-defs/`, `/api-keys/`, `/settings/`, `/email-templates/`, `/letter-templates/`, `/ui-translations/`, `/backup/` |
| Security | `/audit-logs/` (incl. `/audit-logs/search/`), `/incidents/`, `/security-scans/`, `/security-notices/` |
| Knowledge / Feedback | `/knowledge/categories/`, `/knowledge/articles/`, `/feedback/`, `/feedback-comments/`, `/feedback-checklist/` |
| Org | `/ministries/`, `/departments/`, `/units/`, `/form-categories/`, `/form-types/`, `/form-fields/`, `/required-documents/` |

WebSockets: `ws/chat/` and `ws/submissions/{id}/presence/`.

---

## Dynamic Form Builder

A no-code designer for digitizing PSC forms.

1. **Form Types** (`PSCFormType`) — one per PSC form; can be `is_digitized` with a `digitized_form_key`.
2. **Form Fields** (`PSCFormField`) — ordered fields: `section_header` (`start_new_page=true` starts a page), `text`, `textarea`, `number`, `date`, `datetime`, `select`, `radio`, `checkbox`.
3. **Multi-page rendering** — `MultiPageFormRenderer` splits pages at `section_header` + `start_new_page`.
4. **Import** — `.xml` or `.json` bulk field definitions:

   ```xml
   <fields>
     <field>
       <label>Full Name</label>
       <field_key>full_name</field_key>
       <field_type>text</field_type>
       <is_required>true</is_required>
       <display_order>10</display_order>
     </field>
   </fields>
   ```

   ```json
   { "fields": [ { "label": "Full Name", "field_key": "full_name", "field_type": "text", "is_required": true, "display_order": 10 } ] }
   ```

5. **Responses** (`PSCFormResponse`) — JSON keyed by `field_key`. Required digitized forms are validated server-side (`dynamic_form_validation.py`) and gate submission.

---

## Environment Variables

Copy `.env.example` to `.env`. Key variables:

```env
# Django
DJANGO_SECRET_KEY=<long-random-secret>        # required — no fallback
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=scdms.psc.gov.vu,localhost

# Database
POSTGRES_DB=commission_decision
POSTGRES_USER=scdms
POSTGRES_PASSWORD=<strong-db-password>
POSTGRES_HOST=db
POSTGRES_PORT=5432

# CORS / SPA
CORS_ALLOWED_ORIGINS=https://scdms.psc.gov.vu
FRONTEND_URL=https://scdms.psc.gov.vu

# Security
ALLOW_OPEN_REGISTRATION=false
TWO_FACTOR_REQUIRED=false
LOGIN_EMAIL_OTP_REQUIRED=true
SESSION_COOKIE_SECURE=true
CSRF_COOKIE_SECURE=true
SECURE_SSL_REDIRECT=true
SECURE_HSTS_SECONDS=31536000
JWT_ACCESS_MINUTES=30
JWT_REFRESH_DAYS=7
AXES_FAILURE_LIMIT=5
AXES_COOLOFF_HOURS=1

# Email — SMTP only. Production: Brevo (set in Admin → System config, or SMTP_* here).
EMAIL_BACKEND=tracker.email_backend.DynamicEmailBackend
DEFAULT_FROM_EMAIL=PSC Tracker Dev <dev@localhost>
# SMTP_HOST=smtp-relay.brevo.com
# SMTP_PORT=587
# SMTP_USER=<brevo-smtp-login>
# SMTP_PASSWORD=<brevo-smtp-key>
# SMTP_TLS=true

# Redis / Celery / cache
REDIS_PASSWORD=<strong-redis-password>
CELERY_BROKER_URL=redis://:${REDIS_PASSWORD}@redis:6379/0
CELERY_RESULT_BACKEND=redis://:${REDIS_PASSWORD}@redis:6379/0
REDIS_CACHE_URL=redis://:${REDIS_PASSWORD}@redis:6379/1
CACHE_ENABLED=true

# AI
GEMINI_API_KEY=<your-gemini-api-key>
GEMINI_MODEL_HAIKU=gemini-3.5-flash-lite
GEMINI_MODEL_SONNET=gemini-3.8-flash

# Backups
BACKUP_ENCRYPTION_KEY=<fernet-key>       # required for any cloud upload

# Monitoring
SENTRY_DSN=
SENTRY_ENVIRONMENT=production

# Web
WEB_PORT=443
```

Many runtime switches live in `SystemSetting` and are edited in the admin UI instead of `.env`. Examples: SMTP settings, `AI_*` privacy switches, `DG_EMAIL_APPROVAL_ENABLED`, minutes review days, `BACKUP_SCHEDULE`, and the OneDrive/Google Drive connections. Render.com variables are documented in `.env.example` and `docs/deployment-render.md`.

---

## Running with Docker

### Start the full stack

```bash
docker compose up -d
```

This starts seven services: `db`, `redis`, `mailpit`, `backend`, `celery_worker`, `celery_beat` and `web`. The app is at **http://localhost:8080** (`WEB_PORT`), and Mailpit's inbox is at **http://localhost:8025**.

### Production

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

See [docs/deployment-tls.md](docs/deployment-tls.md). For Render.com, see [docs/deployment-render.md](docs/deployment-render.md) and `render.yaml`.

### Deploying changes

```bash
sh scripts/deploy.sh
```

The script syncs locale bundles, prunes old images and build cache, rebuilds and restarts. For a single service:

```bash
docker compose build backend && docker compose up -d backend celery_worker celery_beat
docker compose build web && docker compose up -d web
```

### First run

```bash
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py seed_tracker
docker compose exec backend python manage.py createsuperuser
```

### Logs

```bash
docker compose logs -f backend
docker compose logs -f celery_worker
docker compose logs -f web
```

---

## Development Setup

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
docker compose up -d db redis mailpit
python manage.py migrate
python manage.py seed_tracker
python manage.py runserver
python manage.py test tracker
```

### Frontend

```bash
cd frontend
npm install
npm run dev       # http://localhost:5173, proxies /api to 127.0.0.1:8000
npm run build     # verifies chunk layout, then builds
```

---

## Management Commands

| Command | Purpose |
|---|---|
| `seed_tracker` | Base seed data |
| `seed_public_holidays` | Seed Vanuatu public holidays (incl. in-lieu days) for future years |
| `import_users` | Bulk-create users from CSV and email sign-in details |
| `send_test_email` | Send a test email through the configured SMTP relay (refuses Mailpit in production) |
| `send_smtp_test` | Low-level SMTP connectivity test |
| `backup_db` / `decrypt_backup` | Create a backup / decrypt an encrypted cloud copy |
| `verify_audit_log_integrity` | Walk the audit-log hash chain |
| `purge_expired_data` / `purge_pilot_data` | Retention purge / remove pilot and training data |
| `sync_ui_translations` / `sync_opsc_role_permissions` | Sync translations / role permissions |
| `seed_opsc_training`, `seed_training_sitting`, `seed_csu_minutes_practice`, `seed_psc23_signing_exercise`, `seed_decision_tasks_practice`, `seed_minute_intake` | Training and practice data |
| `seed_odu_forms`, `seed_report_*`, `seed_compliance_*`, `seed_hr_test_documents`, `seed_manager_beta` | Form and test data |
| `renumber_agendas`, `merge_duplicate_ministries`, `reseed_ministries`, `rematerialize_compliance_stages`, `import_legacy_ccms` | Maintenance and migration utilities |

---

## Database Migrations

Migrations live in `backend/tracker/migrations/`, numbered `0001` through `0331`. Recent milestones:

| Range | What it adds |
|---|---|
| `0204–0247` | ODU restructure, plan/report types, IPDU, agenda simplification, private notes, minutes approval chain |
| `0249` | Audit-log hash chain backfill |
| `0255+` | Applicant tracking codes |
| later | Chat, compliance edit delegation, DG emailed approval, email OTP, flying agenda, VIPAM paper, review comments, Deputy Secretary |
| `0314` | Decision holds and actioning before signing |
| `0331` | Public holidays observed in lieu |

### Conventions

- Idempotent SQL uses `RunSQL("ALTER TABLE ... ADD COLUMN IF NOT EXISTS ...")` with `SeparateDatabaseAndState`. Migrations must be replay-safe on a fresh database.
- Seed migrations use `RunPython` with `reverse_code=migrations.RunPython.noop` and must not overwrite admin customisations.

---

## Frontend Routes

All routes except the public group require an authenticated session (`RequireAuth`).

### Public

| Path | Page |
|---|---|
| `/auth/login` | Login (username or email) |
| `/auth/reset-password`, `/auth/reset-password/confirm` | Password reset |
| `/auth/forgot-pin`, `/auth/forgot-pin/confirm` | PIN reset |
| `/auth/2fa`, `/auth/totp-setup` | TOTP step / setup |
| `/auth/set-pin`, `/auth/lock` | PIN setup / lock screen |
| `/track` | Public tracking |
| `/dg-approval/:token` | DG approval |

### Submissions, Dashboards & Tools

| Path | Page |
|---|---|
| `/` | PSC Dashboard |
| `/submissions`, `/submissions/new`, `/submissions/:id` | Submissions |
| `/reports`, `/reports/templates` | Reports |
| `/intelligence`, `/intelligence/dashboards[/:id]`, `/intelligence/reports`, `/intelligence/flags`, `/intelligence/rules`, `/intelligence/automations` | Intelligence suite |
| `/workload`, `/pending-decisions`, `/ministry-performance`, `/implementation`, `/annual-report` | Dashboard surfaces |
| `/calendar` | Commission Calendar |
| `/chat` | Staff chat |
| `/audit-trail` | Audit Trail |
| `/wiki`, `/wiki/:slug`, `/guide/hr-manager`, `/guide/unit-manager`, `/guide/secretary` | Knowledge base and guides |
| `/feedback/checklist` | Feedback checklist |
| `/meetings/capture` | Meeting recording |

### Commission Secretariat

| Path | Page |
|---|---|
| `/secretariat/meeting-room`, `/secretariat/meeting-room/minutes-pipeline`, `/secretariat/meeting-room/logitech-guide` | Meeting Room Hub |
| `/secretariat/meetings`, `/secretariat/meetings/:meetingId/minutes`, `/secretariat/meetings/:meetingId/workspace` | Sittings, Minutes editor, Sitting Workspace |
| `/secretariat/agenda`, `/secretariat/agenda/my-notes`, `/secretariat/agenda/sitting-pack` | Agenda, My Notes, Sitting Pack |
| `/secretariat/minutes`, `/secretariat/minute-intake[/:meetingId]` | Minutes, Minute intake |
| `/secretariat/decisions`, `/secretariat/deferred-agenda`, `/secretariat/tasks` | Decisions, deferrals, task allocation |
| `/secretariat/implementation-report` | Decision Implementation Report |
| `/secretariat/notifications` | Notifications |

### Admin

| Path | Page |
|---|---|
| `/admin-panel` | Admin panel (incl. SMTP/email screen) |
| `/admin/roles-permissions`, `/admin/ministries-departments` | Users, roles, organisation |
| `/admin/form-types`, `/admin/form-types/:formTypeId/builder`, `/admin/agenda-sections` | Forms and agenda config |
| `/admin/api-keys`, `/admin/system-config`, `/admin/security` | Keys, settings, security |
| `/admin/email-templates`, `/admin/letter-templates`, `/admin/daily-brief`, `/admin/ui-translations` | Communications and translations |
| `/admin/feedback`, `/admin/knowledge-base[/new \| /edit/:slug]` | Feedback, knowledge base admin |
| `/admin/backup-restore`, `/admin/trash` | Backups, soft-delete recovery |
| `/ai-reliability`, `/integrity-flags` | AI reliability, integrity flags |

### Account

| Path | Page |
|---|---|
| `/pages/account` | Account settings (PIN, 2FA, inactivity lock, signature, appearance) |
| `/404` | Not found |

---

## Further Documentation

- `docs/email-brevo.md` — Brevo SMTP setup and cutover
- `docs/ai-claude.md`, `backend/tracker/ai/AI_STANDARDS.md` — AI features and standards
- `docs/deployment-tls.md`, `docs/deployment-render.md` — deployment
- `docs/deployment-backup-encryption.md`, `docs/deployment-onedrive-backup.md`, `docs/deployment-google-drive-backup.md` — backups
- `docs/SCDMS_API_DOCUMENTATION.md` — API documentation
- `docs/user-guide*.qmd`, `docs/training/`, `docs/exercises/` — user guides and training material
- `docs/audit/` — enterprise readiness audit and findings register
- `docs/coc/`, `docs/briefing/` — Certificate of Compliance application and Commissioner briefing
- `docs/request-timing.md`, `docs/ui-translations.md` — operations notes
