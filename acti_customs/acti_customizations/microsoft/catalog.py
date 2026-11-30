# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Lectura y validacion del Excel del catalogo Microsoft (precio vigente NCE).

Solo lee/valida el archivo; no toca base de datos. Fail-closed ante archivo mal
formado (hoja o columnas requeridas ausentes): no se hace carga parcial silenciosa.
"""

import re

import openpyxl

# Hoja de referencia histórica (NCE enero MX). YA NO se exige esta hoja en concreto: el catálogo de cada
# mes trae otra (Feb_…, Mar_…). Se conserva como valor legado para compatibilidad de los tests y como
# ejemplo en la ayuda de la consola. La selección real de hoja la hace `resolve_sheet` (ADR-0005 §4).
SHEET = "Jan_NCE_LicenseBasedPL_GA_MX"

# Patrón de las hojas mensuales del price list NCE License-Based de Microsoft para México:
# `<Mes>_NCE_LicenseBasedPL_GA_MX` (p. ej. Jan_/Feb_/Mar_…). Se usa para auto-detectar la hoja sin
# hardcodear el mes (ADR-0005 §4, deficiencia F). Fail-closed si 0 o >1 coinciden y no se declaró hoja.
SHEET_PATTERN = re.compile(r"^[A-Z][a-z]{2}_NCE_LicenseBasedPL_GA_MX$")

# Columnas requeridas (identidad + comercial + precio). Si falta alguna -> fail-closed.
REQUIRED_COLUMNS = (
	"ProductTitle",
	"ProductId",
	"SkuId",
	"SkuTitle",
	"TermDuration",
	"BillingPlan",
	"Segment",
	"Market",
	"Currency",
	"UnitPrice",
)
# Columnas opcionales que se leen si estan presentes. SkuDescription -> Item.description;
# UnitOfMeasure -> informativo (hoy vacio; el Item usa la UOM fiscal E48). ERP Price, PreviousValues,
# LastUpdatedDate NO se leen: son resultados/metadata del sistema viejo (ver ADR-0003).
OPTIONAL_COLUMNS = (
	"SkuDescription",
	"UnitOfMeasure",
	"EffectiveStartDate",
	"EffectiveEndDate",
	"Tags",
	"ChangeIndicator",
)


class CatalogError(Exception):
	"""El archivo del catalogo no es utilizable (estructura invalida)."""


def _cell(value):
	return "" if value is None else str(value).strip()


def _date(value):
	if value is None or value == "":
		return None
	# openpyxl con data_only devuelve datetime; tambien admite texto.
	text = value.isoformat() if hasattr(value, "isoformat") else str(value)
	return text[:10]


def _float(value):
	if value in (None, ""):
		return None
	try:
		return float(value)
	except TypeError, ValueError:
		return None


def resolve_sheet(sheetnames, sheet=None):
	"""Determina la hoja del catálogo a leer (pura; sin BD ni archivo). Fail-closed (ADR-0005 §4).

	- `sheet` declarada → debe existir en el archivo.
	- sin declarar → auto-detección por `SHEET_PATTERN`: exactamente 1 coincidencia la usa;
	  0 o >1 → `CatalogError` pidiendo declarar la hoja (nunca adivina ni elige en silencio).
	"""
	if sheet:
		if sheet not in sheetnames:
			raise CatalogError(f"El archivo no contiene la hoja declarada {sheet!r}. Hojas: {sheetnames}")
		return sheet
	matches = [n for n in sheetnames if SHEET_PATTERN.match(n or "")]
	if len(matches) == 1:
		return matches[0]
	if not matches:
		raise CatalogError(
			"No se encontro una hoja NCE (patron '<Mes>_NCE_LicenseBasedPL_GA_MX'). "
			f"Hojas del archivo: {sheetnames}. Declare la hoja a usar."
		)
	raise CatalogError(f"Hay varias hojas NCE candidatas: {matches}. Declare cual usar (fail-closed).")


def detect_sheet(path, sheet=None):
	"""Abre el .xlsx solo para resolver el nombre de hoja (lectura barata de metadatos)."""
	wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
	try:
		names = list(wb.sheetnames)
	finally:
		wb.close()
	return resolve_sheet(names, sheet)


def read_catalog(path, sheet=None):
	"""Lee el catalogo y devuelve (rows, header).

	`rows` es una lista de dicts (una por fila de datos) con las claves internas
	product_title, product_id, sku_id, sku_title, term_duration, billing_plan,
	segment, market, currency, unit_price, effective_start_date, effective_end_date,
	tags, change_indicator, y `_row` (numero de fila en el Excel, 1-based).

	`sheet`: nombre de hoja a leer. Si no se declara, se auto-detecta por `SHEET_PATTERN`
	(ADR-0005 §4). Lanza CatalogError si la hoja no se resuelve o falta alguna columna requerida.
	"""
	wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
	target = resolve_sheet(wb.sheetnames, sheet)  # CatalogError si no resuelve
	ws = wb[target]
	all_rows = list(ws.iter_rows(values_only=True))
	wb.close()
	if not all_rows:
		raise CatalogError("La hoja del catalogo esta vacia.")

	header = [str(c).strip() if c is not None else "" for c in all_rows[0]]
	pos = {name: header.index(name) for name in header if name}
	missing = [c for c in REQUIRED_COLUMNS if c not in pos]
	if missing:
		raise CatalogError(f"Faltan columnas requeridas en el catalogo: {missing}")

	def get(row, col):
		i = pos.get(col)
		return row[i] if (i is not None and i < len(row)) else None

	rows = []
	for n, row in enumerate(all_rows[1:], start=2):
		if row is None or all(c is None for c in row):
			continue
		rows.append(
			{
				"_row": n,
				"product_title": _cell(get(row, "ProductTitle")),
				"product_id": _cell(get(row, "ProductId")),
				"sku_id": _cell(get(row, "SkuId")),
				"sku_title": _cell(get(row, "SkuTitle")),
				"sku_description": _cell(get(row, "SkuDescription")) or None,
				"unit_of_measure": _cell(get(row, "UnitOfMeasure")) or None,
				"term_duration": _cell(get(row, "TermDuration")),
				"billing_plan": _cell(get(row, "BillingPlan")),
				"segment": _cell(get(row, "Segment")),
				"market": _cell(get(row, "Market")),
				"currency": _cell(get(row, "Currency")),
				"unit_price": _float(get(row, "UnitPrice")),
				"effective_start_date": _date(get(row, "EffectiveStartDate")),
				"effective_end_date": _date(get(row, "EffectiveEndDate")),
				"tags": _cell(get(row, "Tags")) or None,
				"change_indicator": _cell(get(row, "ChangeIndicator")) or None,
			}
		)
	return rows, header
