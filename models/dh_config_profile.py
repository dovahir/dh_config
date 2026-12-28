# -*- coding: utf-8 -*-
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models, tools
from odoo.exceptions import AccessError, UserError, ValidationError

from .dh_config_logging import _DhConfigIrLoggingHandler

_logger = logging.getLogger(__name__)
# Logger padre del módulo para capturar también eventos emitidos desde modelos hermanos
# (p. ej. dh_config_snapshot) preservando el record.name original en ir.logging.
_MODULE_LOGGER = logging.getLogger(__name__.rsplit(".models.", 1)[0])

# Bloques funcionales de módulos nativos para el Paso 1.
# Cada tupla define: clave -> metadata del bloque y módulos técnicos.
MODULE_BLOCKS = {
    "contacts_hr": {
        "label": "Contactos y Empleados",
        "field": "install_block_contacts_hr",
        "optional": False,
        "modules": ("contacts", "hr"),
        "note": "",
    },
    "stock": {
        "label": "Inventario",
        "field": "install_block_stock",
        "optional": False,
        "modules": ("stock",),
        "note": "Odoo auto-instala stock_sms cuando sms está disponible.",
    },
    "purchase": {
        "label": "Compras",
        "field": "install_block_purchase",
        "optional": False,
        "modules": ("purchase",),
        "note": "",
    },
    "sale": {
        "label": "Ventas",
        "field": "install_block_sale",
        "optional": False,
        "modules": ("sale_management",),
        "note": "",
    },
    "fleet": {
        "label": "Flotilla e integraciones",
        "field": "install_block_fleet",
        "optional": False,
        "modules": ("fleet", "account_fleet", "hr_fleet"),
        "note": "",
    },
    "maintenance": {
        "label": "Mantenimiento e integraciones",
        "field": "install_block_maintenance",
        "optional": False,
        "modules": ("maintenance", "stock_maintenance", "hr_maintenance"),
        "note": "",
    },
    "renting": {
        "label": "Alquiler e integraciones (Enterprise)",
        "field": "install_block_renting",
        "optional": False,
        "modules": (
            "sale_renting",
            "sale_stock_renting",
            "sale_management_renting",
            "spreadsheet_dashboard_sale_renting",
        ),
        "note": "Requiere addons Enterprise (OEEL-1).",
    },
    "intercompany": {
        "label": "Reglas Intercompañía (Enterprise)",
        "field": "install_block_intercompany",
        "optional": False,
        "modules": (
            "account_inter_company_rules",
            "sale_purchase_inter_company_rules",
            "sale_purchase_stock_inter_company_rules",
        ),
        "note": "Requiere addons Enterprise (OEEL-1).",
    },
    "l10n_mx": {
        "label": "Localización fiscal México (Enterprise)",
        "field": "install_block_l10n_mx",
        "optional": True,
        "modules": ("l10n_mx", "l10n_mx_edi"),
        "note": "Incluye account_accountant, product_unspsc, 105 bancos MX y 3 UoMs SAT.",
    },
    "purchase_matrix": {
        "label": "Entrada en cuadrícula de Compras",
        "field": "install_block_purchase_matrix",
        "optional": True,
        "modules": ("purchase_product_matrix",),
        "note": "Permite crear variantes dinámicas desde órdenes de compra.",
    },
    "sale_matrix": {
        "label": "Entrada en cuadrícula de Ventas",
        "field": "install_block_sale_matrix",
        "optional": True,
        "modules": ("sale_product_matrix",),
        "note": "Permite crear variantes dinámicas desde cotizaciones/órdenes de venta.",
    },
}

# Módulos explícitamente descartados (excluidos de Paso 1 y auditados sin desinstalar).
DISCARDED_MODULES = (
    "stock_barcode",
    "stock_picking_batch",
    "product_expiry",
)

# Constantes de configuración predeterminada (evita números mágicos).
DEFAULT_DYNAMIC_VARIANT_LIMIT = 3000
DEFAULT_PO_DOUBLE_VALIDATION_AMOUNT = 1.0
DEFAULT_RENTAL_FINE = 0.0
DEFAULT_AUTH_SIGNUP_SCOPE = "b2c"
DEFAULT_INVOICE_POLICY = "delivery"

AUTH_SIGNUP_PARAM = "auth_signup.invitation_scope"
DYNAMIC_VARIANT_LIMIT_PARAM = "product.dynamic_variant_limit"
SALE_AUTO_INVOICE_PARAM = "sale.automatic_invoice"

SNAPSHOT_PAYLOAD_VERSION = 1

PARAM_OWNER_MODULES = {
    AUTH_SIGNUP_PARAM: "auth_signup",
    DYNAMIC_VARIANT_LIMIT_PARAM: "product",
    SALE_AUTO_INVOICE_PARAM: "sale",
}

# Definición declarativa SSOT de las secciones del Paso 2.
STEP2_SECTIONS = (
    {
        "switch_field": "apply_product_config",
        "label": "Productos",
        "global_fields": (
            "group_product_variant",
            "group_uom",
        ),
        "company_fields": (),
    },
    {
        "switch_field": "apply_stock_config",
        "label": "Inventario",
        "global_fields": (
            "group_stock_production_lot",
            "group_stock_multi_locations",
            "group_stock_adv_location",
            "group_stock_tracking_owner",
        ),
        "company_fields": (
            "stock_text_confirmation",
        ),
    },
    {
        "switch_field": "apply_purchase_config",
        "label": "Compras",
        "global_fields": (
            "group_send_reminder",
        ),
        "company_fields": (
            "po_order_approval",
            "po_double_validation_amount",
        ),
    },
    {
        "switch_field": "apply_sale_config",
        "label": "Ventas y Portal",
        "global_fields": (
            "group_product_pricelist",
            "group_sale_order_template",
            "group_warning_sale",
            "group_auto_done_setting",
            "default_invoice_policy",
        ),
        "company_fields": (
            "portal_confirmation_sign",
            "portal_confirmation_pay",
        ),
    },
    {
        "switch_field": "apply_rental_config",
        "label": "Alquiler",
        "global_fields": (
            "group_rental_stock_picking",
        ),
        "company_fields": (),
    },
    {
        "switch_field": "apply_analytic_config",
        "label": "Contabilidad analítica",
        "global_fields": (
            "group_analytic_accounting",
        ),
        "company_fields": (),
    },
)

# Campos de valores predeterminados (ir.default) en product.template para Alquiler.
RENTAL_PRODUCT_DEFAULT_MAP = (
    ("extra_hourly", "rental_extra_hourly"),
    ("extra_daily", "rental_extra_daily"),
    ("preparation_time", "rental_preparation_time"),
)

MODULE_STATE_LABELS = {
    "installed": ("Instalado", "badge text-bg-success"),
    "to install": ("Por instalar", "badge text-bg-info"),
    "to upgrade": ("Por actualizar", "badge text-bg-info"),
    "to remove": ("Por desinstalar", "badge text-bg-warning"),
    "uninstalled": ("Pendiente", "badge text-bg-warning"),
    "uninstallable": ("No instalable", "badge text-bg-danger"),
}

ALL_MANAGED_MODULE_NAMES = tuple(
    dict.fromkeys(
        mod_name
        for block in MODULE_BLOCKS.values()
        for mod_name in block["modules"]
    )
)


class DhConfigProfile(models.Model):
    _name = "dh.config.profile"
    _description = "Perfil de Configuración Base Odoo 19"
    _order = "id desc"

    _dynamic_variant_limit_positive = models.Constraint(
        "CHECK(dynamic_variant_limit >= 1)",
        "El límite de generación de variantes debe ser mayor o igual a 1.",
    )
    _po_double_validation_amount_non_negative = models.Constraint(
        "CHECK(po_double_validation_amount >= 0)",
        "El importe mínimo de aprobación de compra no puede ser negativo.",
    )
    _rental_extra_hourly_non_negative = models.Constraint(
        "CHECK(rental_extra_hourly >= 0)",
        "La tarifa predeterminada por hora de retraso no puede ser negativa.",
    )
    _rental_extra_daily_non_negative = models.Constraint(
        "CHECK(rental_extra_daily >= 0)",
        "La tarifa predeterminada por día de retraso no puede ser negativa.",
    )
    _rental_preparation_time_non_negative = models.Constraint(
        "CHECK(rental_preparation_time >= 0)",
        "El tiempo de preparación predeterminado no puede ser negativo.",
    )

    @api.model
    def _default_target_company_ids(self):
        main_company = self.env.ref("base.main_company", raise_if_not_found=False) or self.env.company
        return [fields.Command.set(main_company.ids)]

    # -------------------------------------------------------------------------
    # Identidad, estado, compañías destino y trazabilidad
    # -------------------------------------------------------------------------
    name = fields.Char(
        string="Nombre del perfil",
        required=True,
        default="Configuración Base Odoo 19",
    )
    state = fields.Selection(
        selection=[
            ("draft", "Borrador"),
            ("apps_installed", "Apps instaladas"),
            ("configured", "Configurado"),
        ],
        string="Estado",
        default="draft",
        required=True,
        readonly=True,
    )
    target_company_ids = fields.Many2many(
        comodel_name="res.company",
        relation="dh_config_profile_company_rel",
        column1="profile_id",
        column2="company_id",
        string="Compañías destino",
        default=_default_target_company_ids,
        help="Compañías a las que se aplicarán los ajustes dependientes de empresa en el Paso 2. "
             "Por defecto incluye únicamente la compañía principal.",
    )
    last_install_date = fields.Datetime(string="Última instalación (Paso 1)", readonly=True)
    last_install_user_id = fields.Many2one(
        comodel_name="res.users",
        string="Ejecutó Paso 1",
        readonly=True,
        ondelete="set null",
    )
    last_config_date = fields.Datetime(string="Última configuración (Paso 2)", readonly=True)
    last_config_user_id = fields.Many2one(
        comodel_name="res.users",
        string="Ejecutó Paso 2",
        readonly=True,
        ondelete="set null",
    )
    execution_log = fields.Text(
        string="Bitácora de ejecución",
        readonly=True,
        help="Historial acumulado de cada ejecución de Paso 1 y Paso 2 en este perfil.",
    )
    auto_backup_before_apply = fields.Boolean(
        string="Respaldar ajustes antes de aplicar Paso 2",
        default=True,
        help="Si está activo, guarda un respaldo de los valores actuales antes de escribir "
             "ajustes, parámetros o valores predeterminados en el Paso 2.",
    )
    snapshot_ids = fields.One2many(
        comodel_name="dh.config.snapshot",
        inverse_name="profile_id",
        string="Respaldos",
    )
    snapshot_count = fields.Integer(
        string="Cantidad de respaldos",
        compute="_compute_snapshot_count",
    )

    # -------------------------------------------------------------------------
    # Paso 1 — Bloques de aplicaciones nativas
    # -------------------------------------------------------------------------
    install_block_contacts_hr = fields.Boolean(
        string="Contactos y Empleados",
        default=True,
        help="Instala contacts y hr.",
    )
    install_block_stock = fields.Boolean(
        string="Inventario",
        default=True,
        help="Instala stock (Odoo auto-instala stock_sms si sms está disponible).",
    )
    install_block_purchase = fields.Boolean(
        string="Compras",
        default=True,
        help="Instala purchase.",
    )
    install_block_sale = fields.Boolean(
        string="Ventas",
        default=True,
        help="Instala sale_management.",
    )
    install_block_fleet = fields.Boolean(
        string="Flotilla e integraciones",
        default=True,
        help="Instala fleet, account_fleet y hr_fleet.",
    )
    install_block_maintenance = fields.Boolean(
        string="Mantenimiento e integraciones",
        default=True,
        help="Instala maintenance, stock_maintenance y hr_maintenance.",
    )
    install_block_renting = fields.Boolean(
        string="Alquiler e integraciones (Enterprise)",
        default=True,
        help="Instala sale_renting, sale_stock_renting, sale_management_renting "
             "y spreadsheet_dashboard_sale_renting.",
    )
    install_block_intercompany = fields.Boolean(
        string="Reglas Intercompañía (Enterprise)",
        default=True,
        help="Instala account_inter_company_rules, sale_purchase_inter_company_rules "
             "y sale_purchase_stock_inter_company_rules.",
    )
    install_block_l10n_mx = fields.Boolean(
        string="Localización fiscal México (Enterprise)",
        default=False,
        help="Opcional: instala l10n_mx y l10n_mx_edi (arrastra account_accountant, "
             "product_unspsc, 105 bancos MX y 3 UoMs SAT).",
    )
    install_block_purchase_matrix = fields.Boolean(
        string="Cuadrícula de variantes en Compras",
        default=False,
        help="Opcional: instala purchase_product_matrix para crear combinaciones dinámicas desde OC.",
    )
    install_block_sale_matrix = fields.Boolean(
        string="Cuadrícula de variantes en Ventas",
        default=False,
        help="Opcional: instala sale_product_matrix para crear combinaciones dinámicas desde cotizaciones/OV.",
    )

    # Indicadores en vivo (Paso 1 y descartados)
    pending_modules_count = fields.Integer(
        string="Módulos pendientes",
        compute="_compute_module_status",
    )
    missing_modules_count = fields.Integer(
        string="Módulos no disponibles",
        compute="_compute_module_status",
    )
    module_status_html = fields.Html(
        string="Estado en vivo de módulos",
        compute="_compute_module_status",
        sanitize=False,
    )
    discarded_installed_warning = fields.Text(
        string="Advertencia de módulos descartados instalados",
        compute="_compute_discarded_modules_warning",
    )

    # -------------------------------------------------------------------------
    # Paso 2 — Switches de sección + espejo booleano directo + valores editables
    # -------------------------------------------------------------------------
    # Sección: Productos (NEW-01 / NEW-02 obligatorios por defecto)
    apply_product_config = fields.Boolean(
        string="Aplicar sección Productos",
        default=True,
        help="Si está desactivado, el Paso 2 no modifica ningún ajuste de Productos.",
    )
    group_product_variant = fields.Boolean(
        string="Variantes de producto",
        default=True,
        help="Espejo booleano de product.group_product_variant.",
    )
    group_uom = fields.Boolean(
        string="Unidades de medida y empaques",
        default=True,
        help="Espejo booleano de uom.group_uom (habilita uom_ids en productos).",
    )

    # Sección opcional: Límite de generación de variantes (NEW-05)
    apply_dynamic_variant_limit = fields.Boolean(
        string="Aplicar límite de variantes",
        default=False,
        help="Opcional: si está desactivado, no modifica product.dynamic_variant_limit.",
    )
    dynamic_variant_limit = fields.Integer(
        string="Límite de variantes (product.dynamic_variant_limit)",
        default=DEFAULT_DYNAMIC_VARIANT_LIMIT,
        help="Máximo de variantes que Odoo genera automáticamente al crear combinaciones 'always'.",
    )

    # Sección: Inventario
    apply_stock_config = fields.Boolean(
        string="Aplicar sección Inventario",
        default=True,
        help="Si está desactivado, el Paso 2 no modifica ningún ajuste de Inventario.",
    )
    group_stock_production_lot = fields.Boolean(
        string="Números de serie y lote",
        default=True,
        help="Espejo booleano de stock.group_production_lot.",
    )
    group_stock_multi_locations = fields.Boolean(
        string="Ubicaciones de almacenamiento",
        default=True,
        help="Espejo booleano de stock.group_stock_multi_locations.",
    )
    group_stock_adv_location = fields.Boolean(
        string="Rutas multi-paso",
        default=False,
        help="Espejo booleano de stock.group_adv_location (desactivado por defecto).",
    )
    group_stock_tracking_owner = fields.Boolean(
        string="Consignación (propietarios de stock)",
        default=False,
        help="Descartado por defecto: espejo booleano de stock.group_tracking_owner.",
    )
    stock_text_confirmation = fields.Boolean(
        string="Texto de confirmación SMS (por compañía)",
        default=False,
        help="Espejo booleano por compañía de stock_text_confirmation.",
    )

    # Sección: Compras
    apply_purchase_config = fields.Boolean(
        string="Aplicar sección Compras",
        default=True,
        help="Si está desactivado, el Paso 2 no modifica ningún ajuste de Compras.",
    )
    group_send_reminder = fields.Boolean(
        string="Recordatorio automático de entrega",
        default=False,
        help="Espejo booleano de purchase.group_send_reminder.",
    )
    po_order_approval = fields.Boolean(
        string="Aprobación de orden de compra (por compañía)",
        default=True,
        help="Espejo booleano por compañía (True = two_step, False = one_step).",
    )
    po_double_validation_amount = fields.Float(
        string="Importe mínimo de aprobación (por compañía)",
        default=DEFAULT_PO_DOUBLE_VALIDATION_AMOUNT,
        help="Umbral monetario a partir del cual se requiere aprobación de la orden de compra.",
    )

    # Sección: Ventas y Portal
    apply_sale_config = fields.Boolean(
        string="Aplicar sección Ventas y Portal",
        default=True,
        help="Si está desactivado, el Paso 2 no modifica ningún ajuste de Ventas ni Portal.",
    )
    auth_signup_invitation_scope = fields.Selection(
        selection=[
            ("b2b", "Solo bajo invitación (b2b)"),
            ("b2c", "Registro gratis (b2c)"),
        ],
        string="Cuenta de cliente (Portal)",
        default=DEFAULT_AUTH_SIGNUP_SCOPE,
        required=True,
        help="Parámetro global auth_signup.invitation_scope.",
    )
    group_product_pricelist = fields.Boolean(
        string="Listas de precios",
        default=True,
        help="Espejo booleano de product.group_product_pricelist. "
             "Precaución: desactivarlo archiva listas de precios activas en Odoo.",
    )
    group_sale_order_template = fields.Boolean(
        string="Plantillas de cotización",
        default=False,
        help="Espejo booleano de sale_management.group_sale_order_template.",
    )
    group_warning_sale = fields.Boolean(
        string="Advertencias de venta",
        default=True,
        help="Espejo booleano de sale.group_warning_sale.",
    )
    group_auto_done_setting = fields.Boolean(
        string="Bloquear órdenes confirmadas",
        default=True,
        help="Espejo booleano de sale.group_auto_done_setting.",
    )
    default_invoice_policy = fields.Selection(
        selection=[
            ("order", "Facturar cantidades pedidas"),
            ("delivery", "Facturar cantidades entregadas"),
        ],
        string="Política de facturación predeterminada",
        default=DEFAULT_INVOICE_POLICY,
        required=True,
        help="Valor predeterminado ir.default para product.template.invoice_policy.",
    )
    portal_confirmation_sign = fields.Boolean(
        string="Firma en línea (por compañía)",
        default=False,
        help="Espejo booleano por compañía de portal_confirmation_sign.",
    )
    portal_confirmation_pay = fields.Boolean(
        string="Pago en línea (por compañía)",
        default=False,
        help="Espejo booleano por compañía de portal_confirmation_pay.",
    )

    # Sección: Alquiler
    apply_rental_config = fields.Boolean(
        string="Aplicar sección Alquiler",
        default=True,
        help="Si está desactivado, el Paso 2 no modifica ajustes ni defaults de Alquiler.",
    )
    group_rental_stock_picking = fields.Boolean(
        string="Traslados de alquiler",
        default=True,
        help="Espejo booleano de sale_stock_renting.group_rental_stock_picking.",
    )
    apply_rental_defaults_global = fields.Boolean(
        string="Fijar defaults globales de Alquiler (compañías futuras)",
        default=True,
        help="Si está marcado, además de aplicar los defaults a las compañías destino, "
             "los establece a nivel global (company_id=False) para futuras compañías.",
    )
    rental_extra_hourly = fields.Float(
        string="Tarifa retraso por hora predeterminada",
        default=DEFAULT_RENTAL_FINE,
        help="Valor ir.default para product.template.extra_hourly.",
    )
    rental_extra_daily = fields.Float(
        string="Tarifa retraso por día predeterminada",
        default=DEFAULT_RENTAL_FINE,
        help="Valor ir.default para product.template.extra_daily.",
    )
    rental_preparation_time = fields.Float(
        string="Tiempo de preparación predeterminado (horas)",
        default=DEFAULT_RENTAL_FINE,
        help="Valor ir.default para product.template.preparation_time.",
    )

    # Sección opcional: Contabilidad analítica (NEW-06)
    apply_analytic_config = fields.Boolean(
        string="Aplicar sección Contabilidad analítica",
        default=False,
        help="Opcional: si está desactivado, no modifica analytic.group_analytic_accounting.",
    )
    group_analytic_accounting = fields.Boolean(
        string="Contabilidad analítica",
        default=True,
        help="Espejo booleano de analytic.group_analytic_accounting (se aplica solo si la sección está activa).",
    )

    # -------------------------------------------------------------------------
    # Validaciones de entrada
    # -------------------------------------------------------------------------
    @api.constrains(
        "dynamic_variant_limit",
        "po_double_validation_amount",
        "rental_extra_hourly",
        "rental_extra_daily",
        "rental_preparation_time",
    )
    def _check_numeric_parameters(self):
        for record in self:
            if record.dynamic_variant_limit < 1:
                raise ValidationError(_("El límite de generación de variantes debe ser mayor o igual a 1."))
            if record.po_double_validation_amount < 0:
                raise ValidationError(_("El importe mínimo de aprobación de compra no puede ser negativo."))
            if (
                record.rental_extra_hourly < 0
                or record.rental_extra_daily < 0
                or record.rental_preparation_time < 0
            ):
                raise ValidationError(_("Los valores predeterminados de Alquiler no pueden ser negativos."))

    # -------------------------------------------------------------------------
    # Sincronización Paso 1 -> Paso 2 (onchange)
    # -------------------------------------------------------------------------
    def _sync_product_section_from_blocks(self):
        if not (
            self.install_block_stock
            or self.install_block_purchase
            or self.install_block_sale
        ):
            self.apply_product_config = False

    @api.onchange("install_block_stock")
    def _onchange_install_block_stock(self):
        if not self.install_block_stock:
            self.apply_stock_config = False
            self._sync_product_section_from_blocks()

    @api.onchange("install_block_purchase")
    def _onchange_install_block_purchase(self):
        if not self.install_block_purchase:
            self.apply_purchase_config = False
            self._sync_product_section_from_blocks()

    @api.onchange("install_block_sale")
    def _onchange_install_block_sale(self):
        if not self.install_block_sale:
            self.apply_sale_config = False
            self._sync_product_section_from_blocks()

    @api.onchange("install_block_renting")
    def _onchange_install_block_renting(self):
        if not self.install_block_renting:
            self.apply_rental_config = False

    # -------------------------------------------------------------------------
    # Consultas de estado en vivo (sin N+1)
    # -------------------------------------------------------------------------
    def _get_module_states_map(self, module_names):
        if not module_names:
            return {}
        modules = self.env["ir.module.module"].sudo().search([("name", "in", list(module_names))])
        return {mod.name: mod.state for mod in modules}

    def _compute_module_status(self):
        state_map = self._get_module_states_map(ALL_MANAGED_MODULE_NAMES)
        for record in self:
            pending_count = 0
            missing_count = 0
            rows = []

            for block in MODULE_BLOCKS.values():
                selected = bool(record[block["field"]])
                block_type = _("Opcional") if block["optional"] else _("Base")
                block_badge = "badge text-bg-secondary" if block["optional"] else "badge text-bg-primary"
                sel_label = _("Seleccionado") if selected else _("Omitido")
                sel_class = "text-body fw-semibold" if selected else "text-muted"

                module_badges = []
                for mod_name in block["modules"]:
                    mod_state = state_map.get(mod_name)
                    if mod_state is None or mod_state == "uninstallable":
                        label = _("No disponible")
                        badge_class = "badge text-bg-danger"
                        if selected:
                            missing_count += 1
                    else:
                        label, badge_class = MODULE_STATE_LABELS.get(
                            mod_state,
                            (mod_state, "badge text-bg-secondary"),
                        )
                        if selected and mod_state == "uninstalled":
                            pending_count += 1

                    module_badges.append(
                        Markup(
                            '<span class="me-2 mb-1 d-inline-block">'
                            '<code class="me-1">{}</code>'
                            '<span class="{}">{}</span>'
                            "</span>"
                        ).format(escape(mod_name), badge_class, escape(label))
                    )

                note_html = (
                    Markup('<div class="small text-muted mt-1">{}</div>').format(escape(block["note"]))
                    if block["note"]
                    else Markup("")
                )
                rows.append(
                    Markup(
                        '<tr class="border-bottom border-secondary-subtle">'
                        '<td class="py-2"><div class="fw-semibold text-body">{}</div>{}</td>'
                        '<td class="py-2"><span class="{}">{}</span></td>'
                        '<td class="py-2"><span class="{}">{}</span></td>'
                        '<td class="py-2">{}</td>'
                        "</tr>"
                    ).format(
                        escape(block["label"]),
                        note_html,
                        block_badge,
                        escape(block_type),
                        sel_class,
                        escape(sel_label),
                        Markup("").join(module_badges),
                    )
                )

            table_html = Markup(
                '<div class="table-responsive border border-secondary-subtle rounded bg-body">'
                '<table class="table table-sm table-hover align-middle mb-0">'
                '<thead class="bg-body-secondary text-body-secondary">'
                "<tr>"
                '<th class="py-2 ps-2">{}</th>'
                '<th class="py-2">{}</th>'
                '<th class="py-2">{}</th>'
                '<th class="py-2 pe-2">{}</th>'
                "</tr>"
                "</thead>"
                "<tbody>{}</tbody>"
                "</table>"
                "</div>"
            ).format(
                escape(_("Bloque")),
                escape(_("Tipo")),
                escape(_("En perfil")),
                escape(_("Módulos y estado en vivo")),
                Markup("").join(rows),
            )
            record.pending_modules_count = pending_count
            record.missing_modules_count = missing_count
            record.module_status_html = table_html

    @api.depends("snapshot_ids")
    def _compute_snapshot_count(self):
        real_ids = [rec_id for rec_id in self.ids if isinstance(rec_id, int)]
        counts = {}
        if real_ids:
            counts = {
                profile.id: count
                for profile, count in self.env["dh.config.snapshot"]._read_group(
                    [("profile_id", "in", real_ids)],
                    ["profile_id"],
                    ["__count"],
                )
            }
        for record in self:
            record.snapshot_count = counts.get(record.id, 0)

    def _compute_discarded_modules_warning(self):
        state_map = self._get_module_states_map(DISCARDED_MODULES)
        active_states = ("installed", "to install", "to upgrade")
        installed_discarded = [
            f"{mod_name} ({state_map[mod_name]})"
            for mod_name in DISCARDED_MODULES
            if state_map.get(mod_name) in active_states
        ]
        if installed_discarded:
            msg = _(
                "Se detectaron módulos descartados ya instalados en esta instancia: %s. "
                "dh_config no los desinstala automáticamente; si no los requiere, "
                "desinstálelos manualmente desde Aplicaciones."
            ) % ", ".join(installed_discarded)
        else:
            msg = False
        for record in self:
            record.discarded_installed_warning = msg

    # -------------------------------------------------------------------------
    # Utilidades de bitácora y auditoría
    # -------------------------------------------------------------------------
    def _ensure_admin(self):
        if not self.env.is_admin():
            raise AccessError(_("Solo los administradores del sistema pueden ejecutar dh_config."))

    def _append_execution_log(self, title, lines):
        self.ensure_one()
        timestamp = fields.Datetime.to_string(fields.Datetime.now())
        header = f"=== {timestamp} | {self.env.user.name} | {title} ==="
        block_text = "\n".join([header, *lines])
        existing = (self.execution_log or "").strip()
        self.execution_log = f"{block_text}\n\n{existing}" if existing else block_text

    def _audit_discarded_modules(self):
        state_map = self._get_module_states_map(DISCARDED_MODULES)
        active_states = ("installed", "to install", "to upgrade")
        detected = []
        for mod_name in DISCARDED_MODULES:
            mod_state = state_map.get(mod_name)
            if mod_state in active_states:
                detected.append(mod_name)
                _logger.warning(
                    "dh_config: el módulo descartado '%s' está activo en esta instancia "
                    "(estado: %s). No se desinstala automáticamente; si desea retirarlo, "
                    "hágalo manualmente desde Aplicaciones.",
                    mod_name,
                    mod_state,
                )
        return detected

    def _run_with_logging(self, func):
        persist_to_db = not tools.config.get("log_db")
        handler = _DhConfigIrLoggingHandler(self.env, persist_to_db=persist_to_db)
        _MODULE_LOGGER.addHandler(handler)
        try:
            result = func()
            return result, list(handler.messages)
        finally:
            _MODULE_LOGGER.removeHandler(handler)

    # -------------------------------------------------------------------------
    # Acciones de UI — Paso 1
    # -------------------------------------------------------------------------
    def action_refresh_module_status(self):
        self.ensure_one()
        self._ensure_admin()
        self.invalidate_recordset(
            ["pending_modules_count", "missing_modules_count", "module_status_html", "discarded_installed_warning"]
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Estado actualizado"),
                "message": _(
                    "Módulos pendientes en bloques seleccionados: %(pending)d | No disponibles: %(missing)d."
                ) % {
                    "pending": self.pending_modules_count,
                    "missing": self.missing_modules_count,
                },
                "type": "info",
                "sticky": False,
            },
        }

    def _get_target_module_names_for_step1(self, block_key=None):
        if block_key is not None:
            if block_key not in MODULE_BLOCKS:
                raise UserError(_("El bloque de módulos solicitado no es válido: %s.") % block_key)
            block = MODULE_BLOCKS[block_key]
            return list(block["modules"]), block["label"]

        selected_names = []
        for block in MODULE_BLOCKS.values():
            if self[block["field"]]:
                selected_names.extend(block["modules"])
        # Defensa en profundidad: nunca incluir módulos descartados.
        cleaned_names = [
            name for name in dict.fromkeys(selected_names) if name not in DISCARDED_MODULES
        ]
        return cleaned_names, _("Bloques seleccionados")

    def _install_modules_for_target(self, block_key=None):
        self.ensure_one()
        self._ensure_admin()

        target_names, scope_label = self._get_target_module_names_for_step1(block_key=block_key)
        if not target_names:
            self._append_execution_log(
                _("Paso 1: Sin bloques seleccionados"),
                [_("[INFO] No hay bloques marcados para instalar en este perfil.")],
            )
            return {
                "installed": [],
                "missing": [],
                "already_installed": [],
                "reloaded": False,
            }

        modules_rs = self.env["ir.module.module"].sudo().search([("name", "in", target_names)])
        mod_by_name = {mod.name: mod for mod in modules_rs}

        missing = []
        already_installed = []
        to_install_names = []
        for name in target_names:
            mod = mod_by_name.get(name)
            if not mod or mod.state == "uninstallable":
                missing.append(name)
            elif mod.state == "installed":
                already_installed.append(name)
            elif mod.state == "uninstalled":
                to_install_names.append(name)

        to_install_rs = self.env["ir.module.module"].sudo().browse(
            [mod_by_name[name].id for name in to_install_names]
        )

        if not to_install_rs:
            def _no_install_ops():
                if missing:
                    _logger.warning(
                        "dh_config (%s): módulos no disponibles en addons_path o no instalables: %s.",
                        scope_label,
                        ", ".join(missing),
                    )
                if already_installed:
                    _logger.info(
                        "dh_config (%s): módulos ya instalados: %s.",
                        scope_label,
                        ", ".join(already_installed),
                    )
                self._audit_discarded_modules()

            _unused, messages = self._run_with_logging(_no_install_ops)
            if self.state == "draft" and self.pending_modules_count == 0 and already_installed:
                self.state = "apps_installed"
            self.last_install_date = fields.Datetime.now()
            self.last_install_user_id = self.env.user
            self._append_execution_log(_("Paso 1: %s (sin nuevas instalaciones)") % scope_label, messages)
            return {
                "installed": [],
                "missing": missing,
                "already_installed": already_installed,
                "reloaded": False,
            }

        # Persistir el estado del formulario antes de resetear el registro ORM.
        record_id = self.id
        user_id = self.env.user.id
        self.env.flush_all()

        try:
            to_install_rs.button_immediate_install()
        except UserError as exc:
            msg = str(exc)
            lower_msg = msg.lower()
            if "scheduled action" in lower_msg or "another module operation" in lower_msg:
                raise UserError(
                    _(
                        "No se pudo iniciar la instalación porque Odoo está ejecutando "
                        "una acción planificada (cron) u otra operación de módulos. "
                        "Espere unos segundos y vuelva a intentarlo.\n\nDetalle técnico: %s"
                    ) % msg
                ) from exc
            raise

        # Tras button_immediate_install(), Odoo reinicia el registry y resetea self.env.
        record = self.env["dh.config.profile"].browse(record_id)

        def _post_install_log():
            _logger.info(
                "dh_config (%s): módulos instalados correctamente: %s.",
                scope_label,
                ", ".join(to_install_names),
            )
            if already_installed:
                _logger.info(
                    "dh_config (%s): módulos que ya estaban instalados: %s.",
                    scope_label,
                    ", ".join(already_installed),
                )
            if missing:
                _logger.warning(
                    "dh_config (%s): módulos omitidos por no estar disponibles: %s.",
                    scope_label,
                    ", ".join(missing),
                )
            record._audit_discarded_modules()

        _unused, messages = record._run_with_logging(_post_install_log)
        record.write({
            "state": "apps_installed",
            "last_install_date": fields.Datetime.now(),
            "last_install_user_id": user_id,
        })
        record._append_execution_log(_("Paso 1: %s") % scope_label, messages)
        return {
            "installed": to_install_names,
            "missing": missing,
            "already_installed": already_installed,
            "reloaded": True,
        }

    def action_install_selected_modules(self):
        result = self._install_modules_for_target(block_key=None)
        if result["reloaded"]:
            return {"type": "ir.actions.client", "tag": "reload"}
        msg_type = "warning" if result["missing"] else "info"
        summary = _("No había módulos pendientes por instalar.")
        if result["missing"]:
            summary += " " + _("No disponibles: %s.") % ", ".join(result["missing"])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Paso 1 finalizado"),
                "message": summary,
                "type": msg_type,
                "sticky": bool(result["missing"]),
            },
        }

    def action_install_block(self):
        block_key = self.env.context.get("dh_config_block")
        result = self._install_modules_for_target(block_key=block_key)
        if result["reloaded"]:
            return {"type": "ir.actions.client", "tag": "reload"}
        block_label = MODULE_BLOCKS[block_key]["label"]
        msg_type = "warning" if result["missing"] else "info"
        summary = _("El bloque '%s' no tiene módulos pendientes por instalar.") % block_label
        if result["missing"]:
            summary += " " + _("No disponibles: %s.") % ", ".join(result["missing"])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Bloque sin cambios"),
                "message": summary,
                "type": msg_type,
                "sticky": bool(result["missing"]),
            },
        }

    # -------------------------------------------------------------------------
    # Acciones de UI y motor idempotente — Paso 2
    # -------------------------------------------------------------------------
    def _filter_existing_settings_fields(self, candidate_vals, settings_fields, section_label):
        """Separa los campos existentes en res.config.settings de los omitidos."""
        applied = {}
        skipped = []
        for field_name, value in candidate_vals.items():
            if field_name in settings_fields:
                applied[field_name] = value
            else:
                skipped.append(field_name)
        if skipped:
            _logger.warning(
                "dh_config (%s): se omitieron ajustes porque sus módulos no están instalados "
                "o los campos no existen en res.config.settings: %s.",
                section_label,
                ", ".join(skipped),
            )
        return applied, skipped

    def _collect_step2_settings_dicts(self, settings_fields, module_states):
        """Construye los diccionarios de ajustes globales, por compañía y parámetros."""
        global_vals = {}
        company_vals = {}
        params_to_set = []
        skipped_fields = []

        for section in STEP2_SECTIONS:
            if not self[section["switch_field"]]:
                continue
            section_global = {fname: self[fname] for fname in section["global_fields"]}
            section_company = {fname: self[fname] for fname in section["company_fields"]}
            g_ok, g_skip = self._filter_existing_settings_fields(
                section_global, settings_fields, section["label"]
            )
            c_ok, c_skip = self._filter_existing_settings_fields(
                section_company, settings_fields, section["label"]
            )
            global_vals.update(g_ok)
            company_vals.update(c_ok)
            skipped_fields.extend(g_skip)
            skipped_fields.extend(c_skip)

        if self.apply_sale_config:
            if module_states.get("auth_signup") == "installed":
                params_to_set.append((AUTH_SIGNUP_PARAM, self.auth_signup_invitation_scope))
            else:
                skipped_fields.append(AUTH_SIGNUP_PARAM)
                _logger.warning(
                    "dh_config (Ventas y Portal): se omitió '%s' porque el módulo "
                    "'auth_signup' no está instalado.",
                    AUTH_SIGNUP_PARAM,
                )

        if self.apply_dynamic_variant_limit:
            if module_states.get("product") == "installed":
                params_to_set.append((DYNAMIC_VARIANT_LIMIT_PARAM, str(self.dynamic_variant_limit)))
            else:
                skipped_fields.append(DYNAMIC_VARIANT_LIMIT_PARAM)
                _logger.warning(
                    "dh_config (Límite de variantes): se omitió '%s' porque el módulo "
                    "'product' no está instalado.",
                    DYNAMIC_VARIANT_LIMIT_PARAM,
                )

        return global_vals, company_vals, params_to_set, skipped_fields

    def _collect_rental_defaults(self):
        """Resuelve los defaults ir.default de Alquiler aplicables en product.template."""
        skipped = []
        defaults_to_apply = []
        if not self.apply_rental_config:
            return defaults_to_apply, skipped

        product_fields = self.env["product.template"]._fields
        for target_field, source_field in RENTAL_PRODUCT_DEFAULT_MAP:
            if target_field in product_fields:
                defaults_to_apply.append((target_field, self[source_field]))
            else:
                skipped.append(f"product.template.{target_field}")

        if skipped:
            _logger.warning(
                "dh_config (Alquiler): se omitieron defaults ir.default porque sus campos "
                "no existen en product.template: %s.",
                ", ".join(skipped),
            )
        return defaults_to_apply, skipped

    def _get_step2_execution_plan(self):
        """Calcula qué ajustes, parámetros y defaults tocará el Paso 2 antes de escribir."""
        self.ensure_one()
        settings_model = self.env["res.config.settings"].sudo()
        settings_fields = settings_model._fields
        module_states = self._get_module_states_map(("auth_signup", "product", "sale"))

        global_vals, company_vals, params_to_set, skipped_fields = self._collect_step2_settings_dicts(
            settings_fields, module_states
        )
        rental_defaults_to_apply, rental_skipped = self._collect_rental_defaults()

        # Incluir sale.automatic_invoice cuando se modifica default_invoice_policy y sale está instalado,
        # ya que sale/wizard/res_config_settings.py borra ese parámetro si != 'order'.
        params_map = dict(params_to_set)
        snapshot_param_keys = list(params_map.keys())
        snapshot_param_applied = dict(params_map)
        if (
            "default_invoice_policy" in global_vals
            and module_states.get("sale") == "installed"
            and SALE_AUTO_INVOICE_PARAM not in snapshot_param_keys
        ):
            snapshot_param_keys.append(SALE_AUTO_INVOICE_PARAM)
            if global_vals["default_invoice_policy"] != "order":
                snapshot_param_applied[SALE_AUTO_INVOICE_PARAM] = False

        has_companies = bool(self.target_company_ids)
        has_rental_scope = bool(
            rental_defaults_to_apply and (self.apply_rental_defaults_global or has_companies)
        )
        active_sections = []
        for section in STEP2_SECTIONS:
            if not self[section["switch_field"]]:
                continue
            contributes_global = any(fname in global_vals for fname in section["global_fields"])
            contributes_company = has_companies and any(
                fname in company_vals for fname in section["company_fields"]
            )
            contributes_auth = (
                section["switch_field"] == "apply_sale_config"
                and AUTH_SIGNUP_PARAM in params_map
            )
            contributes_rental = (
                section["switch_field"] == "apply_rental_config"
                and has_rental_scope
            )
            if contributes_global or contributes_company or contributes_auth or contributes_rental:
                active_sections.append(section["label"])

        if self.apply_dynamic_variant_limit and DYNAMIC_VARIANT_LIMIT_PARAM in params_map:
            active_sections.append("Límite de variantes")

        has_effective_changes = bool(
            global_vals
            or (company_vals and has_companies)
            or params_to_set
            or has_rental_scope
        )

        return {
            "global_vals": global_vals,
            "company_vals": company_vals,
            "params_to_set": params_to_set,
            "snapshot_param_keys": snapshot_param_keys,
            "snapshot_param_applied": snapshot_param_applied,
            "rental_defaults_to_apply": rental_defaults_to_apply,
            "rental_skipped": rental_skipped,
            "skipped_fields": list(skipped_fields) + list(rental_skipped),
            "active_sections": active_sections,
            "has_effective_changes": has_effective_changes,
        }

    def _apply_rental_ir_defaults(self, defaults_to_apply=None, skipped=None):
        """Aplica ir.default de Alquiler en product.template según compañías elegidas."""
        applied = []
        if not self.apply_rental_config:
            return applied, []

        if defaults_to_apply is None or skipped is None:
            defaults_to_apply, skipped = self._collect_rental_defaults()

        if not defaults_to_apply:
            return applied, skipped

        ir_default = self.env["ir.default"].sudo()
        if self.apply_rental_defaults_global:
            for field_name, value in defaults_to_apply:
                ir_default.set("product.template", field_name, value, company_id=False)

        for company in self.target_company_ids:
            for field_name, value in defaults_to_apply:
                ir_default.set("product.template", field_name, value, company_id=company.id)

        applied = [f"product.template.{field_name}={value!r}" for field_name, value in defaults_to_apply]
        if self.apply_rental_defaults_global or self.target_company_ids:
            company_names = ", ".join(self.target_company_ids.mapped("name")) or _("ninguna")
            scope_txt = (
                _("global (company_id=False) y compañías [%s]") % company_names
                if self.apply_rental_defaults_global
                else _("compañías [%s]") % company_names
            )
            _logger.info(
                "dh_config (Alquiler): defaults ir.default aplicados en %s: %s.",
                scope_txt,
                ", ".join(applied),
            )
        else:
            _logger.warning(
                "dh_config (Alquiler): no se aplicaron defaults ir.default porque no hay "
                "compañías destino seleccionadas ni default global activo."
            )
        return applied, skipped

    def _log_company_scope_notice(self, company_vals):
        if not company_vals:
            return
        selected = self.target_company_ids
        all_companies = self.env["res.company"].sudo().search([])
        skipped_companies = all_companies - selected
        summary = ", ".join(f"{key}={value!r}" for key, value in company_vals.items())
        if not selected:
            _logger.warning(
                "dh_config: se omitieron los ajustes por compañía (%s) porque no se seleccionó "
                "ninguna compañía destino.",
                summary,
            )
            return

        selected_names = ", ".join(selected.mapped("name"))
        if skipped_companies:
            skipped_names = ", ".join(skipped_companies.mapped("name"))
            _logger.warning(
                "dh_config: ajustes por compañía aplicados en [%s] (%s). "
                "Compañías no seleccionadas: [%s].",
                selected_names,
                summary,
                skipped_names,
            )
        else:
            _logger.info(
                "dh_config: ajustes por compañía aplicados en todas las compañías seleccionadas [%s] (%s).",
                selected_names,
                summary,
            )

    def apply_selected_configurations(self):
        """Ejecuta de forma idempotente y segura los ajustes marcados en el Paso 2.

        Separado de action_apply_configurations() para poder invocarse directamente
        en pruebas automatizadas (TransactionCase).
        """
        self.ensure_one()
        self._ensure_admin()

        def _execute():
            settings_model = self.env["res.config.settings"].sudo()
            plan = self._get_step2_execution_plan()
            global_vals = plan["global_vals"]
            company_vals = plan["company_vals"]
            params_to_set = plan["params_to_set"]
            skipped_fields = plan["skipped_fields"]

            # 0. Respaldo automático antes de escribir cualquier ajuste, parámetro o default.
            snapshot = False
            if self.auto_backup_before_apply and plan["has_effective_changes"]:
                snapshot = self.env["dh.config.snapshot"].sudo().create_from_profile_plan(
                    profile=self,
                    plan=plan,
                    trigger_type="auto_pre_apply",
                )
                _logger.info(
                    "dh_config: respaldo automático pre-Paso 2 creado: %s (ID %d).",
                    snapshot.name,
                    snapshot.id,
                )

            # 1. Parámetros del sistema (ir.config_parameter)
            icp = self.env["ir.config_parameter"].sudo()
            for key, value in params_to_set:
                icp.set_param(key, value)
                _logger.info("dh_config: parámetro aplicado %s=%r.", key, value)

            # 2. Ajustes globales vía res.config.settings
            anchor_company = (
                self.target_company_ids[:1]
                or self.env.ref("base.main_company", raise_if_not_found=False)
                or self.env.company
            )
            if global_vals:
                settings_rec = settings_model.with_company(anchor_company).create({
                    "company_id": anchor_company.id,
                    **global_vals,
                })
                settings_rec.set_values()
                _logger.info(
                    "dh_config: ajustes globales aplicados: %s.",
                    ", ".join(f"{key}={value!r}" for key, value in global_vals.items()),
                )

            # 3. Ajustes dependientes de compañía (target_company_ids)
            if company_vals and self.target_company_ids:
                for company in self.target_company_ids:
                    settings_rec = settings_model.with_company(company).create({
                        "company_id": company.id,
                        **company_vals,
                    })
                    settings_rec.set_values()
            self._log_company_scope_notice(company_vals)

            # 4. Valores predeterminados (ir.default) de Alquiler
            rental_applied, _rental_skipped = self._apply_rental_ir_defaults(
                defaults_to_apply=plan["rental_defaults_to_apply"],
                skipped=plan["rental_skipped"],
            )

            # 5. Auditoría de módulos descartados
            discarded_detected = self._audit_discarded_modules()

            return {
                "params": dict(params_to_set),
                "global_settings": global_vals,
                "company_settings": company_vals,
                "target_company_ids": self.target_company_ids.ids,
                "rental_defaults": rental_applied,
                "skipped_fields": skipped_fields,
                "discarded_detected": discarded_detected,
                "snapshot_id": snapshot.id if snapshot else False,
            }

        result, messages = self._run_with_logging(_execute)
        if not messages:
            messages.append("[INFO] No había secciones activas para aplicar en el Paso 2.")
        self.write({
            "state": "configured",
            "last_config_date": fields.Datetime.now(),
            "last_config_user_id": self.env.user.id,
        })
        self._append_execution_log(_("Paso 2: Configuraciones aplicadas"), messages)
        return result

    def action_apply_configurations(self):
        self.ensure_one()
        self.apply_selected_configurations()
        return {"type": "ir.actions.client", "tag": "reload"}

    # -------------------------------------------------------------------------
    # Acciones de UI — Respaldos pre-Paso 2
    # -------------------------------------------------------------------------
    def action_create_manual_snapshot(self):
        self.ensure_one()
        self._ensure_admin()

        def _create_manual():
            plan = self._get_step2_execution_plan()
            if not plan["has_effective_changes"]:
                return False
            snapshot = self.env["dh.config.snapshot"].sudo().create_from_profile_plan(
                profile=self,
                plan=plan,
                trigger_type="manual",
            )
            _logger.info(
                "dh_config: respaldo manual creado: %s (ID %d).",
                snapshot.name,
                snapshot.id,
            )
            return snapshot

        snapshot, messages = self._run_with_logging(_create_manual)
        if not snapshot:
            if messages:
                self._append_execution_log(_("Respaldo manual omitido"), messages)
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Sin ajustes para respaldar"),
                    "message": _(
                        "No hay secciones activas con ajustes, parámetros o compañías "
                        "aplicables para generar un respaldo."
                    ),
                    "type": "warning",
                    "sticky": False,
                },
            }

        self._append_execution_log(_("Respaldo manual creado"), messages)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Respaldo creado"),
                "message": _("Se creó correctamente el respaldo '%s'.") % snapshot.name,
                "type": "success",
                "sticky": False,
            },
        }

    def action_view_snapshots(self):
        self.ensure_one()
        self._ensure_admin()
        return {
            "type": "ir.actions.act_window",
            "name": _("Respaldos de configuración"),
            "res_model": "dh.config.snapshot",
            "view_mode": "list,form",
            "domain": [("profile_id", "=", self.id)],
            "context": {
                "default_profile_id": self.id,
                "create": False,
            },
        }
