# ADR-0008 — Alias de Customer obligatorio y prellenado

## Estado
Aceptada — 2026-12-07.

## Contexto

Se requiere que el campo **`alias`** de Customer (nombre comercial / corto) sea **obligatorio**, se
**prellene** con el nombre del cliente al crear, y sea **editable** sin sobrescribir lo capturado; además,
poblar el alias de los clientes existentes. Restricciones: **no** crear campos, DocTypes ni patches; **no**
modificar el nombre fiscal (`customer_name`).

`alias` es un campo **NATIVO de ERPNext Customer** (no es Custom Field): existe en todos los sitios
(portable) y no lo define esta app.

## Decisión

1. **Obligatoriedad vía Property Setter (fixture).** `Customer-alias-reqd` fija `reqd=1` sobre el DocField
   nativo `alias`. Es un Property Setter —ni Custom Field, ni DocType, ni patch—, versionado en los
   `fixtures` de acti_customs y aplicado en `bench migrate`. (Autorización de Property Setter sobre campo
   nativo: expresamente solicitada.)

2. **Prellenado al crear (set-if-empty).** `doc_events["Customer"]["before_insert"]` →
   `acti_customizations.customer.seed_customer_alias`: si `alias` está vacío, se copia `customer_name`.
   Solo al crear → un guardado posterior no re-toca el alias; el usuario lo edita libremente y **no se
   sobrescribe**. Nunca modifica `customer_name`.

3. **Poblado inicial idempotente (one-off).** `one_offs/seed_customer_alias.py` copia
   `customer_name → alias` **solo** en clientes con alias vacío (conserva los existentes), por escritura
   directa del campo (no `save` → no dispara validaciones fiscales). Dry-run por defecto. **No versionado**
   (política de one_offs); se ejecuta una vez por sitio con autorización.

## Consecuencias
- Obligatoriedad y prellenado consistentes sin tocar core ni crear metadata nueva (solo un Property Setter
  y un hook).
- La obligatoriedad aplica a **todo** Customer tras el migrate; el prellenado garantiza que un alta nueva
  siempre tenga alias (no bloquea al usuario).
- El poblado inicial deja a los clientes existentes conformes de forma idempotente.

## Alternativas descartadas
- Custom Field nuevo de alias: innecesario (el nativo existe) y prohibido por alcance.
- Patch de datos para el poblado: prohibido por alcance; se usa one-off idempotente.
- Hook en `validate` (en vez de `before_insert`): re-evaluaría en cada guardado; `before_insert` acota el
  prellenado al alta y preserva ediciones.
