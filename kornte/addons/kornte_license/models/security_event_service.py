# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Shared Unified Security Event Correlation Engine (§9, §11, §12).

Hosted inside ``kornte_engine`` (the sole compulsory dependency of all KPL-1
premium apps) so ``kornte_cctv``, ``kornte_biometrics``, automatic doors,
smart locks, visitor management (``appointments`` / standalone passes),
``ultra_attendance``, ``field_service``, and external alarm devices can publish
and correlate structured security events WITHOUT creating hard dependencies on
one another.
"""

from __future__ import annotations

import json
import logging
import uuid

from kornte import api, fields, models, _
from kornte.exceptions import UserError

_logger = logging.getLogger(__name__)

_MUTABLE_RESPONSE_FIELDS = frozenset({
    "acknowledgment_state",
    "acknowledged_by",
    "acknowledged_at",
    "incident_ref",
    "evidence_refs",
    "investigation_notes",
    "response_actions",
    "related_camera_code",
    "footage_available",
    "footage_status_note",
    "footage_reference_url",
    "message_follower_ids",
    "message_ids",
    "activity_ids",
})


class KornteSecurityEvent(models.Model):
    _name = "kornte.security.event"
    _description = "Unified Security Event Bus"
    _inherit = ["mail.thread"]
    _order = "event_timestamp desc, id desc"
    _check_company_auto = True

    event_uid = fields.Char(
        string="Event UID",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        default=lambda self: f"SEC-{uuid.uuid4().hex[:16].upper()}",
    )
    company_id = fields.Many2one(
        "res.company",
        required=True,
        readonly=True,
        index=True,
        default=lambda self: self.env.company,
    )
    event_timestamp = fields.Datetime(
        string="Event Timestamp (UTC)",
        required=True,
        readonly=True,
        index=True,
        default=fields.Datetime.now,
    )
    server_received_at = fields.Datetime(
        string="Server Received At (UTC)",
        required=True,
        readonly=True,
        index=True,
        default=fields.Datetime.now,
    )

    # Location hierarchy (loose text/codes — zero hard dependency on kia.space or cctv!)
    site_name = fields.Char(string="Site", readonly=True, index=True)
    building_name = fields.Char(string="Building", readonly=True)
    floor_name = fields.Char(string="Floor", readonly=True)
    zone_name = fields.Char(string="Zone / Room", readonly=True)
    location_code = fields.Char(string="Location Code", readonly=True, index=True)

    # Source & Device identity
    source_app = fields.Selection([
        ("biometrics", "Biometrics & Physical Access"),
        ("identity_access", "Identity & Physical Access"),
        ("cctv", "CCTV & Video Surveillance"),
        ("visitor_mgmt", "Visitor Management"),
        ("automatic_door", "Automatic Door / Gate"),
        ("smart_lock", "Smart Electronic Lock"),
        ("alarm_panel", "Alarm / Intrusion Panel"),
        ("attendance", "Attendance"),
        ("field_service", "Field Service"),
        ("doc_design", "Doc Design / Card Printer"),
        ("system", "Platform / System"),
    ], required=True, readonly=True, index=True, default="system")
    source_model = fields.Char(readonly=True, index=True)
    source_res_id = fields.Integer(readonly=True, index=True)
    device_code = fields.Char(string="Device Code", readonly=True, index=True)
    device_name = fields.Char(string="Device Name", readonly=True)

    # Classification
    event_category = fields.Selection([
        ("access_granted", "Access Granted"),
        ("access_denied", "Access Denied"),
        ("unauthorized_attempt", "Unauthorized Access Attempt"),
        ("forced_open", "Door Forced Open"),
        ("held_open", "Door Held Open"),
        ("device_tamper", "Device Tamper Alert"),
        ("device_offline", "Device / Camera Offline"),
        ("device_online", "Device / Camera Restored Online"),
        ("motion_detected", "Motion Detected"),
        ("analytics_alert", "Camera Analytics Alert"),
        ("visitor_checkin", "Visitor Check-In"),
        ("visitor_movement", "Visitor Movement / Checkpoint"),
        ("visitor_checkout", "Visitor Check-Out"),
        ("visitor_overstay", "Visitor Overstay Alert"),
        ("visitor_badge_lost", "Visitor Badge Lost / Unreturned"),
        ("door_fault", "Automatic Door Fault"),
        ("door_obstruction", "Automatic Door Obstruction"),
        ("safety_bypass_blocked", "Safety Sensor Bypass Blocked"),
        ("emergency_release", "Emergency Release Activated"),
        ("evacuation", "Emergency Evacuation"),
        ("credential_issued", "Credential Issued"),
        ("credential_printed", "Credential Printed"),
        ("credential_revoked", "Credential Revoked"),
        ("spoof_suspected", "Biometric Spoof / PAD Failure"),
        ("biometric_event", "Biometric Verification Event"),
        ("remote_unlock", "Remote Door Unlock"),
        ("video_accessed", "Video Stream / Playback Accessed"),
        ("video_exported", "Video Footage Exported"),
        ("maintenance_alert", "Maintenance Alert"),
    ], required=True, readonly=True, index=True)
    severity = fields.Selection([
        ("info", "Info"),
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ], required=True, readonly=True, index=True, default="info")
    summary = fields.Char(required=True, readonly=True)

    # Subject / credential context (authorized labels only — zero raw biometric/PII dumps)
    subject_label = fields.Char(string="Associated Person / Label", readonly=True, index=True)
    credential_ref = fields.Char(string="Credential Reference", readonly=True, index=True)

    # Cross-app correlation & honest footage availability
    related_door_code = fields.Char(string="Related Door Code", readonly=True, index=True)
    related_camera_code = fields.Char(string="Related Camera Code", index=True)
    correlation_group = fields.Char(string="Correlation Key", readonly=True, index=True)
    footage_available = fields.Boolean(
        string="Footage Verified Available",
        default=False,
        help="True ONLY when a linked camera/NVR actually reports online recording capability. "
             "Kornte never implies footage was captured when cameras or NVRs are unavailable.",
    )
    footage_status_note = fields.Char(
        string="Footage Availability Note",
        default="No camera linked or CCTV module not installed.",
    )
    footage_reference_url = fields.Char(string="External NVR Playback Reference")

    # Investigation & response workflow (audited via chatter)
    acknowledgment_state = fields.Selection([
        ("new", "New"),
        ("acknowledged", "Acknowledged"),
        ("investigating", "Investigating"),
        ("resolved", "Resolved"),
        ("false_alarm", "False Alarm"),
    ], default="new", required=True, index=True, tracking=True)
    acknowledged_by = fields.Many2one("res.users", readonly=True, ondelete="set null")
    acknowledged_at = fields.Datetime(readonly=True)
    incident_ref = fields.Char(string="Incident Reference", index=True, tracking=True)
    evidence_refs = fields.Text(string="Evidence References")
    investigation_notes = fields.Text(string="Investigation Notes")
    response_actions = fields.Text(string="Response Actions Taken")
    payload_json = fields.Text(string="Structured Payload (JSON)", readonly=True)

    _uid_company_uniq = models.Constraint(
        "unique(company_id, event_uid)",
        "Security event UID must be unique per company (idempotent ingestion).",
    )

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"[{rec.severity.upper()}] {rec.event_uid} — {rec.summary or rec.event_category}"

    @api.model
    def publish_event(
        self,
        *,
        source_app: str,
        event_category: str,
        summary: str,
        severity: str = "info",
        company_id: int | None = None,
        event_uid: str | None = None,
        event_timestamp=None,
        site_name: str = "",
        building_name: str = "",
        floor_name: str = "",
        zone_name: str = "",
        location_code: str = "",
        source_model: str = "",
        source_res_id: int = 0,
        device_code: str = "",
        device_name: str = "",
        subject_label: str = "",
        credential_ref: str = "",
        related_door_code: str = "",
        related_camera_code: str = "",
        door_code: str = "",
        camera_code: str = "",
        incident_ref: str = "",
        evidence_ref: str = "",
        payload: dict | None = None,
        **_extra,
    ):
        """Idempotently publish a structured security event and correlate camera state honestly."""
        cat_aliases = {
            "visitor_check_in": "visitor_checkin",
            "visitor_check_out": "visitor_checkout",
            "visitor_lost_badge": "visitor_badge_lost",
            "lost_badge": "visitor_badge_lost",
            "visitor_denied": "access_denied",
            "visitor_escort_missing": "access_denied",
            "visitor_zone_denied": "unauthorized_attempt",
            "camera_offline": "device_offline",
            "camera_online": "device_online",
            "camera_tamper": "device_tamper",
            "nvr_disk_fault": "maintenance_alert",
            "nvr_offline": "device_offline",
            "motion_alert": "motion_detected",
            "line_crossing": "analytics_alert",
            "intrusion_alert": "analytics_alert",
            "anpr_alert": "analytics_alert",
            "evidence_exported": "video_exported",
            "door_forced": "forced_open",
            "door_held_open": "held_open",
            "auto_door_fault": "door_fault",
            "auto_door_obstruction": "door_obstruction",
            "auto_door_mode_change": "maintenance_alert",
            "auto_door_safety_override_blocked": "safety_bypass_blocked",
            "auto_door_emergency": "emergency_release",
            "auto_door_inspection": "maintenance_alert",
            "print_failed": "maintenance_alert",
        }
        valid_cats = {k for k, _ in self._fields["event_category"].selection}
        norm_cat = cat_aliases.get(event_category, event_category)
        if norm_cat not in valid_cats:
            norm_cat = "maintenance_alert"

        sev_aliases = {"warning": "medium", "warn": "medium", "error": "high", "alert": "high"}
        valid_sevs = {k for k, _ in self._fields["severity"].selection}
        norm_sev = sev_aliases.get((severity or "info").lower(), (severity or "info").lower())
        if norm_sev not in valid_sevs:
            norm_sev = "info"

        source_aliases = {
            "kornte_biometrics": "identity_access",
            "kornte_cctv": "cctv",
            "ultra_attendance": "attendance",
            "system_administration": "system",
            "kornte_engine": "system",
        }
        valid_sources = {k for k, _ in self._fields["source_app"].selection}
        norm_source = source_aliases.get(source_app, source_app)
        if norm_source not in valid_sources:
            norm_source = "system"

        cid = company_id or self.env.company.id
        uid_val = (event_uid or "").strip() or f"SEC-{uuid.uuid4().hex[:16].upper()}"
        existing = self.sudo().search([("company_id", "=", cid), ("event_uid", "=", uid_val)], limit=1)
        if existing:
            return existing

        eff_door_code = (related_door_code or door_code or "").strip()
        cam_code = (related_camera_code or camera_code or "").strip()
        footage_ok = False
        footage_note = "CCTV module not installed; no footage verified."
        footage_url = ""

        # Dynamic optional correlation with kornte_cctv (ZERO hard dependency!)
        if "cctv.camera" in self.env:
            Camera = self.env["cctv.camera"].sudo()
            cam = Camera.browse()
            if cam_code:
                cam = Camera.search([("company_id", "=", cid), ("code", "=", cam_code)], limit=1)
            elif eff_door_code:
                cam = Camera.search([("company_id", "=", cid), ("linked_door_code", "=", eff_door_code)], limit=1)

            if cam:
                cam_code = cam.code
                c_status = (getattr(cam, "status", None) or getattr(cam, "health_status", None) or "unverified")
                c_recording = bool(getattr(cam, "has_active_recording", False) or getattr(cam, "recording_state", "") == "recording")
                if c_status == "online" and c_recording:
                    footage_ok = True
                    footage_note = (
                        f"Linked camera {cam.code} ({cam.name}) reports ONLINE & RECORDING on "
                        f"{cam.recorder_id.name if cam.recorder_id else 'edge storage'}."
                    )
                    footage_url = getattr(cam, "web_hls_url", "") or getattr(cam, "playback_reference_url", "") or ""
                else:
                    footage_ok = False
                    footage_note = (
                        f"Linked camera {cam.code} ({cam.name}) is {str(c_status).upper()} — "
                        f"no footage verified available for this timestamp."
                    )
            else:
                footage_note = "No CCTV camera paired to this door or location code — no footage verified."

        corr_key = eff_door_code or cam_code or location_code or credential_ref or uid_val
        vals = {
            "event_uid": uid_val,
            "company_id": cid,
            "event_timestamp": event_timestamp or fields.Datetime.now(),
            "server_received_at": fields.Datetime.now(),
            "site_name": site_name or "",
            "building_name": building_name or "",
            "floor_name": floor_name or "",
            "zone_name": zone_name or "",
            "location_code": location_code or "",
            "source_app": norm_source,
            "source_model": source_model or "",
            "source_res_id": int(source_res_id or 0),
            "device_code": device_code or "",
            "device_name": device_name or "",
            "event_category": norm_cat,
            "severity": norm_sev,
            "summary": (summary or event_category)[:250],
            "subject_label": subject_label or "",
            "credential_ref": credential_ref or "",
            "related_door_code": eff_door_code,
            "related_camera_code": cam_code,
            "correlation_group": corr_key,
            "footage_available": footage_ok,
            "footage_status_note": footage_note,
            "footage_reference_url": footage_url,
            "incident_ref": incident_ref or "",
            "evidence_refs": evidence_ref or "",
            "payload_json": json.dumps({**(payload or {}), **({"original_category": event_category} if norm_cat != event_category else {})}, default=str),
        }
        rec = self.sudo().create(vals)

        # Evaluate matching alert rules (never escalate on failure)
        rules = self.env["kornte.security.alert.rule"].sudo().search([
            ("active", "=", True),
            ("company_id", "in", [False, cid]),
            ("event_category", "=", norm_cat),
        ])
        for rule in rules:
            if rule.auto_note:
                rec.sudo().message_post(body=f"Alert Rule [{rule.name}]: {rule.auto_note}")
        return rec

    def action_acknowledge(self):
        for rec in self:
            rec.write({
                "acknowledgment_state": "acknowledged",
                "acknowledged_by": self.env.user.id,
                "acknowledged_at": fields.Datetime.now(),
            })

    def action_start_investigation(self):
        for rec in self:
            rec.write({
                "acknowledgment_state": "investigating",
                "acknowledged_by": rec.acknowledged_by.id or self.env.user.id,
                "acknowledged_at": rec.acknowledged_at or fields.Datetime.now(),
            })

    def action_resolve(self):
        for rec in self:
            rec.write({"acknowledgment_state": "resolved"})

    def write(self, vals):
        forbidden = set(vals.keys()) - _MUTABLE_RESPONSE_FIELDS
        if forbidden:
            raise UserError(_(
                "Core security event fields are immutable for audit integrity: %s",
                ", ".join(sorted(forbidden)),
            ))
        return super().write(vals)

    def unlink(self):
        raise UserError(_("Unified security events are append-only audit records and cannot be deleted."))


class KornteSecurityAlertRule(models.Model):
    _name = "kornte.security.alert.rule"
    _description = "Unified Security Event Alert Rule"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", ondelete="cascade")
    event_category = fields.Selection(
        selection=lambda self: self.env["kornte.security.event"]._fields["event_category"].selection,
        required=True,
    )
    min_severity = fields.Selection([
        ("info", "Info"),
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ], default="medium", required=True)
    auto_note = fields.Char(string="Operator Escalation Instruction")
