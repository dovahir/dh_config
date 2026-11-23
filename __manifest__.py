# -*- coding: utf-8 -*-
{
    "name": "Configuración Base Odoo 19",
    "version": "19.0.1.0.0",
    "category": "Hidden/Tools",
    "summary": "Configuración centralizada y portable de ajustes sobre módulos nativos de Odoo 19.",
    "description": """
Configuración Base Odoo 19
==========================
Centraliza los ajustes iniciales y las preferencias operativas de las aplicaciones estándar de Odoo 19 en un solo paquete reutilizable.

Características principales:
- Mantiene en un solo lugar las preferencias generales del sistema y de las empresas.
- Facilita replicar la misma configuración base en nuevas instalaciones o ambientes de prueba.
- Permite incorporar ajustes adicionales de forma ordenada conforme crezca la operación.
    """,
    "author": "Aldahir",
    "maintainer": "Aldahir",
    "depends": ["base", "base_setup"],
    "data": [
        "data/ir_config_parameter.xml",
        "data/res_company_data.xml",
    ],
    "post_init_hook": "post_init_hook",
    "license": "LGPL-3",
    "installable": True,
    "application": False,
    "auto_install": False,
}
