# -*- coding: utf-8 -*-
import logging

_logger = logging.getLogger(__name__)


def _get_main_company(env):
    """Retorna la compañía principal de la instancia o la compañía activa del entorno."""
    return env.ref("base.main_company", raise_if_not_found=False) or env.company


def _log_company_scoped_settings_notice(env, main_company, company_settings):
    """Registra en el log los ajustes por compañía aplicados únicamente a la principal.

    Permite recordar al administrador evaluar o replicar la misma configuración
    cuando existan o se creen compañías adicionales.
    """
    other_companies = env["res.company"].sudo().search([("id", "!=", main_company.id)])
    applied_summary = ", ".join(f"{key}={value!r}" for key, value in company_settings.items())
    if other_companies:
        company_names = ", ".join(other_companies.mapped("name"))
        _logger.warning(
            "odoo_config: ajustes por compañía aplicados únicamente a la compañía principal "
            "'%s' (%s). Existen otras compañías (%s); revise y aplique manualmente esta "
            "configuración en ellas si deben compartir el mismo comportamiento.",
            main_company.name,
            applied_summary,
            company_names,
        )
    else:
        _logger.info(
            "odoo_config: ajustes por compañía aplicados únicamente a la compañía principal "
            "'%s' (%s). Si existen o se agregan otras compañías, evalúe aplicar también "
            "esta configuración en ellas.",
            main_company.name,
            applied_summary,
        )


def _log_omitted_module_uninstalls(env):
    """Registra avisos cuando un ajuste omitido implicaría desinstalar un módulo nativo."""
    barcode_module = env["ir.module.module"].sudo().search([
        ("name", "=", "stock_barcode"),
        ("state", "in", ("installed", "to install", "to upgrade")),
    ], limit=1)
    if barcode_module:
        _logger.warning(
            "odoo_config: se omitió desmarcar 'Lector de códigos de barras' "
            "(module_stock_barcode) porque en Odoo desactivar esa casilla implica "
            "desinstalar el módulo '%s' (estado actual: %s). Si realmente desea "
            "deshabilitarlo, desinstale el módulo manualmente.",
            barcode_module.name,
            barcode_module.state,
        )


def _apply_config_settings(env):
    """Aplica de forma idempotente ajustes de configuración en res.config.settings."""
    main_company = _get_main_company(env)

    # Ajustes globales (grupos/permisos y valores predeterminados compartidos en la instancia)
    global_settings = {
        # Inventario
        "group_stock_production_lot": True,
        "group_stock_multi_locations": True,
        # Compras
        "group_send_reminder": False,
        # Ventas
        "group_product_pricelist": True,
        "group_sale_order_template": False,
        "group_warning_sale": True,
        "group_auto_done_setting": True,
        "default_invoice_policy": "delivery",
    }

    # Ajustes dependientes de compañía (aplicados inicialmente a la compañía principal)
    company_settings = {
        # Inventario
        "stock_text_confirmation": False,
        # Compras
        "po_order_approval": True,
        "po_double_validation_amount": 1.0,
        # Ventas
        "portal_confirmation_sign": False,
        "portal_confirmation_pay": False,
    }

    settings_vals = {
        "company_id": main_company.id,
        **global_settings,
        **company_settings,
    }
    settings = env["res.config.settings"].sudo().with_company(main_company).create(settings_vals)
    settings.set_values()

    _log_company_scoped_settings_notice(env, main_company, company_settings)


def _apply_ir_defaults(env):
    """Aplica valores predeterminados idempotentes mediante ir.default.

    Guía para ajustes futuros:
    - Registrar valores por defecto utilizando
      ``env["ir.default"].set(model_name, field_name, value, company_id=...)``
      para evitar sobrescrituras ambiguas y mantener trazabilidad por compañía.
    """
    return


def apply_native_configurations(env):
    """Orquesta la aplicación ordenada e idempotente de configuraciones nativas."""
    _apply_config_settings(env)
    _apply_ir_defaults(env)
    _log_omitted_module_uninstalls(env)


def post_init_hook(env):
    """Gancho post-instalación de Odoo 19 para inicializar configuraciones nativas."""
    apply_native_configurations(env)
