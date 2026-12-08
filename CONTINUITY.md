# CONTINUITY.md — acti_customs

> Solo para recuperación de contexto de sesión. No es plan, backlog ni documentación.

**Fecha:** 2026-12-08
**Rama activa:** `feat/microsoft-alt-supplier-surcharge` (base `upstream/version-16` = v0.6.0 → objetivo **v0.7.0**, MINOR)
**Tarea actual:** Cerrar el ciclo con PR a `version-16` (v0.7.0), antes del «cotizador comercial integral».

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
