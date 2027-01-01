# -*- coding: utf-8 -*-
"""Revocation records and immutable audit trail for Kornte License."""

import logging
from kornte import api, fields, models, _
from kornte.exceptions import UserError

from ..services.crypto_engine import verify_revocation_record

_logger = logging.getLogger(__name__)


class KornteLicenseRevocation(models.Model):
    _name = "kornte.license.revocation"
    _description = "Kornte License Revocation Record"
    _order = "revoked_at desc, id desc"

    license_id = fields.Char(string="License ID", required=True, index=True)
    key_ref = fields.Char(string="Key Reference", index=True)
    reason = fields.Char(string="Revocation Reason", default="revoked")
    revoked_at = fields.Datetime(string="Revoked At", default=fields.Datetime.now, required=True)
    source = fields.Selection(
        [
            ("signed_record", "Signed Revocation Record"),
            ("reissued", "Superseded by Reissuance"),
            ("local_deactivation", "Local Deactivation / Transfer"),
        ],
        string="Source",
        default="signed_record",
        required=True,
    )
    signature_fingerprint = fields.Char(string="Signature Fingerprint")
    active = fields.Boolean(default=True)

    @api.model
    def is_license_revoked(self, license_id):
        if not license_id:
            return False
        return bool(self.sudo().search_count([("license_id", "=", str(license_id).strip()), ("active", "=", True)]))

    @api.model
    def apply_signed_revocation(self, signed_record_token):
        keyring = self.env["kornte.license.installation"].sudo()._get_public_keyring()
        ok, payload, reason = verify_revocation_record(signed_record_token, public_keyring=keyring)
        if not ok:
            raise UserError(_("Invalid revocation record: %s") % reason)

        lic_id = payload.get("license_id")
        if not lic_id:
            raise UserError(_("Revocation record is missing license_id."))

        existing = self.sudo().search([("license_id", "=", lic_id), ("active", "=", True)], limit=1)
        if not existing:
            self.sudo().create({
                "license_id": lic_id,
                "reason": payload.get("reason") or "revoked",
                "source": "signed_record",
            })

        # Update any matching issued record
        issued = self.env["kornte.license.issued"].sudo().search([("license_id", "=", lic_id)], limit=1)
        if issued:
            issued.write({"state": "revoked", "revoked_at": fields.Datetime.now()})

        # If this installation is currently using the revoked license, mark it revoked
        inst = self.env["kornte.license.installation"].sudo().search(
            [("active_license_id", "=", lic_id), ("state", "in", ["licensed", "trial"])],
            limit=1,
        )
        if inst:
            inst.write({"state": "suspended", "status_message": _("License revoked: %s") % (payload.get("reason") or "revoked")})

        self.env["kornte.license.audit"].sudo().log_event(
            event_type="revocation_applied",
            license_id=lic_id,
            summary=_("Signed revocation applied (%s).") % (payload.get("reason") or "revoked"),
        )
        return True


class KornteLicenseAudit(models.Model):
    _name = "kornte.license.audit"
    _description = "Kornte License Audit Log"
    _order = "create_date desc, id desc"

    event_type = fields.Selection(
        [
            ("activation", "License Activation"),
            ("validation", "License Validation"),
            ("transfer", "Installation Transfer"),
            ("deactivation", "License Deactivation"),
            ("batch_generation", "Batch Generation"),
            ("reissuance", "License Reissuance"),
            ("revocation_applied", "Revocation Applied"),
            ("user_limit_warning", "User Limit Warning"),
            ("user_limit_blocked", "User Limit Blocked"),
            ("migration", "Legacy Migration"),
        ],
        string="Event Type",
        required=True,
        index=True,
    )
    license_id = fields.Char(string="License ID", index=True)
    key_ref = fields.Char(string="Key Reference")
    actor_id = fields.Many2one("res.users", string="Actor", default=lambda self: self.env.user, readonly=True)
    summary = fields.Text(string="Summary", required=True)
    details_json = fields.Text(string="Metadata (JSON)")

    @api.model
    def log_event(self, event_type, summary, license_id="", key_ref="", details_json=""):
        return self.sudo().create({
            "event_type": event_type,
            "license_id": license_id or "",
            "key_ref": key_ref or "",
            "actor_id": self.env.user.id if self.env.user else False,
            "summary": summary,
            "details_json": details_json or "",
        })
