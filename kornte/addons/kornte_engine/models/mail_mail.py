# -*- coding: utf-8 -*-
from kornte import models


class MailMail(models.Model):
    _inherit = "mail.mail"

    def _prepare_outgoing_body(self):
        body_html = super()._prepare_outgoing_body()
        return self.env["mail.render.mixin"].kornte_remove_kornte_links(
            body_html or "", to_keep=self.body
        )
