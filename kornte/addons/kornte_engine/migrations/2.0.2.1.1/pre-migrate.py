# SPDX-License-Identifier: LicenseRef-KPL-1
"""Pre-migration for pro_engine 2.1.0 -> 2.1.1.

Removes obsolete static cross-module bridge views left over from pre-decoupled
kornte_biometrics v1.0.0 before sibling HR/Attendance views revalidate.
Idempotent and safe when kornte_biometrics is not installed.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        DELETE FROM ir_ui_view
         WHERE id IN (
             SELECT res_id FROM ir_model_data
              WHERE module = 'kornte_biometrics'
                AND model = 'ir.ui.view'
                AND (name LIKE '%bridge%' OR name LIKE '%hr_employee%' OR name LIKE '%attendance_badge%')
         )
    """)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'kornte_biometrics'
           AND model = 'ir.ui.view'
           AND (name LIKE '%bridge%' OR name LIKE '%hr_employee%' OR name LIKE '%attendance_badge%')
    """)
