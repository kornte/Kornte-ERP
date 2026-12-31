# -*- coding: utf-8 -*-
"""Platform-wide Chatter Opt-In Policy & Tracking/Follower Suppression.

By default (``kornte_engine.disable_chatter = True``), chatter UI, field-tracking
message noise, automatic follower subscriptions, and auto-subscribe email
notifications are disabled across the entire Kornte platform unless a model is
explicitly opted in via ``kornte.chatter.policy``.

Existing ``mail.message``, ``mail.followers``, ``mail.activity``, and
``ir.attachment`` rows are NEVER deleted or altered. Explicit programmatic
``message_post()`` calls (e.g. audit logs, approvals, alerts) continue to work.
"""
from kornte import _, api, fields, models, tools
from kornte.exceptions import ValidationError


def _truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


class KornteChatterPolicy(models.Model):
    _name = "kornte.chatter.policy"
    _description = "Kornte Chatter Opt-In Policy"
    _order = "model_name asc"

    model_id = fields.Many2one(
        "ir.model",
        string="Model",
        required=True,
        ondelete="cascade",
        domain=[("transient", "=", False)],
    )
    model_name = fields.Char(
        string="Model Technical Name",
        related="model_id.model",
        store=True,
        readonly=True,
        index=True,
    )
    enabled = fields.Boolean(
        string="Show Chatter UI",
        default=False,
        help="When enabled, the chatter panel is rendered on form views for this model even when chatter is disabled globally.",
    )
    allow_tracking = fields.Boolean(
        string="Field Tracking",
        default=False,
        help="Allow automatic field-change tracking messages to be recorded in mail.message for this model.",
    )
    allow_auto_subscribe = fields.Boolean(
        string="Auto-Subscribe Followers",
        default=False,
        help="Allow automatic follower subscriptions on create/write for this model.",
    )
    allow_activities = fields.Boolean(
        string="Activities",
        default=False,
        help="Allow activity controls to appear in the chatter bar when chatter UI is enabled.",
    )
    reason = fields.Text(
        string="Justification",
        help="Business justification for opting this model into chatter, tracking, followers, or activities.",
    )
    active = fields.Boolean(default=True)

    _model_unique = models.Constraint(
        "UNIQUE(model_id)",
        "A chatter policy already exists for this model.",
    )

    @api.constrains("enabled", "allow_tracking", "allow_auto_subscribe", "allow_activities", "reason")
    def _check_reason_when_enabled(self):
        for rec in self:
            if (rec.enabled or rec.allow_tracking or rec.allow_auto_subscribe or rec.allow_activities) and not (rec.reason or "").strip():
                raise ValidationError(_("Provide a short business justification before enabling chatter options for %s.") % (rec.model_name or rec.model_id.name))

    @api.model
    @tools.ormcache()
    def _cached_config(self):
        ICP = self.env["ir.config_parameter"].sudo()
        # Default OFF across the entire platform unless explicitly switched to False.
        raw = ICP.get_param("kornte_engine.disable_chatter", "True")
        global_disabled = _truthy(raw)
        policies = self.sudo().search([("active", "=", True)])
        return {
            "disabled": global_disabled,
            "enabled_models": sorted({p.model_name for p in policies if p.enabled and p.model_name}),
            "tracking_models": sorted({p.model_name for p in policies if p.allow_tracking and p.model_name}),
            "autosub_models": sorted({p.model_name for p in policies if p.allow_auto_subscribe and p.model_name}),
            "activity_models": sorted({p.model_name for p in policies if p.allow_activities and p.model_name}),
        }

    @api.model
    def get_effective_config(self):
        cfg = self._cached_config()
        return {
            "disabled": bool(cfg["disabled"]),
            "enabled_models": list(cfg["enabled_models"]),
            "tracking_models": list(cfg["tracking_models"]),
            "autosub_models": list(cfg["autosub_models"]),
            "activity_models": list(cfg["activity_models"]),
        }

    @api.model
    def _clear_policy_cache(self):
        self.env.registry.clear_cache()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self._clear_policy_cache()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._clear_policy_cache()
        return res

    def unlink(self):
        res = super().unlink()
        self._clear_policy_cache()
        return res


class IrConfigParameterChatterCache(models.Model):
    _inherit = "ir.config_parameter"

    @api.model
    def set_param(self, key, value):
        res = super().set_param(key, value)
        if key == "kornte_engine.disable_chatter":
            self.env.registry.clear_cache()
        return res


class MailThreadChatterPolicy(models.AbstractModel):
    _inherit = "mail.thread"

    def _kornte_chatter_flag(self, bucket):
        """Return True if the specified chatter behavior is allowed for this model."""
        if self.env.context.get("mail_force_tracking"):
            return True
        if "kornte.chatter.policy" not in self.env:
            return False
        try:
            cfg = self.env["kornte.chatter.policy"].sudo()._cached_config()
        except Exception:
            # During early install/upgrade before the table exists, fall back to safe default (suppress).
            return False
        if not cfg.get("disabled"):
            return True
        return self._name in cfg.get(bucket, ())

    def _track_finalize(self):
        if not self._kornte_chatter_flag("tracking_models"):
            # Clear pending tracking context without creating noisy tracking mail.message entries.
            precommit_data = self.env.cr.precommit.data
            precommit_data.pop(f"mail.tracking.{self._name}", None)
            return
        return super()._track_finalize()

    def _message_auto_subscribe(self, updated_values, followers_existing_policy="skip"):
        if not self._kornte_chatter_flag("autosub_models"):
            return False
        return super()._message_auto_subscribe(updated_values, followers_existing_policy=followers_existing_policy)

    def _message_auto_subscribe_notify(self, partner_ids, template):
        if not self._kornte_chatter_flag("autosub_models"):
            return False
        return super()._message_auto_subscribe_notify(partner_ids, template)
