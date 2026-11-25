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
- Instala automáticamente las aplicaciones base requeridas para la operación: Contactos, Empleados, Flotilla, Inventario, Compras, Ventas y Alquiler.
- Mantiene en un solo lugar las preferencias generales del sistema y de las empresas.
- Activa el seguimiento por números de serie y lotes, así como el uso de ubicaciones de almacenamiento en Inventario.
- Desactiva el envío automático de confirmaciones por mensaje de texto en Inventario para la empresa principal.
- Habilita la aprobación de órdenes de compra a partir de un importe mínimo configurado y desactiva el recordatorio automático de entrega a proveedores.
- Configura Ventas con listas de precios, advertencias de venta, bloqueo de órdenes confirmadas, facturación sobre lo entregado y registro abierto de cuentas de cliente, desactivando plantillas de cotización, firma y pago en línea en la empresa principal.
- Conserva en el registro interno del sistema los avisos relevantes generados durante la configuración inicial.
- Facilita replicar la misma configuración base en nuevas instalaciones o ambientes de prueba.
    """,
    "author": "Aldahir",
    "maintainer": "Aldahir",
    "depends": [
        "base",
        "base_setup",
        "contacts",
        "hr",
        "fleet",
        "stock",
        "stock_sms",
        "purchase",
        "sale_management",
        "sale_renting",
    ],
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
