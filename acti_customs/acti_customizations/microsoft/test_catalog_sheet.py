# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Tests de la resolución de hoja del catálogo (ADR-0005 §4, deficiencia F). Mayormente puros."""

import io
import os
import tempfile
import unittest

import openpyxl
from frappe.tests.utils import FrappeTestCase

from acti_customs.acti_customizations.microsoft.catalog import (
	CatalogError,
	detect_sheet,
	read_catalog,
	resolve_sheet,
)


class TestResolveSheet(unittest.TestCase):
	"""Función pura: no requiere BD ni archivo."""

	def test_declarada_existente(self):
		self.assertEqual(resolve_sheet(["Feb_NCE_LicenseBasedPL_GA_MX", "Otra"], "Otra"), "Otra")

	def test_declarada_inexistente_failclosed(self):
		with self.assertRaises(CatalogError):
			resolve_sheet(["A", "B"], "No existe")

	def test_autodeteccion_unica(self):
		self.assertEqual(
			resolve_sheet(["Resumen", "Mar_NCE_LicenseBasedPL_GA_MX"]),
			"Mar_NCE_LicenseBasedPL_GA_MX",
		)

	def test_autodeteccion_enero_legacy(self):
		self.assertEqual(resolve_sheet(["Jan_NCE_LicenseBasedPL_GA_MX"]), "Jan_NCE_LicenseBasedPL_GA_MX")

	def test_autodeteccion_cero_failclosed(self):
		with self.assertRaises(CatalogError):
			resolve_sheet(["Hoja1", "Datos"])

	def test_autodeteccion_multiple_failclosed(self):
		with self.assertRaises(CatalogError):
			resolve_sheet(["Jan_NCE_LicenseBasedPL_GA_MX", "Feb_NCE_LicenseBasedPL_GA_MX"])


_COLUMNS = [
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
]
_ROW = {
	"ProductTitle": "P",
	"ProductId": "PA",
	"SkuId": "1",
	"SkuTitle": "S",
	"TermDuration": "P1Y",
	"BillingPlan": "Annual",
	"Segment": "Commercial",
	"Market": "MX",
	"Currency": "USD",
	"UnitPrice": 10,
}


class TestDetectAndRead(FrappeTestCase):
	"""detect_sheet/read_catalog sobre .xlsx reales en memoria (no tocan BD)."""

	def _bytes(self, sheet_title):
		wb = openpyxl.Workbook()
		ws = wb.active
		ws.title = sheet_title
		ws.append(_COLUMNS)
		ws.append([_ROW.get(c, "") for c in _COLUMNS])
		buf = io.BytesIO()
		wb.save(buf)
		return buf.getvalue()

	def test_detecta_mes_distinto_de_enero(self):
		content = self._bytes("Feb_NCE_LicenseBasedPL_GA_MX")
		self.assertEqual(detect_sheet(io.BytesIO(content)), "Feb_NCE_LicenseBasedPL_GA_MX")
		rows, _h = read_catalog(io.BytesIO(content))  # auto-detecta
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["product_id"], "PA")

	def test_hoja_no_nce_failclosed(self):
		content = self._bytes("CatalogoRaro")
		with self.assertRaises(CatalogError):
			detect_sheet(io.BytesIO(content))
		with self.assertRaises(CatalogError):
			read_catalog(io.BytesIO(content))

	def test_hoja_declarada_se_respeta(self):
		content = self._bytes("CatalogoRaro")
		rows, _h = read_catalog(io.BytesIO(content), sheet="CatalogoRaro")
		self.assertEqual(len(rows), 1)

	def test_path_tambien_funciona(self):
		fd, path = tempfile.mkstemp(suffix=".xlsx")
		os.close(fd)
		try:
			with open(path, "wb") as fh:
				fh.write(self._bytes("Apr_NCE_LicenseBasedPL_GA_MX"))
			self.assertEqual(detect_sheet(path), "Apr_NCE_LicenseBasedPL_GA_MX")
		finally:
			os.remove(path)
