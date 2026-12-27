# -*- coding: utf-8 -*-
{
    "name": "Configuración Base Odoo 19 (DH)",
    "version": "19.0.1.0.0",
    "category": "Hidden/Tools",
    "summary": "Perfiles persistentes en dos pasos para instalar aplicaciones nativas y aplicar ajustes base en Odoo 19.",
    "description": """
Configuración Base Odoo 19 (DH)
===============================
Permite preparar una instancia nueva o existente de Odoo 19 desde una pantalla dedicada para administradores, sin realizar cambios automáticos al instalarse.

Características principales:
- Instalación segura: al instalarse no modifica aplicaciones, parámetros ni preferencias del sistema hasta que el administrador ejecute los pasos.
- Flujo guiado en dos pasos desde perfiles persistentes: primero selecciona e instala aplicaciones nativas por bloques (o todas juntas en tandas seguras) y después aplica los ajustes operativos.
- Bloques base marcados por defecto (desmarcables): Contactos, Empleados, Inventario, Compras, Ventas, Flotilla, Mantenimiento, Alquiler e Intercompañía.
- Bloques y ajustes opcionales (desmarcados por defecto): Localización fiscal de México, entrada en cuadrícula para Compras y Ventas, Contabilidad analítica y límite máximo de variantes.
- Ajustes editables por dominio con control independiente: variantes de producto, unidades de medida, seguimiento por lotes/series, ubicaciones, aprobación de compras, políticas y advertencias de ventas, registro de clientes, traslados y tarifas predeterminadas de alquiler en cero.
- Selección flexible de compañías destino: aplica configuraciones por empresa únicamente a las compañías elegidas (por defecto la compañía principal) y permite re-ejecutar el proceso de forma segura.
- Auditoría preventiva: detecta y advierte en pantalla y bitácora sobre funciones descartadas que estén instaladas (sin desinstalarlas automáticamente) y conserva el historial de ejecuciones.
- Desinstalación limpia: una vez concluida la configuración inicial, el módulo puede desinstalarse sin perder las aplicaciones ni los ajustes aplicados.
    """,
    "author": "Aldahir",
    "maintainer": "Aldahir",
    "depends": [
        "base",
        "base_setup",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/dh_config_profile_views.xml",
        "views/dh_config_menus.xml",
    ],
    "license": "LGPL-3",
    "installable": True,
    "application": False,
    "auto_install": False,
}
