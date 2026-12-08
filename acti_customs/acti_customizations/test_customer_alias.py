# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Pruebas del comportamiento permanente del alias de Customer (Acuerdo 03): prellenado al crear
(set-if-empty) y no-sobrescritura. La obligatoriedad (Property Setter) se valida por metadata/GUI.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from acti_customs.acti_customizations.customer import seed_customer_alias
from acti_customs.acti_customizations.microsoft._test_guard import assert_isolated_test_site


class TestCustomerAlias(FrappeTestCase):
	def setUp(self):
		assert_isolated_test_site()
		self.cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		self.terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or frappe.db.get_value(
			"Territory", {}, "name"
		)
		if not (self.cg and self.terr):
			self.skipTest("Falta Customer Group/Territory en el site de pruebas")

	def _new_customer(self, customer_name, alias=None):
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": customer_name,
				"customer_type": "Company",
				"customer_group": self.cg,
				"territory": self.terr,
			}
		)
		if alias is not None:
			doc.alias = alias
		doc.insert(ignore_permissions=True)
		return doc

	# ── Unidad pura del hook (sin DB) ───────────────────────────────────────────

	def test_hook_llena_si_vacio(self):
		d = frappe._dict(alias="", customer_name="Razón Fiscal SA de CV")
		seed_customer_alias(d)
		self.assertEqual(d.alias, "Razón Fiscal SA de CV")

	def test_hook_no_sobrescribe(self):
		d = frappe._dict(alias="Alias previo", customer_name="Razón Fiscal SA de CV")
		seed_customer_alias(d)
		self.assertEqual(d.alias, "Alias previo")

	def test_hook_no_toca_sin_customer_name(self):
		d = frappe._dict(alias="", customer_name=None)
		seed_customer_alias(d)
		self.assertFalse(d.get("alias"))

	# ── Integración: before_insert real sobre Customer ──────────────────────────

	def test_alta_prellena_alias(self):
		c = self._new_customer("_Test Alias Vacio ACME")
		self.assertEqual(c.alias, "_Test Alias Vacio ACME")  # prellenado = nombre fiscal

	def test_alta_conserva_alias_capturado(self):
		c = self._new_customer("_Test Alias Fiscal ACME", alias="Comercial ACME")
		self.assertEqual(c.alias, "Comercial ACME")  # no se sobrescribe
		self.assertEqual(c.customer_name, "_Test Alias Fiscal ACME")  # nombre fiscal intacto
