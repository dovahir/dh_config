# -*- coding: utf-8 -*-
from unittest.mock import patch

from psycopg2.errors import CheckViolation

from odoo import tools
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, common, tagged
from odoo.tools import mute_logger

from ..models.dh_config_profile import (
    AUTH_SIGNUP_PARAM,
    DISCARDED_MODULES,
    DYNAMIC_VARIANT_LIMIT_PARAM,
    MODULE_BLOCKS,
)


@tagged("post_install", "-at_install", "dh_config")
class TestDhConfigProfile(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.main_company = cls.env.ref("base.main_company", raise_if_not_found=False) or cls.env.company
        cls.company_b = cls.env["res.company"].create({
            "name": "DH Config Test Company B",
            "currency_id": cls.main_company.currency_id.id,
        })
        cls.basic_user = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Usuario Estándar DH Config",
            "login": "dh_config_basic_user",
            "email": "dh_config_basic_user@example.com",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id])],
            "company_id": cls.main_company.id,
            "company_ids": [(6, 0, [cls.main_company.id])],
        })
        cls.admin_user = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Administrador DH Config",
            "login": "dh_config_admin_user",
            "email": "dh_config_admin_user@example.com",
            "group_ids": [(6, 0, [cls.env.ref("base.group_system").id])],
            "company_id": cls.main_company.id,
            "company_ids": [(6, 0, [cls.main_company.id, cls.company_b.id])],
        })

    def test_defaults_and_zero_side_effects_contract(self):
        """Un perfil nuevo refleja los defaults base marcados, opcionales apagados y compañía principal."""
        manifest = self.env["ir.module.module"].sudo().search([("name", "=", "dh_config")], limit=1)
        self.assertTrue(manifest)
        dep_names = set(manifest.dependencies_id.mapped("name"))
        self.assertEqual(dep_names, {"base", "base_setup"})

        profile = self.env["dh.config.profile"].create({})
        self.assertEqual(profile.state, "draft")
        self.assertEqual(profile.target_company_ids, self.main_company)

        # Bloques base en True, opcionales en False
        for block in MODULE_BLOCKS.values():
            expected = not block["optional"]
            self.assertEqual(profile[block["field"]], expected, msg=f"Default incorrecto en {block['field']}")

        # Nuevos obligatorios (NEW-01, NEW-02) y descartado de consignación (NEW-07)
        self.assertTrue(profile.apply_product_config)
        self.assertTrue(profile.group_product_variant)
        self.assertTrue(profile.group_uom)
        self.assertTrue(profile.apply_stock_config)
        self.assertFalse(profile.group_stock_tracking_owner)
        self.assertFalse(profile.group_stock_adv_location)

        # Opcionales en False por defecto
        self.assertFalse(profile.apply_dynamic_variant_limit)
        self.assertEqual(profile.dynamic_variant_limit, 3000)
        self.assertFalse(profile.apply_analytic_config)
        self.assertTrue(profile.group_analytic_accounting)

        # Editables con sus valores por defecto
        self.assertEqual(profile.po_double_validation_amount, 1.0)
        self.assertEqual(profile.auth_signup_invitation_scope, "b2c")
        self.assertEqual(profile.default_invoice_policy, "delivery")
        self.assertTrue(profile.apply_rental_defaults_global)
        self.assertEqual(profile.rental_extra_hourly, 0.0)
        self.assertEqual(profile.rental_extra_daily, 0.0)
        self.assertEqual(profile.rental_preparation_time, 0.0)

    def test_onchange_step1_disables_step2_sections(self):
        """Desmarcar bloques en Paso 1 apaga sus secciones en Paso 2 vía Form onchange."""
        with Form(self.env["dh.config.profile"]) as form:
            self.assertTrue(form.apply_product_config)
            self.assertTrue(form.apply_stock_config)
            self.assertTrue(form.apply_purchase_config)
            self.assertTrue(form.apply_sale_config)
            self.assertTrue(form.apply_rental_config)

            form.install_block_stock = False
            self.assertFalse(form.apply_stock_config)
            self.assertTrue(form.apply_product_config)

            form.install_block_purchase = False
            self.assertFalse(form.apply_purchase_config)
            self.assertTrue(form.apply_product_config)

            form.install_block_sale = False
            self.assertFalse(form.apply_sale_config)
            self.assertFalse(form.apply_product_config)

            form.install_block_renting = False
            self.assertFalse(form.apply_rental_config)

            profile = form.save()

        self.assertFalse(profile.apply_stock_config)
        self.assertFalse(profile.apply_purchase_config)
        self.assertFalse(profile.apply_sale_config)
        self.assertFalse(profile.apply_product_config)
        self.assertFalse(profile.apply_rental_config)

    def test_apply_step2_mirror_boolean_and_editable_values(self):
        """El Paso 2 aplica valores editables y espejo booleano en parámetros, grupos, compañía e ir.default."""
        # Preparar valores distintos antes de aplicar
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param(AUTH_SIGNUP_PARAM, "b2b")
        icp.set_param(DYNAMIC_VARIANT_LIMIT_PARAM, "1000")

        profile = self.env["dh.config.profile"].create({
            "name": "Perfil Custom Valores",
            "target_company_ids": [(6, 0, [self.main_company.id])],
            "apply_product_config": True,
            "group_product_variant": True,
            "group_uom": True,
            "apply_dynamic_variant_limit": True,
            "dynamic_variant_limit": 2500,
            "apply_stock_config": True,
            "group_stock_production_lot": True,
            "group_stock_multi_locations": True,
            "group_stock_adv_location": False,
            "group_stock_tracking_owner": False,
            "stock_text_confirmation": False,
            "apply_purchase_config": True,
            "group_send_reminder": False,
            "po_order_approval": True,
            "po_double_validation_amount": 500.0,
            "apply_sale_config": True,
            "auth_signup_invitation_scope": "b2c",
            "group_product_pricelist": True,
            "group_sale_order_template": False,
            "group_warning_sale": True,
            "group_auto_done_setting": True,
            "default_invoice_policy": "order",
            "portal_confirmation_sign": False,
            "portal_confirmation_pay": False,
            "apply_rental_config": True,
            "group_rental_stock_picking": True,
            "apply_rental_defaults_global": True,
            "rental_extra_hourly": 12.5,
            "rental_extra_daily": 99.0,
            "rental_preparation_time": 2.0,
            "apply_analytic_config": False,
        })

        result = profile.apply_selected_configurations()
        self.assertEqual(profile.state, "configured")
        self.assertTrue(profile.last_config_date)
        self.assertEqual(profile.last_config_user_id, self.env.user)
        self.assertIn("Paso 2: Configuraciones aplicadas", profile.execution_log)

        self.assertEqual(icp.get_param(AUTH_SIGNUP_PARAM), "b2c")
        self.assertEqual(icp.get_param(DYNAMIC_VARIANT_LIMIT_PARAM), "2500")

        base_user = self.env.ref("base.group_user")
        if "group_product_variant" in result["global_settings"]:
            self.assertIn(self.env.ref("product.group_product_variant"), base_user.implied_ids)
        if "group_uom" in result["global_settings"]:
            self.assertIn(self.env.ref("uom.group_uom"), base_user.implied_ids)
        if "group_stock_tracking_owner" in result["global_settings"]:
            self.assertNotIn(self.env.ref("stock.group_tracking_owner"), base_user.implied_ids)

        if "po_order_approval" in result["company_settings"]:
            self.assertEqual(self.main_company.po_double_validation, "two_step")
            self.assertEqual(self.main_company.po_double_validation_amount, 500.0)
        if "default_invoice_policy" in result["global_settings"]:
            self.assertEqual(
                self.env["ir.default"].sudo()._get("product.template", "invoice_policy"),
                "order",
            )
        if "product.template.extra_hourly" in " ".join(result["rental_defaults"]):
            ir_default = self.env["ir.default"].sudo()
            self.assertEqual(ir_default._get("product.template", "extra_hourly", company_id=False), 12.5)
            self.assertEqual(ir_default._get("product.template", "extra_hourly", company_id=self.main_company.id), 12.5)
            self.assertEqual(ir_default._get("product.template", "extra_daily", company_id=self.main_company.id), 99.0)
            self.assertEqual(ir_default._get("product.template", "preparation_time", company_id=self.main_company.id), 2.0)

    def test_disabled_sections_do_not_overwrite_existing_settings(self):
        """Las secciones con apply_* = False no deben alterar los ajustes ya vigentes."""
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param(DYNAMIC_VARIANT_LIMIT_PARAM, "1234")

        base_user = self.env.ref("base.group_user")
        analytic_group = self.env.ref("analytic.group_analytic_accounting", raise_if_not_found=False)
        if analytic_group:
            base_user.sudo()._apply_group(analytic_group)

        profile = self.env["dh.config.profile"].create({
            "name": "Solo sin tocar secciones apagadas",
            "apply_product_config": False,
            "apply_dynamic_variant_limit": False,
            "dynamic_variant_limit": 9999,
            "apply_stock_config": False,
            "apply_purchase_config": False,
            "apply_sale_config": False,
            "apply_rental_config": False,
            "apply_analytic_config": False,
            "group_analytic_accounting": False,
        })
        profile.apply_selected_configurations()

        self.assertEqual(icp.get_param(DYNAMIC_VARIANT_LIMIT_PARAM), "1234")
        if analytic_group:
            self.assertIn(analytic_group, base_user.implied_ids)

    def test_multi_company_isolation_and_idempotency(self):
        """Los ajustes por compañía se aplican solo a target_company_ids y son idempotentes."""
        if "po_double_validation" in self.company_b._fields:
            self.company_b.write({
                "po_double_validation": "one_step",
                "po_double_validation_amount": 9999.0,
            })
            self.main_company.write({
                "po_double_validation": "one_step",
                "po_double_validation_amount": 100.0,
            })
        if "portal_confirmation_sign" in self.company_b._fields:
            self.company_b.write({"portal_confirmation_sign": True})
            self.main_company.write({"portal_confirmation_sign": True})

        ir_default = self.env["ir.default"].sudo()
        if "extra_hourly" in self.env["product.template"]._fields:
            ir_default.set("product.template", "extra_hourly", 77.0, company_id=self.company_b.id)
            ir_default.set("product.template", "extra_hourly", 55.0, company_id=self.main_company.id)

        profile = self.env["dh.config.profile"].create({
            "name": "Multi-compañía Aislado",
            "target_company_ids": [(6, 0, [self.main_company.id])],
            "apply_product_config": False,
            "apply_dynamic_variant_limit": False,
            "apply_stock_config": False,
            "apply_purchase_config": True,
            "po_order_approval": True,
            "po_double_validation_amount": 15.0,
            "apply_sale_config": True,
            "portal_confirmation_sign": False,
            "apply_rental_config": True,
            "apply_rental_defaults_global": False,
            "rental_extra_hourly": 0.0,
            "apply_analytic_config": False,
        })

        # Primera ejecución: solo main_company
        profile.apply_selected_configurations()
        if "po_double_validation" in self.company_b._fields:
            self.assertEqual(self.main_company.po_double_validation, "two_step")
            self.assertEqual(self.main_company.po_double_validation_amount, 15.0)
            self.assertEqual(self.company_b.po_double_validation, "one_step")
            self.assertEqual(self.company_b.po_double_validation_amount, 9999.0)
        if "portal_confirmation_sign" in self.company_b._fields:
            self.assertFalse(self.main_company.portal_confirmation_sign)
            self.assertTrue(self.company_b.portal_confirmation_sign)
        if "extra_hourly" in self.env["product.template"]._fields:
            self.assertEqual(ir_default._get("product.template", "extra_hourly", company_id=self.main_company.id), 0.0)
            self.assertEqual(ir_default._get("product.template", "extra_hourly", company_id=self.company_b.id), 77.0)

        # Segunda ejecución (re-ejecución idempotente sumando company_b)
        profile.write({"target_company_ids": [(6, 0, [self.main_company.id, self.company_b.id])]})
        profile.apply_selected_configurations()
        if "po_double_validation" in self.company_b._fields:
            self.assertEqual(self.company_b.po_double_validation, "two_step")
            self.assertEqual(self.company_b.po_double_validation_amount, 15.0)
        if "portal_confirmation_sign" in self.company_b._fields:
            self.assertFalse(self.company_b.portal_confirmation_sign)
        if "extra_hourly" in self.env["product.template"]._fields:
            self.assertEqual(ir_default._get("product.template", "extra_hourly", company_id=self.company_b.id), 0.0)

        self.assertEqual(profile.execution_log.count("Paso 2: Configuraciones aplicadas"), 2)

    def test_defensive_skip_missing_module_and_ir_logging(self):
        """Omite ajustes de módulos/campos ausentes sin abortar y persiste warnings en ir.logging."""
        profile = self.env["dh.config.profile"].create({
            "name": "Omisión Defensiva",
            "apply_product_config": False,
            "apply_stock_config": False,
            "apply_purchase_config": False,
            "apply_sale_config": True,
            "apply_rental_config": False,
            "apply_dynamic_variant_limit": True,
            "apply_analytic_config": False,
        })

        with patch.object(type(profile), "_get_module_states_map", return_value={}):
            with patch.object(tools.config, "get", return_value=False):
                result = profile.apply_selected_configurations()

        self.assertIn(AUTH_SIGNUP_PARAM, result["skipped_fields"])
        self.assertIn(DYNAMIC_VARIANT_LIMIT_PARAM, result["skipped_fields"])
        self.assertIn("se omitió", profile.execution_log)

        log_rec = self.env["ir.logging"].sudo().search([
            ("name", "=", "odoo.addons.dh_config.models.dh_config_profile"),
            ("message", "ilike", AUTH_SIGNUP_PARAM),
        ], limit=1)
        self.assertTrue(log_rec, "El handler debería haber persistido el aviso en ir.logging.")

    def test_discarded_modules_excluded_and_warning(self):
        """Los módulos descartados jamás aparecen en MODULE_BLOCKS y se advierten si están instalados."""
        managed = {mod for block in MODULE_BLOCKS.values() for mod in block["modules"]}
        for discarded in DISCARDED_MODULES:
            self.assertNotIn(discarded, managed)

        profile = self.env["dh.config.profile"].create({})
        barcode_mod = self.env["ir.module.module"].sudo().search([("name", "=", "stock_barcode")], limit=1)
        if barcode_mod and barcode_mod.state == "installed":
            self.assertTrue(profile.discarded_installed_warning)
            self.assertIn("stock_barcode", profile.discarded_installed_warning)

        # Validar respuesta de refresco y ausencia de clases Bootstrap 4 / Dark Mode prohibidas en HTML
        action = profile.action_refresh_module_status()
        self.assertEqual(action["type"], "ir.actions.client")
        self.assertEqual(action["tag"], "display_notification")
        html = str(profile.module_status_html or "")
        for forbidden in ("bg-white", "bg-light", "text-bg-light", "text-dark", "text-black", "ml-", "mr-"):
            self.assertNotIn(forbidden, html)

    def test_step1_invalid_block_and_noop_already_installed(self):
        """Bloque inválido lanza UserError y un bloque ya instalado no dispara reinstalación."""
        profile = self.env["dh.config.profile"].create({})
        with self.assertRaises(UserError):
            profile.with_context(dh_config_block="bloque_inexistente").action_install_block()

        with patch.object(type(self.env["ir.module.module"]), "button_immediate_install") as mock_install:
            action = profile.with_context(dh_config_block="contacts_hr").action_install_block()
            contacts_state = self.env["ir.module.module"].sudo().search([("name", "=", "contacts")], limit=1).state
            hr_state = self.env["ir.module.module"].sudo().search([("name", "=", "hr")], limit=1).state
            if contacts_state == "installed" and hr_state == "installed":
                mock_install.assert_not_called()
                self.assertEqual(action["tag"], "display_notification")

    def test_access_control_admin_only(self):
        """Solo base.group_system puede acceder a dh.config.profile."""
        profile = self.env["dh.config.profile"].with_user(self.admin_user).create({"name": "Perfil Admin"})
        self.assertTrue(profile.exists())

        with self.assertRaises(AccessError):
            self.env["dh.config.profile"].with_user(self.basic_user).create({"name": "No permitido"})

        with self.assertRaises(AccessError):
            profile.with_user(self.basic_user).read(["name"])

        with self.assertRaises(AccessError):
            profile.with_user(self.basic_user).apply_selected_configurations()

    def test_numeric_validation_constraints(self):
        """Valores negativos o límite de variantes < 1 deben rechazarse por las constraints SQL."""
        with mute_logger("odoo.sql_db"):
            with self.assertRaises(CheckViolation), self.env.cr.savepoint():
                self.env["dh.config.profile"].create({"dynamic_variant_limit": 0})
            with self.assertRaises(CheckViolation), self.env.cr.savepoint():
                self.env["dh.config.profile"].create({"po_double_validation_amount": -1.0})
            with self.assertRaises(CheckViolation), self.env.cr.savepoint():
                self.env["dh.config.profile"].create({"rental_extra_hourly": -0.5})
            with self.assertRaises(CheckViolation), self.env.cr.savepoint():
                self.env["dh.config.profile"].create({"rental_extra_daily": -1.0})
            with self.assertRaises(CheckViolation), self.env.cr.savepoint():
                self.env["dh.config.profile"].create({"rental_preparation_time": -0.1})
