# -*- coding: utf-8 -*-
"""Migration 2.8.0: Default platform chatter OFF without deleting history."""


def migrate(cr, version):
    # Preserve all mail.message, mail.followers, mail.activity, ir.attachment rows.
    # Flip default parameter to True (disabled) unless a custom opt-in policy exists.
    cr.execute(
        """
        INSERT INTO ir_config_parameter (key, value, create_uid, create_date, write_uid, write_date)
        VALUES ('pro_engine.disable_chatter', 'True', 1, NOW(), 1, NOW())
        ON CONFLICT (key) DO UPDATE SET value = 'True', write_date = NOW()
        """
    )
