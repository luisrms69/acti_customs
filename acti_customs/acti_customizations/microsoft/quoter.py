# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Selector/cotizador Microsoft dentro de Quotation (ADR-0003).

Selecciona entre los `Item` del catálogo Microsoft (item_group "Licenciamiento Microsoft") y agrega
el Item existente a una Quotation Draft. NO consulta `Microsoft Offer` (eliminado). NO crea Items.

Costo: NO se recalcula en runtime (la regla /12 se aplicó en el sync y vive en Item Price). El costo
para la venta se obtiene de la infraestructura de costo de ERPNext a través del resolver genérico de
`erpnext_proposals` (Item Price + FX por fecha/moneda). Aquí solo queda la regla comercial de margen
bruto: `precio = ROUNDUP(costo / (1 - margen), 2)`.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from acti_customs.acti_customizations.microsoft.keys import (
	build_display_name,
	friendly_billing,
	friendly_term,
	is_trial_offer,
)
from acti_customs.acti_customizations.microsoft.materializer import (
	ITEM_GROUP,
	STOCK_UOM,
	periodicity_from_ms,
)

# Orden de resolución (dimensiones). product_id/sku_id colapsan solos salvo ambigüedad real.
SELECT_ORDER = (
	"product_title",
	"product_id",
	"sku_title",
	"sku_id",
	"term_duration",
	"billing_plan",
	"segment",
)
VISIBLE_FIELDS = ("product_title", "sku_title", "term_duration", "billing_plan", "segment")
REQUIRED_ITEMS_FIELD = "required_items"

# Código de source del resolver de erpnext_proposals para "Item comprable sin fuente de costo".
SRC_SIN_COSTO = "sin_costo"

# Dimensión del selector -> campo real en Item.
_ITEM_FIELD = {
	"product_title": "ms_product_title",
	"product_id": "ms_product_id",
	"sku_title": "ms_sku_title",
	"sku_id": "ms_sku_id",
	"term_duration": "ms_term_duration",
	"billing_plan": "ms_billing_plan",
	"segment": "ms_segment",
}

_LABELS = {
	"product_title": "Producto",
	"product_id": "Product Id",
	"sku_title": "SKU",
	"sku_id": "Sku Id",
	"term_duration": "Compromiso",
	"billing_plan": "Facturacion",
	"segment": "Segmento",
}


class QuoterError(frappe.ValidationError):
	pass


def _value_label(field, value):
	if field == "term_duration":
		return friendly_term(value)
	if field == "billing_plan":
		return friendly_billing(value)
	return value


def _display_labels(term_duration, billing_plan, segment, tags=None):
	if is_trial_offer(term_duration, billing_plan, tags):
		return "Prueba 1 mes", ""
	return friendly_term(term_duration), friendly_billing(billing_plan)


def _candidates(selected):
	"""Items Microsoft NCE activos que cumplen la selección parcial (identidad por item_code).

	Mismo criterio NCE que el sync (`_plan`): solo Items con `ms_product_id` set. Items legacy/manuales
	del mismo Item Group pero SIN `ms_product_id` NO son ofertas Microsoft NCE y quedan fuera del selector.
	"""
	filters = {
		"item_group": ITEM_GROUP,
		"disabled": 0,
		"ms_catalog_active": 1,
		"ms_product_id": ["is", "set"],
	}
	for k, v in (selected or {}).items():
		if k in _ITEM_FIELD and v not in (None, ""):
			filters[_ITEM_FIELD[k]] = v
	return frappe.get_all(
		"Item",
		filters=filters,
		fields=[
			"name",
			"item_name",
			"ms_product_title",
			"ms_product_id",
			"ms_sku_title",
			"ms_sku_id",
			"ms_term_duration",
			"ms_billing_plan",
			"ms_segment",
		],
	)


def _dim(item, field):
	"""Valor de una dimensión del selector para un Item."""
	return item.get(_ITEM_FIELD[field]) or ""


def _item_summary(item):
	compromiso, facturacion = _display_labels(
		item["ms_term_duration"], item["ms_billing_plan"], item["ms_segment"]
	)
	return {
		"offer_key": item["name"],  # identidad = item_code
		"item": item["name"],
		"item_code": item["name"],
		"product_title": item["ms_product_title"],
		"sku_title": item["ms_sku_title"],
		"term_duration": item["ms_term_duration"],
		"billing_plan": item["ms_billing_plan"],
		"segment": item["ms_segment"],
		"compromiso": compromiso,
		"facturacion": facturacion,
		"is_trial": is_trial_offer(item["ms_term_duration"], item["ms_billing_plan"]),
		"display": item["item_name"]
		or build_display_name(
			item["ms_sku_title"], item["ms_term_duration"], item["ms_billing_plan"], item["ms_segment"]
		),
	}


def next_step(selected):
	"""Resolución progresiva (lógica pura sobre Item)."""
	selected = dict(selected or {})
	cands = _candidates(selected)
	if not cands:
		return {"error": "No hay licencias que coincidan con la seleccion."}
	for field in SELECT_ORDER:
		if selected.get(field) not in (None, ""):
			continue
		values = sorted({_dim(c, field) for c in cands})
		if len(values) == 1:
			selected[field] = values[0]
			cands = [c for c in cands if _dim(c, field) == values[0]]
			continue
		if field not in VISIBLE_FIELDS:
			# disambiguador interno (product_id/sku_id) ambiguo: se DIFIERE (el GUI no lo presenta);
			# no bloquea ni filtra — las dimensiones visibles terminan de fijar la oferta.
			continue
		return {
			"field": field,
			"label": _LABELS.get(field, field),
			"options": [{"value": v, "label": _value_label(field, v)} for v in values],
			"selected": selected,
		}
	if len(cands) != 1:
		return {"error": f"Seleccion ambigua: {len(cands)} licencias resuelven la misma identidad."}
	return {"resolved": _item_summary(cands[0]), "selected": selected}


def resolve_path(selected):
	"""Resolución progresiva CON selecciones editables (ver detalle en la versión previa).

	`product_id`/`sku_id` NO son dimensiones visibles del GUI: son disambiguadores internos que
	"colapsan solos salvo ambigüedad real". Cuando colapsan a un único valor se aplican como filtro;
	cuando quedan ambiguos NO generan un paso (el GUI no puede presentarlos) ni detienen la resolución:
	se DIFIEREN y las dimensiones visibles (compromiso/facturación/segmento) terminan de fijar la oferta.
	"""
	sel = dict(selected or {})
	running = {}
	steps = []
	for field in SELECT_ORDER:
		cands = _candidates(running)
		if not cands:
			return {
				"steps": steps,
				"selected": running,
				"error": "No hay licencias que coincidan con la seleccion.",
			}
		values = sorted({_dim(c, field) for c in cands})
		chosen = sel.get(field)
		if chosen not in values:
			chosen = values[0] if len(values) == 1 else None
		if field not in VISIBLE_FIELDS:
			# disambiguador interno (product_id/sku_id): filtra solo si colapsa; si es ambiguo, difiere.
			if len(values) == 1:
				running[field] = values[0]
			continue
		steps.append(
			{
				"field": field,
				"label": _LABELS.get(field, field),
				"options": [{"value": v, "label": _value_label(field, v)} for v in values],
				"value": chosen,
				"ambiguous": chosen is None,
			}
		)
		if chosen is None:
			return {"steps": steps, "selected": running}
		running[field] = chosen
	cands = _candidates(running)
	if len(cands) != 1:
		return {"steps": steps, "selected": running, "error": f"Seleccion ambigua: {len(cands)} licencias."}
	return {"steps": steps, "selected": running, "resolved": _item_summary(cands[0])}


# --- Pricing (margen bruto custom; el costo llega ya resuelto) -----------------


def require_whole_qty(qty):
	"""Cantidad ENTERA para licencias Microsoft (no fracciones). Devuelve el entero validado.

	Guard específico del cotizador Microsoft (NO una validación global de UOM): `E48 - Servicio` es
	compartida por servicios que sí admiten fracciones, así que no se marca whole-number globalmente.
	La regla "sin fracciones" aplica solo a las ofertas Microsoft, en los entry points de este módulo.
	"""
	q = flt(qty)
	if q <= 0:
		raise QuoterError("La cantidad debe ser mayor a 0.")
	if q != int(q):
		raise QuoterError(
			"Las licencias Microsoft no admiten cantidades fraccionarias; use un numero entero."
		)
	return int(q)


def roundup2(value):
	"""ROUNDUP a 2 decimales (siempre hacia arriba).

	Delegado al motor económico genérico de ``erpnext_proposals`` (fuente única del redondeo comercial;
	ADR-0038). Import diferido: preserva la independencia de acti en tiempo de import."""
	from erpnext_proposals.erpnext_proposals.utils.configurator import roundup2 as _roundup2

	return _roundup2(value)


def compute_unit_price(cost, margin_fraction):
	"""Precio de venta por margen BRUTO, delegado al motor económico genérico de ``erpnext_proposals``
	(«un costo, un origen»; ADR-0038): ``precio = ROUNDUP(costo / (1 - margen), 2)``. El guard previo de
	``price_summary`` mantiene ``margin_fraction`` en ``[0, 1)``."""
	from erpnext_proposals.erpnext_proposals.utils.configurator import price_from_cost_and_margin

	return price_from_cost_and_margin(cost, margin_fraction)


def capture_profile():
	"""Handler declarativo del perfil de captura «catálogo externo» del catálogo Microsoft (ADR-0038).

	Lo consume ``erpnext_proposals`` por el hook ``proposal_capture_profiles``
	(``get_capture_profile_handlers``): erpnext_proposals permanece genérico (no conoce el catálogo) y acti
	aporta la identidad del catálogo (Item Group) y el punto de entrada de captura en cliente — el mismo
	diálogo que ya usa el botón del cotizador (``acti_customs.ms.open_dialog``)."""
	from erpnext_proposals.erpnext_proposals.utils.configurator import PROFILE_EXTERNAL

	return {
		"profile": PROFILE_EXTERNAL,
		"item_group": ITEM_GROUP,
		"label": _("Cotizador Microsoft"),
		"client_handler": "acti_customs.ms.open_dialog",
	}


def commitment_cycles(term_duration, billing_plan):
	"""Nº de CICLOS de facturación en el compromiso = `commitment_months / interval_months`.
	Ej.: 12m mensual→12, 12m anual→1, 36m anual→3, 36m trienal→1. `one_time`/sin compromiso → 1.
	`interval_months` = (12 si la cadencia es anual, 1 si mensual) x `interval_count`."""
	behavior, interval, interval_count, commitment_months = periodicity_from_ms(term_duration, billing_plan)
	if behavior != "recurring" or not commitment_months:
		return 1
	interval_months = (12 if interval == "Year" else 1) * (interval_count or 1)
	if interval_months <= 0:
		return 1
	return max(1, round(flt(commitment_months) / interval_months))


def cycles_for_duration(contract_months, billing_plan):
	"""Inc-03: nº de CICLOS de facturación en una DURACIÓN contractual dada, independiente del término del SKU.
	``cycles = round(contract_months / interval_months)`` con la MISMA cadencia de facturación que usa
	``commitment_cycles``. Ej.: 36m anual→3, 36m mensual→36, 12m anual→1. `one_time`/sin facturación periódica
	o sin duración → 1. Cuando ``contract_months`` == término del SKU, devuelve lo mismo que ``commitment_cycles``
	(por eso el default conserva el comportamiento actual)."""
	behavior, interval, interval_count, _commit = periodicity_from_ms("P1Y", billing_plan)
	if behavior != "recurring" or not contract_months:
		return 1
	interval_months = (12 if interval == "Year" else 1) * (interval_count or 1)
	if interval_months <= 0:
		return 1
	return max(1, round(flt(contract_months) / interval_months))


def price_summary(summary, cost, qty, margin_pct, contract_months=None):
	"""Resumen de precio a partir de un COSTO ya resuelto (en la moneda de la Quotation).

	`summary` es el dict de `_item_summary`. `cost` viene del resolver de costo (Item Price + FX),
	NO se recalcula aquí (semántica de catálogo = POR PERIODO, intacta). `margin_pct` es porcentaje.
	Regla de precio por periodo: ROUNDUP(costo/(1-margen),2). El `price_unit` que va a la Quotation es
	**CONTRACTUAL** = precio por periodo x ciclos del compromiso (ADR-0028); la cantidad = licencias reales.
	El motor económico distribuye ese importe contractual por periodos. `margin_pct` es invariante (precio y
	costo se escalan por los mismos ciclos).
	"""
	qty = flt(qty)
	margin_pct = flt(margin_pct)
	if qty <= 0:
		raise QuoterError("La cantidad debe ser mayor a 0.")
	if margin_pct < 0 or margin_pct >= 100:
		raise QuoterError("El margen debe ser >= 0 y < 100%.")
	cost = flt(cost)
	price_per_period = compute_unit_price(cost, margin_pct / 100.0)
	# Inc-03: DURACIÓN contractual del licenciamiento (meses), independiente del término del SKU y del plazo del
	# proyecto. Default = término del SKU (sin cambio de comportamiento). Si la preventa captura otra duración,
	# los ciclos —y por tanto el precio contractual y el compromiso de la línea— se escalan a esa duración.
	behavior, interval, interval_count, _commit = periodicity_from_ms(
		summary.get("term_duration"), summary.get("billing_plan")
	)
	sku_term_months = cint(_commit)  # término propio del SKU en meses (P1Y→12, P3Y→36; 0 si one_time)
	eff_months = cint(contract_months) if contract_months else sku_term_months
	if eff_months and eff_months > 0:
		cycles = cycles_for_duration(eff_months, summary.get("billing_plan"))
	else:
		cycles = commitment_cycles(summary.get("term_duration"), summary.get("billing_plan"))
	price_unit = roundup2(price_per_period * cycles)  # precio unitario CONTRACTUAL
	return {
		"item": summary["item"],
		"display": summary["display"],
		"sku_title": summary["sku_title"],
		"compromiso": summary["compromiso"],
		"facturacion": summary["facturacion"],
		"is_trial": summary["is_trial"],
		"segment": summary["segment"],
		"qty": qty,
		"cycles": cycles,
		# Inc-03: duración contractual efectiva + término del SKU (para el default del formulario) + snapshot
		# económico (comportamiento/cadencia) derivado de los atributos Microsoft, para que la línea marque la
		# excepción comercial cuando la duración difiere del término del SKU.
		"contract_months": eff_months,
		"sku_term_months": sku_term_months,
		"economic_behavior": behavior or "",
		"billing_interval": interval or "",
		"billing_interval_count": cint(interval_count),
		"cost_unit": round(cost, 4),  # costo POR PERIODO (catálogo, intacto)
		"cost_unit_contractual": round(cost * cycles, 4),
		"margin_pct": margin_pct,
		"price_per_period": price_per_period,  # precio unitario POR PERIODO (transparencia/PF)
		"price_unit": price_unit,  # precio unitario CONTRACTUAL → rate de la Quotation
		"amount": round(price_unit * qty, 2),  # valor contractual de la línea
	}


def _load_valid_item(item_code):
	"""Carga y valida que el item_code sea un Item Microsoft activo (fail-closed)."""
	if not frappe.db.exists("Item", item_code):
		raise QuoterError(f"Item inexistente: {item_code!r}")
	vals = frappe.db.get_value(
		"Item", item_code, ["item_group", "disabled", "ms_catalog_active"], as_dict=True
	)
	if vals.item_group != ITEM_GROUP:
		raise QuoterError(f"El Item {item_code!r} no pertenece al catalogo Microsoft.")
	if vals.disabled:
		raise QuoterError(f"El Item {item_code!r} esta deshabilitado.")
	# Guard de retiro comercial: no se puede AGREGAR una oferta retirada a una cotizacion (ni via UI
	# ni por llamada directa). NO afecta la facturacion de compromisos existentes: esos flujos nativos
	# (conversion/facturacion) no pasan por aqui y el Item sigue habilitado (disabled=0).
	if not vals.ms_catalog_active:
		raise QuoterError(
			f"El Item {item_code!r} fue retirado del catalogo Microsoft (no disponible para cotizar). "
			f"Los compromisos existentes se pueden seguir facturando normalmente."
		)
	return item_code


def _summary_for(item_code):
	item = frappe.db.get_value(
		"Item",
		item_code,
		[
			"name",
			"item_name",
			"ms_product_title",
			"ms_product_id",
			"ms_sku_title",
			"ms_sku_id",
			"ms_term_duration",
			"ms_billing_plan",
			"ms_segment",
		],
		as_dict=True,
	)
	return _item_summary(item)


def _get_resolver():
	"""Devuelve el resolver de costo genérico de erpnext_proposals (indirección testeable)."""
	from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost

	return resolve_external_cost


def resolve_cost(item_code, transaction_date, currency, company):
	"""FRONTERA con el resolver genérico de erpnext_proposals (Item Price + FX por fecha).

	acti_customs NO reimplementa selección de Price List, FX ni consulta Currency Exchange: delega en
	`resolve_external_cost(item, uom, transaction_date, company, target_currency)` y usa `ec.amount`
	(el costo externo expresado en la moneda de la Quotation). Fail-closed sin degradar a 0 cuando el
	costo es irresoluble (`amount is None`: `sin_tipo_cambio` / `ambiguo_price_list`). `sin_costo` /
	`no_purchase` devuelven 0 legítimo (p. ej. Trial). Devuelve el costo por unidad en `currency`.
	"""
	try:
		resolver = _get_resolver()
	except ImportError as exc:
		raise QuoterError(
			"Resolucion de costo pendiente: erpnext_proposals no esta instalado en este site."
		) from exc
	ec = resolver(
		item_code,
		uom=STOCK_UOM,
		transaction_date=transaction_date,
		company=company,
		target_currency=currency,
	)
	if ec.amount is None:
		# sin_tipo_cambio / ambiguo_price_list: irresoluble → fail-closed, NO se degrada a 0.
		raise QuoterError(
			f"Costo externo irresoluble ({ec.source}) para {item_code!r} en {currency}: "
			f"revise tipo de cambio / Price List de compra. No se degrada a 0."
		)
	if ec.source == SRC_SIN_COSTO:
		# El resolver ya distingue precio-0 (buying_item_price, costo 0 válido, p. ej. Trial) de
		# SIN precio (sin_costo). 'sin_costo' = Item comprable sin fuente de costo → fail-closed:
		# nunca cotizar aplicando margen sobre 0 (posible licencia mal sincronizada).
		raise QuoterError(
			f"Item comprable {item_code!r} sin fuente de costo (sin_costo): fail-closed. "
			f"No se cotiza sobre costo 0 (revise el Buying Item Price / sincronizacion del catalogo)."
		)
	# buying_item_price (incluye 0 legítimo, p. ej. Trial), no_purchase, last_purchase_rate, valuation_rate.
	return flt(ec.amount)


# --- API whitelisted (para el diálogo en Quotation) ---------------------------


DEFAULT_QUOTE_CURRENCY_FALLBACK = "USD"


@frappe.whitelist()
def get_default_quote_currency():
	"""Moneda predeterminada del cotizador Microsoft (configurable en 'Microsoft Catalog Sync').

	Fuente única: el campo `default_quote_currency` del Single. Fallback a USD (≈98.7% del
	licenciamiento NCE se factura en USD) si no está configurada. NO cambia la moneda de ningún
	documento por sí misma; el JS la aplica solo al iniciar una Quotation nueva y sin líneas.
	"""
	cur = frappe.db.get_single_value("Microsoft Catalog Sync", "default_quote_currency")
	return cur or DEFAULT_QUOTE_CURRENCY_FALLBACK


# --- Incremento de costo por proveedor alternativo (ADR-0006) -----------------
# El cliente usa ocasionalmente un proveedor alternativo de licencias con un costo SUPERIOR. El cotizador
# permite, POR RENGLÓN, marcar "proveedor alternativo" y aplicar un % de incremento sobre el costo ORIGINAL
# del catálogo (una sola vez, NO acumulativo). El costo ajustado se asigna a los campos EXISTENTES
# `proposal_frozen_cost_*` de erpnext_proposals (sin Custom Fields nuevos) con un `source` marcador, de modo
# que el guardado/versionamiento/formalización lo PRESERVEN (el materializador force=False salta las filas ya
# marcadas) y solo una sincronización explícita de costos (force) lo sustituya por el costo del catálogo.

DEFAULT_ALT_SURCHARGE_FALLBACK = 0.0
# `source` marcador del costo congelado ajustado: deja traza del origen (proveedor alternativo Microsoft NCE)
# y actúa como marcador de "ya materializado" para el resolver genérico de erpnext_proposals.
MS_ALT_FROZEN_SOURCE = "microsoft_nce_alt"


@frappe.whitelist()
def get_default_alt_supplier_surcharge_pct():
	"""% de incremento por proveedor alternativo predeterminado (configurable en 'Microsoft Catalog Sync').

	Fuente única: el campo `alt_supplier_surcharge_pct` del Single; fallback 0.0 si no está configurado. Es
	solo el VALOR INICIAL que el cotizador propone por renglón; el usuario puede ajustarlo por licencia.
	"""
	val = frappe.db.get_single_value("Microsoft Catalog Sync", "alt_supplier_surcharge_pct")
	return flt(val) if val not in (None, "") else DEFAULT_ALT_SURCHARGE_FALLBACK


def _effective_surcharge_pct(alt_supplier, surcharge_pct):
	"""% efectivo a aplicar. 0 si el proveedor alternativo NO está activo. Si está activo y no se provee un
	%, cae al default configurado. Valida que no sea negativo (fail-closed)."""
	if not cint(alt_supplier):
		return 0.0
	pct = get_default_alt_supplier_surcharge_pct() if surcharge_pct in (None, "") else flt(surcharge_pct)
	if pct < 0:
		raise QuoterError("El incremento por proveedor alternativo no puede ser negativo.")
	return pct


def _surcharge_factor(pct):
	"""Factor multiplicativo (1 + pct/100), aplicado UNA sola vez sobre el costo original del catálogo."""
	return 1.0 + flt(pct) / 100.0


def resolve_frozen_cost_fields(item_code, transaction_date, company, surcharge_pct):
	"""Campos `proposal_frozen_cost_*` (moneda BASE de la Company) con el incremento aplicado sobre el costo
	ORIGINAL del catálogo. Reutiliza el resolver genérico de erpnext_proposals (SIN `target_currency` → base
	normalizada, idéntico a lo que materializa `_materialize_item_costs`) y conserva la trazabilidad ADR-0024:
	importe origen x factor, FX intacto, de modo que `rate == source_amount x exchange_rate` sigue cuadrando.
	Fail-closed si el costo base es irresoluble (no se degrada a 0)."""
	resolver = _get_resolver()
	ec = resolver(item_code, uom=STOCK_UOM, transaction_date=transaction_date, company=company)
	if ec.amount is None:
		raise QuoterError(
			f"Costo externo base irresoluble ({ec.source}) para {item_code!r}: revise tipo de cambio / "
			f"Price List de compra. No se aplica incremento sobre un costo indefinido."
		)
	factor = _surcharge_factor(surcharge_pct)
	src_amt = (flt(ec.source_amount) * factor) if ec.source_amount is not None else None
	return {
		"proposal_frozen_cost_rate": flt(ec.amount) * factor,
		"proposal_frozen_cost_source": MS_ALT_FROZEN_SOURCE,
		"proposal_frozen_cost_currency": ec.normalized_currency or "",
		"proposal_frozen_cost_source_amount": src_amt,
		"proposal_frozen_cost_source_currency": ec.source_currency or "",
		"proposal_frozen_cost_exchange_rate": ec.exchange_rate,
	}


@frappe.whitelist()
def get_next_options(selected: str | None = None):
	if isinstance(selected, str):
		selected = frappe.parse_json(selected) if selected else {}
	return next_step(selected or {})


@frappe.whitelist()
def get_selection_path(selected: str | None = None):
	if isinstance(selected, str):
		selected = frappe.parse_json(selected) if selected else {}
	return resolve_path(selected or {})


def _pricing_context(quotation=None, company=None, currency=None, transaction_date=None):
	"""(company, currency, transaction_date) para resolver el costo del preview.

	- Quotation PERSISTIDA (existe en BD) → se deriva de la BD (comportamiento v0.3.0, back-compat).
	- Quotation NUEVA/sin guardar (no existe en BD) → se usa el contexto EXPLÍCITO del formulario.
	Fail-closed: si falta cualquiera de los tres, error (nunca se degrada el costo por contexto ausente).
	"""
	if quotation and frappe.db.exists("Quotation", quotation):
		q = frappe.db.get_value(
			"Quotation", quotation, ["company", "currency", "transaction_date"], as_dict=True
		)
		company, currency, transaction_date = q.company, q.currency, q.transaction_date
	if not (company and currency and transaction_date):
		raise QuoterError("Falta contexto (company, currency y transaction_date) para resolver el costo.")
	return company, currency, transaction_date


@frappe.whitelist()
def get_price_preview(
	offer_key: str,
	qty: float,
	margin_pct: float,
	quotation: str | None = None,
	company: str | None = None,
	currency: str | None = None,
	transaction_date: str | None = None,
	alt_supplier: int = 0,
	surcharge_pct: float | None = None,
	contract_months: int | None = None,
):
	"""Preview de precio. Deriva el contexto (moneda/fecha/company) de la Quotation PERSISTIDA o, si es
	NUEVA/sin guardar, del contexto EXPLÍCITO del formulario. Fail-closed si falta contexto. Sigue
	llamando exactamente a resolve_cost + price_summary (misma y única lógica económica).

	Proveedor alternativo (ADR-0006): si `alt_supplier`, aplica el % de incremento sobre el costo ORIGINAL
	del catálogo ANTES de calcular el precio de venta (así precio y rentabilidad consideran el costo
	ajustado). Devuelve además `frozen_cost` (campos `proposal_frozen_cost_*` en moneda base) para que la
	ruta de Quotation NUEVA (alta cliente) fije el costo congelado en la fila antes del primer guardado."""
	item_code = _load_valid_item(offer_key)
	company, currency, transaction_date = _pricing_context(quotation, company, currency, transaction_date)
	pct = _effective_surcharge_pct(alt_supplier, surcharge_pct)
	cost = resolve_cost(item_code, transaction_date, currency, company)
	summary = price_summary(
		_summary_for(item_code),
		cost * _surcharge_factor(pct),
		qty,
		margin_pct,
		contract_months=contract_months,
	)
	summary["alt_supplier"] = bool(pct)
	summary["surcharge_pct"] = pct
	summary["cost_unit_catalog"] = round(cost, 4)  # costo por periodo SIN incremento (transparencia)
	if pct:
		summary["frozen_cost"] = resolve_frozen_cost_fields(item_code, transaction_date, company, pct)
	return summary


@frappe.whitelist()
def add_license_to_quotation(
	quotation: str,
	offer_key: str,
	qty: float,
	margin_pct: float,
	alt_supplier: int = 0,
	surcharge_pct: float | None = None,
	contract_months: int | None = None,
):
	"""Destino VENTA: agrega el Item Microsoft como línea Quotation Item con rate calculado.

	Proveedor alternativo (ADR-0006): si `alt_supplier`, el precio se calcula sobre el costo ORIGINAL del
	catálogo incrementado, y el costo ajustado se asigna a los campos EXISTENTES `proposal_frozen_cost_*`
	de la fila ANTES de guardar. Como quedan con `source` marcado, el materializador de erpnext_proposals
	(`_materialize_item_costs`, force=False) los PRESERVA en este y en los guardados posteriores; solo una
	sincronización explícita de costos (force) los sustituye por el costo vigente del catálogo."""
	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("write")
	if q.docstatus != 0:
		raise QuoterError("La Quotation no esta en Draft.")
	qty = require_whole_qty(qty)
	item_code = _load_valid_item(offer_key)
	pct = _effective_surcharge_pct(alt_supplier, surcharge_pct)
	cost = resolve_cost(item_code, q.transaction_date, q.currency, q.company)
	summary = price_summary(
		_summary_for(item_code),
		cost * _surcharge_factor(pct),
		qty,
		margin_pct,
		contract_months=contract_months,
	)
	row = q.append("items", {"item_code": item_code, "qty": summary["qty"], "rate": summary["price_unit"]})
	if pct:
		# Costo ajustado congelado (moneda base) ANTES del save → el marcador hace que el materializador
		# force=False lo preserve en vez de re-resolver el costo del catálogo.
		for field, value in resolve_frozen_cost_fields(item_code, q.transaction_date, q.company, pct).items():
			row.set(field, value)
	# Inc-03: si la duración contractual difiere del término propio del SKU, fijar el compromiso de la línea
	# como EXCEPCIÓN comercial para que la materialización económica de erpnext_proposals lo PRESERVE (no lo
	# re-derive al término del SKU). Reusa el helper genérico; sin él (erpnext_proposals ausente) se omite.
	if cint(summary.get("contract_months")) and cint(summary.get("contract_months")) != cint(
		summary.get("sku_term_months")
	):
		try:
			from erpnext_proposals.erpnext_proposals.utils.quotation import apply_line_commitment_exception

			apply_line_commitment_exception(row, q.company, summary.get("contract_months"))
		except ImportError:
			pass
	q.save()
	summary["quotation"] = q.name
	summary["destination"] = "sale"
	summary["alt_supplier"] = bool(pct)
	summary["surcharge_pct"] = pct
	return summary


def build_required_row(item_code, qty):
	"""Fila para required_items: SOLO item/qty/uom (fieldnames reales de Proposal Required Item)."""
	uom = frappe.db.get_value("Item", item_code, "stock_uom")
	return {"item": item_code, "qty": flt(qty), "uom": uom}


@frappe.whitelist()
def add_license_as_cost(quotation: str, offer_key: str, qty: float):
	"""Destino COSTO: agrega el Item Microsoft a required_items (item/qty/uom). Sin costo/precio/margen.

	El costo y el análisis económico los resuelve erpnext_proposals (fuente única: Item Price + FX).
	"""
	qty = require_whole_qty(qty)
	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("write")
	if q.docstatus != 0:
		raise QuoterError("La Quotation no esta en Draft.")
	if not q.meta.has_field(REQUIRED_ITEMS_FIELD):
		raise QuoterError(
			"Esta Quotation no tiene la tabla de Items requeridos (requiere erpnext_proposals)."
		)
	item_code = _load_valid_item(offer_key)
	q.append(REQUIRED_ITEMS_FIELD, build_required_row(item_code, qty))
	q.save()
	return {"item": item_code, "qty": qty, "destination": "cost", "quotation": q.name}
