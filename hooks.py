# -*- coding: utf-8 -*-


def _apply_config_settings(env):
    """Aplica de forma idempotente ajustes de configuración en res.config.settings.

    Guía para ajustes futuros:
    - Ejecutar siempre por compañía con ``env["res.config.settings"].with_company(company)``
      para garantizar consistencia multi-compañía al crear y ejecutar el asistente
      (``settings = env["res.config.settings"].with_company(company).create(vals)``
      seguido de ``settings.execute()``).
    - Queda estrictamente prohibido activar campos ``module_*`` desde este hook;
      las dependencias de módulos deben declararse únicamente en ``__manifest__.py``.
    """
    return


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


def post_init_hook(env):
    """Gancho post-instalación de Odoo 19 para inicializar configuraciones nativas."""
    apply_native_configurations(env)
