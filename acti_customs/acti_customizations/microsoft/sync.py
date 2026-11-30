# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Sincronización del catálogo Microsoft: Excel → Item + Item Price + Item Default (ADR-0003/0005).

Flujo idempotente, nativo, sin `Microsoft Offer`:
  - lee/valida el Excel (fail-closed si está mal formado; hoja auto-detectada o declarada, ADR-0005 §4);
  - por cada oferta: UPSERT del Item (identidad = item_code determinista) con metadata Microsoft mínima;
  - persiste el COSTO (regla /12) como Buying Item Price USD en `Microsoft NCE - Compra`, con vigencias;
  - fija `Item Default.default_price_list` del Item para la Company;
  - ofertas ausentes: marca `ms_catalog_active=0` (operable) y cierra su Item Price vigente (sin borrar).

ADMINISTRACIÓN (ADR-0005): el Apply es ATÓMICO (transacción única, rollback total ante fallo), con el
log de la importación persistido ANTES de la transacción para que SOBREVIVA al rollback; se versionan los
catálogos (`Microsoft Catalog`), se historian las ejecuciones (`Microsoft Catalog Import`), se sella la
procedencia de cada Item Price y se protege contra catálogos anteriores, archivos cambiados, estado
obsoleto del Dry Run, retiros masivos accidentales y aplicaciones concurrentes.

acti_customs CONSUME catálogos fiscales (UOM/Item Group); no los crea. El `UnitPrice` crudo es input:
NO se persiste como segunda verdad; solo el costo calculado vive en Item Price.
"""

import io
import time

import frappe
from frappe import _
from frappe.utils import cint, getdate, now

from acti_customs.acti_customizations.microsoft.catalog import (
	CatalogError,
	detect_sheet,
	read_catalog,
)
from acti_customs.acti_customizations.microsoft.digest import compute_digest
from acti_customs.acti_customizations.microsoft.fingerprint import state_fingerprint
from acti_customs.acti_customizations.microsoft.keys import OfferKeyError, microsoft_cost
from acti_customs.acti_customizations.microsoft.materializer import (
	ITEM_GROUP,
	STOCK_UOM,
	item_code_for,
	upsert_item,
)
from acti_customs.acti_customizations.microsoft.pricing import (
	PRICE_LIST,
	close_open_item_prices,
	ensure_price_list,
	set_item_default_price_list,
	upsert_buying_item_price,
)

VALID_SEGMENTS = ("Commercial", "Education", "Charity")

# Tope de códigos listados en `details` del reporte (presentación acotada; el conteo total va aparte).
DETAIL_LIMIT = 50

# Salvaguarda de retiro (ADR-0005 §9): si el plan retiraría > este % de los Items MS gestionados, el
# Apply se bloquea (posible archivo incompleto) salvo confirmación explícita del administrador.
RETIREMENT_PCT_THRESHOLD = 10.0

# Nombre base del named lock de aplicación (MariaDB GET_LOCK). Se acota por site en `_apply_lock_name`.
APPLY_LOCK_PREFIX = "acti_ms_catalog_apply"


class SyncConcurrencyError(frappe.ValidationError):
	"""Ya hay una aplicación en curso (mutex global, ADR-0005 §7)."""


class VersionGuardError(frappe.ValidationError):
	"""Se intentó aplicar un catálogo con fecha anterior a la del vigente (ADR-0005 §6)."""


class RetirementGuardError(frappe.ValidationError):
	"""El plan retiraría demasiados Items; posible archivo incompleto (ADR-0005 §9)."""


class DryRunStaleError(frappe.ValidationError):
	"""El estado o el archivo cambiaron desde el Dry Run revisado (ADR-0005 §5.3/§8)."""


class CatalogFileError(frappe.ValidationError):
	"""El archivo original del catálogo no está disponible o su integridad no verifica (ADR-0005 §2.1)."""


# --------------------------------------------------------------------------------------------------
# Resolución de Company (pura, determinista) y preflight fiscal
# --------------------------------------------------------------------------------------------------
def resolve_company(explicit, companies):
	"""Company objetivo del Item Default (pura, determinista; sin selección silenciosa)."""
	if explicit:
		if explicit not in companies:
			raise CatalogError(f"Company {explicit!r} no existe en el site (fail-closed).")
		return explicit
	if len(companies) == 1:
		return companies[0]
	if not companies:
		raise CatalogError("No hay Company en el site (fail-closed).")
	raise CatalogError(
		"Hay multiples Companies: especifique la Company objetivo en 'Microsoft Catalog Sync' (fail-closed)."
	)


def _resolve_company(explicit=None):
	return resolve_company(explicit, frappe.get_all("Company", pluck="name"))


def _assert_preflight():
	if not frappe.db.exists("UOM", STOCK_UOM):
		raise CatalogError(f"Falta la UOM {STOCK_UOM!r} (la administra facturacion_mexico).")
	if not frappe.db.exists("Item Group", ITEM_GROUP):
		raise CatalogError(f"Falta el Item Group {ITEM_GROUP!r}.")
	ensure_price_list()  # crea o valida (fail-closed si incompatible)


def _as_source(file):
	"""Fuente reabrible para openpyxl: envuelve bytes en un BytesIO NUEVO (permite abrir dos veces:
	detección de hoja + lectura). Para rutas/objetos file-like se devuelve tal cual."""
	return io.BytesIO(file) if isinstance(file, (bytes, bytearray)) else file


# --------------------------------------------------------------------------------------------------
# Plan (solo lectura) y aplicación atómica
# --------------------------------------------------------------------------------------------------
def _plan(rows):
	"""Plan de sincronización (solo lectura).

	"Gestionados por el sync" = Items del catálogo NCE, marcados por `ms_product_id` set. Los Items
	legacy/manuales que compartan el Item Group pero NO tengan `ms_product_id` quedan FUERA.
	"""
	existing_rows = frappe.get_all(
		"Item",
		filters={"item_group": ITEM_GROUP, "ms_product_id": ["is", "set"]},
		fields=["name", "disabled", "ms_catalog_active"],
	)
	existing = {r.name for r in existing_rows}
	retired_now = {r.name for r in existing_rows if not r.ms_catalog_active or r.disabled}
	needs_transition = sorted(r.name for r in existing_rows if r.disabled)
	errors, valid, file_codes = [], [], set()
	for r in rows:
		if r["segment"] not in VALID_SEGMENTS:
			errors.append({"row": r["_row"], "error": f"Segment invalido: {r['segment']!r}"})
			continue
		try:
			code = item_code_for(r)
		except OfferKeyError as exc:
			errors.append({"row": r["_row"], "error": str(exc)})
			continue
		if code in file_codes:
			errors.append({"row": r["_row"], "item_code": code, "error": "item_code duplicado en el archivo"})
			continue
		file_codes.add(code)
		valid.append((code, r))

	to_retire = sorted(existing - file_codes)
	items_new = [c for c, _r in valid if c not in existing]
	items_existing = [c for c, _r in valid if c in existing]
	items_reactivated = sorted(c for c in items_existing if c in retired_now)
	return {
		"valid": valid,
		"errors": errors,
		"managed_count": len(existing),
		"items_new": items_new,
		"items_existing": items_existing,
		"items_reactivated": items_reactivated,
		"needs_transition": needs_transition,
		"to_retire": to_retire,
	}


def _retirement_pct(plan):
	"""% de Items MS gestionados que el plan retiraría (salvaguarda de retiro, ADR-0005 §9)."""
	managed = plan.get("managed_count") or 0
	if not managed:
		return 0.0
	return round(100.0 * len(plan["to_retire"]) / managed, 2)


def _apply(plan, company, import_name=None, catalog_name=None):
	"""Aplica el plan. NO commitea ni captura por fila: cualquier error se PROPAGA para que el llamador
	revierta TODO (transacción única atómica, ADR-0005 §5.1). El commit/rollback lo controla el
	orquestador (`_run_apply`); en llamadas directas/tests lo controla el FrappeTestCase."""
	created = updated = prices = defaults = retired = 0
	existing_new = set(plan["items_new"])
	for code, r in plan["valid"]:
		was_new = code in existing_new
		upsert_item(r)  # crea/reactiva + ms_catalog_active=1 + disabled=0
		created += 1 if was_new else 0
		updated += 0 if was_new else 1
		cost = microsoft_cost(r.get("unit_price"), r["term_duration"], r["billing_plan"])
		upsert_buying_item_price(
			code,
			cost,
			STOCK_UOM,
			r.get("effective_start_date"),
			r.get("effective_end_date"),
			import_name=import_name,
			catalog_name=catalog_name,
		)
		prices += 1
		set_item_default_price_list(code, company)
		defaults += 1

	for code in plan["to_retire"]:
		# Retiro comercial SIN bloquear operaciones: ms_catalog_active=0 (fuera del cotizador) y
		# disabled=0 (el Item sigue operable para facturar compromisos existentes). Cierra vigencias
		# del costo, conservando el historico. No se borra nada.
		frappe.db.set_value("Item", code, {"ms_catalog_active": 0, "disabled": 0})
		close_open_item_prices(code, import_name=import_name, catalog_name=catalog_name)
		retired += 1

	return {
		"items_created": created,
		"items_updated": updated,
		"items_reactivated": len(plan["items_reactivated"]),
		"prices_upserted": prices,
		"item_defaults_set": defaults,
		"items_retired": retired,
		"row_errors": [],
	}


def sync_microsoft_catalog(
	file, dry_run=True, company=None, import_name=None, catalog_name=None, declared_sheet=None
):
	"""Sincroniza el catálogo Microsoft desde un .xlsx.

	`file`: ruta local (str/os.PathLike), contenido binario del .xlsx (bytes/bytearray) u objeto
	file-like (seekable). dry_run=True analiza sin escribir; dry_run=False aplica (NO commitea: el
	commit/rollback lo controla el orquestador — ADR-0005 §5.1). `declared_sheet`: hoja a leer; si
	None se auto-detecta (ADR-0005 §4). `import_name`/`catalog_name`: contexto para sellar procedencia.
	"""
	dry_run = bool(cint(dry_run)) if not isinstance(dry_run, bool) else dry_run
	sheet = detect_sheet(_as_source(file), declared_sheet)  # CatalogError si no resuelve
	rows, _header = read_catalog(_as_source(file), sheet=sheet)
	preflight_ok = frappe.db.exists("UOM", STOCK_UOM) and frappe.db.exists("Item Group", ITEM_GROUP)
	target_company = None
	if not dry_run:
		_assert_preflight()
		target_company = _resolve_company(company)  # fail-closed si ambigua/ausente

	plan = _plan(rows)
	report = {
		"dry_run": dry_run,
		"sheet": sheet,
		"price_list": PRICE_LIST,
		"preflight_ok": bool(preflight_ok),
		"target_company": target_company,
		"rows_read": len(rows),
		"rows_valid": len(plan["valid"]),
		"managed_count": plan["managed_count"],
		"items_new": len(plan["items_new"]),
		"items_existing": len(plan["items_existing"]),
		"items_reactivated": len(plan["items_reactivated"]),
		"items_needing_transition": len(plan["needs_transition"]),
		"items_to_retire": len(plan["to_retire"]),
		"retirement_pct": _retirement_pct(plan),
		"errors": plan["errors"],
		"details": {
			"new": plan["items_new"][:DETAIL_LIMIT],
			"reactivated": plan["items_reactivated"][:DETAIL_LIMIT],
			"to_retire": plan["to_retire"][:DETAIL_LIMIT],
			"needs_transition": plan["needs_transition"][:DETAIL_LIMIT],
		},
	}
	if not dry_run:
		report["applied"] = _apply(plan, target_company, import_name=import_name, catalog_name=catalog_name)
	return report


# --------------------------------------------------------------------------------------------------
# Versionamiento, historial, procedencia y salvaguardas (ADR-0005)
# --------------------------------------------------------------------------------------------------
def _basename(file_url):
	if not file_url:
		return None
	return file_url.rstrip("/").split("/")[-1]


def _store_catalog_file(catalog, content, original_filename):
	"""Crea un File PRIVADO e INDEPENDIENTE con el contenido ORIGINAL del Excel, adjunto al propio
	`Microsoft Catalog` (ADR-0005 §2.1). No transforma el contenido. Devuelve el File insertado.

	La independencia física frente al adjunto del Single se apoya en el comportamiento nativo de Frappe:
	el File se deduplica por `content_hash` y, al borrar/limpiar el adjunto del Single, el borrado físico
	se omite mientras otro File (este) referencie el mismo `content_hash`. Verificado en pruebas.
	"""
	fname = f"{catalog.name}-{original_filename or 'catalogo.xlsx'}"
	f = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": fname,
			"is_private": 1,
			"content": content,  # bytes originales, sin transformar
			"attached_to_doctype": "Microsoft Catalog",
			"attached_to_name": catalog.name,
			"attached_to_field": "catalog_file",
		}
	).insert(ignore_permissions=True)
	catalog.db_set("catalog_file", f.file_url)
	return f


def _catalog_file_content(catalog):
	"""Contenido (bytes) del Excel ORIGINAL conservado en el propio `Microsoft Catalog`.

	Fail-closed (`CatalogFileError`) si el adjunto no existe / no es accesible: no se aplica un catálogo
	cuyo archivo histórico esté ausente (ADR-0005 §2.1)."""
	url = catalog.get("catalog_file")
	if not url:
		raise CatalogFileError(
			_("El catalogo {0} no tiene archivo original conservado; no se puede operar.").format(
				catalog.name
			)
		)
	# Lookup ESTRICTO del File PROPIO del catálogo (adjunto a él). NO se acepta cualquier File que
	# comparta `file_url` (p. ej. el adjunto temporal del Single, deduplicado por content_hash): el
	# archivo histórico es específicamente el conservado en ESTE Microsoft Catalog. Si falta → ausente.
	file_name = frappe.db.get_value(
		"File",
		{"file_url": url, "attached_to_doctype": "Microsoft Catalog", "attached_to_name": catalog.name},
		"name",
	)
	if not file_name:
		raise CatalogFileError(
			_("No se encontro el File original (adjunto) del catalogo {0}: archivo ausente.").format(
				catalog.name
			)
		)
	try:
		content = frappe.get_doc("File", file_name).get_content()
	except Exception as exc:
		frappe.log_error(f"MS catalog {catalog.name}: no se pudo leer el archivo original: {exc}")
		raise CatalogFileError(
			_("No se pudo leer el archivo original del catalogo {0}.").format(catalog.name)
		)
	if content is None:
		raise CatalogFileError(
			_("El archivo original del catalogo {0} esta vacio o ausente.").format(catalog.name)
		)
	return content


def _assert_catalog_file_integrity(catalog):
	"""Verifica que el SHA-256 del archivo conservado coincida con el `file_digest` registrado.

	Bloquea (CatalogFileError) si el archivo fue alterado: la aplicación no procede con un original
	cuya integridad no se pueda verificar (ADR-0005 §2.1). Devuelve el contenido validado."""
	content = _catalog_file_content(catalog)
	actual = compute_digest(content)
	if actual != catalog.file_digest:
		raise CatalogFileError(
			_(
				"Integridad del archivo original del catalogo {0} fallida: digest registrado {1}, "
				"actual {2}. Operacion bloqueada."
			).format(catalog.name, catalog.file_digest, actual)
		)
	return content


def _register_or_get_catalog(single, content):
	"""Devuelve el `Microsoft Catalog` del archivo adjunto. Dedup por `file_digest` (ADR-0005 §2.1).

	Al registrar uno NUEVO, conserva el Excel ORIGINAL como File propio del catálogo (independiente del
	Single) y verifica su integridad SHA-256 contra el digest registrado."""
	digest = compute_digest(content)
	existing = frappe.db.get_value("Microsoft Catalog", {"file_digest": digest}, "name")
	if existing:
		return frappe.get_doc("Microsoft Catalog", existing)
	period = single.get("catalog_period")
	if not period:
		frappe.throw(_("Capture la 'Fecha del catalogo' en la consola antes de registrar."))
	sheet = detect_sheet(_as_source(content))  # CatalogError si no resuelve
	original_filename = _basename(single.catalog_file)
	doc = frappe.get_doc(
		{
			"doctype": "Microsoft Catalog",
			"original_filename": original_filename,
			"file_digest": digest,
			"sheet_name": sheet,
			"catalog_period": period,
			"status": "Recibido",
			"received_at": now(),
			"received_by": frappe.session.user,
		}
	)
	doc.insert(ignore_permissions=True)  # autoname por fecha; aún sin catalog_file
	_store_catalog_file(doc, content, original_filename)  # File propio e inmutable
	_assert_catalog_file_integrity(doc)  # SHA-256 del conservado == digest registrado (fail-closed)
	return doc


def _last_applied_catalog():
	rows = frappe.get_all(
		"Microsoft Catalog",
		filters={"status": "Aplicado"},
		fields=["name", "catalog_period"],
		order_by="catalog_period desc, modified desc",
		limit=1,
	)
	return frappe._dict(rows[0]) if rows else None


def _assert_not_older(catalog):
	"""Prohíbe aplicar un catálogo con fecha anterior a la del vigente (ADR-0005 §6, sin override en v1)."""
	last = _last_applied_catalog()
	if last and getdate(catalog.catalog_period) < getdate(last.catalog_period):
		raise VersionGuardError(
			_(
				"Reimportar un catalogo anterior NO es un rollback: alteraria vigencias y retiraria "
				"productos. Operacion prohibida. Ultimo aplicado: {0} (fecha {1}); candidato: fecha {2}."
			).format(last.name, last.catalog_period, catalog.catalog_period)
		)


def _latest_successful_dry_run(catalog_name):
	rows = frappe.get_all(
		"Microsoft Catalog Import",
		filters={"catalog": catalog_name, "run_type": "Dry Run", "status": "Exito"},
		fields=["name", "file_digest", "state_fingerprint", "retirement_pct"],
		order_by="creation desc",
		limit=1,
	)
	return frappe._dict(rows[0]) if rows else None


def _new_import(catalog, run_type, digest, fingerprint, target_company=None, sheet=None):
	imp = frappe.get_doc(
		{
			"doctype": "Microsoft Catalog Import",
			"catalog": catalog.name,
			"run_type": run_type,
			"status": "En curso",
			"file_digest": digest,
			"state_fingerprint": fingerprint,
			"target_company": target_company,
			"sheet_name": sheet,
			"started_at": now(),
			"started_by": frappe.session.user,
		}
	)
	imp.insert(ignore_permissions=True)
	return imp


def _finish_import(imp, status, report, duration, error=None):
	imp.reload()
	imp.status = status
	imp.finished_at = now()
	imp.duration_seconds = duration
	if report:
		applied = report.get("applied") or {}
		imp.rows_read = report.get("rows_read")
		imp.rows_valid = report.get("rows_valid")
		imp.items_new = applied.get("items_created", report.get("items_new"))
		imp.items_updated = applied.get("items_updated", report.get("items_existing"))
		imp.items_reactivated = applied.get("items_reactivated", report.get("items_reactivated"))
		imp.items_retired = applied.get("items_retired", report.get("items_to_retire"))
		imp.prices_upserted = applied.get("prices_upserted", 0)
		imp.item_defaults_set = applied.get("item_defaults_set", 0)
		imp.retirement_pct = report.get("retirement_pct", 0)
		imp.result_json = frappe.as_json(report, indent=1)
	if error:
		imp.error_log = error
	imp.save(ignore_permissions=True)


def _apply_lock_name():
	"""Nombre del named lock de MariaDB, ACOTADO POR SITE (los named locks son globales del servidor;
	sin el sufijo por `db_name` dos sites del mismo MariaDB se serializarían entre sí)."""
	return f"{APPLY_LOCK_PREFIX}:{frappe.conf.db_name}"


def _acquire_apply_lock(timeout=0):
	"""Mutex ROBUSTO cross-proceso vía MariaDB `GET_LOCK` (ADR-0005 §7). Devuelve True si lo obtuvo.

	`GET_LOCK` es exclusivo entre conexiones/procesos y —a diferencia de un lock de fila— NO se libera
	con COMMIT, por lo que se sostiene durante toda la transacción atómica del Apply. Si el proceso muere,
	MariaDB libera el lock al cerrarse la conexión → no quedan bloqueos permanentes. `timeout=0` =
	no-bloqueante (falla de inmediato si otra ejecución lo tiene)."""
	got = frappe.db.sql("SELECT GET_LOCK(%s, %s)", (_apply_lock_name(), timeout))[0][0]
	return got == 1


def _release_apply_lock():
	frappe.db.sql("SELECT RELEASE_LOCK(%s)", (_apply_lock_name(),))


def _apply_lock_holder():
	"""connection_id que sostiene el lock, o None si está libre (comprobación de EJECUCIÓN ACTIVA real)."""
	return frappe.db.sql("SELECT IS_USED_LOCK(%s)", (_apply_lock_name(),))[0][0]


def _apply_version_transition(catalog, last_applied):
	"""Marca el catálogo `Aplicado` y supersede al anterior (dentro de la transacción atómica)."""
	catalog.db_set("status", "Aplicado")
	if last_applied and last_applied.name != catalog.name:
		prev_status = frappe.db.get_value("Microsoft Catalog", last_applied.name, "status")
		if prev_status == "Aplicado":
			frappe.db.set_value(
				"Microsoft Catalog",
				last_applied.name,
				{"status": "Superado", "superseded_by": catalog.name},
			)


def _clear_single_after_success(single):
	"""Limpia SOLO los campos temporales de carga de la consola tras una operación exitosa (ADR-0005 §3):
	`catalog_file` y `catalog_period`. **Conserva** `target_company` y el historial (`last_import`,
	`last_result`, `last_run_*`).

	Usa `db_set` (no `save`) para NO disparar el borrado nativo del File adjunto al Single: el archivo
	original ya está conservado, independiente, en el `Microsoft Catalog`. El File temporal del Single
	queda sólo desreferenciado (inofensivo); la limpieza NUNCA toca el archivo histórico."""
	single.db_set("catalog_file", None)
	single.db_set("catalog_period", None)


def _run_dry_run(single, content):
	catalog = _register_or_get_catalog(single, content)
	# El Dry Run analiza y valida el archivo ORIGINAL CONSERVADO en el catálogo (no el adjunto temporal):
	# así se revisa exactamente lo que luego aplicará el Apply. Bloquea si el original falta/está alterado.
	hist_content = _assert_catalog_file_integrity(catalog)
	digest = catalog.file_digest
	last_applied = _last_applied_catalog()
	fp = state_fingerprint(digest, last_applied.name if last_applied else None)
	imp = _new_import(
		catalog, "Dry Run", digest, fp, target_company=single.get("target_company"), sheet=catalog.sheet_name
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persiste el inicio del log de ejecucion
	t0 = time.monotonic()
	report = sync_microsoft_catalog(
		hist_content, dry_run=True, company=single.get("target_company"), declared_sheet=catalog.sheet_name
	)
	duration = time.monotonic() - t0
	_finish_import(imp, "Exito", report, duration)
	if catalog.status == "Recibido":
		catalog.db_set("status", "Validado")
	single.db_set("last_import", imp.name)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- cierre del log del Dry Run (sin datos comerciales)
	report["import"] = imp.name
	report["catalog"] = catalog.name
	return report


def _run_apply(single, content, confirm_large_retirement=0):
	"""Gate de concurrencia ROBUSTO: toma el named lock de MariaDB (no-bloqueante) y sostiene TODO el
	Apply bajo él (incluidos los guards que leen estado compartido → sin ventana de carrera entre
	procesos). Lo libera SIEMPRE en `finally`. Si otra ejecución lo tiene, rechaza de inmediato."""
	if not _acquire_apply_lock(timeout=0):
		holder = _apply_lock_holder()
		raise SyncConcurrencyError(
			_(
				"Hay una aplicacion del catalogo en curso (lock activo, conexion {0}). Espere a que termine."
			).format(holder)
		)
	try:
		return _run_apply_locked(single, content, confirm_large_retirement)
	finally:
		_release_apply_lock()


def _run_apply_locked(single, content, confirm_large_retirement=0):
	"""Cuerpo del Apply, ejecutado con el named lock ya tomado (ver `_run_apply`)."""
	catalog = _register_or_get_catalog(single, content)
	current_digest = compute_digest(content)

	# Verificación de digest ANTES de aplicar (precisión de dirección): el archivo adjunto debe ser el
	# registrado. Por dedup de registro ambos coinciden; se verifica explícitamente de todos modos.
	if current_digest != catalog.file_digest:
		raise DryRunStaleError(_("El archivo adjunto no coincide con el catalogo registrado (digest)."))

	# Prohibición de catálogos anteriores (sin override).
	_assert_not_older(catalog)

	# "Aplicado = revisado": exige un Dry Run exitoso de ESTE catálogo, con el MISMO archivo y el MISMO
	# estado (firma). Si algo cambió entre revisión y aplicación → se exige repetir el Dry Run. Estas
	# lecturas corren BAJO el lock, así que ningún Apply concurrente puede alterar el estado entre medias.
	last_dry = _latest_successful_dry_run(catalog.name)
	if not last_dry:
		frappe.throw(_("Ejecute un Dry Run exitoso de este catalogo antes de aplicar."))
	if last_dry.file_digest != current_digest:
		raise DryRunStaleError(_("El archivo cambio respecto al Dry Run revisado. Repita el Dry Run."))
	last_applied = _last_applied_catalog()
	current_fp = state_fingerprint(current_digest, last_applied.name if last_applied else None)
	if last_dry.state_fingerprint != current_fp:
		raise DryRunStaleError(
			_("El estado del catalogo/datos cambio desde el Dry Run revisado. Repita el Dry Run.")
		)

	# Salvaguarda de retiro masivo (posible archivo incompleto). Usa el % del Dry Run revisado (la firma
	# garantiza que el plan es idéntico). Desbloqueo con confirmación explícita (NO es override de §6).
	if (last_dry.retirement_pct or 0) > RETIREMENT_PCT_THRESHOLD and not cint(confirm_large_retirement):
		raise RetirementGuardError(
			_(
				"El catalogo retiraria {0}% de los Items Microsoft (> {1}% de umbral): posible archivo "
				"incompleto. Revise el Dry Run; para proceder, confirme el retiro masivo explicitamente."
			).format(last_dry.retirement_pct, RETIREMENT_PCT_THRESHOLD)
		)

	# Se aplica el archivo HISTÓRICO conservado y validado en el catálogo (NO el adjunto temporal del
	# Single). Bloquea fail-closed si el original está ausente o alterado (ADR-0005 §2.1; prueba 14).
	hist_content = _assert_catalog_file_integrity(catalog)

	# Crea el log 'En curso' y lo COMMITEA antes de la transacción atómica (para que SOBREVIVA al
	# rollback — ADR-0005 §5.2). El named lock NO se libera con COMMIT: se mantiene hasta el `finally`.
	company = _resolve_company(single.get("target_company"))
	imp = _new_import(
		catalog, "Apply", current_digest, current_fp, target_company=company, sheet=catalog.sheet_name
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- log 'En curso' persistido ANTES del apply atomico

	# Aplicación ATÓMICA dentro de un savepoint: éxito → commit total; fallo → rollback SOLO de lo
	# comercial (el log 'En curso' ya está commiteado y sobrevive) y se marca Fallo en transacción nueva.
	save_point = "ms_catalog_apply"
	frappe.db.savepoint(save_point)
	t0 = time.monotonic()
	try:
		report = sync_microsoft_catalog(
			hist_content,
			dry_run=False,
			company=company,
			import_name=imp.name,
			catalog_name=catalog.name,
			declared_sheet=catalog.sheet_name,
		)
		_apply_version_transition(catalog, last_applied)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- commit unico final de la transaccion atomica
	except Exception:
		frappe.db.rollback(save_point=save_point)  # revierte TODO lo comercial; el log sobrevive
		duration = time.monotonic() - t0
		_finish_import(imp, "Fallo", None, duration, error=frappe.get_traceback())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persiste el registro del fallo
		raise

	duration = time.monotonic() - t0
	_finish_import(imp, "Exito", report, duration)
	single.db_set("last_import", imp.name)
	_clear_single_after_success(single)  # limpia archivo temporal + fecha; conserva Company e historial
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- cierre del log del Apply exitoso
	report["import"] = imp.name
	report["catalog"] = catalog.name
	return report


@frappe.whitelist(methods=["POST"])
def run_sync_from_single(dry_run: int = 1, confirm_large_retirement: int = 0):
	"""Ejecuta la sincronización usando el archivo y la Company de 'Microsoft Catalog Sync'. Solo System Manager."""
	frappe.only_for("System Manager")
	dry_run = bool(cint(dry_run))
	single = frappe.get_single("Microsoft Catalog Sync")
	if not single.catalog_file:
		frappe.throw(_("Adjunte el archivo .xlsx del catalogo Microsoft primero."))
	if not single.get("catalog_period"):
		frappe.throw(_("Capture la 'Fecha del catalogo' antes de ejecutar (captura manual autoritativa)."))
	file_doc = frappe.get_doc("File", {"file_url": single.catalog_file})
	# get_content() es la abstracción nativa de Frappe: funciona con archivos locales y con
	# almacenamiento externo (p. ej. dfp_external_storage/B2), sin exigir una ruta local.
	content = file_doc.get_content()
	if dry_run:
		return _run_dry_run(single, content)
	return _run_apply(single, content, confirm_large_retirement=confirm_large_retirement)


@frappe.whitelist(methods=["POST"])
def register_current_as_baseline():
	"""Registra el catálogo adjunto como LÍNEA BASE `Aplicado` SIN reaplicarlo (ADR-0005 §12, decisión 4).

	Operación GUI autorizada y de solo registro: crea el `Microsoft Catalog` (identidad + digest + hoja +
	fecha) y lo marca `Aplicado` para dar al guard de versión su piso de referencia, **sin ejecutar el
	sincronizador** y **sin sellar procedencias históricas** en los Item Price existentes (no se fabrica
	origen no demostrable). Solo System Manager y solo si aún NO hay ningún catálogo `Aplicado`.
	"""
	frappe.only_for("System Manager")
	single = frappe.get_single("Microsoft Catalog Sync")
	if not single.catalog_file:
		frappe.throw(_("Adjunte el archivo .xlsx del catalogo a registrar como linea base."))
	if not single.get("catalog_period"):
		frappe.throw(_("Capture la 'Fecha del catalogo' antes de registrar la linea base."))
	if frappe.get_all("Microsoft Catalog", filters={"status": "Aplicado"}, limit=1):
		frappe.throw(
			_("Ya existe un catalogo Aplicado: la linea base se registra una sola vez (fail-closed).")
		)
	file_doc = frappe.get_doc("File", {"file_url": single.catalog_file})
	content = file_doc.get_content()
	# Registra el catálogo conservando su Excel ORIGINAL como File propio (independiente del Single) y
	# verificando su integridad SHA-256. NO lee filas ni aplica; solo identidad/digest/hoja/archivo.
	catalog = _register_or_get_catalog(single, content)
	_assert_catalog_file_integrity(catalog)  # el original conservado debe verificar antes de marcar base
	catalog.db_set("status", "Aplicado")
	catalog.db_set(
		"notes",
		(catalog.notes or "")
		+ "\nLinea base registrada SIN reaplicar (ADR-0005). Los Item Price existentes conservan "
		"procedencia nula: origen no demostrable, no se fabrica.",
	)
	_clear_single_after_success(single)  # limpia archivo temporal + fecha; conserva Company e historial
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- registro de linea base (sin datos comerciales)
	return {"catalog": catalog.name, "status": "Aplicado", "baseline": True}


@frappe.whitelist(methods=["POST"])
def recover_orphan_imports():
	"""Recupera importaciones 'En curso' huérfanas de un proceso que ya NO corre. Solo System Manager.

	Comprobación de EJECUCIÓN ACTIVA real (ADR-0005 §7) — NO por antigüedad: intenta tomar el MISMO named
	lock del Apply (no-bloqueante). Si NO lo obtiene, hay una aplicación activa (su proceso sostiene el
	lock) → no se recupera nada. Si lo obtiene, no existe ninguna ejecución activa (MariaDB libera el lock
	al morir la conexión del proceso caído) → cualquier 'En curso' es un huérfano REAL y se marca Fallo.
	Se sostiene el lock durante la recuperación para excluir un Apply que arranque en paralelo.
	"""
	frappe.only_for("System Manager")
	if not _acquire_apply_lock(timeout=0):
		holder = _apply_lock_holder()
		return {
			"recovered": [],
			"active": True,
			"active_lock_holder": holder,
			"message": _("Hay una ejecucion ACTIVA (lock en uso); no se recupera ningun huerfano."),
		}
	try:
		running = frappe.get_all("Microsoft Catalog Import", filters={"status": "En curso"}, fields=["name"])
		recovered = []
		for r in running:
			imp = frappe.get_doc("Microsoft Catalog Import", r.name)
			imp.status = "Fallo"
			imp.finished_at = now()
			imp.error_log = (
				imp.error_log or ""
			) + "\n[Recuperado] Huerfano real: el lock de aplicacion estaba LIBRE (proceso no activo)."
			imp.save(ignore_permissions=True)
			recovered.append(r.name)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persiste la recuperacion de huerfanos
		return {"recovered": recovered, "active": False}
	finally:
		_release_apply_lock()
