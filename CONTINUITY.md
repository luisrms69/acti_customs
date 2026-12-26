# CONTINUITY.md — acti_customs

> Solo para recuperación de contexto de sesión. No es plan, backlog ni documentación.

**Fecha:** 2026-12-25
**Rama activa:** `fix/quoter-autofill-cost-center` (base `upstream/version-16` = v0.8.0 → objetivo **v0.8.1**, PATCH)
**Tarea actual:** Fix del Cotizador Microsoft — autollenado de Proposal Cost Center al agregar licencia (reutiliza `_autofill_cost_center` de erpnext_proposals).

---

## PR actual — v0.8.1 (`fix/quoter-autofill-cost-center`)

Commits:
- `4a79759` — **fix(cotizador) autofill Proposal Cost Center**: tras `add_license_to_quotation` + `reload_doc()`
  (ruta que NO dispara el evento nativo del renglón), invoca `configurator._autofill_cost_center(frm)` +
  `_suggest_template(frm)` de erpnext_proposals; guard `typeof` (degrada sin error). Reutiliza el resolutor
  nativo Item/Item Group/Brand; sin lógica paralela. JS puro (`public/js/quotation_microsoft.js`).
- bump `0.8.0 → 0.8.1` + CHANGELOG + CONTINUITY (este commit).

**Dependencia cross-repo:** dependencia **funcional** de **erpnext_proposals ≥ v0.43.0** (expone
`configurator._autofill_cost_center`, introducido en v0.43.0 — PR #92, ADR-0038). Compatible con v0.49.0.
**No** es dependencia de instalación (`required_apps = ["erpnext"]`; guard `typeof` degrada sin erpnext_proposals).
**Orden de homologación: 1º erpnext_proposals v0.49.0, 2º acti_customs v0.8.1.**

**Homologación:** cambio **solo-JS** → **no** requiere `bench migrate`. Sí `bench build --app acti_customs`
+ `bench --site <site> clear-cache` + refrescar navegador. Validado en GUI de desarrollo (Quotation real con
Centro de Costos auto-asignado).

**Limitación de pruebas:** acti_customs **no tiene site de pruebas declarado en `/test-guard`**; no se corrió su
suite por el procedimiento estándar. CI ejecuta descubrimiento de tests + linters (ruff, prettier, eslint, semgrep,
pip-audit). Validación funcional: flujo end-to-end en GUI por el usuario.

**Deuda documental conocida (no corregida aquí):** `docs/CHANGELOG.md` no registra v0.5.0, v0.6.0 ni v0.8.0
(publicadas como releases). Fuera de alcance; backfill por decisión posterior.

> El contexto previo (v0.8.0 y anteriores) se conserva abajo como historial.

---

## Historial — v0.8.0 (`feat/commercial-configurator-integration`)

Commits:
- `1ae7f6a` — **fix Inc-05**: tras `add_license_to_quotation` + `reload_doc()` (ruta server que NO dispara el evento
  nativo `item_code`), el cotizador invoca el disparador único de sugerencia de plantilla de erpnext_proposals
  (`configurator._suggest_template`); sin handler nuevo ni paralelo; guard `typeof` para degradar sin erpnext_proposals.
- `236729c` — **Inc-03 duración contractual**: campo «Duración del contrato (meses)» en el diálogo (default = término del
  SKU); `cycles_for_duration` + `price_summary(contract_months=)` escalan precio contractual y ciclos; marca la línea
  como excepción vía `erpnext_proposals.apply_line_commitment_exception`. Docs de usuario actualizadas.
- bump `0.7.0 → 0.8.0` + CONTINUITY.

**Dependencia cross-repo:** requiere **erpnext_proposals v0.47.0** (expone `apply_line_commitment_exception`, el hook
`proposal_capture_profiles` y `configurator._suggest_template`). **Orden de integración: mergear PRIMERO
erpnext_proposals (#98), luego este PR.** Degrada sin error si erpnext_proposals no está (try/except + typeof).

> El contexto previo (v0.7.0 y anteriores) se conserva abajo como historial.

---

## Recuperación rápida

PR que agrupa 4 acuerdos sobre `upstream/version-16` (bump `0.6.0 → 0.7.0` ya aplicado en `d481516`):

- `d481516` feat (ADR-0006) — incremento de costo por **proveedor alternativo** en el cotizador Microsoft:
  check por línea + % editable (default en `Microsoft Catalog Sync.alt_supplier_surcharge_pct`), sobre el
  costo original del catálogo (no acumulativo), a `proposal_frozen_cost_*` (sin Custom Fields nuevos).
- `f5a7654` feat (ADR-0007) — clasificador de **título comercial** (taxonomía del cliente) registrado en
  `proposal_title_classifiers` de erpnext_proposals (Opción II / ADR-0035).
- `83979a4` feat (ADR-0008) — **alias** de Customer obligatorio + prellenado con `customer_name` (Property
  Setter `Customer-alias-reqd`; seed idempotente `before_insert`; no modifica `customer_name`).
- `4bc151f` feat — ocultar «Escanear código de barras» en Quotation (form-only, solo este cliente).

Objetivo inmediato: autorizar en el gate `pr-ready` el **push + creación del PR** de acti_customs.

Criterio de avance: PR abierto a `version-16` con CI en verde.

---

## Estado actual

### Ya cerrado
- Los 4 acuerdos implementados, validados en GUI y commiteados. Bump v0.7.0 aplicado.
- Tests (site de tests, por módulo): quoter 51·OK, pricing 7·OK, materializer 6·OK, customer_alias 5·OK,
  proposal_title 11·OK (+ 32 del `run-tests --app`).

### En progreso
- `/ship pr` acti_customs: preparado hasta el gate `pr-ready` (sin push todavía).

### Pendiente inmediato
1. Autorizar push + PR de acti_customs.
2. Merge (por `/ship merge`, lo hace el usuario): **DESPUÉS** del PR de erpnext_proposals (#91).

### No repetir
- No validar `run-tests --app` como suite completa: solo descubre 32; correr los módulos DB por `--module`.
- No agregar `.claude/` al repo ni modificar `.gitignore`.

---

## Decisiones vigentes
- **Orden de merge:** erpnext_proposals (provee el consumidor `proposal_title_classifiers`, ADR-0035) se
  mergea **antes** que acti_customs (que registra el clasificador). Integración blanda: `required_apps`
  no incluye erpnext_proposals; no rompe install/migrate; solo el *efecto* del título depende del orden.

---

## Archivos relevantes ahora

### Leer primero
- `docs/adr/0006-incremento-costo-proveedor-alternativo.md`
- `acti_customs/acti_customizations/microsoft/quoter.py`

### No tocar
- `version-16` (protegida). `acti_customs/__init__.py` (versión ya en 0.7.0).

---

## Riesgos / cuidados
- Tests de catálogo destructivos: correr solo en el site de tests dedicado (aislado), nunca en dev.
- `.claude/` queda untracked por decisión (fuera del PR, sin tocar `.gitignore`).
