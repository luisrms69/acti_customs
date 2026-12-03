# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Tests de administración/versionamiento del catálogo Microsoft (ADR-0005).

Integración sobre el flujo real (`run_sync_from_single`) y los helpers del orquestador: registro y
dedup por digest, Dry Run sin escritura comercial, Apply atómico, supervivencia del log al rollback,
guard de versión (catálogo anterior), salvaguarda de retiro, invalidación del Dry Run por firma de
estado, concurrencia y recuperación de huérfanos, procedencia y bitácora de precios.

Requieren el site de tests migrado (DocTypes nuevos) y una Company (Item Default). Si falta algo se omite.
"""

import io
from unittest import mock

import frappe
import openpyxl
from frappe.tests.utils import FrappeTestCase

from acti_customs.acti_customizations.microsoft import sync as sync_mod
from acti_customs.acti_customizations.microsoft._test_guard import (
	assert_isolated_test_site,
	delete_ms_items_created_since,
	ms_items_baseline,
)
from acti_customs.acti_customizations.microsoft.digest import compute_digest
from acti_customs.acti_customizations.microsoft.materializer import ITEM_GROUP, STOCK_UOM
from acti_customs.acti_customizations.microsoft.pricing import PRICE_LIST
from acti_customs.acti_customizations.microsoft.sync import (
	CatalogFileError,
	RetirementGuardError,
	SyncConcurrencyError,
	VersionGuardError,
	recover_orphan_imports,
	register_current_as_baseline,
	run_sync_from_single,
)
from acti_customs.acti_customizations.microsoft.test_materializer import _prereqs

SHEET = "Jan_NCE_LicenseBasedPL_GA_MX"
COLUMNS = [
	"ProductTitle",
	"ProductId",
	"SkuId",
	"SkuTitle",
	"SkuDescription",
	"TermDuration",
	"BillingPlan",
	"Segment",
	"Market",
	"Currency",
	"UnitPrice",
	"EffectiveStartDate",
	"EffectiveEndDate",
]


def _row(pid, sku, price=120, seg="Commercial", start="2026-01-01"):
	return {
		"ProductTitle": f"Prod {pid}",
		"ProductId": pid,
		"SkuId": sku,
		"SkuTitle": f"Sku {sku}",
		"SkuDescription": "desc",
		"TermDuration": "P1Y",
		"BillingPlan": "Annual",
		"Segment": seg,
		"Market": "MX",
		"Currency": "USD",
		"UnitPrice": price,
		"EffectiveStartDate": start,
		"EffectiveEndDate": "9999-11-30",
	}


def _code(pid, sku):
	return f"MS-{pid}-{sku}-P1Y-Annual-Commercial"


class TestCatalogAdmin(FrappeTestCase):
	def setUp(self):
		if not frappe.db.exists("DocType", "Microsoft Catalog"):
			self.skipTest("DocTypes ADR-0005 no migrados en este site.")
		self._seq = 0
		assert_isolated_test_site()
		self._baseline = ms_items_baseline()
		_prereqs()
		self._company = frappe.db.get_value("Company", {}, "name")

	def tearDown(self):
		self._cleanup()

	def _cleanup(self):
		# Guarda fail-closed: solo en site de pruebas aislado autorizado (protege también los DocTypes
		# de administración del catálogo, no solo los Item).
		assert_isolated_test_site()
		# Primero los File ligados a catálogos/Single (usa mecanismos reales de File).
		for flt in (
			{"attached_to_doctype": "Microsoft Catalog"},
			{"attached_to_doctype": "Microsoft Catalog Sync"},
		):
			for name in frappe.get_all("File", filters=flt, pluck="name"):
				frappe.delete_doc("File", name, force=True, ignore_permissions=True)
		for dt, flt in (
			("Microsoft Catalog Price Trace", {}),
			("Microsoft Catalog Import", {}),
			("Microsoft Catalog", {}),
			("Item Price", {"price_list": PRICE_LIST}),
		):
			if not frappe.db.exists("DocType", dt):
				continue
			for name in frappe.get_all(dt, filters=flt, pluck="name"):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		# Items del catálogo MS: borrado ACOTADO a los creados por la prueba (nunca el catálogo completo).
		delete_ms_items_created_since(getattr(self, "_baseline", set()))
		single = frappe.get_single("Microsoft Catalog Sync")
		single.catalog_file = None
		single.catalog_period = None
		single.last_import = None
		single.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- limpieza de test

	def _single_file_name(self):
		"""Nombre del File adjunto al campo del Single (como lo tendría el GUI)."""
		url = frappe.db.get_single_value("Microsoft Catalog Sync", "catalog_file")
		return frappe.db.get_value(
			"File",
			{
				"file_url": url,
				"attached_to_doctype": "Microsoft Catalog Sync",
				"attached_to_field": "catalog_file",
			},
			"name",
		)

	def _xlsx_bytes(self, rows):
		wb = openpyxl.Workbook()
		ws = wb.active
		ws.title = SHEET
		ws.append(COLUMNS)
		for r in rows:
			ws.append([r.get(c, "") for c in COLUMNS])
		buf = io.BytesIO()
		wb.save(buf)
		return buf.getvalue()

	def _attach(self, rows, period, company=None):
		"""Adjunta el .xlsx a la consola Single usando el mecanismo REAL de File/Attach (File privado
		ligado al campo `catalog_file` del Single, como haría la GUI) y captura la fecha."""
		self._seq += 1
		content = self._xlsx_bytes(rows)
		f = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"cat-{self._seq}.xlsx",
				"is_private": 1,
				"content": content,
				"attached_to_doctype": "Microsoft Catalog Sync",
				"attached_to_name": "Microsoft Catalog Sync",
				"attached_to_field": "catalog_file",
			}
		).insert(ignore_permissions=True)
		single = frappe.get_single("Microsoft Catalog Sync")
		single.catalog_file = f.file_url
		single.catalog_period = period
		single.target_company = company or self._company
		single.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- preparacion de test
		return content

	def _need_company(self):
		if not self._company:
			self.skipTest("Site sin Company; el Apply se valida en site configurado.")

	# ---------------------------------------------------------------- registro / dedup
	def test_dry_run_registra_catalogo_y_no_escribe_comercial(self):
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		rep = run_sync_from_single(dry_run=1)
		self.assertTrue(rep["dry_run"])
		cat = frappe.get_doc("Microsoft Catalog", rep["catalog"])
		self.assertEqual(cat.status, "Validado")
		self.assertTrue(cat.file_digest)
		imp = frappe.get_doc("Microsoft Catalog Import", rep["import"])
		self.assertEqual(imp.run_type, "Dry Run")
		self.assertEqual(imp.status, "Exito")
		# Dry Run NO crea Items ni Item Prices
		self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 0)
		self.assertEqual(frappe.db.count("Item Price", {"price_list": PRICE_LIST}), 0)

	def test_dedup_por_contenido(self):
		self._attach([_row("PA", "1")], "2026-01-01")
		r1 = run_sync_from_single(dry_run=1)
		# Mismo contenido (otro File, mismo bytes) → mismo digest → mismo Microsoft Catalog.
		self._attach([_row("PA", "1")], "2026-01-01")
		r2 = run_sync_from_single(dry_run=1)
		self.assertEqual(r1["catalog"], r2["catalog"])
		self.assertEqual(frappe.db.count("Microsoft Catalog"), 1)

	# ---------------------------------------------------------------- apply atómico + procedencia
	def test_apply_atomico_crea_items_precios_procedencia_y_trace(self):
		self._need_company()
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		rep = run_sync_from_single(dry_run=0)
		imp_name = rep["import"]
		self.assertTrue(frappe.db.exists("Item", _code("PA", "1")))
		self.assertTrue(frappe.db.exists("Item", _code("PB", "2")))
		cat = frappe.get_doc("Microsoft Catalog", rep["catalog"])
		self.assertEqual(cat.status, "Aplicado")
		imp = frappe.get_doc("Microsoft Catalog Import", imp_name)
		self.assertEqual(imp.run_type, "Apply")
		self.assertEqual(imp.status, "Exito")
		self.assertGreaterEqual(imp.duration_seconds, 0)
		# Procedencia sellada en Item Price
		ip = frappe.get_all(
			"Item Price",
			filters={"item_code": _code("PA", "1"), "price_list": PRICE_LIST},
			fields=["ms_created_import", "ms_last_import"],
		)[0]
		self.assertEqual(ip.ms_created_import, imp_name)
		self.assertEqual(ip.ms_last_import, imp_name)
		# Bitácora de precios (Created) por importación
		traces = frappe.get_all(
			"Microsoft Catalog Price Trace", filters={"import": imp_name, "action": "Created"}, pluck="name"
		)
		self.assertEqual(len(traces), 2)

	def test_apply_exige_dry_run_previo(self):
		self._need_company()
		self._attach([_row("PA", "1")], "2026-01-01")
		with self.assertRaises(frappe.ValidationError):
			run_sync_from_single(dry_run=0)  # sin Dry Run previo

	# ----------------------------------------- conservación independiente del Excel original (§2.1)
	def _catalog_file_doc(self, catalog_name):
		url = frappe.db.get_value("Microsoft Catalog", catalog_name, "catalog_file")
		name = frappe.db.get_value("File", {"file_url": url, "attached_to_name": catalog_name}, "name")
		return frappe.get_doc("File", name) if name else None

	def test_catalogo_conserva_file_propio_e_integridad(self):
		content = self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		rep = run_sync_from_single(dry_run=1)
		fdoc = self._catalog_file_doc(rep["catalog"])
		# File PRIVADO propio, adjunto al Microsoft Catalog (no al Single)
		self.assertIsNotNone(fdoc)
		self.assertEqual(fdoc.attached_to_doctype, "Microsoft Catalog")
		self.assertEqual(fdoc.attached_to_name, rep["catalog"])
		self.assertTrue(fdoc.is_private)
		# contenido ORIGINAL sin transformar; SHA-256 == digest registrado; descargable
		stored = fdoc.get_content()
		self.assertEqual(compute_digest(stored), compute_digest(content))
		self.assertEqual(
			compute_digest(stored), frappe.db.get_value("Microsoft Catalog", rep["catalog"], "file_digest")
		)

	def test_dos_excels_independientes_tras_sustituir_y_limpiar(self):
		self._need_company()
		# Catálogo 1 (archivo A) → aplicar → su File propio
		cA = self._attach([_row("PA", "1")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		r1 = run_sync_from_single(dry_run=0)
		fA = self._catalog_file_doc(r1["catalog"])
		digA = compute_digest(cA)
		self.assertEqual(compute_digest(fA.get_content()), digA)
		# SUSTITUIR/limpiar el adjunto del Single como la GUI: borrar el File ligado al campo del Single.
		# (mecanismo real de File; comparten content_hash con el del catálogo si el contenido coincide)
		single_file = self._single_file_name()
		if single_file:
			frappe.delete_doc("File", single_file, force=True, ignore_permissions=True)
		frappe.db.set_single_value("Microsoft Catalog Sync", "catalog_file", None)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- simula sustitución/limpieza del adjunto del Single
		# El archivo histórico del catálogo 1 SIGUE disponible e íntegro.
		fA2 = self._catalog_file_doc(r1["catalog"])
		self.assertIsNotNone(fA2)
		self.assertEqual(compute_digest(fA2.get_content()), digA)
		# Catálogo 2 (archivo B, contenido distinto) → aplicar (fecha posterior)
		cB = self._attach([_row("PA", "1"), _row("PB", "2")], "2026-02-01")
		digB = compute_digest(cB)
		self.assertNotEqual(digA, digB)
		run_sync_from_single(dry_run=1)
		r2 = run_sync_from_single(dry_run=0)
		fB = self._catalog_file_doc(r2["catalog"])
		# AMBOS conservan su propio Excel original, descargable, con su respectivo SHA-256.
		self.assertEqual(compute_digest(self._catalog_file_doc(r1["catalog"]).get_content()), digA)
		self.assertEqual(compute_digest(fB.get_content()), digB)
		self.assertNotEqual(r1["catalog"], r2["catalog"])

	def test_apply_usa_historico_y_bloquea_si_ausente(self):
		self._need_company()
		self._attach([_row("PA", "1")], "2026-01-01")
		rep = run_sync_from_single(dry_run=1)
		# Borra el File histórico del catálogo → Apply debe bloquear (archivo ausente).
		fdoc = self._catalog_file_doc(rep["catalog"])
		frappe.delete_doc("File", fdoc.name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- simula pérdida del archivo histórico
		with self.assertRaises(CatalogFileError):
			run_sync_from_single(dry_run=0)
		self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 0)

	def test_integridad_bloquea_si_archivo_alterado(self):
		# "Archivo alterado": el contenido conservado ya no coincide con el digest REGISTRADO. Se prueba
		# el guard de integridad que usa el Apply (`_assert_catalog_file_integrity`) directamente, pues
		# alterar el digest rompería además la dedup de registro por contenido.
		self._attach([_row("PA", "1")], "2026-01-01")
		rep = run_sync_from_single(dry_run=1)
		catalog = frappe.get_doc("Microsoft Catalog", rep["catalog"])
		catalog.db_set("file_digest", "integridad-rota")  # registrado ya no coincide con el conservado
		with self.assertRaises(CatalogFileError):
			sync_mod._assert_catalog_file_integrity(catalog)

	def test_navegacion_import_a_catalog_a_excel(self):
		self._need_company()
		content = self._attach([_row("PA", "1")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		rep = run_sync_from_single(dry_run=0)
		imp = frappe.get_doc("Microsoft Catalog Import", rep["import"])
		# Import → Catalog → File original (SHA-256 recuperable)
		self.assertTrue(imp.catalog)
		fdoc = self._catalog_file_doc(imp.catalog)
		self.assertEqual(compute_digest(fdoc.get_content()), compute_digest(content))

	# ----------------------------------------------------- limpieza del formulario (§3)
	def test_form_limpio_tras_apply_exitoso(self):
		self._need_company()
		self._attach([_row("PA", "1")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		rep = run_sync_from_single(dry_run=0)
		single = frappe.get_single("Microsoft Catalog Sync")
		self.assertFalse(single.catalog_file)  # archivo temporal limpiado
		self.assertFalse(single.catalog_period)  # fecha limpiada
		self.assertEqual(single.target_company, self._company)  # Company conservada
		self.assertEqual(single.last_import, rep["import"])  # referencia histórica conservada

	def test_form_no_se_limpia_tras_dry_run(self):
		self._attach([_row("PA", "1")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		single = frappe.get_single("Microsoft Catalog Sync")
		self.assertTrue(single.catalog_file)  # se conserva para permitir Aplicar
		self.assertTrue(single.catalog_period)

	def test_form_no_se_limpia_tras_fallo(self):
		self._need_company()
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		run_sync_from_single(dry_run=1)

		def boom(*a, **k):
			raise RuntimeError("fallo inyectado")

		with mock.patch.object(sync_mod, "upsert_buying_item_price", side_effect=boom):
			with self.assertRaises(RuntimeError):
				run_sync_from_single(dry_run=0)
		single = frappe.get_single("Microsoft Catalog Sync")
		self.assertTrue(single.catalog_file)  # se conserva para reintentar/revisar
		self.assertTrue(single.catalog_period)

	def test_linea_base_conserva_excel_y_limpia_form(self):
		content = self._attach([_row("PA", "1"), _row("PB", "2")], "2026-09-26")
		res = register_current_as_baseline()
		fdoc = self._catalog_file_doc(res["catalog"])
		self.assertIsNotNone(fdoc)
		self.assertEqual(compute_digest(fdoc.get_content()), compute_digest(content))
		single = frappe.get_single("Microsoft Catalog Sync")
		self.assertFalse(single.catalog_file)
		self.assertFalse(single.catalog_period)
		self.assertEqual(single.target_company, self._company)

	# ---------------------------------------------------------------- atomicidad: rollback + log vive
	def test_fallo_revierte_todo_pero_el_log_sobrevive(self):
		self._need_company()
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		run_sync_from_single(dry_run=1)

		real = sync_mod.upsert_buying_item_price
		calls = {"n": 0}

		def boom(*a, **k):
			calls["n"] += 1
			if calls["n"] == 2:
				raise RuntimeError("fallo inyectado a media carga")
			return real(*a, **k)

		with mock.patch.object(sync_mod, "upsert_buying_item_price", side_effect=boom):
			with self.assertRaises(RuntimeError):
				run_sync_from_single(dry_run=0)

		# Rollback TOTAL de lo comercial: ningún Item ni Item Price persistido.
		self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 0)
		self.assertEqual(frappe.db.count("Item Price", {"price_list": PRICE_LIST}), 0)
		# El log del Apply fallido SOBREVIVE al rollback.
		failed = frappe.get_all(
			"Microsoft Catalog Import",
			filters={"run_type": "Apply", "status": "Fallo"},
			fields=["name", "error_log"],
		)
		self.assertEqual(len(failed), 1)
		self.assertIn("fallo inyectado", failed[0].error_log or "")
		# El catálogo NO quedó Aplicado.
		self.assertFalse(frappe.get_all("Microsoft Catalog", filters={"status": "Aplicado"}))
		# Traza de precios revertida (no quedó bitácora de una corrida fallida).
		self.assertEqual(frappe.db.count("Microsoft Catalog Price Trace", {"import": failed[0].name}), 0)

	# ---------------------------------------------------------------- guard de versión (sin override)
	def test_bloquea_catalogo_anterior(self):
		self._need_company()
		# Aplica período 2026-02
		self._attach([_row("PA", "1")], "2026-02-01")
		run_sync_from_single(dry_run=1)
		run_sync_from_single(dry_run=0)
		# Intenta aplicar período 2026-01 (anterior) con contenido distinto
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		with self.assertRaises(VersionGuardError):
			run_sync_from_single(dry_run=0)

	# ---------------------------------------------------------------- línea base (decisión 4)
	def test_linea_base_registra_aplicado_sin_reaplicar(self):
		# Simula el estado existente (prices sin procedencia no se tocan): registrar baseline NO crea
		# Items ni Item Prices ni Imports, solo marca el catálogo Aplicado.
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-09-01")
		res = register_current_as_baseline()
		self.assertTrue(res["baseline"])
		cat = frappe.get_doc("Microsoft Catalog", res["catalog"])
		self.assertEqual(cat.status, "Aplicado")
		self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 0)
		self.assertEqual(frappe.db.count("Item Price", {"price_list": PRICE_LIST}), 0)
		self.assertEqual(frappe.db.count("Microsoft Catalog Import"), 0)

	def test_linea_base_solo_una_vez(self):
		self._attach([_row("PA", "1")], "2026-09-01")
		register_current_as_baseline()
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-09-01")
		with self.assertRaises(frappe.ValidationError):
			register_current_as_baseline()

	def test_linea_base_da_piso_al_guard_de_version(self):
		self._need_company()
		# Línea base en 2026-09 (sin aplicar). Un catálogo anterior (2026-08) debe quedar bloqueado.
		self._attach([_row("PA", "1")], "2026-09-01")
		register_current_as_baseline()
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-08-01")
		run_sync_from_single(dry_run=1)
		with self.assertRaises(VersionGuardError):
			run_sync_from_single(dry_run=0)

	def test_mismo_periodo_correccion_permitida_supersede(self):
		self._need_company()
		self._attach([_row("PA", "1")], "2026-03-01")
		run_sync_from_single(dry_run=1)
		r1 = run_sync_from_single(dry_run=0)
		# Corrección del MISMO período, archivo distinto (registro independiente) → permitido, supersede.
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-03-01")
		run_sync_from_single(dry_run=1)
		r2 = run_sync_from_single(dry_run=0)
		self.assertNotEqual(r1["catalog"], r2["catalog"])
		self.assertEqual(frappe.db.get_value("Microsoft Catalog", r1["catalog"], "status"), "Superado")
		self.assertEqual(
			frappe.db.get_value("Microsoft Catalog", r1["catalog"], "superseded_by"), r2["catalog"]
		)
		self.assertEqual(frappe.db.get_value("Microsoft Catalog", r2["catalog"], "status"), "Aplicado")

	# ------------------------------------------- SIN periodicidad mensual (fechas arbitrarias / por día)
	def test_multiples_catalogos_mismo_mes_distinto_dia(self):
		self._need_company()
		# Dos catálogos del MISMO mes, días distintos: el posterior (día 20) aplica y supersede al del día 10.
		self._attach([_row("PA", "1")], "2026-05-10")
		run_sync_from_single(dry_run=1)
		r1 = run_sync_from_single(dry_run=0)
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-05-20")
		run_sync_from_single(dry_run=1)
		r2 = run_sync_from_single(dry_run=0)
		# Coexisten dos Microsoft Catalog distintos del mismo mes (nombre incluye el día).
		self.assertNotEqual(r1["catalog"], r2["catalog"])
		self.assertEqual(frappe.db.count("Microsoft Catalog"), 2)
		self.assertTrue(r1["catalog"].startswith("MSCAT-2026-05-10-"))
		self.assertTrue(r2["catalog"].startswith("MSCAT-2026-05-20-"))
		self.assertEqual(frappe.db.get_value("Microsoft Catalog", r1["catalog"], "status"), "Superado")
		self.assertEqual(frappe.db.get_value("Microsoft Catalog", r2["catalog"], "status"), "Aplicado")

	def test_orden_por_fecha_completa_bloquea_dia_anterior_mismo_mes(self):
		self._need_company()
		# Aplica el día 20; un catálogo del día 15 (mismo mes, fecha anterior) debe quedar BLOQUEADO:
		# el orden es por fecha COMPLETA, no por mes.
		self._attach([_row("PA", "1")], "2026-05-20")
		run_sync_from_single(dry_run=1)
		run_sync_from_single(dry_run=0)
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-05-15")
		run_sync_from_single(dry_run=1)
		with self.assertRaises(VersionGuardError):
			run_sync_from_single(dry_run=0)

	# ---------------------------------------------------------------- salvaguarda de retiro
	def test_retiro_masivo_bloquea_sin_confirmacion(self):
		self._need_company()
		self._attach([_row("PA", "1"), _row("PB", "2"), _row("PC", "3")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		run_sync_from_single(dry_run=0)
		# Nuevo catálogo con solo 1 de 3 → retiraría 66% (> umbral 10%)
		self._attach([_row("PA", "1")], "2026-02-01")
		run_sync_from_single(dry_run=1)
		with self.assertRaises(RetirementGuardError):
			run_sync_from_single(dry_run=0)
		# Con confirmación explícita, procede.
		rep = run_sync_from_single(dry_run=0, confirm_large_retirement=1)
		self.assertEqual(rep["applied"]["items_retired"], 2)

	# ---------------------------------------------------------------- invalidación del Dry Run
	def test_dry_run_obsoleto_por_cambio_de_estado(self):
		self._need_company()
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		# Primer apply para tener universo gestionado
		run_sync_from_single(dry_run=1)
		run_sync_from_single(dry_run=0)
		# Dry Run del mismo catálogo (idempotente)
		self._attach([_row("PA", "1"), _row("PB", "2")], "2026-01-01")
		run_sync_from_single(dry_run=1)
		# Cambia el estado entre revisión y aplicación (se retira manualmente un Item gestionado)
		frappe.db.set_value("Item", _code("PB", "2"), "ms_catalog_active", 0)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- simulacion de cambio de estado
		with self.assertRaises(sync_mod.DryRunStaleError):
			run_sync_from_single(dry_run=0)

	# ------------------------------------------------- concurrencia REAL (mutex MariaDB cross-conexión)
	def _second_conn(self):
		"""Segunda conexión MariaDB independiente (otra 'sesión/proceso') para probar el named lock."""
		from frappe.database import get_db

		return get_db(
			socket=frappe.conf.get("db_socket"),
			host=frappe.conf.get("db_host"),
			port=frappe.conf.get("db_port"),
			user=frappe.conf.db_name,
			password=frappe.conf.db_password,
			cur_db_name=frappe.conf.db_name,
		)

	def test_lock_exclusivo_entre_conexiones(self):
		# El named lock es exclusivo entre conexiones (no hay ventana de carrera entre procesos).
		conn2 = self._second_conn()
		lock = sync_mod._apply_lock_name()
		try:
			self.assertEqual(conn2.sql("SELECT GET_LOCK(%s,0)", (lock,))[0][0], 1)  # conn2 lo toma
			self.assertFalse(sync_mod._acquire_apply_lock(timeout=0))  # main NO puede
			self.assertIsNotNone(sync_mod._apply_lock_holder())  # hay titular → ejecución activa
		finally:
			conn2.sql("SELECT RELEASE_LOCK(%s)", (lock,))
			conn2.close()
		# liberado → main ya puede tomarlo
		self.assertTrue(sync_mod._acquire_apply_lock(timeout=0))
		sync_mod._release_apply_lock()

	def test_apply_concurrente_rechazado_por_mutex(self):
		self._need_company()
		self._attach([_row("PA", "1")], "2026-01-01")
		conn2 = self._second_conn()
		lock = sync_mod._apply_lock_name()
		try:
			conn2.sql("SELECT GET_LOCK(%s,0)", (lock,))  # otra "ejecución" sostiene el lock
			with self.assertRaises(SyncConcurrencyError):
				run_sync_from_single(dry_run=0)  # rechazado por el mutex antes de tocar datos
			# no dejó el lock tomado por la conexión principal (no lo adquirió)
			self.assertEqual(frappe.db.count("Item", {"item_group": ITEM_GROUP}), 0)
		finally:
			conn2.sql("SELECT RELEASE_LOCK(%s)", (lock,))
			conn2.close()

	# --------------------------------------- recuperación de huérfanos por EJECUCIÓN ACTIVA (no por edad)
	def _make_orphan(self, digest):
		cat = frappe.get_doc(
			{
				"doctype": "Microsoft Catalog",
				"catalog_period": "2026-01-01",
				"file_digest": digest,
				"status": "Validado",
			}
		).insert(ignore_permissions=True)
		imp = frappe.get_doc(
			{
				"doctype": "Microsoft Catalog Import",
				"catalog": cat.name,
				"run_type": "Apply",
				"status": "En curso",
				"started_at": frappe.utils.now(),
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- preparacion de test
		return imp

	def test_recupera_huerfano_solo_si_lock_libre(self):
		# Lock LIBRE (ningún proceso activo) → el 'En curso' es un huérfano real y se recupera.
		imp = self._make_orphan("d-free")
		res = recover_orphan_imports()
		self.assertFalse(res["active"])
		self.assertIn(imp.name, res["recovered"])
		self.assertEqual(frappe.db.get_value("Microsoft Catalog Import", imp.name, "status"), "Fallo")

	def test_no_recupera_con_ejecucion_activa(self):
		# Lock EN USO por otra conexión (ejecución activa) → NO se recupera nada (recién-creado o no).
		imp = self._make_orphan("d-active")
		conn2 = self._second_conn()
		lock = sync_mod._apply_lock_name()
		try:
			conn2.sql("SELECT GET_LOCK(%s,0)", (lock,))
			res = recover_orphan_imports()
			self.assertTrue(res["active"])
			self.assertEqual(res["recovered"], [])
			self.assertEqual(frappe.db.get_value("Microsoft Catalog Import", imp.name, "status"), "En curso")
		finally:
			conn2.sql("SELECT RELEASE_LOCK(%s)", (lock,))
			conn2.close()
