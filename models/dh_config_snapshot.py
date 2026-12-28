# -*- coding: utf-8 -*-
import base64
import json
import logging
import re
from datetime import date, datetime

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .dh_config_profile import (
    ALL_MANAGED_MODULE_NAMES,
    PARAM_OWNER_MODULES,
    SNAPSHOT_PAYLOAD_VERSION,
)

_logger = logging.getLogger(__name__)

TRIGGER_LABELS = {
    "auto_pre_apply": "Pre-Paso 2",
    "manual": "Manual",
    "auto_pre_restore": "Pre-restauración",
}

PARAM_TYPE_LABEL = "Parámetro"
GLOBAL_SETTING_TYPE_LABEL = "Ajuste global"
COMPANY_SETTING_TYPE_LABEL = "Ajuste por compañía"
RENTAL_DEFAULT_TYPE_LABEL = "Default Alquiler"


class DhConfigSnapshot(models.Model):
    _name = "dh.config.snapshot"
    _description = "Respaldo de Configuración Base Odoo 19"
    _order = "id desc"

    name = fields.Char(
        string="Nombre",
        required=True,
        readonly=True,
    )
    profile_id = fields.Many2one(
        comodel_name="dh.config.profile",
        string="Perfil",
        required=True,
        ondelete="cascade",
        index=True,
        readonly=True,
    )
    trigger_type = fields.Selection(
        selection=[
            ("auto_pre_apply", "Automático pre-Paso 2"),
            ("manual", "Manual"),
            ("auto_pre_restore", "Seguridad pre-restauración"),
        ],
        string="Origen",
        required=True,
        readonly=True,
    )
    target_company_ids = fields.Many2many(
        comodel_name="res.company",
        relation="dh_config_snapshot_company_rel",
        column1="snapshot_id",
        column2="company_id",
        string="Compañías incluidas",
        readonly=True,
    )
    payload_json = fields.Text(
        string="Carga útil JSON",
        required=True,
        readonly=True,
    )
    summary_html = fields.Html(
        string="Detalle de ajustes respaldados",
        compute="_compute_summary_html",
        sanitize=False,
    )
    download_filename = fields.Char(
        string="Nombre de archivo JSON",
        compute="_compute_download_file",
    )
    download_file = fields.Binary(
        string="Archivo JSON",
        compute="_compute_download_file",
        attachment=False,
        store=False,
    )
    restored_date = fields.Datetime(
        string="Última restauración",
        readonly=True,
    )
    restored_user_id = fields.Many2one(
        comodel_name="res.users",
        string="Restaurado por",
        readonly=True,
        ondelete="set null",
    )
    restored_summary = fields.Text(
        string="Resultado de última restauración",
        readonly=True,
    )

    # -------------------------------------------------------------------------
    # Utilidades de acceso y serialización
    # -------------------------------------------------------------------------
    def _ensure_admin(self):
        if not self.env.is_admin():
            raise AccessError(_("Solo los administradores del sistema pueden gestionar respaldos de dh_config."))

    @api.model
    def _to_json_value(self, value):
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, models.BaseModel):
            if not value:
                return False
            return value.id if len(value) == 1 else value.ids
        if isinstance(value, datetime):
            return fields.Datetime.to_string(value)
        if isinstance(value, date):
            return fields.Date.to_string(value)
        return str(value)

    @api.model
    def _values_differ(self, a, b):
        if type(a) is bool or type(b) is bool:
            return type(a) is not type(b) or a != b
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a) != float(b)
        return a != b

    @api.model
    def _parse_company_id(self, cid_str):
        try:
            cid = int(cid_str)
        except (TypeError, ValueError):
            return None
        return cid if cid > 0 else None

    @api.model
    def _find_ir_default(self, model_name, field_name, company_id=False):
        field = self.env["ir.model.fields"].sudo()._get(model_name, field_name)
        if not field:
            return self.env["ir.default"].sudo().browse()
        return self.env["ir.default"].sudo().search([
            ("field_id", "=", field.id),
            ("user_id", "=", False),
            ("company_id", "=", company_id or False),
            ("condition", "=", False),
        ], limit=1)

    @api.model
    def _preload_icp_states(self, keys):
        key_list = list(dict.fromkeys(keys))
        if not key_list:
            return {}
        recs = self.env["ir.config_parameter"].sudo().search([("key", "in", key_list)])
        by_key = {rec.key: rec.value for rec in recs}
        return {
            key: {"exists": key in by_key, "value": by_key.get(key)}
            for key in key_list
        }

    @api.model
    def _preload_ir_defaults(self, model_name, field_names, company_ids):
        """Precarga registros ir.default separando explícitamente global (False) y compañía."""
        unique_fields = list(dict.fromkeys(field_names))
        if not unique_fields:
            return {}
        ir_fields = self.env["ir.model.fields"].sudo()
        field_map = {}
        for fname in unique_fields:
            ir_field = ir_fields._get(model_name, fname)
            if ir_field:
                field_map[ir_field.id] = fname
        if not field_map:
            return {}

        has_global = any(cid is False or cid is None for cid in company_ids)
        real_cids = sorted({cid for cid in company_ids if isinstance(cid, int) and cid > 0})
        if not has_global and not real_cids:
            return {}

        domain = [
            ("field_id", "in", list(field_map.keys())),
            ("user_id", "=", False),
            ("condition", "=", False),
        ]
        if has_global and real_cids:
            domain.extend(["|", ("company_id", "=", False), ("company_id", "in", real_cids)])
        elif has_global:
            domain.append(("company_id", "=", False))
        else:
            domain.append(("company_id", "in", real_cids))

        recs = self.env["ir.default"].sudo().search(domain)
        result = {}
        for rec in recs:
            fname = field_map.get(rec.field_id.id)
            cid_key = rec.company_id.id if rec.company_id else False
            result[(fname, cid_key)] = rec
        return result

    # -------------------------------------------------------------------------
    # Captura de respaldos
    # -------------------------------------------------------------------------
    @api.model
    def _build_snapshot_payload(
        self,
        profile,
        trigger_type,
        sections,
        param_keys,
        global_fields,
        company_fields_by_id,
        rental_global_fields,
        rental_company_fields_by_id,
        include_applied=False,
        param_applied_map=None,
        param_owner_map=None,
        global_applied_map=None,
        company_applied_map=None,
        rental_applied_map=None,
    ):
        now = fields.Datetime.now()
        stamp = fields.Datetime.to_string(now)

        param_applied_map = param_applied_map or {}
        param_owner_map = param_owner_map or {}
        global_applied_map = global_applied_map or {}
        company_applied_map = company_applied_map or {}
        rental_applied_map = rental_applied_map or {}

        settings_model = self.env["res.config.settings"].sudo()
        settings_fields = settings_model._fields
        product_fields = self.env["product.template"]._fields

        # Determinar compañías incluidas en el respaldo preservando orden.
        company_ids_order = list(
            dict.fromkeys([*company_fields_by_id.keys(), *rental_company_fields_by_id.keys()])
        )
        companies_by_id = {
            comp.id: comp
            for comp in self.env["res.company"].sudo().browse(company_ids_order).exists()
        }
        companies_included = self.env["res.company"].sudo().browse(
            [cid for cid in company_ids_order if cid in companies_by_id]
        )

        anchor_company = (
            companies_included[:1]
            or profile.target_company_ids[:1]
            or self.env.ref("base.main_company", raise_if_not_found=False)
            or self.env.company
        )

        # 1. Parámetros del sistema (ir.config_parameter, precargados en lote)
        icp_states = self._preload_icp_states(param_keys)
        params_payload = {}
        for key in param_keys:
            state = icp_states.get(key, {"exists": False, "value": None})
            if include_applied:
                if key in param_applied_map:
                    applied_val = self._to_json_value(param_applied_map[key])
                else:
                    applied_val = state["value"] if state["exists"] else None
            else:
                applied_val = None
            params_payload[key] = {
                "exists": state["exists"],
                "value": state["value"],
                "applied": applied_val,
                "owner_module": param_owner_map.get(key) or PARAM_OWNER_MODULES.get(key),
            }

        # 2. Ajustes globales vía res.config.settings.default_get() (sin efectos colaterales)
        global_payload = {}
        existing_global_fields = [fname for fname in global_fields if fname in settings_fields]
        if existing_global_fields:
            defaults = settings_model.with_company(anchor_company).default_get(existing_global_fields)
            for fname in existing_global_fields:
                global_payload[fname] = {
                    "value": self._to_json_value(defaults.get(fname)),
                    "applied": (
                        self._to_json_value(global_applied_map[fname])
                        if include_applied and fname in global_applied_map
                        else None
                    ),
                }

        # 3. Ajustes por compañía vía default_get() + new() (sin efectos colaterales)
        company_payload = {}
        for cid, c_fields in company_fields_by_id.items():
            company = companies_by_id.get(cid)
            if not company:
                continue
            existing_company_fields = [fname for fname in c_fields if fname in settings_fields]
            if not existing_company_fields:
                continue
            defaults = settings_model.with_company(company).default_get(existing_company_fields)
            settings_new = settings_model.with_company(company).new({
                **defaults,
                "company_id": company.id,
            })
            c_values = {}
            for fname in existing_company_fields:
                c_values[fname] = {
                    "value": self._to_json_value(settings_new[fname]),
                    "applied": (
                        self._to_json_value(company_applied_map[fname])
                        if include_applied and fname in company_applied_map
                        else None
                    ),
                }
            company_payload[str(company.id)] = {
                "company_name": company.name,
                "values": c_values,
            }

        # 4. Valores predeterminados (ir.default) de Alquiler en product.template (precargados en lote)
        rental_field_candidates = [
            fname
            for fname in dict.fromkeys([
                *rental_global_fields,
                *(f for flist in rental_company_fields_by_id.values() for f in flist),
            ])
            if fname in product_fields
        ]
        rental_company_keys = []
        if rental_global_fields:
            rental_company_keys.append(False)
        rental_company_keys.extend(
            cid for cid in rental_company_fields_by_id if cid in companies_by_id
        )
        rental_default_recs = self._preload_ir_defaults(
            "product.template", rental_field_candidates, rental_company_keys
        )

        rental_global_payload = {}
        for fname in rental_global_fields:
            if fname not in product_fields:
                continue
            rec = rental_default_recs.get((fname, False))
            state = (
                {"exists": True, "value": json.loads(rec.json_value)}
                if rec
                else {"exists": False, "value": None}
            )
            rental_global_payload[fname] = {
                "exists": state["exists"],
                "value": state["value"],
                "applied": (
                    self._to_json_value(rental_applied_map[fname])
                    if include_applied and fname in rental_applied_map
                    else None
                ),
            }

        rental_companies_payload = {}
        for cid, r_fields in rental_company_fields_by_id.items():
            company = companies_by_id.get(cid)
            if not company:
                continue
            existing_r_fields = [fname for fname in r_fields if fname in product_fields]
            if not existing_r_fields:
                continue
            r_values = {}
            for fname in existing_r_fields:
                rec = rental_default_recs.get((fname, company.id))
                state = (
                    {"exists": True, "value": json.loads(rec.json_value)}
                    if rec
                    else {"exists": False, "value": None}
                )
                r_values[fname] = {
                    "exists": state["exists"],
                    "value": state["value"],
                    "applied": (
                        self._to_json_value(rental_applied_map[fname])
                        if include_applied and fname in rental_applied_map
                        else None
                    ),
                }
            rental_companies_payload[str(company.id)] = r_values

        module_states = profile._get_module_states_map(ALL_MANAGED_MODULE_NAMES)
        installed_managed_modules = {
            mod_name: mod_state
            for mod_name, mod_state in sorted(module_states.items())
            if mod_state == "installed"
        }

        payload = {
            "version": SNAPSHOT_PAYLOAD_VERSION,
            "meta": {
                "captured_at": stamp,
                "captured_by": self.env.user.name,
                "captured_by_id": self.env.user.id,
                "profile_id": profile.id,
                "profile_name": profile.name,
                "trigger_type": trigger_type,
                "sections": list(sections),
                "companies": {str(comp.id): comp.name for comp in companies_included},
                "installed_managed_modules": installed_managed_modules,
            },
            "params": params_payload,
            "global_settings": global_payload,
            "company_settings": company_payload,
            "rental_defaults": {
                "global": rental_global_payload,
                "companies": rental_companies_payload,
            },
        }
        return payload, companies_included, stamp

    @api.model
    def create_from_profile_plan(self, profile, plan, trigger_type="auto_pre_apply"):
        """Crea un respaldo a partir del plan calculado por dh.config.profile."""
        self._ensure_admin()
        include_applied = trigger_type == "auto_pre_apply"
        global_vals = plan["global_vals"]
        company_vals = plan["company_vals"]
        rental_defaults_to_apply = plan["rental_defaults_to_apply"]
        rental_applied_map = dict(rental_defaults_to_apply)
        rental_field_names = list(rental_applied_map.keys())

        target_company_ids = profile.target_company_ids.ids
        company_fields_by_id = (
            {cid: list(company_vals.keys()) for cid in target_company_ids}
            if company_vals and target_company_ids
            else {}
        )
        rental_global_fields = (
            rental_field_names
            if rental_field_names and profile.apply_rental_defaults_global
            else []
        )
        rental_company_fields_by_id = (
            {cid: rental_field_names for cid in target_company_ids}
            if rental_field_names and target_company_ids
            else {}
        )

        payload, companies_included, stamp = self._build_snapshot_payload(
            profile=profile,
            trigger_type=trigger_type,
            sections=plan["active_sections"],
            param_keys=plan["snapshot_param_keys"],
            global_fields=list(global_vals.keys()),
            company_fields_by_id=company_fields_by_id,
            rental_global_fields=rental_global_fields,
            rental_company_fields_by_id=rental_company_fields_by_id,
            include_applied=include_applied,
            param_applied_map=plan.get("snapshot_param_applied"),
            param_owner_map=PARAM_OWNER_MODULES,
            global_applied_map=global_vals,
            company_applied_map=company_vals,
            rental_applied_map=rental_applied_map,
        )

        prefix = TRIGGER_LABELS.get(trigger_type, trigger_type)
        return self.create({
            "name": f"{prefix} — {stamp}",
            "profile_id": profile.id,
            "trigger_type": trigger_type,
            "target_company_ids": [fields.Command.set(companies_included.ids)],
            "payload_json": json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True),
        })

    def _create_safety_snapshot_from_payload(self, payload):
        """Captura un respaldo auto_pre_restore con exactamente el mismo alcance que payload."""
        self.ensure_one()
        params_data = payload.get("params") or {}
        global_data = payload.get("global_settings") or {}
        company_data = payload.get("company_settings") or {}
        rental_data = payload.get("rental_defaults") or {}
        rental_global_data = rental_data.get("global") or {}
        rental_companies_data = rental_data.get("companies") or {}

        company_fields_by_id = {}
        for cid_str, c_entry in company_data.items():
            cid = self._parse_company_id(cid_str)
            if cid and isinstance(c_entry, dict):
                company_fields_by_id[cid] = list((c_entry.get("values") or {}).keys())

        rental_company_fields_by_id = {}
        for cid_str, r_entry in rental_companies_data.items():
            cid = self._parse_company_id(cid_str)
            if cid and isinstance(r_entry, dict):
                rental_company_fields_by_id[cid] = list(r_entry.keys())

        param_owner_map = {
            key: (entry.get("owner_module") if isinstance(entry, dict) else None)
            for key, entry in params_data.items()
        }
        sections = (payload.get("meta") or {}).get("sections") or []

        safety_payload, companies_included, stamp = self._build_snapshot_payload(
            profile=self.profile_id,
            trigger_type="auto_pre_restore",
            sections=sections,
            param_keys=list(params_data.keys()),
            global_fields=list(global_data.keys()),
            company_fields_by_id=company_fields_by_id,
            rental_global_fields=list(rental_global_data.keys()),
            rental_company_fields_by_id=rental_company_fields_by_id,
            include_applied=False,
            param_owner_map=param_owner_map,
        )
        return self.sudo().create({
            "name": f"{TRIGGER_LABELS['auto_pre_restore']} — {stamp}",
            "profile_id": self.profile_id.id,
            "trigger_type": "auto_pre_restore",
            "target_company_ids": [fields.Command.set(companies_included.ids)],
            "payload_json": json.dumps(safety_payload, indent=2, ensure_ascii=False, sort_keys=True),
        })

    # -------------------------------------------------------------------------
    # Campos computados (HTML Dark-Mode / descarga JSON)
    # -------------------------------------------------------------------------
    def _format_value_cell(self, value, exists=True):
        if not exists:
            return Markup('<span class="fst-italic text-muted">{}</span>').format(
                escape(_("(No existía)"))
            )
        if value is None:
            return Markup('<span class="text-muted">—</span>')
        if isinstance(value, bool):
            badge_class = "badge text-bg-success" if value else "badge text-bg-secondary"
            label = "True" if value else "False"
            return Markup('<span class="{}">{}</span>').format(badge_class, escape(label))
        return Markup('<code class="text-body">{}</code>').format(escape(str(value)))

    def _format_applied_cell(self, applied, show_applied, is_param=False):
        if not show_applied:
            return Markup('<span class="text-muted">—</span>')
        if is_param and applied is False:
            return Markup('<span class="fst-italic text-muted">{}</span>').format(
                escape(_("(Eliminado)"))
            )
        return self._format_value_cell(applied, exists=True)

    def _build_summary_row(self, row_type, key, scope, backed_html, applied_html, changed):
        change_badge = (
            Markup(' <span class="badge text-bg-warning ms-1">{}</span>').format(
                escape(_("Cambia"))
            )
            if changed
            else Markup("")
        )
        return Markup(
            '<tr class="border-bottom border-secondary-subtle">'
            '<td class="py-2 ps-2"><span class="badge text-bg-secondary">{}</span></td>'
            '<td class="py-2"><code class="text-body">{}</code></td>'
            '<td class="py-2 text-body-secondary">{}</td>'
            '<td class="py-2">{}</td>'
            '<td class="py-2 pe-2">{}{}</td>'
            "</tr>"
        ).format(
            escape(row_type),
            escape(key),
            escape(scope),
            backed_html,
            applied_html,
            change_badge,
        )

    @api.depends("payload_json", "trigger_type")
    def _compute_summary_html(self):
        for record in self:
            try:
                payload = json.loads(record.payload_json or "")
                if not isinstance(payload, dict):
                    raise ValueError(_("La raíz del respaldo debe ser un objeto JSON."))
            except (TypeError, ValueError) as exc:
                record.summary_html = Markup(
                    '<div class="alert alert-danger mb-0" role="alert">{}</div>'
                ).format(escape(_("No se pudo interpretar el JSON del respaldo: %s") % exc))
                continue

            meta = payload.get("meta") or {}
            show_applied = record.trigger_type == "auto_pre_apply"
            rows = []

            # Parámetros
            for key, entry in (payload.get("params") or {}).items():
                if not isinstance(entry, dict):
                    continue
                exists = bool(entry.get("exists"))
                val = entry.get("value")
                applied = entry.get("applied")
                if show_applied:
                    if not exists and applied in (None, False):
                        changed = False
                    elif exists and applied is False:
                        changed = True
                    elif not exists and applied not in (None, False):
                        changed = True
                    else:
                        changed = str(val) != str(applied)
                else:
                    changed = False
                rows.append(
                    record._build_summary_row(
                        PARAM_TYPE_LABEL,
                        key,
                        _("Global (BD)"),
                        record._format_value_cell(val, exists=exists),
                        record._format_applied_cell(applied, show_applied, is_param=True),
                        changed,
                    )
                )

            # Ajustes globales
            for key, entry in (payload.get("global_settings") or {}).items():
                if not isinstance(entry, dict):
                    continue
                val = entry.get("value")
                applied = entry.get("applied")
                changed = show_applied and applied is not None and record._values_differ(val, applied)
                rows.append(
                    record._build_summary_row(
                        GLOBAL_SETTING_TYPE_LABEL,
                        key,
                        _("Global"),
                        record._format_value_cell(val, exists=True),
                        record._format_applied_cell(applied, show_applied),
                        changed,
                    )
                )

            # Ajustes por compañía
            for cid_str, c_data in (payload.get("company_settings") or {}).items():
                if not isinstance(c_data, dict):
                    continue
                comp_label = c_data.get("company_name") or f"ID {cid_str}"
                scope = _("Compañía: %s") % comp_label
                for key, entry in (c_data.get("values") or {}).items():
                    if not isinstance(entry, dict):
                        continue
                    val = entry.get("value")
                    applied = entry.get("applied")
                    changed = show_applied and applied is not None and record._values_differ(val, applied)
                    rows.append(
                        record._build_summary_row(
                            COMPANY_SETTING_TYPE_LABEL,
                            key,
                            scope,
                            record._format_value_cell(val, exists=True),
                            record._format_applied_cell(applied, show_applied),
                            changed,
                        )
                    )

            # Defaults ir.default de Alquiler
            rental_data = payload.get("rental_defaults") or {}
            companies_meta = meta.get("companies") or {}
            for key, entry in (rental_data.get("global") or {}).items():
                if not isinstance(entry, dict):
                    continue
                exists = bool(entry.get("exists"))
                val = entry.get("value")
                applied = entry.get("applied")
                changed = show_applied and applied is not None and (
                    not exists or record._values_differ(val, applied)
                )
                rows.append(
                    record._build_summary_row(
                        RENTAL_DEFAULT_TYPE_LABEL,
                        f"product.template.{key}",
                        _("Global (company_id=False)"),
                        record._format_value_cell(val, exists=exists),
                        record._format_applied_cell(applied, show_applied),
                        changed,
                    )
                )
            for cid_str, r_fields in (rental_data.get("companies") or {}).items():
                if not isinstance(r_fields, dict):
                    continue
                comp_label = companies_meta.get(cid_str) or f"ID {cid_str}"
                scope = _("Compañía: %s") % comp_label
                for key, entry in r_fields.items():
                    if not isinstance(entry, dict):
                        continue
                    exists = bool(entry.get("exists"))
                    val = entry.get("value")
                    applied = entry.get("applied")
                    changed = show_applied and applied is not None and (
                        not exists or record._values_differ(val, applied)
                    )
                    rows.append(
                        record._build_summary_row(
                            RENTAL_DEFAULT_TYPE_LABEL,
                            f"product.template.{key}",
                            scope,
                            record._format_value_cell(val, exists=exists),
                            record._format_applied_cell(applied, show_applied),
                            changed,
                        )
                    )

            sections = meta.get("sections") or []
            sections_badges = Markup("").join(
                Markup('<span class="badge text-bg-info me-1 mb-1">{}</span>').format(escape(sec))
                for sec in sections
            ) or Markup('<span class="text-muted">{}</span>').format(escape(_("Ninguna")))

            meta_bar = Markup(
                '<div class="p-2 mb-2 rounded border border-secondary-subtle bg-body-secondary small">'
                '<div class="text-body-secondary mb-1">'
                '<strong class="text-body me-1">{}</strong>{}'
                '<span class="mx-2">|</span>'
                '<strong class="text-body me-1">{}</strong>{}'
                '<span class="mx-2">|</span>'
                '<strong class="text-body me-1">{}</strong>v{}'
                "</div>"
                '<div class="text-body-secondary">'
                '<strong class="text-body me-1">{}</strong>{}'
                "</div>"
                "</div>"
            ).format(
                escape(_("Capturado:")),
                escape(meta.get("captured_at") or "—"),
                escape(_("Usuario:")),
                escape(meta.get("captured_by") or "—"),
                escape(_("Esquema:")),
                escape(str(payload.get("version", "?"))),
                escape(_("Secciones:")),
                sections_badges,
            )

            if not rows:
                record.summary_html = meta_bar + Markup(
                    '<div class="p-3 rounded border border-secondary-subtle bg-body text-muted small">{}</div>'
                ).format(escape(_("Este respaldo no contiene ajustes individuales.")))
                continue

            table_html = Markup(
                '<div class="table-responsive border border-secondary-subtle rounded bg-body">'
                '<table class="table table-sm table-hover align-middle mb-0">'
                '<thead class="bg-body-secondary text-body-secondary">'
                "<tr>"
                '<th class="py-2 ps-2">{}</th>'
                '<th class="py-2">{}</th>'
                '<th class="py-2">{}</th>'
                '<th class="py-2">{}</th>'
                '<th class="py-2 pe-2">{}</th>'
                "</tr>"
                "</thead>"
                "<tbody>{}</tbody>"
                "</table>"
                "</div>"
            ).format(
                escape(_("Tipo")),
                escape(_("Ajuste")),
                escape(_("Alcance")),
                escape(_("Valor respaldado")),
                escape(_("Valor objetivo/aplicado")),
                Markup("").join(rows),
            )
            record.summary_html = meta_bar + table_html

    @api.depends("payload_json", "profile_id", "create_date")
    def _compute_download_file(self):
        for record in self:
            if isinstance(record.id, int):
                base_dt = record.create_date or fields.Datetime.now()
                stamp = fields.Datetime.to_string(base_dt).replace(" ", "_").replace(":", "-")
                profile_part = record.profile_id.id or 0
                raw_name = f"dh_config_backup_p{profile_part}_s{record.id}_{stamp}.json"
            else:
                raw_name = "dh_config_backup.json"
            record.download_filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_name)
            record.download_file = base64.b64encode((record.payload_json or "{}").encode("utf-8"))

    # -------------------------------------------------------------------------
    # Acciones: descarga y restauración defensiva
    # -------------------------------------------------------------------------
    def action_download_json(self):
        self.ensure_one()
        self._ensure_admin()
        return {
            "type": "ir.actions.act_url",
            "url": (
                f"/web/content?model=dh.config.snapshot&id={self.id}"
                f"&field=download_file&filename_field=download_filename&download=true"
            ),
            "target": "self",
        }

    def _parse_payload(self):
        self.ensure_one()
        try:
            payload = json.loads(self.payload_json or "")
        except (TypeError, ValueError) as exc:
            raise UserError(
                _("El contenido JSON del respaldo '%s' no es válido: %s") % (self.name, exc)
            ) from exc
        if not isinstance(payload, dict):
            raise UserError(_("El respaldo '%s' no contiene un objeto JSON válido.") % self.name)
        version = payload.get("version")
        if version != SNAPSHOT_PAYLOAD_VERSION:
            raise UserError(
                _(
                    "La versión del respaldo '%(name)s' (%(version)r) no es compatible "
                    "(se esperaba %(expected)d)."
                )
                % {
                    "name": self.name,
                    "version": version,
                    "expected": SNAPSHOT_PAYLOAD_VERSION,
                }
            )
        return payload

    def restore_snapshot(self, create_safety_snapshot=True):
        """Restaura de forma defensiva los valores contenidos en este respaldo.

        Separado de action_restore() para permitir invocación directa en TransactionCase.
        """
        self.ensure_one()
        self._ensure_admin()
        payload = self._parse_payload()

        def _do_restore():
            safety_snapshot = False
            if create_safety_snapshot:
                safety_snapshot = self._create_safety_snapshot_from_payload(payload)
                _logger.info(
                    "dh_config: respaldo de seguridad pre-restauración creado: %s (ID %d).",
                    safety_snapshot.name,
                    safety_snapshot.id,
                )

            params_data = payload.get("params") or {}
            global_data = payload.get("global_settings") or {}
            company_data = payload.get("company_settings") or {}
            rental_data = payload.get("rental_defaults") or {}
            rental_global_data = rental_data.get("global") or {}
            rental_companies_data = rental_data.get("companies") or {}
            meta_companies = (payload.get("meta") or {}).get("companies") or {}

            skipped = []
            restored_params = {}
            restored_global = {}
            restored_companies = {}
            restored_rental_defaults = []

            # Precargar compañías existentes y estados de módulos propietarios (sin N+1).
            candidate_company_ids = set()
            for raw_map in (company_data, rental_companies_data, meta_companies):
                for cid_str in raw_map:
                    cid = self._parse_company_id(cid_str)
                    if cid:
                        candidate_company_ids.add(cid)
            existing_companies = (
                {
                    comp.id: comp
                    for comp in self.env["res.company"].sudo().browse(sorted(candidate_company_ids)).exists()
                }
                if candidate_company_ids
                else {}
            )

            owner_modules = set()
            for key, entry in params_data.items():
                if not isinstance(entry, dict):
                    continue
                owner = entry.get("owner_module") or PARAM_OWNER_MODULES.get(key)
                if owner:
                    owner_modules.add(owner)
            module_states = (
                self.profile_id._get_module_states_map(tuple(owner_modules))
                if owner_modules
                else {}
            )

            # Determinar compañía ancla para ajustes globales.
            anchor_company = False
            for raw_map in (company_data, rental_companies_data, meta_companies):
                for cid_str in raw_map:
                    cid = self._parse_company_id(cid_str)
                    if cid and cid in existing_companies:
                        anchor_company = existing_companies[cid]
                        break
                if anchor_company:
                    break
            if not anchor_company:
                anchor_company = (
                    self.env.ref("base.main_company", raise_if_not_found=False)
                    or self.env.company
                )

            settings_model = self.env["res.config.settings"].sudo()
            settings_fields = settings_model._fields

            # 1. Ajustes globales (res.config.settings)
            # Se aplican antes de ir.config_parameter para evitar que set_values()
            # vuelva a crear o borre parámetros restaurados (p. ej. sale.automatic_invoice).
            global_vals = {}
            for field_name, entry in global_data.items():
                if not isinstance(entry, dict):
                    continue
                if field_name not in settings_fields:
                    skipped.append(field_name)
                    _logger.warning(
                        "dh_config (restauración): se omitió ajuste global '%s' porque "
                        "no existe en res.config.settings.",
                        field_name,
                    )
                    continue
                global_vals[field_name] = entry.get("value")
            if global_vals:
                settings_model.with_company(anchor_company).create({
                    "company_id": anchor_company.id,
                    **global_vals,
                }).set_values()
                restored_global.update(global_vals)
                _logger.info(
                    "dh_config (restauración): ajustes globales restaurados: %s.",
                    ", ".join(f"{key}={value!r}" for key, value in global_vals.items()),
                )

            # 2. Ajustes por compañía (res.config.settings)
            for cid_str, c_entry in company_data.items():
                cid = self._parse_company_id(cid_str)
                company = existing_companies.get(cid) if cid else None
                if not company:
                    skipped.append(f"company:{cid_str}")
                    _logger.warning(
                        "dh_config (restauración): se omitió compañía ID '%s' porque ya no existe.",
                        cid_str,
                    )
                    continue
                if not isinstance(c_entry, dict):
                    continue
                c_vals = {}
                for field_name, entry in (c_entry.get("values") or {}).items():
                    if not isinstance(entry, dict):
                        continue
                    if field_name not in settings_fields:
                        skipped.append(f"{company.id}:{field_name}")
                        _logger.warning(
                            "dh_config (restauración): se omitió '%s' en compañía '%s' porque "
                            "no existe en res.config.settings.",
                            field_name,
                            company.name,
                        )
                        continue
                    c_vals[field_name] = entry.get("value")
                if c_vals:
                    settings_model.with_company(company).create({
                        "company_id": company.id,
                        **c_vals,
                    }).set_values()
                    restored_companies[str(company.id)] = c_vals
                    _logger.info(
                        "dh_config (restauración): ajustes restaurados en compañía '%s': %s.",
                        company.name,
                        ", ".join(f"{key}={value!r}" for key, value in c_vals.items()),
                    )

            # 3. Parámetros del sistema (ir.config_parameter)
            icp = self.env["ir.config_parameter"].sudo()
            for key, entry in params_data.items():
                if not isinstance(entry, dict):
                    continue
                owner_module = entry.get("owner_module") or PARAM_OWNER_MODULES.get(key)
                if owner_module and module_states.get(owner_module) != "installed":
                    skipped.append(key)
                    _logger.warning(
                        "dh_config (restauración): se omitió parámetro '%s' porque el módulo "
                        "'%s' no está instalado.",
                        key,
                        owner_module,
                    )
                    continue
                if entry.get("exists"):
                    val = entry.get("value")
                    icp.set_param(key, val)
                    restored_params[key] = val
                    _logger.info("dh_config (restauración): parámetro restaurado %s=%r.", key, val)
                else:
                    icp.set_param(key, False)
                    restored_params[key] = False
                    _logger.info(
                        "dh_config (restauración): parámetro eliminado (no existía) %s.",
                        key,
                    )

            # 4. Valores predeterminados (ir.default) de Alquiler en product.template (precargados en lote)
            product_fields = self.env["product.template"]._fields
            ir_default = self.env["ir.default"].sudo()

            rental_fields_to_preload = list(rental_global_data.keys())
            rental_company_keys = [False] if rental_global_data else []
            for cid_str, r_entries in rental_companies_data.items():
                cid = self._parse_company_id(cid_str)
                if cid in existing_companies and isinstance(r_entries, dict):
                    rental_fields_to_preload.extend(r_entries.keys())
                    rental_company_keys.append(cid)
            existing_rental_defaults = self._preload_ir_defaults(
                "product.template",
                [fname for fname in rental_fields_to_preload if fname in product_fields],
                rental_company_keys,
            )

            def _restore_rental_scope(entries, company_id, scope_key):
                for field_name, entry in entries.items():
                    if not isinstance(entry, dict):
                        continue
                    if field_name not in product_fields:
                        skipped.append(f"{scope_key}:product.template.{field_name}")
                        _logger.warning(
                            "dh_config (restauración): se omitió default product.template.%s "
                            "(%s) porque el campo no existe.",
                            field_name,
                            scope_key,
                        )
                        continue
                    if entry.get("exists"):
                        val = entry.get("value")
                        ir_default.set("product.template", field_name, val, company_id=company_id)
                        desc = f"{scope_key}:product.template.{field_name}={val!r}"
                        restored_rental_defaults.append(desc)
                        _logger.info("dh_config (restauración): default restaurado %s.", desc)
                    else:
                        existing_def = existing_rental_defaults.pop((field_name, company_id), None)
                        if existing_def:
                            existing_def.unlink()
                        desc = f"{scope_key}:product.template.{field_name}=(eliminado)"
                        restored_rental_defaults.append(desc)
                        _logger.info("dh_config (restauración): default eliminado %s.", desc)

            if rental_global_data:
                _restore_rental_scope(rental_global_data, False, "global")

            for cid_str, r_entries in rental_companies_data.items():
                cid = self._parse_company_id(cid_str)
                company = existing_companies.get(cid) if cid else None
                if not company:
                    skipped.append(f"rental_company:{cid_str}")
                    _logger.warning(
                        "dh_config (restauración): se omitieron defaults de Alquiler para "
                        "compañía ID '%s' porque ya no existe.",
                        cid_str,
                    )
                    continue
                if isinstance(r_entries, dict):
                    _restore_rental_scope(r_entries, company.id, f"company_{company.id}")

            return {
                "safety_snapshot_id": safety_snapshot.id if safety_snapshot else False,
                "restored_params": restored_params,
                "restored_global": restored_global,
                "restored_companies": restored_companies,
                "restored_rental_defaults": restored_rental_defaults,
                "skipped": skipped,
            }

        result, messages = self.profile_id._run_with_logging(_do_restore)
        summary_lines = [
            _("Parámetros restaurados: %d") % len(result["restored_params"]),
            _("Ajustes globales restaurados: %d") % len(result["restored_global"]),
            _("Compañías restauradas: %d") % len(result["restored_companies"]),
            _("Defaults de Alquiler procesados: %d") % len(result["restored_rental_defaults"]),
        ]
        if result["safety_snapshot_id"]:
            summary_lines.append(
                _("Respaldo de seguridad creado: ID %d") % result["safety_snapshot_id"]
            )
        if result["skipped"]:
            summary_lines.append(
                _("Omitidos (%d): %s") % (len(result["skipped"]), ", ".join(result["skipped"]))
            )

        self.write({
            "restored_date": fields.Datetime.now(),
            "restored_user_id": self.env.user.id,
            "restored_summary": "\n".join(summary_lines),
        })
        self.profile_id._append_execution_log(
            _("Restauración de respaldo: %s") % self.name,
            messages,
        )
        return result

    def action_restore(self):
        self.ensure_one()
        self._ensure_admin()
        self.restore_snapshot(create_safety_snapshot=True)
        return {"type": "ir.actions.client", "tag": "reload"}
