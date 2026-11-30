# ADR-0005: Versionamiento, historial y trazabilidad del catálogo Microsoft

**Fecha:** 2026-11-29
**Status:** Aceptado (versión definitiva — incorpora la resolución de dirección sobre los 4 puntos
abiertos y las 6 condiciones adicionales)
**Actualiza:** ADR-0003 (catálogo nativo Item + Item Price) y ADR-0004 (retiro `ms_catalog_active`)
**No supersede:** el motor de sincronización de ADR-0003/0004 se reutiliza íntegro; este ADR lo
envuelve con identidad, historial, trazabilidad y salvaguardas de versión.

> **Enmienda 2026-11-29 — se elimina la suposición de periodicidad mensual.** Los catálogos Microsoft
> se reciben **en cualquier fecha y con cualquier frecuencia** (puede haber varios el mismo mes). El
> campo que las versiona es la **FECHA del catálogo** (no un «período (mes)»): etiqueta visible **«Fecha
> del catálogo»**, día incluido. Se **conserva** el fieldname interno `catalog_period` por compatibilidad
> (sin rename, sin patch de datos). El control de versiones ordena y bloquea por **fecha completa**
> (día), no por mes. La identificación por digest, el historial, el control de catálogos anteriores y la
> **independencia de las vigencias de Item Price** se mantienen. Donde el texto original diga «período
> (mes)» o «1.º del mes», léase **«fecha del catálogo (cualquier fecha/frecuencia)»**. La «hoja mensual»
> se refiere al **nombre de hoja que pone Microsoft** en el Excel (p. ej. `Feb_NCE_…`), no a la cadencia
> con que recibimos catálogos.

> **Enmienda 2026-11-30 — conservación obligatoria del archivo original y limpieza del formulario.**
> Corrige defectos hallados en la prueba funcional:
> 1. **Archivo original conservado por catálogo (§2.1).** Al registrar un `Microsoft Catalog` (incluida
>    la línea base) se crea un **File privado propio, `attached_to` ese catálogo**, con el **contenido
>    original sin transformar**; se verifica que su **SHA-256 == `file_digest`**. El Excel es
>    **consultable/descargable desde el documento Microsoft Catalog** y es **independiente** del adjunto
>    del Single: reemplazar/limpiar/eliminar el adjunto del Single **no** afecta el archivo histórico
>    (Frappe deduplica y preserva el contenido físico por `content_hash` mientras el File del catálogo lo
>    referencie; el lookup del original es **estricto** por `attached_to` el catálogo, no por `file_url`
>    compartido). El historial permite navegar `Microsoft Catalog Import → catalog → Excel`.
> 2. **Apply desde el archivo histórico (§5).** El Dry Run y el Apply **leen y validan el archivo
>    conservado en el catálogo** (no el adjunto temporal del Single). Si el original está **ausente o su
>    integridad no verifica**, la operación se **bloquea** (`CatalogFileError`).
> 3. **Error de fecha (GUI).** Los botones **guardan el Single automáticamente** antes de ejecutar, de
>    modo que archivo/fecha/Company capturados coincidan con lo que lee el backend (que lee el Single
>    persistido). El usuario **no** tiene que guardar manualmente.
> 4. **Limpieza del formulario (§3).** Tras un **Apply exitoso** o el **registro de línea base**, se
>    limpian `catalog_file` y `catalog_period` (con `db_set`, sin borrar ningún File histórico) y se
>    **conservan** `target_company` y el historial (`last_import`/`last_result`). **No** se limpia tras un
>    Dry Run ni tras un fallo (para revisar/reintentar). Al iniciar una carga nueva no aparece el Excel
>    anterior.

---

## 0. Alcance y método

Este ADR resuelve las decisiones de arquitectura pendientes (CONTINUIDAD §10) sobre administración del
catálogo Microsoft en `acti_customs`: **versionamiento de catálogos, historial de ejecuciones,
trazabilidad precio↔catálogo↔ejecución, atomicidad, identidad del archivo (digest), hoja hardcodeada
(nombre de hoja de Microsoft), control de versiones y compatibilidad con el estado existente**, más las condiciones de
dirección (inmutabilidad del archivo, concurrencia, supervivencia del log al rollback, salvaguarda de
retiro, invalidación del Dry Run, conservación del histórico nativo de precios).

Es un **diseño aprobado para su construcción**: **no** autoriza todavía implementación ni cambios de
BD/Git/sync. El fix económico de `feat/economic-periodicity-adapter` completa su ciclo `/ship`
independiente **antes** de iniciar este desarrollo; el overhaul de `erpnext_proposals` se conserva íntegro.

### Resolución de dirección incorporada (fuente de verdad de este ADR)

| # | Decisión aprobada |
|---|---|
| 1 | **Fecha del catálogo:** captura **manual obligatoria y autoritativa** (cualquier fecha/frecuencia; varios el mismo mes); las fechas del Excel solo validan/sugieren, nunca definen la fecha del catálogo ni se confunden con las vigencias de cada precio. |
| 2 | **Catálogos anteriores:** **prohibido** aplicarlos (orden por **fecha completa**). **Sin override** en v1. Se permite la reejecución idempotente del catálogo vigente y correcciones de la **misma fecha** **mediante registros independientes**. |
| 3 | **Atomicidad:** **transacción única**; se eliminan los commits parciales; un fallo revierte **todas** las modificaciones de Items, Item Prices y datos afectados. |
| 4 | **Línea base:** registrar el catálogo v 0926 como línea base vía **operación GUI autorizada**, sin reaplicarlo y **sin asignar procedencias históricas no demostrables**. |
| A | Archivo original de un catálogo registrado **inmutable**; una corrección exige un **registro independiente**. |
| B | **Impedir aplicaciones concurrentes** sobre el mismo catálogo y conjunto de datos. |
| C | El registro de una importación **fallida debe sobrevivir** al rollback de las modificaciones comerciales. |
| D | El **Dry Run identifica claramente los productos a retirar** y contempla salvaguardas contra retiros accidentales por archivos incompletos. |
| E | Definir la **invalidación del Dry Run** cuando cambia el estado del catálogo vigente o los datos relevantes entre revisión y aplicación. |
| F | Conservar el **historial de precios** con Item Price y sus vigencias **nativas**. |

---

## 1. Contexto (deficiencias que se atienden)

El Single `Microsoft Catalog Sync` (issingle=1, consola de operación) retiene **solo el último
archivo** y **solo la última ejecución** (`last_run_at`, `last_run_dry_run`, `last_result` JSON). De ahí
las deficiencias confirmadas (§6 de CONTINUIDAD):

| | Deficiencia | Severidad |
|---|---|---|
| A | Sin versionamiento de catálogos (la versión solo se infiere del nombre de archivo) | — |
| B | Sin historial de importaciones (cada corrida sobrescribe `last_run_*`) | — |
| C | Sin trazabilidad documental del Excel (solo el último queda vinculado) | — |
| D | Sin trazabilidad catálogo→Item Price (0 campos de procedencia en Item Price) | — |
| E | Sin protección contra reimportar un catálogo anterior (no es rollback) | — |
| F | Hoja Excel hardcodeada `SHEET = "Jan_NCE_LicenseBasedPL_GA_MX"` (`catalog.py:12`) | **CRÍTICA** |
| G | `_apply` no atómico: `frappe.db.commit()` cada 200 filas + commit final (`sync.py:151-162`) | Importante |
| H | Sin digest/hash: no se garantiza "aplicado = revisado en Dry Run"; dedup solo por nombre | Importante |

El resto del motor (identidad determinista `keys.py`, retiro `ms_catalog_active`, Item Price nativo,
resolución de Company fail-closed, `CatalogError`) **es correcto y se conserva**.

---

## 2. Decisión — modelo de datos

**Se conserva el Single `Microsoft Catalog Sync` como CONSOLA de operación**. Se le **quita** el rol de
"memoria del proceso": deja de ser la única fuente de historial. Se introducen **dos DocTypes nuevos**
(regulares), porque **no existe equivalente nativo** para la *identidad de un catálogo recibido* ni para
el *evento de una importación*.

### 2.1 `Microsoft Catalog` — un registro por archivo/versión de catálogo recibido

Resuelve A, C, E, H, condición A (inmutabilidad) y el ordenamiento de versiones.

| Campo | Tipo | Propósito |
|---|---|---|
| `catalog_file` | Attach, **read-only tras el alta** | **File PRIVADO propio** del catálogo (`attached_to` este Microsoft Catalog), con el Excel original **sin transformar**; **inmutable** e **independiente del adjunto del Single**; consultable/descargable desde el documento. SHA-256 verificado == `file_digest` (Enmienda 2026-11-30). |
| `file_digest` | Data, read-only, **unique** | SHA-256 del contenido → dedup **por contenido** (H), no por nombre. |
| `original_filename` | Data, read-only | Nombre del archivo tal como se recibió (C). |
| `sheet_name` | Data | Hoja detectada/declarada del Excel (resuelve F; ver §4). |
| `catalog_period` | Date, **reqd=1** | **Fecha del catálogo** (etiqueta visible «Fecha del catálogo»; fieldname conservado), cualquier fecha/frecuencia, **captura manual autoritativa** (dec. 1). Eje de versiones (orden por fecha completa). |
| `status` | Select | `Recibido` / `Validado` / `Aplicado` / `Superado` / `Rechazado`. |
| `received_at`, `received_by` | Datetime / Link User | Recepción. |
| `superseded_by` | Link → Microsoft Catalog | Catálogo posterior que lo reemplazó (cadena de versiones). |
| `notes` | Small Text | Nota del administrador (p. ej. "corrección del catálogo del 2026-09-26"). |

- **Autoname:** serie legible por fecha — `MSCAT-{YYYY}-{MM}-{DD}-.####` — con `file_digest` como
  índice **único** independiente. Dos archivos **distintos** de la misma fecha conviven (corrección =
  registro independiente, cond. A + dec. 2); el **mismo** archivo (mismo digest) no se duplica.
- **Inmutabilidad (cond. A):** una vez creado con estado ≠ `Recibido`, `catalog_file`/`file_digest` son
  read-only. Corregir un catálogo **no** es editar el registro: es **registrar otro** `Microsoft Catalog`
  del mismo `catalog_period` con su propio archivo y digest. El `Version` nativo deja traza de cualquier
  cambio de campos mutables (`status`, `notes`).
- **Permisos:** System Manager.

### 2.2 `Microsoft Catalog Import` — un registro por EJECUCIÓN (Dry Run o Apply)

Resuelve B, G, C (supervivencia del log) y E (invalidación del Dry Run).

| Campo | Tipo | Propósito |
|---|---|---|
| `catalog` | Link → Microsoft Catalog | Catálogo ejecutado. |
| `run_type` | Select | `Dry Run` / `Apply`. |
| `status` | Select | `En curso` / `Exito` / `Fallo` / `Parcial`. |
| `file_digest` | Data, read-only | Digest del archivo al ejecutar → base del assert "aplicado = revisado" (H, §5.2). |
| `state_fingerprint` | Data, read-only | **Firma del estado** contra el que se calculó el plan (invalidación del Dry Run; §8). |
| `sheet_name`, `target_company` | Data / Link Company | Parámetros efectivos. |
| `started_at`, `finished_at`, `started_by` | Datetime / Link User | Ventana y autor. |
| `rows_read … items_retired` | Int (read-only) | Métricas (`rows_read`, `rows_valid`, `items_new`, `items_updated`, `items_reactivated`, `items_retired`, `prices_upserted`, `item_defaults_set`). |
| `retirement_pct` | Float, read-only | % de Items gestionados que el plan retiraría (salvaguarda de retiro; §9). |
| `result_json` | Code (JSON), read-only | El reporte completo (`report` de `sync_microsoft_catalog`), idéntico al que hoy guarda `Single.last_result`. |
| `error_log` | Long Text, read-only | Traza del fallo si `status=Fallo`. |

- El Single conserva un **puntero de conveniencia** `last_import` (Link); el historial autoritativo vive
  en el DocType. Las **list views nativas** de ambos DocTypes cubren la consulta por GUI (§12.17).

> **Por qué DocType y no child tables del Single:** el Single es singleton; el historial es N catálogos ×
> M ejecuciones, con permisos, list views y enlaces desde Item Price. Dos DocTypes regulares son el
> patrón nativo correcto.

---

## 3. Decisión — trazabilidad precio ↔ catálogo ↔ ejecución (D) y conservación nativa (cond. F)

El histórico de precios **sigue siendo nativo** (Item Price + `valid_from`/`valid_upto` en
`Microsoft NCE - Compra`); **no** se crea tabla paralela (§9.3, §7, cond. F). Se añade **procedencia** con
**dos Custom Fields en Item Price** (vía fixtures, **no** schema patch):

| Custom Field (Item Price) | Semántica |
|---|---|
| `ms_created_import` | Link → Microsoft Catalog Import. **Procedencia original**: ejecución que **creó** la vigencia. Se fija al insertar y **nunca se sobrescribe**. |
| `ms_last_import` | Link → Microsoft Catalog Import. **Última** ejecución que modificó la fila (rate/valid_upto o cierre). Se actualiza en cada upsert/cierre. |

- `upsert_buying_item_price` y `close_open_item_prices` reciben el `import` actual y sellan los campos.
- El detalle campo-a-campo se delega al **`Version`/Track Changes nativo** de Item Price; no se duplica
  un log propio. (Ver impedimento I-5 sobre el alcance global de Track Changes.)
- **Sin fabricar historia (D + dec. 4 + §11):** los ≈3 932 Item Price existentes **sin procedencia**
  quedan con ambos campos en `null` (origen honestamente desconocido). La primera Apply que los toque
  sellará `ms_last_import`; `ms_created_import` permanece `null`.

---

## 4. Decisión — hoja parametrizable (F) y fecha autoritativa (dec. 1)

`catalog.py` deja de hardcodear la hoja. `read_catalog(path, sheet=None)`:

1. Si `sheet` se pasa (fijado en `Microsoft Catalog.sheet_name`) → se exige esa hoja.
2. Si no, **auto-detección fail-closed** por patrón NCE `^[A-Z][a-z]{2}_NCE_LicenseBasedPL_GA_MX$`:
   1 hoja coincide → se usa y se guarda; 0 o >1 → `CatalogError` pidiendo declarar la hoja (nunca adivina).
3. La validación de columnas requeridas se mantiene (fail-closed).

> El patrón de hoja coincide con el **nombre que Microsoft** da a la hoja mensual del price list
> (`<Mes>_NCE_…`); es una propiedad del **archivo**, no de la cadencia con que recibimos catálogos.

**Fecha del catálogo (`catalog_period`) — manual, obligatoria y autoritativa (dec. 1):** la captura el
administrador al registrar el catálogo; admite **cualquier fecha y frecuencia** (varios el mismo mes). El
Excel **no** define la fecha; solo la **valida/sugiere** (p. ej. contra el `EffectiveStartDate`
predominante). El ordenamiento de versiones (E) usa **exclusivamente** `catalog_period` como **fecha
completa**; **nunca** el nombre de archivo ni las vigencias individuales de cada Item Price (§9: versión
del catálogo ≠ vigencia de cada precio).

---

## 5. Decisión — atomicidad e integridad de importación (G, H, cond. C)

### 5.1 Apply atómico que revierte todo (dec. 3, G)
`_apply` se ejecuta en **una sola transacción**:
- Se **eliminan** los `frappe.db.commit()` cada 200 filas; un **único commit final** si la corrida
  completa termina sin error.
- Cualquier error a media carga → `frappe.db.rollback()` → se revierten **todas** las modificaciones
  (Items, Item Prices, Item Defaults, retiros). **No** queda estado parcial.
- Los errores de **datos por fila** (segmento inválido, item_code duplicado en archivo) se filtran
  **antes** en `_plan` y no entran a la transacción. Un error **dentro** de `_apply` se trata como fallo
  de infraestructura → **aborta todo** (fail-closed), sustituyendo el "recolectar y seguir" actual.
- **Idempotencia** como red: `item_code`, `upsert_item` y `upsert_buying_item_price` son idempotentes;
  reejecutar el **mismo** catálogo tras un fallo converge sin duplicar (§9.1, §7, dec. 2).

### 5.2 Supervivencia del log de fallo al rollback (cond. C) — **separación log ↔ dato comercial**
Impedimento resuelto (ver I-1): si la fila `Microsoft Catalog Import` se creara **dentro** de la
transacción atómica, el `rollback` la borraría. Secuencia obligatoria:

1. Crear `Microsoft Catalog Import` (`status=En curso`, con `file_digest` y `state_fingerprint`) y
   **`frappe.db.commit()`** → el log queda persistido **antes** de tocar datos comerciales.
2. Abrir un **savepoint** y ejecutar las mutaciones comerciales (`_apply`).
3. **Éxito:** liberar savepoint, `commit`; `Import.status=Exito` + métricas + `result_json`; marcar
   catálogo `Aplicado`; el anterior → `Superado`.
4. **Fallo:** `frappe.db.rollback(save_point=...)` (revierte **solo** lo comercial; el log sobrevive) →
   en transacción nueva: `Import.status=Fallo` + `error_log` + `commit`. El `Microsoft Catalog`
   permanece en su estado previo (no pasa a `Aplicado`).

### 5.3 "Aplicado = revisado en Dry Run" (H)
- Al **registrar** un `Microsoft Catalog` se calcula `file_digest` (SHA-256 del contenido vía
  `File.get_content()`, ya usado en `sync.py:234`).
- **Apply exige** que el digest del archivo coincida con el de la última Dry Run `Exito` de ese catálogo
  **y** que la firma de estado siga vigente (§8). Si el archivo cambió → bloqueo fail-closed.
- Dedup por contenido: registrar un archivo cuyo `file_digest` ya existe → se reutiliza el
  `Microsoft Catalog` existente; reaplicar el mismo digest es idempotente y se **marca** como tal.

---

## 6. Decisión — control de versiones (E, dec. 2) — prohibición dura, sin override

Antes de un **Apply**, guard comparando la **fecha** (`catalog_period`) del candidato contra la del último
`Microsoft Catalog` en estado `Aplicado` (comparación por **fecha completa**, no por mes):

| Caso | Acción |
|---|---|
| candidato.fecha **>** último aplicado | Avance normal. Al terminar, el anterior → `Superado` (`superseded_by`). |
| candidato.fecha **==** último aplicado | Reejecución/corrección legítima de la **misma fecha**, como **registro independiente** (cond. A). Permitido; se anota. |
| candidato.fecha **<** último aplicado | **Bloqueo duro fail-closed.** **No hay override en v1** (dec. 2). Mensaje: "Reimportar un catálogo anterior NO es un rollback; alteraría vigencias y retiraría productos. Operación prohibida." |

Dos catálogos del **mismo mes** en **días distintos** son versiones distintas ordenadas por día; varios el
mismo mes conviven sin problema. El guard es sobre la **fecha del catálogo** (`catalog_period`),
independiente de las vigencias (`valid_from`/`valid_upto`) de cada Item Price.

---

## 7. Decisión — concurrencia (cond. B) — un solo Apply a la vez sobre el dataset

Dos Apply simultáneos —aunque sean de catálogos distintos— corromperían el mismo conjunto de Items/Item
Prices. Se adopta un **mutex global de aplicación** (no per-catálogo), con doble barrera nativa:

1. **Lock de fila + estado:** al iniciar un Apply se toma `for_update` sobre una fila ancla (el Single
   `Microsoft Catalog Sync` o el `Microsoft Catalog` objetivo) y se verifica que **no** exista otra
   `Microsoft Catalog Import` en `status=En curso`. Si la hay → se aborta fail-closed ("Hay una aplicación
   en curso"). El `for_update` serializa aplicaciones concurrentes durante la transacción.
2. **Recuperación de lock huérfano (impedimento I-3):** una Import puede quedar `En curso` si el proceso
   muere (kill, caída). Se define un **timeout de heartbeat** (`started_at` + margen): pasado el umbral,
   una Import `En curso` se considera **huérfana** y el administrador puede marcarla `Fallo` desde la GUI
   (acción explícita, nunca automática en migrate). No se reutiliza silenciosamente.

---

## 8. Decisión — invalidación del Dry Run (cond. E) — firma de estado

Un Dry Run es una foto; entre la revisión y el Apply pueden cambiar el archivo **o el estado**. Además del
digest (§5.3), el Dry Run captura una **`state_fingerprint`**: hash determinista del estado relevante
contra el que se calculó el plan, compuesto por:

- `file_digest` del catálogo;
- identidad del último `Microsoft Catalog` **`Aplicado`** (para detectar que entró otro catálogo entre
  medias);
- firma del universo gestionado que afecta el plan: conjunto de `item_code` MS existentes
  (`ms_product_id` set) con su `ms_catalog_active` y `disabled` (lo que decide nuevos/retiros/
  reactivaciones/transición en `_plan`).

**En el Apply** se recalcula la firma y se exige que coincida con la del Dry Run `Exito` revisado. Si
difiere → el Dry Run está **obsoleto** → bloqueo fail-closed exigiendo un **Dry Run fresco**. Esto
garantiza "aplicado = revisado" a nivel **plan**, no solo de archivo (re-verificación fresca inmediata
antes de la operación sensible, alineado con el estándar del ecosistema).

---

## 9. Decisión — salvaguarda de retiro (cond. D)

El retiro masivo accidental (archivo incompleto/truncado) es el riesgo operativo más caro. Salvaguardas:

1. **El Dry Run identifica claramente los retiros:** ya reporta `items_to_retire` + `details.to_retire`
   (acotado a 50, con conteo total aparte). El reporte `frappe.msgprint` (ADR-0004) **destaca** el bloque
   de retiros y el `retirement_pct` (% sobre Items MS gestionados).
2. **Guard de proporción de retiro:** si `retirement_pct` supera un umbral configurable (p. ej. 10 %), el
   Apply se **bloquea fail-closed** indicando el posible archivo incompleto. El desbloqueo requiere una
   **confirmación explícita** del administrador registrada en la Import (este es un *acknowledgement* de un
   retiro legítimo grande — **no** es el override de catálogo anterior, que sigue prohibido, §6).
3. **Chequeo de completitud:** si `rows_read` es drásticamente menor que el universo del catálogo vigente,
   el Dry Run lo advierte como señal de archivo incompleto, reforzando el guard anterior.

---

## 10. Decisión — flujo GUI rediseñado (consola)

1. **Adjuntar archivo** en el Single → acción *Registrar catálogo*: calcula digest, detecta/confirma hoja,
   **exige `catalog_period`** (dec. 1), dedup por contenido, crea/enlaza el `Microsoft Catalog`
   (`Recibido`); `catalog_file`/`file_digest` quedan inmutables (cond. A).
2. **Dry Run** → crea `Microsoft Catalog Import` (`Dry Run`), ejecuta `sync_microsoft_catalog(dry_run=1)`
   (sin escribir), captura `file_digest` + `state_fingerprint` (§8), guarda métricas + `retirement_pct` +
   `result_json`; catálogo → `Validado`. Reporte `frappe.msgprint` de ADR-0004 conservado, con retiros
   destacados (§9).
3. **Aplicar catálogo** → mutex de concurrencia (§7) → guard de versión (§6) → assert digest + firma de
   estado vigentes (§5.3, §8) → guard de retiro (§9) → log `En curso` commit (§5.2) → `_apply` atómico
   (§5.1) → sella procedencia en Item Price (§3) → marca catálogo `Aplicado` y el anterior `Superado`. La
   confirmación nativa del botón Aplicar (ADR-0004), la Company fail-closed y `CatalogError` se mantienen.

---

## 11. Nativo reutilizado vs. nuevo (§14.3 del encargo)

| Elemento | Decisión |
|---|---|
| Identidad del Item (`keys.py`, `MS-…`) | **Existente, intacto** (§9.1). |
| Costo e histórico de precio (Item Price + Price List + vigencias) | **Existente, intacto** (§7, §9.3, cond. F). |
| Retiro `ms_catalog_active=0 / disabled=0` + cierre de vigencias | **Existente, intacto** (§9.2, ADR-0004). |
| Archivo original (File) y `get_content()` | **Nativo reutilizado** para conservar/validar Excel y digest. |
| Trail campo-a-campo de Item Price | **`Version`/Track Changes nativo** (no log propio). |
| Consulta de historial por GUI | **List views nativas** de los 2 DocTypes nuevos. |
| Serialización de aplicaciones | **`for_update` nativo** + guard de estado (§7). |
| `Microsoft Catalog` / `Microsoft Catalog Import` | **DocTypes nuevos** (sin equivalente nativo). |
| `ms_created_import`, `ms_last_import` en Item Price | **Custom Fields nuevos** (fixtures), no schema patch. |
| `read_catalog(sheet=None)`, apply atómico, digest, firma de estado, guards | **Cambios de código** en `catalog.py`/`sync.py`/`pricing.py`, sin tocar identidad ni upstream. |

**Metadata por fixtures; DocTypes por código; sin data patch (§11, ADR-0004):** instalables por
`bench install-app`/`migrate`. **No** hay migración automática de datos en migrate. El registro de la
línea base (§12) es **acción GUI autorizada**, no patch.

---

## 12. Compatibilidad con el estado existente (§11, dec. 4)

- **Item Price existentes (≈3 932):** procedencia `null` (honesto). **Sin backfill** de procedencia ni de
  condiciones económicas. La próxima Apply sella `ms_last_import` en los que toque; `ms_created_import`
  queda `null` (no inventamos quién los creó).
- **Catálogo ya aplicado** ("Cotizador Licencias v 0926 LM.xlsx", 2026-09-26): acción GUI **autorizada,
  idempotente, de solo registro** *Registrar catálogo actual como línea base* → crea su `Microsoft Catalog`
  (`Aplicado`, digest del archivo presente en el Single, `catalog_period` capturado manualmente)
  **sin reaplicar** y **sin asignar procedencias históricas no demostrables** (dec. 4). Da al guard de
  versión (§6) un piso de referencia.
- No se reconstruye historia inexistente ni se elimina información.

---

## 13. Invariantes preservadas (§9) y pruebas de aceptación (§12)

**Invariantes:** (1) identidad determinista intacta; (2) retiro `ms_catalog_active=0/disabled=0` + cierre
sin borrar, intacto; (3) primero nativo (Item/Item Price/File/Version); (4) Company fail-closed +
`CatalogError`; (5) sin conocimiento Microsoft en `erpnext_proposals`.

**Cobertura de §12 (19 pruebas):** 1 registro → `Microsoft Catalog`; 2 conservación del Excel → File
inmutable + digest (cond. A); 3–4 Dry Run/Apply → Import por corrida; 5 resultado → `result_json`+métricas;
6–7 update/alta → motor existente; 8 condiciones económicas → sitio con ambas apps (§8 CONTINUIDAD); 9
reejecución idempotente → §5.1; 10 duplicado por contenido → digest unique (§5.3); 11 versión posterior →
guard (§6); 12 precios anteriores → vigencias nativas (cond. F); 13 trazabilidad → `ms_created/last_import`
(§3); 14 bloqueo de catálogo anterior → guard duro sin override (§6); 15 archivo incompleto/hoja faltante →
`read_catalog` fail-closed (§4) + guard de retiro (§9); 16 fallos parciales/reintentos → Apply atómico +
rollback + log superviviente (§5); 17 historial por GUI → list views; 18 estado histórico → §12 sin
backfill; 19 compatibilidad con overhaul económico → adaptador de periodicidad ya corregido (fuera de este
ADR). Concurrencia (cond. B) e invalidación de Dry Run (cond. E) añaden cobertura a 9, 11, 16.

---

## 14. Consecuencias

- Catálogos e importaciones versionados, auditables y consultables por GUI.
- Cada Item Price nuevo/modificado sabe de qué ejecución vino; el trail fino es el `Version` nativo.
- Reimportar un catálogo anterior es imposible por diseño (sin override).
- "Aplicado = revisado" garantizado a nivel archivo **y** plan (digest + firma de estado).
- Apply todo-o-nada; un fallo no deja estado parcial **y** su log sobrevive.
- Aplicaciones serializadas; retiros masivos accidentales bloqueados por umbral.
- El motor de ADR-0003/0004 se conserva; no hay sincronizador paralelo.
- Costo: Apply más lento (transacción única) — ver impedimentos I-2.

---

## 15. Alternativas descartadas

- Mantener solo el Single con `last_run_*` (sin historial/versión/trazabilidad).
- Child tables dentro del Single (frágil; sin permisos/list view/links por fila).
- Tabla paralela de precios con versión propia (viola §9.3/§7/cond. F).
- Data patch para procedencia o línea base (prohibido §11/ADR-0004; se usa acción GUI autorizada).
- Versionar por nombre de archivo (inseguro; se versiona por `file_digest` + `catalog_period` manual).
- Commits por lotes (no resuelven G; transacción única).
- **Override de catálogo anterior** (rechazado por dirección en v1, dec. 2).
- Crear la Import dentro de la transacción atómica (se perdería el log al rollback — ver I-1/§5.2).

---

## 16. Fuera de alcance

- Ejecutar cualquier sincronización (Dry Run o Apply): suspendida hasta autorización.
- Cambios en `erpnext_proposals` (bloqueo de Proposals vigente; overhaul conservado íntegro).
- Backfill de condiciones económicas (lo hace el sync ordinario ya corregido).
- Automatización/scheduler de la carga (posible fase futura).
- Limpieza de `docs/usuario/catalogo-microsoft.md` (deuda documental de ADR-0004).

---

## 17. Impedimentos técnicos concretos (a considerar en construcción)

- **I-1 — Rollback borra el log (RESUELTO en diseño, §5.2).** La fila de Import debe crearse y
  **commitearse antes** de abrir la transacción atómica, y el fallo registrarse en transacción nueva tras
  `rollback(save_point=...)`. Si se usa un savepoint anidado, verificar que `frappe.db.rollback(save_point)`
  revierte solo lo comercial y que el `commit` del log inicial no arrastra cambios comerciales previos
  (crear el log como **primera** escritura de la operación).
- **I-2 — Transacción única de ~3 934 `Item.save`.** `Item` dispara validaciones/hooks pesados
  (`on_update`, website, etc.); 4 k en una sola transacción implica **locks largos** sobre `tabItem`/
  `tabItem Price` y mayor uso de memoria. Mitigación: ejecutar la carga **fuera de horario**, medir sobre
  una **copia restaurada** (no producción) y evaluar tiempo/locks reales antes de dar por buena la
  transacción única. Si la medición lo exige, la única alternativa compatible con "revertir todo" es
  reducir el trabajo por Item (no desactivar validaciones core), no volver a commits por lotes.
- **I-3 — Lock huérfano.** Una Import `En curso` tras una caída bloquearía futuras aplicaciones.
  Mitigación: timeout de heartbeat + reset **manual** desde la GUI (§7). Nunca reset automático en migrate.
- **I-4 — Inmutabilidad real del File.** Frappe no garantiza inmutabilidad física del contenido de un
  `File` (puede sobrescribirse en disco/almacenamiento externo). La garantía efectiva es el **digest
  reverificado** en cada Apply (§5.3): si el contenido cambió, el digest no coincide y se bloquea. El
  campo `catalog_file` read-only evita el cambio por GUI, pero el digest es la salvaguarda fuerte.
- **I-5 — Track Changes global en Item Price.** Activar `track_changes` en `Item Price` (Property
  Setter-fixture) genera `Version` para **todas** las Item Price (incluidas selling), no solo las de
  `Microsoft NCE - Compra` — overhead de volumen a considerar. Alternativa si pesa: registrar la
  procedencia solo con los dos Custom Fields (§3) y **no** activar Track Changes global, aceptando trail
  más grueso. Decisión de volumen a validar en construcción.
- **I-6 — Firma de estado sobre ~3 934 Items.** Calcular `state_fingerprint` (§8) recorre el universo MS
  gestionado en Dry Run y Apply. Es una lectura acotada (`item_code`, `ms_catalog_active`, `disabled` por
  `ms_product_id` set), barata frente al costo del propio sync; se ordena determinísticamente antes de
  hashear para que la firma sea estable.
