# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Digest SHA-256 del archivo del catálogo Microsoft (ADR-0005 §5.3, deficiencia H).

Identidad por CONTENIDO del Excel: permite (a) deduplicar catálogos por contenido —no por nombre— y
(b) garantizar que el archivo APLICADO es exactamente el REVISADO en Dry Run. Función pura (sin BD).
"""

import hashlib


def compute_digest(content):
	"""SHA-256 (hex) del contenido del catálogo.

	Acepta `bytes`/`bytearray` (lo normal: `File.get_content()` de un .xlsx) o `str` (se codifica
	UTF-8). No abre archivos ni toca BD: el llamador provee el contenido binario ya leído.
	"""
	if isinstance(content, str):
		content = content.encode("utf-8")
	if not isinstance(content, (bytes, bytearray)):
		raise TypeError(f"compute_digest espera bytes/str, recibio {type(content).__name__}")
	return hashlib.sha256(bytes(content)).hexdigest()
