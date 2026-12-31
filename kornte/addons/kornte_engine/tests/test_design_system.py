# -*- coding: utf-8 -*-
"""Browser checks for the Kornte Pro shared UI presentation layer.

These HttpCase tours are intentionally kept in Kornte Pro: shared UI behavior
must not require changes to business addons. Run them in an Kornte 19 test runtime
before treating the design system as verified.
"""
from kornte.tests import HttpCase, tagged


def _admin(test):
    admin = test.env.ref("base.user_admin")
    admin.password = "admin"
    return admin


def _partner_with_section_fixture(test):
    partner = test.env["res.partner"].create({
        "name": "Kornte UI Verification Partner",
        "company_type": "company",
        "email": "design-system@example.test",
        "phone": "+254700000001",
    })
    test.env["ir.ui.view"].create({
        "name": "kornte.pro.design.system.verification.partner.form",
        "model": "res.partner",
        "inherit_id": test.env.ref("base.view_partner_form").id,
        "priority": 99,
        "arch": """
            <data>
                <xpath expr="//sheet/group[1]" position="after">
                    <group name="kornte_ui_test_section" string="Kornte UI verification">
                        <group name="kornte_ui_nested_test_section" string="Contact details">
                            <field name="email" widget="email"/>
                            <field name="phone" widget="phone"/>
                            <field name="vat" invisible="not is_company"/>
                        </group>
                    </group>
                </xpath>
            </data>
        """,
    })
    return partner


@tagged("post_install", "-at_install")
class TestKornteDesignSystemUi(HttpCase):
    """Representative form, native list, x2many, dark-mode and smart-button checks."""

    def test_shared_form_sections_and_native_components(self):
        admin = _admin(self)
        partner = _partner_with_section_fixture(self)
        self.start_tour(
            f"/kornte/res.partner/{partner.id}",
            "kornte_design_system_form_tour",
            login="admin",
            timeout=300,
        )

    def test_native_readonly_list_presentation(self):
        _admin(self)
        self.env["res.partner"].create({"name": "Kornte UI List Row", "phone": "+254700000102"})
        self.start_tour(
            "/kornte/action-base.action_partner_form",
            "kornte_design_system_list_tour",
            login="admin",
            timeout=300,
        )

    def test_planned_activity_presentation_in_chatter(self):
        admin = _admin(self)
        partner = self.env["res.partner"].create({"name": "Kornte UI Activity Partner", "phone": "+254700000103"})
        self.env["mail.activity"].create({
            "activity_type_id": self.env.ref("mail.mail_activity_data_todo").id,
            "res_model_id": self.env["ir.model"]._get("res.partner").id,
            "res_id": partner.id,
            "user_id": admin.id,
            "summary": "Kornte UI activity presentation check",
        })
        settings = self.env["res.users.settings"]._find_or_create_for_user(admin)
        settings.obs_chatter_activities = True
        self.start_tour(
            f"/kornte/res.partner/{partner.id}",
            "kornte_design_system_activity_tour",
            login="admin",
            timeout=300,
        )

    def test_smart_buttons_and_editable_x2many_list(self):
        admin = _admin(self)
        admin.write({
            "group_ids": [(4, self.env.ref("product.group_product_variant").id)],
        })
        attribute = self.env["product.attribute"].create({"name": "Kornte UI Color"})
        value = self.env["product.attribute.value"].create({
            "name": "Kornte UI Red",
            "attribute_id": attribute.id,
        })
        product = self.env["product.template"].create({
            "name": "Kornte UI Product",
            "attribute_line_ids": [(0, 0, {
                "attribute_id": attribute.id,
                "value_ids": [(6, 0, [value.id])],
            })],
        })
        self.start_tour(
            f"/kornte/product.template/{product.id}",
            "kornte_design_system_product_relations_tour",
            login="admin",
            timeout=300,
        )

    def test_light_theme_tokens_on_complex_form(self):
        admin = _admin(self)
        self.env["res.users.settings"]._find_or_create_for_user(admin).color_scheme = "light"
        partner = _partner_with_section_fixture(self)
        self.start_tour(
            f"/kornte/res.partner/{partner.id}",
            "kornte_design_system_light_tokens_tour",
            login="admin",
            timeout=300,
        )

    def test_dark_theme_tokens_on_complex_form(self):
        admin = _admin(self)
        self.env["res.users.settings"]._find_or_create_for_user(admin).color_scheme = "dark"
        partner = _partner_with_section_fixture(self)
        self.start_tour(
            f"/kornte/res.partner/{partner.id}",
            "kornte_design_system_dark_tokens_tour",
            login="admin",
            timeout=300,
        )


@tagged("post_install", "-at_install")
class TestKornteDesignSystemResponsive(HttpCase):
    """Verify the form-section layer at a phone viewport, in addition to existing responsive tours."""

    browser_size = "390x844"

    def test_mobile_form_section_fits_native_sheet(self):
        admin = _admin(self)
        partner = _partner_with_section_fixture(self)
        self.start_tour(
            f"/kornte/res.partner/{partner.id}",
            "kornte_design_system_mobile_form_tour",
            login="admin",
            timeout=300,
        )
