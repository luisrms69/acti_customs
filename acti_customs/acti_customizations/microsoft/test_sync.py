# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Tests del sincronizador nativo Excel -> Item + Item Price + Item Default (ADR-0003).

Module test. Genera .xlsx temporales con las columnas reales del catálogo NCE (incluida ERP Price,
para verificar que se IGNORA). Las pruebas de `apply` requieren una Company en el site (Item Default);
en un site pelón (CI sin setup wizard) se omiten y el pipeline se valida en un site configurado.
"""

import io
import os
import tempfile
from unittest import mock

import frappe
import openpyxl
from frappe.tests.utils import FrappeTestCase

from acti_customs.acti_customizations.microsoft import sync as sync_mod
from acti_customs.acti_customizations.microsoft.catalog import SHEET, CatalogError
from acti_customs.acti_customizations.microsoft.materializer import ITEM_GROUP, STOCK_UOM
from acti_customs.acti_customizations.microsoft.pricing import PRICE_LIST
from acti_customs.acti_customizations.microsoft.sync import (
	resolve_company,
	run_sync_from_single,
	sync_microsoft_catalog,
)
from acti_customs.acti_customizations.microsoft.test_materializer import _prereqs

COLUMNS = [
	"ChangeIndicator",
	"ProductTitle",
	"ProductId",
	"SkuId",
	"SkuTitle",
	"Publisher",
	"SkuDescription",
	"UnitOfMeasure",
	"TermDuration",
	"BillingPlan",
	"Market",
	"Currency",
	"UnitPrice",
	"EffectiveStartDate",
	"EffectiveEndDate",
	"Tags",
	"ERP Price",
	"Segment",
]
ROW_A = {
	"ProductTitle": "Office 365 E3",
	"ProductId": "PA",
	"SkuId": "1",
	"SkuTitle": "Sku A",
	"TermDuration": "P1Y",
	"BillingPlan": "Monthly",
	"Market": "MX",
	"Currency": "USD",
	"UnitPrice": 120,
	"EffectiveStartDate": "2026-01-01",
	"EffectiveEndDate": "9999-11-30",
	"Tags": "License",
	"ERP Price": 999.99,
	"Segment": "Commercial",
}
ROW_B = {
	"ProductTitle": "Office 365 E5",
	"ProductId": "PB",
	"SkuId": "2",
	"SkuTitle": "Sku B",
	"TermDuration": "P1Y",
	"BillingPlan": "Annual",
	"Market": "MX",
	"Currency": "USD",
	"UnitPrice": 200,
	"EffectiveStartDate": "2026-01-01",
	"EffectiveEndDate": "9999-11-30",
	"Tags": "License",
	"ERP Price": 888.88,
	"Segment": "Education",
}
CODE_A = "MS-PA-1-P1Y-Monthly-Commercial"
CODE_B = "MS-PB-2-P1Y-Annual-Education"


class TestSync(FrappeTestCase):
	def setUp(self):
		self._tmp = []
		self._cleanup()
		_prereqs()
		self._company = frappe.db.get_value("Company", {}, "name")
		self._has_company = bool(self._company)

	def tearDown(self):
		for p in self._tmp:
			if os.path.exists(p):
				os.remove(p)
		self._cleanup()

	def _cleanup(self):
		for name in frappe.get_all("Item Price", filters={"price_list": PRICE_LIST}, pluck="name"):
			frappe.delete_doc("Item Price", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Item", filters={"item_group": ITEM_GROUP}, pluck="name"):
			frappe.delete_doc("Item", name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- limpieza de test

	def _xlsx(self, rows):
		fd, path = tempfile.mkstemp(suffix=".xlsx")
		os.close(fd)
		self._tmp.append(path)
		wb = openpyxl.Workbook()
		ws = wb.active
		ws.title = SHEET
		ws.append(COLUMNS)
		for r in rows:
			ws.append([r.get(c, "") for c in COLUMNS])
		wb.save(path)
		return path

	def _xlsx_bytes(self, rows):
		"""Devuelve el .xlsx como bytes en memoria (sin ruta local), como File.get_content()."""
		wb = openpyxl.Workbook()
		ws = wb.active
		ws.title = SHEET
		ws.append(COLUMNS)
		for r in rows:
			ws.append([r.get(c, "") for c in COLUMNS])
		buf = io.BytesIO()
		wb.save(buf)
		return buf.getvalue()

	def _apply(self, rows):
		return sync_microsoft_catalog(self._xlsx(rows), dry_run=False, company=self._company)

	def _price(self, code):
		rows = frappe.get_all(
			"Item Price",
			filters={"item_code": code, "price_list": PRICE_LIST},
			fields=["price_list_rate", "valid_from", "valid_upto"],
			order_by="valid_from asc",
		)
		return rows

	# --- dry run (no requiere Company) ---
	def test_dry_run_no_escribe(self):
		rep = sync_microsoft_catalog(self._xlsx([ROW_A, ROW_B]), dry_run=True)
		self.assertEqual(rep["rows_valid"], 2)
		self.assertEqual(rep["items_new"], 2)
		self.assertNotIn("applied", rep)
		self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 0)

	def test_reporte_incluye_detalle_acotado_para_presentacion(self):
		# El reporte trae `details` con listas de códigos (acotadas a DETAIL_LIMIT) para la UI nativa,
		# además de los conteos. No inventa métricas: los códigos salen del plan real.
		rep = sync_microsoft_catalog(self._xlsx([ROW_A, ROW_B]), dry_run=True)
		self.assertIn("details", rep)
		self.assertEqual(set(rep["details"]["new"]), {CODE_A, CODE_B})
		self.assertEqual(rep["items_new"], 2)
		self.assertLessEqual(len(rep["details"]["new"]), sync_mod.DETAIL_LIMIT)

	# --- compatibilidad con contenido binario (File gestionado, sin ruta local) ---
	def test_dry_run_desde_contenido_binario(self):
		"""sync_microsoft_catalog acepta bytes del .xlsx (get_content), no solo una ruta."""
		rep = sync_microsoft_catalog(self._xlsx_bytes([ROW_A, ROW_B]), dry_run=True)
		self.assertEqual(rep["rows_valid"], 2)
		self.assertEqual(rep["items_new"], 2)
		self.assertNotIn("applied", rep)

	def test_run_sync_from_single_usa_get_content_sin_get_full_path(self):
		"""run_sync_from_single lee el File por get_content() (no get_full_path) y delega en _run_dry_run.

		Exige archivo adjunto + periodo manual autoritativo (ADR-0005); _run_dry_run se aísla con un mock
		para verificar el CONTRATO de lectura del archivo y el paso del contenido binario.
		"""
		single = mock.MagicMock()
		single.catalog_file = "/private/files/catalogo.xlsx"
		single.get.return_value = "2026-09-01"  # catalog_period presente (captura manual)

		file_doc = mock.MagicMock()
		content = self._xlsx_bytes([ROW_A, ROW_B])
		file_doc.get_content.return_value = content
		file_doc.get_full_path.side_effect = AssertionError("get_full_path() no debe usarse")

		with (
			mock.patch.object(sync_mod.frappe, "only_for"),
			mock.patch.object(sync_mod.frappe, "get_single", return_value=single),
			mock.patch.object(sync_mod.frappe, "get_doc", return_value=file_doc),
			mock.patch.object(sync_mod, "_run_dry_run", return_value={"dry_run": True, "ok": 1}) as m_dry,
		):
			rep = run_sync_from_single(dry_run=1)

		self.assertTrue(rep["dry_run"])
		file_doc.get_content.assert_called_once()
		file_doc.get_full_path.assert_not_called()
		m_dry.assert_called_once_with(single, content)

	# --- apply (requiere Company) ---
	def test_apply_crea_item_price_itemdefault(self):
		if not self._has_company:
			self.skipTest("Site sin Company; apply se valida en site configurado.")
		self._apply([ROW_A, ROW_B])
		self.assertTrue(frappe.db.exists("Item", CODE_A))
		self.assertTrue(frappe.db.exists("Item", CODE_B))
		# /12: P1Y+Monthly -> 120/12 = 10 ; P1Y+Annual -> 200
		self.assertEqual(self._price(CODE_A)[0].price_list_rate, 10.0)
		self.assertEqual(self._price(CODE_B)[0].price_list_rate, 200.0)
		# Item Default apunta a la Price List Microsoft
		company = frappe.db.get_value("Company", {}, "name")
		it = frappe.get_doc("Item", CODE_A)
		self.assertTrue(
			any(d.company == company and d.default_price_list == PRICE_LIST for d in it.item_defaults)
		)

	def test_erp_price_ignorado_y_unitprice_no_paralelo(self):
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A])
		# el costo persistido es el /12 (10), NO ERP Price (999.99) NI UnitPrice crudo (120)
		self.assertEqual(self._price(CODE_A)[0].price_list_rate, 10.0)
		it = frappe.get_doc("Item", CODE_A)
		# no hay campo económico paralelo en el Item (ms_currency/ms_offer_label eliminados)
		self.assertFalse(it.get("ms_currency"))
		self.assertNotIn(999.99, [self._price(CODE_A)[0].price_list_rate])

	def test_idempotente(self):
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A, ROW_B])
		self._apply([ROW_A, ROW_B])
		self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 2)
		self.assertEqual(frappe.db.count("Item Price", {"item_code": CODE_A, "price_list": PRICE_LIST}), 1)

	def test_retiro_marca_inactivo_sin_deshabilitar_y_cierra_precio(self):
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A, ROW_B])
		rep = self._apply([ROW_A])  # falta B -> retiro comercial
		# Retiro: fuera de catalogo (ms_catalog_active=0) pero OPERABLE (disabled=0) para facturar.
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "ms_catalog_active"), 0)
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "disabled"), 0)
		self.assertEqual(rep["applied"]["items_retired"], 1)
		# su Item Price abierto se cerró (valid_upto no vacío) — conservado, no borrado
		self.assertTrue(frappe.db.exists("Item Price", {"item_code": CODE_B, "price_list": PRICE_LIST}))
		self.assertTrue(self._price(CODE_B)[0].valid_upto)

	def test_retirado_sigue_operable_para_facturar(self):
		"""Un Item retirado (disabled=0) NO dispara 'Item is disabled' en get_item_details/validate_end_of_life,
		por lo que convertir/facturar compromisos existentes sigue funcionando."""
		if not self._has_company:
			self.skipTest("Site sin Company.")
		from erpnext.stock.doctype.item.item import validate_end_of_life

		self._apply([ROW_A, ROW_B])
		self._apply([ROW_A])  # B retirado
		# No debe lanzar: el Item retirado sigue habilitado para operaciones.
		validate_end_of_life(CODE_B)  # sin excepcion

	def test_reactivacion(self):
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A, ROW_B])
		self._apply([ROW_A])  # B desaparece -> retirado (active=0, disabled=0)
		rep = self._apply([ROW_A, ROW_B])  # B reaparece
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "ms_catalog_active"), 1)
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "disabled"), 0)
		self.assertEqual(rep["applied"]["items_reactivated"], 1)

	def test_transicion_dry_run_reporta_sin_escribir(self):
		"""Regla 3: el Dry Run identifica Items NCE deshabilitados por el sync viejo, sin escribir datos."""
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A, ROW_B])
		frappe.db.set_value("Item", CODE_B, "disabled", 1)  # simula estado dejado por el sync viejo
		rep = sync_microsoft_catalog(self._xlsx([ROW_A, ROW_B]), dry_run=True)
		self.assertEqual(rep["items_needing_transition"], 1)
		self.assertNotIn("applied", rep)
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "disabled"), 1)  # Dry Run NO escribio

	def test_transicion_apply_en_catalogo_habilita_y_activa(self):
		"""Item NCE deshabilitado por el sync viejo que SIGUE en catalogo -> disabled=0, ms_catalog_active=1."""
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A, ROW_B])
		frappe.db.set_value("Item", CODE_B, {"disabled": 1, "ms_catalog_active": 0})  # estado viejo
		self._apply([ROW_A, ROW_B])  # B sigue presente
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "disabled"), 0)
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "ms_catalog_active"), 1)

	def test_transicion_apply_ausente_habilita_y_retira(self):
		"""Item NCE deshabilitado por el sync viejo que YA NO esta en catalogo -> disabled=0, ms_catalog_active=0."""
		if not self._has_company:
			self.skipTest("Site sin Company.")
		self._apply([ROW_A, ROW_B])
		frappe.db.set_value("Item", CODE_B, {"disabled": 1, "ms_catalog_active": 0})  # estado viejo
		self._apply([ROW_A])  # B ausente
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "disabled"), 0)
		self.assertEqual(frappe.db.get_value("Item", CODE_B, "ms_catalog_active"), 0)

	# --- selección de Company (pura, determinista) ---
	def test_resolve_company_una(self):
		self.assertEqual(resolve_company(None, ["ACME"]), "ACME")

	def test_resolve_company_multiples_con_explicita(self):
		self.assertEqual(resolve_company("B", ["A", "B", "C"]), "B")

	def test_resolve_company_multiples_sin_explicita_failclosed(self):
		with self.assertRaises(CatalogError):
			resolve_company(None, ["A", "B"])

	def test_resolve_company_explicita_inexistente_failclosed(self):
		with self.assertRaises(CatalogError):
			resolve_company("X", ["A", "B"])

	def test_resolve_company_cero_failclosed(self):
		with self.assertRaises(CatalogError):
			resolve_company(None, [])

	def test_item_default_solo_company_objetivo(self):
		companies = frappe.get_all("Company", pluck="name")
		if len(companies) < 2:
			self.skipTest("Se requieren >=2 Companies para verificar aislamiento del Item Default.")
		self._apply([ROW_A])  # usa self._company como objetivo
		other = next(c for c in companies if c != self._company)
		it = frappe.get_doc("Item", CODE_A)
		self.assertTrue(
			any(d.company == self._company and d.default_price_list == PRICE_LIST for d in it.item_defaults)
		)
		# NO se tocaron defaults de otra Company
		self.assertFalse(any(d.company == other for d in it.item_defaults))

	def test_item_legacy_no_gestionado_no_se_desactiva(self):
		# Item legacy en el mismo Item Group pero SIN ms_product_id (no NCE) no debe ser tocado por el sync.
		if not self._has_company:
			self.skipTest("Site sin Company.")
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": "LEGACY-NO-NCE-001",
				"item_name": "Legacy no NCE",
				"item_group": ITEM_GROUP,
				"stock_uom": STOCK_UOM,
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
		rep = self._apply([ROW_A])  # el legacy NO está en el Excel
		self.assertEqual(rep["items_to_retire"], 0)  # el legacy no cuenta como "desaparecido"
		self.assertEqual(frappe.db.get_value("Item", "LEGACY-NO-NCE-001", "disabled"), 0)  # intacto
		# legacy sin ms_product_id: el sync NO lo retira (no entra a to_retire); su ms_catalog_active no se baja a 0
		self.assertNotEqual(frappe.db.get_value("Item", "LEGACY-NO-NCE-001", "ms_catalog_active"), 0)
