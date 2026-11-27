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
- Instala automáticamente las aplicaciones e integraciones nativas requeridas para la operación: Contactos, Empleados, Flotilla (con integración contable y de empleados), Mantenimiento (con integración de inventario y empleados), Inventario, Compras, Ventas, Alquiler (con traslados de inventario, gestión comercial y tablero), Reglas Intercompañía (contabilidad, ventas, compras e inventario) y Reglas de Automatización.
- Mantiene en un solo lugar las preferencias generales del sistema y de las empresas.
- Activa el seguimiento por números de serie y lotes y el uso de ubicaciones de almacenamiento en Inventario, manteniendo desactivadas las rutas multi-paso.
- Desactiva el envío automático de confirmaciones por mensaje de texto en Inventario para la empresa principal.
- Habilita la aprobación de órdenes de compra a partir de un importe mínimo configurado y desactiva el recordatorio automático de entrega a proveedores.
- Configura Ventas con listas de precios, advertencias de venta, bloqueo de órdenes confirmadas, facturación sobre lo entregado y registro abierto de cuentas de cliente, desactivando plantillas de cotización, firma y pago en línea en la empresa principal.
- Habilita los traslados de inventario en Alquiler y deja en cero las tarifas predeterminadas por retraso (por hora y por día) y el tiempo de preparación en todas las empresas existentes y futuras.
- Incorpora estados estándar de baja para vehículos en Flotilla ("Baja por pérdida total" y "Venta / Baja definitiva") y automatiza el archivado de vehículos dados de baja y equipos de mantenimiento marcados como desechados.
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
        "account_fleet",
        "hr_fleet",
        "maintenance",
        "stock_maintenance",
        "hr_maintenance",
        "stock",
        "stock_sms",
        "purchase",
        "sale_management",
        "sale_renting",
        "sale_stock_renting",
        "sale_management_renting",
        "spreadsheet_dashboard_sale_renting",
        "account_inter_company_rules",
        "sale_purchase_inter_company_rules",
        "sale_purchase_stock_inter_company_rules",
        "base_automation",
    ],
    "data": [
        "data/ir_config_parameter.xml",
        "data/res_company_data.xml",
        "data/fleet_config_data.xml",
        "data/base_automation_data.xml",
    ],
    "post_init_hook": "post_init_hook",
    "license": "LGPL-3",
    "installable": True,
    "application": False,
    "auto_install": False,
}
