# Copyright (c) 2026, ACTI and contributors
# For license information, please see license.txt
"""Verificación de las protecciones de las pruebas destructivas del catálogo Microsoft (incidente
2026-12-02). Garantiza que: (1) el borrado está ACOTADO a los registros creados por la prueba y NUNCA
elimina preexistentes; (2) la guarda es FAIL-CLOSED en un site no autorizado."""

from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from acti_customs.acti_customizations.microsoft._test_guard import (
	assert_isolated_test_site,
	delete_ms_items_created_since,
	is_isolated_test_site,
	ms_items_baseline,
)
from acti_customs.acti_customizations.microsoft.materializer import upsert_item
from acti_customs.acti_customizations.microsoft.test_materializer import ROW, _prereqs


class TestCatalogGuard(FrappeTestCase):
	def setUp(self):
		assert_isolated_test_site()
		_prereqs()
		self._created = []

	def tearDown(self):
		for c in self._created:
			if frappe.db.exists("Item", c):
				frappe.delete_doc("Item", c, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- limpieza de test

	def _mk(self, product_id):
		row = dict(ROW)
		row["product_id"] = product_id
		code = upsert_item(row)
		self._created.append(code)
		return code

	def test_scoped_delete_preserves_preexisting(self):
		# Un Item "preexistente" (parte del baseline) NUNCA debe eliminarse; solo lo creado después.
		pre = self._mk("PREEXIST")
		baseline = ms_items_baseline()
		self.assertIn(pre, baseline)
		new = self._mk("CREADO")
		deleted = delete_ms_items_created_since(baseline)
		self.assertIn(new, deleted)
		self.assertNotIn(pre, deleted)
		self.assertTrue(frappe.db.exists("Item", pre), "el registro preexistente debe sobrevivir")
		self.assertFalse(frappe.db.exists("Item", new), "solo se elimina lo creado por la prueba")

	def test_guard_fail_closed_without_allow_tests(self):
		# Sin `allow_tests` (un site de desarrollo/producción no lo declara) la guarda ABORTA: no borra nada.
		with mock.patch.dict(frappe.conf, {"allow_tests": 0}):
			self.assertFalse(is_isolated_test_site())
			with self.assertRaises(RuntimeError):
				assert_isolated_test_site()
			with self.assertRaises(RuntimeError):
				delete_ms_items_created_since(set())
