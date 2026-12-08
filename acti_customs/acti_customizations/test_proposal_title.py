# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Pruebas del clasificador de título comercial (taxonomía del cliente; hook de erpnext_proposals ADR-0035).

La regla agregada (mixto→comercial, respaldo plantilla, etc.) vive y se prueba en erpnext_proposals; aquí se
prueba SOLO el mapeo de la taxonomía: Item Group (consciente del árbol, más específico) y Proposal Template.
"""

import unittest
from unittest.mock import patch

import frappe

from acti_customs.acti_customizations import proposal_title as pt

_ANC = "acti_customs.acti_customizations.proposal_title._ancestors_self_first"


class TestProposalTitleClassifier(unittest.TestCase):
	def test_grupo_microsoft(self):
		with patch(_ANC, return_value=["Licenciamiento Microsoft"]):
			self.assertEqual(pt._title_for_group("Licenciamiento Microsoft"), pt.TITLE_MICROSOFT)

	def test_mas_especifico_gana_sobre_ancestro_mapeado(self):
		# self "Equipos de Cómputo" (→ suministro) gana antes de llegar al padre "Infraestructura y Tecnología".
		with patch(_ANC, return_value=["Equipos de Cómputo", "Infraestructura y Tecnología"]):
			self.assertEqual(pt._title_for_group("Equipos de Cómputo"), pt.TITLE_EQUIPOS)

	def test_ancestro_mapeado_cuando_hoja_no_lo_esta(self):
		# Hoja sin ancla propia pero con ancestro mapeado → título del ancestro.
		with patch(_ANC, return_value=["Switches L3", "Infraestructura y Tecnología"]):
			self.assertEqual(pt._title_for_group("Switches L3"), pt.TITLE_INFRA)

	def test_grupo_sin_mapeo(self):
		with patch(_ANC, return_value=["Papelería y artículos de oficina"]):
			self.assertIsNone(pt._title_for_group("Papelería y artículos de oficina"))

	def test_classify_mixto_devuelve_varios(self):
		def _fake(group):
			return {
				"Licenciamiento Microsoft": ["Licenciamiento Microsoft"],
				"Bolsas de Horas": ["Bolsas de Horas"],
			}[group]

		with patch(_ANC, side_effect=_fake):
			res = pt.classify(item_groups=["Licenciamiento Microsoft", "Bolsas de Horas"])
		self.assertEqual(set(res["item_titles"]), {pt.TITLE_MICROSOFT, pt.TITLE_BOLSA_HORAS})

	def test_classify_shape(self):
		with patch(_ANC, return_value=["X"]):
			res = pt.classify(item_groups=["X"], template=None)
		self.assertIn("item_titles", res)
		self.assertIn("template_title", res)

	# ── Respaldo por plantilla (sin DB) ─────────────────────────────────────────

	def test_template_microsoft(self):
		self.assertEqual(pt._title_for_template("Licenciamiento Microsoft NCE"), pt.TITLE_MICROSOFT)

	def test_template_bolsa_horas(self):
		self.assertEqual(
			pt._title_for_template("Bolsa de Horas - Consultoría Microsoft"), pt.TITLE_BOLSA_HORAS
		)

	def test_template_consultoria(self):
		self.assertEqual(
			pt._title_for_template("Consultoría - Servicios Profesionales"), pt.TITLE_CONSULTORIA
		)

	def test_template_sin_match(self):
		self.assertIsNone(pt._title_for_template("Plantilla E2E"))
		self.assertIsNone(pt._title_for_template(None))

	# ── Integración real con el árbol de Item Group (si existe el grupo) ─────────

	def test_resolucion_real_microsoft(self):
		if not frappe.db.exists("Item Group", "Licenciamiento Microsoft"):
			self.skipTest("Item Group 'Licenciamiento Microsoft' no existe en este site")
		self.assertEqual(
			pt.classify(item_groups=["Licenciamiento Microsoft"])["item_titles"], [pt.TITLE_MICROSOFT]
		)
