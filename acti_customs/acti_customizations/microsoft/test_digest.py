# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Tests del digest SHA-256 del catálogo (ADR-0005 §5.3, deficiencia H). Puros."""

import hashlib
import unittest

from acti_customs.acti_customizations.microsoft.digest import compute_digest


class TestDigest(unittest.TestCase):
	def test_estable_y_hex_sha256(self):
		d = compute_digest(b"hola mundo")
		self.assertEqual(d, hashlib.sha256(b"hola mundo").hexdigest())
		self.assertEqual(len(d), 64)

	def test_bytes_y_str_equivalentes(self):
		self.assertEqual(compute_digest("abc"), compute_digest(b"abc"))

	def test_contenido_distinto_digest_distinto(self):
		self.assertNotEqual(compute_digest(b"catalogo-v1"), compute_digest(b"catalogo-v2"))

	def test_mismo_contenido_mismo_digest(self):
		# Dedup por contenido: dos "archivos" con el mismo contenido → mismo digest (no por nombre).
		self.assertEqual(compute_digest(b"xlsx-bytes"), compute_digest(bytearray(b"xlsx-bytes")))

	def test_tipo_invalido(self):
		with self.assertRaises(TypeError):
			compute_digest(123)
