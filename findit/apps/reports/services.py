import re
from django.urls import reverse
from apps.ao_management.models import AOAssignment
from apps.claims.models import OwnershipClaim
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from .models import FoundReport, LostReport

STOP_WORDS = {
    "the", "and", "for", "with", "near", "from", "this", "that", "was", "were",
    "have", "lost", "found", "item", "campus", "inside", "outside", "around",
}


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {t for t in tokens if t not in STOP_WORDS}


def score_lost_vs_found(lost: LostReport, found: FoundReport) -> dict:
    if lost.campus_id != found.campus_id:
        return {"score": 0, "reasons": [], "factor_breakdown": []}

    score = 0
    reasons = []
    factor_breakdown = []

    # 1. Category match (25 pts)
    cat_pts = 0
    cat_detail = f"Lost: {lost.category.name} vs Found: {found.category.name}"
    if lost.category_id == found.category_id:
        cat_pts = 25
        score += 25
        reasons.append(f"Same category ({lost.category.name}, +25)")
        cat_detail = f"Exact category match ({lost.category.name})"
    factor_breakdown.append({
        "label": "Category",
        "points": cat_pts,
        "max_points": 25,
        "matched": cat_pts > 0,
        "detail": cat_detail,
    })

    # 2. Title + Description keyword similarity (25 pts)
    lost_tokens = _tokenize(f"{lost.title} {lost.description} {lost.identifying_features}")
    found_tokens = _tokenize(f"{found.title} {found.description} {found.identifying_features}")
    kw_pts = 0
    kw_detail = "No overlapping descriptive keywords"
    if lost_tokens and found_tokens:
        overlap = lost_tokens.intersection(found_tokens)
        union = lost_tokens.union(found_tokens)
        ratio = len(overlap) / max(len(union), 1)
        kw_pts = min(25, round(ratio * 45) + (6 if len(overlap) >= 2 else 0))
        kw_pts = min(25, kw_pts)
        if kw_pts > 0:
            score += kw_pts
            sample = ", ".join(sorted(overlap)[:4])
            reasons.append(f"Keyword match: {sample} (+{kw_pts})")
            kw_detail = f"Matched terms: {sample}"
    factor_breakdown.append({
        "label": "Keywords & Features",
        "points": kw_pts,
        "max_points": 25,
        "matched": kw_pts > 0,
        "detail": kw_detail,
    })

    # 3. Color match (10 pts)
    color_pts = 0
    color_detail = "Colour not matched"
    if lost.color and found.color:
        lc, fc = lost.color.strip().lower(), found.color.strip().lower()
        if lc == fc or lc in fc or fc in lc:
            color_pts = 10
            score += 10
            reasons.append(f"Matching colour '{found.color}' (+10)")
            color_detail = f"Colour aligns ({found.color})"
    factor_breakdown.append({
        "label": "Colour",
        "points": color_pts,
        "max_points": 10,
        "matched": color_pts > 0,
        "detail": color_detail,
    })

    # 4. Brand match (10 pts)
    brand_pts = 0
    brand_detail = "Brand not matched"
    if lost.brand and found.brand:
        lb, fb = lost.brand.strip().lower(), found.brand.strip().lower()
        if lb == fb or lb in fb or fb in lb:
            brand_pts = 10
            score += 10
            reasons.append(f"Matching brand '{found.brand}' (+10)")
            brand_detail = f"Brand aligns ({found.brand})"
    factor_breakdown.append({
        "label": "Brand / Make",
        "points": brand_pts,
        "max_points": 10,
        "matched": brand_pts > 0,
        "detail": brand_detail,
    })

    # 5. Location / Building similarity (15 pts)
    lost_loc = _tokenize(f"{lost.building} {lost.specific_location}")
    found_loc = _tokenize(f"{found.building} {found.specific_location}")
    loc_pts = 0
    loc_detail = f"Lost in {lost.building}; found in {found.building}"
    if lost.building.strip().lower() == found.building.strip().lower() and lost.building.strip():
        loc_pts = 12
        if lost.specific_location.strip().lower() == found.specific_location.strip().lower():
            loc_pts = 15
        score += loc_pts
        reasons.append(f"Same building '{found.building}' (+{loc_pts})")
        loc_detail = f"Same building ({found.building})"
    elif lost_loc and found_loc and lost_loc.intersection(found_loc):
        loc_pts = 8
        score += 8
        reasons.append("Nearby location keywords (+8)")
        loc_detail = "Adjacent location terms match"
    factor_breakdown.append({
        "label": "Building & Area",
        "points": loc_pts,
        "max_points": 15,
        "matched": loc_pts > 0,
        "detail": loc_detail,
    })

    # 6. Date proximity (15 pts)
    day_diff = (found.found_date - lost.lost_date).days
    date_pts = 0
    date_detail = f"Found {day_diff} day(s) relative to lost date"
    if day_diff >= -1:
        abs_diff = abs(day_diff)
        if abs_diff == 0:
            date_pts = 15
        elif abs_diff <= 2:
            date_pts = 12
        elif abs_diff <= 5:
            date_pts = 8
        elif abs_diff <= 10:
            date_pts = 4
        if date_pts > 0:
            score += date_pts
            reasons.append(f"Date within {abs_diff} day(s) (+{date_pts})")
            date_detail = f"Within {abs_diff} day(s) of reported loss"
    factor_breakdown.append({
        "label": "Date Proximity",
        "points": date_pts,
        "max_points": 15,
        "matched": date_pts > 0,
        "detail": date_detail,
    })

    normalized = min(100, score)
    return {
        "score": normalized,
        "reasons": reasons,
        "factor_breakdown": factor_breakdown,
    }


def compute_smart_matches_for_lost(lost_report: LostReport, limit: int = 8):
    candidates = (
        FoundReport.objects.filter(
            campus=lost_report.campus,
            status__in=[FoundReport.Status.AVAILABLE, FoundReport.Status.CLAIM_PENDING],
        )
        .exclude(finder=lost_report.reporter)
        .select_related("category", "campus")
    )
    matches = []
    for found in candidates:
        res = score_lost_vs_found(lost_report, found)
        if res["score"] >= 25:
            matches.append(
                {
                    "found_report": found,
                    "score": res["score"],
                    "reasons": res["reasons"],
                    "factor_breakdown": res["factor_breakdown"],
                }
            )
    matches.sort(key=lambda m: m["score"], reverse=True)
    return matches[:limit]


def notify_potential_matches_for_found(found_report: FoundReport):
    open_lost = (
        LostReport.objects.filter(
            campus=found_report.campus,
            status__in=[
                LostReport.Status.OPEN,
                LostReport.Status.AO_INVESTIGATING,
                LostReport.Status.AO_EXPIRED,
                LostReport.Status.CCTV_REQUESTED,
            ],
        )
        .exclude(reporter=found_report.finder)
        .select_related("reporter", "category")
    )
    notified = 0
    for lost in open_lost:
        res = score_lost_vs_found(lost, found_report)
        if res["score"] >= 45:
            notify_user(
                recipient=lost.reporter,
                campus=found_report.campus,
                event_type=Notification.EventType.POSSIBLE_MATCH,
                title=f"Possible Match ({res['score']}%): {found_report.title}",
                message=(
                    f"A newly reported found item ({found_report.reference_code}) matched your lost report "
                    f"{lost.reference_code}. Review and submit a claim if it belongs to you."
                ),
                link_url=reverse("reports:found_detail", args=[found_report.pk]),
            )
            notified += 1
    return notified


def build_lost_report_timeline(
    lost_report: LostReport,
    assignments=None,
    cctv_requests=None,
    linked_claims=None,
) -> list[dict]:
    """Assemble a chronological, real-DB lifecycle timeline for a lost item report."""
    events = [
        {
            "timestamp": lost_report.created_at,
            "title": "Lost item report submitted",
            "detail": (
                f"Logged as {lost_report.reference_code} for {lost_report.building}"
                f"{', ' + lost_report.specific_location if lost_report.specific_location else ''}."
            ),
            "actor": lost_report.reporter.display_name,
            "category": "report",
            "tone": "active",
        }
    ]

    if lost_report.distribution_warning:
        events.append({
            "timestamp": lost_report.created_at,
            "title": "AO distribution notice",
            "detail": lost_report.distribution_warning,
            "actor": "Campus Routing",
            "category": "ao",
            "tone": "pending",
        })

    if assignments is None:
        assignments = list(
            lost_report.ao_assignments.select_related("ao_office", "responding_officer")
            .prefetch_related("responses__officer")
            .order_by("assigned_at")
        )

    for a in assignments:
        events.append({
            "timestamp": a.assigned_at,
            "title": f"Distributed to {a.ao_office.name}",
            "detail": f"24-hour investigation window opened ({a.ao_office.code}).",
            "actor": "Campus Routing",
            "category": "ao",
            "tone": "active",
        })
        responses = list(a.responses.all())
        for resp in sorted(responses, key=lambda r: r.created_at):
            tone = (
                "success"
                if resp.status == AOAssignment.Status.FOUND
                else ("pending" if resp.status == AOAssignment.Status.MORE_INFO else "neutral")
            )
            storage_suffix = f" Storage note: {resp.storage_note}." if resp.storage_note else ""
            events.append({
                "timestamp": resp.created_at,
                "title": f"{a.ao_office.name}: {resp.get_status_display()}",
                "detail": f"{resp.remarks}{storage_suffix}",
                "actor": resp.officer.display_name,
                "category": "ao",
                "tone": tone,
            })
        if a.status == AOAssignment.Status.EXPIRED and not responses:
            events.append({
                "timestamp": a.deadline_at,
                "title": f"24-hour window expired at {a.ao_office.name}",
                "detail": "No response recorded before deadline; eligible for security escalation once all AO checks finish.",
                "actor": "Deadline Monitor",
                "category": "ao",
                "tone": "danger",
            })

    if cctv_requests is None:
        cctv_requests = list(
            lost_report.cctv_requests.select_related("security_office", "reviewed_by")
            .prefetch_related("investigation__updates__author")
            .order_by("created_at")
        )

    for req in cctv_requests:
        events.append({
            "timestamp": req.created_at,
            "title": f"CCTV review requested ({req.request_reference})",
            "detail": f"Submitted to {req.security_office.name} for camera zone '{req.cctv_location}'.",
            "actor": req.requester.display_name,
            "category": "security",
            "tone": "active",
        })
        if req.reviewed_at:
            events.append({
                "timestamp": req.reviewed_at,
                "title": f"Security review: {req.get_status_display()}",
                "detail": req.rejection_reason or f"Accepted by {req.security_office.name}.",
                "actor": req.reviewed_by.display_name if req.reviewed_by else req.security_office.name,
                "category": "security",
                "tone": "danger" if req.status == req.Status.REJECTED else "teal",
            })
        inv = getattr(req, "investigation", None)
        if inv:
            for upd in sorted(inv.updates.all(), key=lambda u: u.created_at):
                if upd.is_visible_to_user:
                    tone = (
                        "success"
                        if upd.status_snapshot in (req.Status.ITEM_FOUND, req.Status.COMPLETED)
                        else "active"
                    )
                    events.append({
                        "timestamp": upd.created_at,
                        "title": f"Security update: {upd.get_status_snapshot_display()}",
                        "detail": upd.message,
                        "actor": upd.author.display_name if upd.author else req.security_office.name,
                        "category": "security",
                        "tone": tone,
                    })

    if linked_claims is None:
        linked_claims = list(
            lost_report.linked_claims.select_related("found_report", "claimant", "reviewed_by")
            .prefetch_related("history__actor")
            .order_by("created_at")
        )

    for claim in linked_claims:
        for h in sorted(claim.history.all(), key=lambda x: x.created_at):
            tone = (
                "success"
                if h.to_status == OwnershipClaim.Status.APPROVED
                else ("danger" if h.to_status in (OwnershipClaim.Status.REJECTED, OwnershipClaim.Status.DISPUTED) else "active")
            )
            events.append({
                "timestamp": h.created_at,
                "title": f"Claim {claim.claim_reference}: {dict(OwnershipClaim.Status.choices).get(h.to_status, h.to_status)}",
                "detail": f"{h.note} (Found item {claim.found_report.reference_code}).",
                "actor": h.actor.display_name if h.actor else "System",
                "category": "claim",
                "tone": tone,
            })
        handover = getattr(claim, "handover", None)
        if handover:
            events.append({
                "timestamp": handover.created_at,
                "title": f"Handover scheduled ({handover.handover_reference})",
                "detail": f"Meeting location: {handover.meeting_location}.",
                "actor": "Handover Verification",
                "category": "handover",
                "tone": "teal",
            })
            if handover.status == handover.Status.COMPLETED:
                completed_ts = max(
                    ts
                    for ts in (
                        handover.finder_confirmed_at,
                        handover.claimant_confirmed_at,
                        handover.updated_at,
                    )
                    if ts is not None
                )
                events.append({
                    "timestamp": completed_ts,
                    "title": f"Handover completed ({handover.handover_reference})",
                    "detail": "Dual-party verification confirmed and item marked Recovered.",
                    "actor": "Dual Confirmation",
                    "category": "handover",
                    "tone": "success",
                })

    events.sort(key=lambda e: e["timestamp"])
    return events


def get_lost_report_next_action(
    lost_report: LostReport,
    *,
    assignments=None,
    cctv_eligible: bool = False,
    cctv_reason: str = "",
    smart_matches=None,
    linked_claims=None,
) -> dict:
    """Return clear, deterministic next-step guidance based on live DB state."""
    assignments = list(assignments or [])
    smart_matches = list(smart_matches or [])
    linked_claims = list(linked_claims or [])

    if lost_report.status == LostReport.Status.RECOVERED:
        return {
            "title": "Item marked Recovered",
            "description": "This report is complete. You can review full AO, security, and handover records anytime.",
            "cta_label": "View Recovery History",
            "cta_url": reverse("reports:recovery_history"),
            "tone": "success",
        }

    if lost_report.status == LostReport.Status.CLOSED:
        return {
            "title": "Report Closed",
            "description": "No further automated checks are running for this reference.",
            "cta_label": "Browse Found Catalog",
            "cta_url": reverse("reports:found_list"),
            "tone": "neutral",
        }

    found_assignment = next((a for a in assignments if a.status == AOAssignment.Status.FOUND), None)
    if found_assignment:
        office = found_assignment.ao_office
        hours_info = f" ({office.operating_hours})" if office.operating_hours else ""
        return {
            "title": f"Visit {office.name} to verify and collect your item",
            "description": (
                f"{office.name} located a matching item at {office.building}"
                f"{', ' + office.office_room if office.office_room else ''}{hours_info}. "
                "Bring your campus ID for custody verification."
            ),
            "cta_label": "Browse Found Catalog",
            "cta_url": reverse("reports:found_list"),
            "tone": "success",
        }

    for claim in linked_claims:
        handover = getattr(claim, "handover", None)
        if claim.status == OwnershipClaim.Status.APPROVED and handover:
            return {
                "title": f"Complete dual-verified handover ({handover.handover_reference})",
                "description": (
                    f"Your claim was approved. Meet at {handover.meeting_location} and enter the "
                    "verification code with the finder to finalize recovery."
                ),
                "cta_label": "Open Handover Verification",
                "cta_url": reverse("handovers:detail", args=[handover.pk]),
                "tone": "teal",
            }
        if claim.status in (OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW):
            return {
                "title": f"Await review on ownership claim {claim.claim_reference}",
                "description": (
                    f"Your claim for {claim.found_report.reference_code} is under review by the finder or campus administrator."
                ),
                "cta_label": "View Ownership Claim",
                "cta_url": reverse("claims:claim_detail", args=[claim.pk]),
                "tone": "active",
            }

    if lost_report.status == LostReport.Status.FOUND_BY_CCTV:
        return {
            "title": "Follow Campus Security findings",
            "description": (
                "Campus Security logged a positive sighting during CCTV review. Check the official findings "
                "below and coordinate with the listed Security or AO desk."
            ),
            "cta_label": "Browse Found Catalog",
            "cta_url": reverse("reports:found_list"),
            "tone": "success",
        }

    more_info_assignment = next((a for a in assignments if a.status == AOAssignment.Status.MORE_INFO), None)
    if more_info_assignment:
        return {
            "title": f"{more_info_assignment.ao_office.name} requested additional details",
            "description": (
                f"Review the office remark below ({more_info_assignment.latest_remarks[:120]}) or visit "
                f"{more_info_assignment.ao_office.building} to clarify."
            ),
            "cta_label": "Open Messages",
            "cta_url": reverse("messaging:inbox"),
            "tone": "pending",
        }

    if smart_matches and smart_matches[0]["score"] >= 45:
        top = smart_matches[0]
        return {
            "title": f"Inspect high-confidence match ({top['score']}%): {top['found_report'].reference_code}",
            "description": (
                f"Found item '{top['found_report'].title}' at {top['found_report'].building} matches key attributes "
                "of your report. Inspect it and submit a private claim if it belongs to you."
            ),
            "cta_label": "Inspect Found Item",
            "cta_url": reverse("reports:found_detail", args=[top["found_report"].pk]),
            "tone": "teal",
        }

    if cctv_eligible:
        return {
            "title": "Escalate to Campus Security CCTV Review",
            "description": (
                "All 24-hour AO office checks finished without locating your item. You can now manually submit "
                "a targeted CCTV footage review request."
            ),
            "cta_label": "Request CCTV Investigation",
            "cta_url": reverse("security_management:user_request_cctv", args=[lost_report.pk]),
            "tone": "teal",
        }

    pending_assignments = [a for a in assignments if a.status == AOAssignment.Status.PENDING]
    if pending_assignments:
        return {
            "title": f"AO office checks in progress ({len(pending_assignments)} desk(s) remaining)",
            "description": (
                "Your report is actively being reviewed across campus Administrative Offices. You will be "
                "notified immediately on any response or if the 24-hour window expires."
            ),
            "cta_label": "Browse Found Catalog",
            "cta_url": reverse("reports:found_list"),
            "tone": "active",
        }

    return {
        "title": "Monitor suggested matches & CCTV status",
        "description": cctv_reason or "Compare newly posted found items on your campus or follow active security updates.",
        "cta_label": "Browse Found Catalog",
        "cta_url": reverse("reports:found_list"),
        "tone": "neutral",
    }


def evaluate_claim_eligibility(found_report: FoundReport, user) -> dict:
    """Return explicit DB-driven eligibility status and human-readable explanation for claiming a found item."""
    if not user.is_authenticated:
        return {
            "eligible": False,
            "code": "AUTH_REQUIRED",
            "reason": "Sign in with your campus account to submit an ownership claim.",
            "existing_claim": None,
        }

    if found_report.finder_id == user.id:
        return {
            "eligible": False,
            "code": "IS_FINDER",
            "reason": "You published this found item report. Review incoming ownership claims instead of submitting one.",
            "existing_claim": None,
        }

    if not user.is_portal_admin and user.campus_id != found_report.campus_id:
        return {
            "eligible": False,
            "code": "CAMPUS_MISMATCH",
            "reason": f"Only verified members of {found_report.campus.name} can claim items reported on this campus.",
            "existing_claim": None,
        }

    existing_claim = OwnershipClaim.objects.filter(
        found_report=found_report,
        claimant=user,
    ).order_by("-created_at").first()

    if existing_claim and existing_claim.status in (
        OwnershipClaim.Status.PENDING,
        OwnershipClaim.Status.UNDER_REVIEW,
        OwnershipClaim.Status.APPROVED,
    ):
        return {
            "eligible": False,
            "code": "ACTIVE_CLAIM_EXISTS",
            "reason": (
                f"You already submitted claim {existing_claim.claim_reference} "
                f"(status: {existing_claim.get_status_display()})."
            ),
            "existing_claim": existing_claim,
        }

    if found_report.status in (
        FoundReport.Status.CLAIM_APPROVED,
        FoundReport.Status.RECOVERED,
        FoundReport.Status.CLOSED,
        FoundReport.Status.HANDOVER_PENDING,
        FoundReport.Status.DISPUTED,
    ):
        return {
            "eligible": False,
            "code": "ITEM_UNAVAILABLE",
            "reason": (
                f"New claims are paused because this item is currently marked "
                f"{found_report.get_status_display().lower()}."
            ),
            "existing_claim": existing_claim,
        }

    return {
        "eligible": True,
        "code": "ELIGIBLE",
        "reason": (
            "Available for private ownership verification. Your proof and serial/identifying details remain "
            "visible only to the item custodian and campus administrators."
        ),
        "existing_claim": existing_claim,
    }
