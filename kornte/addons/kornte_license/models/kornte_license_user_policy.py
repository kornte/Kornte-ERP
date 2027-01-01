# -*- coding: utf-8 -*-
"""Active Licensed User Counting & Enforcement Policy."""

import logging
from kornte import api, fields, models, _
from kornte.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class KornteLicenseUserPolicy(models.AbstractModel):
    _name = "kornte.license.user.policy"
    _description = "Kornte License Active User Limit Policy"

    @api.model
    def _excluded_system_user_ids(self):
        """Return technical/template user IDs excluded from named licensed user counts."""
        ids = []
        for xmlid in ("base.user_root", "base.default_user"):
            rec = self.env.ref(xmlid, raise_if_not_found=False)
            if rec:
                ids.append(rec.id)
        return ids

    @api.model
    def count_active_licensed_users(self):
        """Count active internal system users (deduplicated across multi-company).

        Important:
        - Counts ``res.users`` with ``active=True`` and ``share=False`` (internal ERP users).
        - Excludes deactivated users (``active=False``).
        - Excludes portal/public users (``share=True``).
        - Excludes employee-only (``hr.employee``) and contact (``res.partner``) records.
        - Multi-company users share one ``res.users`` record and are counted once.
        """
        excluded = self._excluded_system_user_ids()
        domain = [("active", "=", True), ("share", "=", False)]
        if excluded:
            domain.append(("id", "not in", excluded))
        return self.env["res.users"].sudo().search_count(domain)

    @api.model
    def get_seat_summary(self):
        inst = self.env["kornte.license.installation"].sudo()._get_or_create_singleton()
        active_users = self.count_active_licensed_users()
        unlimited = bool(inst.internal_unlimited_mode or inst.unlimited_users)
        limit = 0 if unlimited else int(inst.user_limit or 0)
        return {
            "active_users": active_users,
            "unlimited_users": unlimited,
            "user_limit": limit,
            "remaining": None if unlimited else max(limit - active_users, 0),
            "state": inst.state,
        }

    @api.model
    def assert_can_add_licensed_users(self, additional_count=1):
        """Enforce licensed user limit before activating/creating internal users."""
        if additional_count <= 0:
            return True
        inst = self.env["kornte.license.installation"].sudo()._get_or_create_singleton()
        if inst.state != "licensed" or inst.internal_unlimited_mode or inst.unlimited_users:
            return True

        limit = int(inst.user_limit or 0)
        if limit <= 0:
            return True

        current = self.count_active_licensed_users()
        projected = current + additional_count
        if projected > limit:
            self.env["kornte.license.audit"].sudo().log_event(
                event_type="user_limit_blocked",
                license_id=inst.active_license_id or "",
                key_ref=inst.active_key_ref or "",
                summary=_("Blocked adding %s user(s): %s active / %s licensed limit.") % (
                    additional_count, current, limit
                ),
            )
            raise ValidationError(_(
                "Kornte License user limit reached: %(current)s active licensed users out of %(limit)s allowed. "
                "Deactivate unused users or upgrade your Kornte License before adding more internal users.",
                current=current,
                limit=limit,
            ))

        if projected >= max(1, int(limit * 0.8)):
            self.env["kornte.license.audit"].sudo().log_event(
                event_type="user_limit_warning",
                license_id=inst.active_license_id or "",
                key_ref=inst.active_key_ref or "",
                summary=_("Approaching licensed user limit: %s / %s active users.") % (projected, limit),
            )
        return True


class ResUsersLicenseLimit(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        Policy = self.env["kornte.license.user.policy"].sudo()
        # Only count newly created internal active users
        portal_group = self.env.ref("base.group_portal", raise_if_not_found=False)
        public_group = self.env.ref("base.group_public", raise_if_not_found=False)
        internal_new = 0
        for vals in vals_list:
            if vals.get("active", True) is False:
                continue
            if vals.get("share"):
                continue
            # Check if explicitly assigned portal/public in group_ids
            g_cmds = vals.get("group_ids") or vals.get("groups_id") or []
            is_share_cmd = False
            for cmd in g_cmds:
                if isinstance(cmd, (list, tuple)) and len(cmd) >= 2:
                    gid = cmd[1] if cmd[0] == 4 else None
                    if gid and ((portal_group and gid == portal_group.id) or (public_group and gid == public_group.id)):
                        is_share_cmd = True
            if not is_share_cmd:
                internal_new += 1

        if internal_new > 0 and not self.env.context.get("kornte_license_skip_user_limit"):
            Policy.assert_can_add_licensed_users(internal_new)
        return super().create(vals_list)

    def write(self, vals):
        Policy = self.env["kornte.license.user.policy"].sudo()
        if not self.env.context.get("kornte_license_skip_user_limit"):
            reactivating = vals.get("active") is True
            making_internal = vals.get("share") is False
            if reactivating or making_internal:
                newly_counted = 0
                for user in self:
                    was_counted = bool(user.active and not user.share)
                    will_be_active = vals.get("active", user.active)
                    will_be_share = vals.get("share", user.share)
                    if not was_counted and bool(will_be_active and not will_be_share):
                        newly_counted += 1
                if newly_counted > 0:
                    Policy.assert_can_add_licensed_users(newly_counted)
        return super().write(vals)
