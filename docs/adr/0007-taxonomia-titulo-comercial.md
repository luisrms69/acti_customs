# ADR-0007 — Taxonomía de título comercial (clasificador del cotizador)

## Estado
Aceptada — 2026-12-07. Consume el mecanismo genérico de `erpnext_proposals`
([ADR-0035](../../../erpnext_proposals/docs/adr/0035-sugerencia-titulo-comercial.md)), Opción II.

## Contexto

`erpnext_proposals` sugiere `proposal_title` mediante un hook genérico (`proposal_title_classifiers`) pero
**no** define taxonomía: cada app cliente aporta la suya. El cliente necesita ocho títulos comerciales en
lenguaje natural derivados de su catálogo, **sin crear campos, DocTypes ni clasificación nueva**.

## Decisión

`acti_customs.acti_customizations.proposal_title.classify` se registra en `proposal_title_classifiers` y
mapea la clasificación **existente** a un título:

1. **Item Group de los artículos, consciente del árbol.** Por cada grupo se recorre el grupo y sus
   ancestros (nested set) de **hoja a raíz** y gana el **ancla más específica**. Anclas → título:
   - `Licenciamiento Microsoft` → *Propuesta de licenciamiento Microsoft*
   - `Licenciamiento de Software` / `Licenciamiento SENDGRID` / `Suscripciones SaaS` /
     `Servicios de Hosting y Dominios` → *Propuesta de licenciamiento de software*
   - `Bolsas de Horas` → *Propuesta de bolsa de horas*
   - `Servicios de Consultoria` / `Consultoría y Asesoría` / `Consultoria para Plataformas` → *Propuesta de consultoría*
   - `Servicios Profesionales (Honorarios)` / `Servicios administrativos y profesionales` → *Propuesta de servicios profesionales*
   - `Infraestructura y Tecnología` / `Infraestructura` / `Servidores y Almacenamiento` / `Equipos de Red` → *Propuesta de infraestructura tecnológica*
   - `Equipos de Cómputo` / `Componentes y Refacciones` → *Propuesta de suministro de equipos*
2. **Respaldo por Proposal Template** (solo si los artículos no clasifican): coincidencia por palabra clave
   del nombre (`licenciamiento microsoft`, `bolsa de horas`, `consultor`, `servicios profesionales`).
3. El genérico **«Propuesta comercial»** y la regla agregada (una categoría / **mixto → comercial** sin
   prioridad / respaldo plantilla / sin señal → no prellenar) los aplica `erpnext_proposals`, no esta app.

## Consecuencias
- La taxonomía del cliente vive en su app; `erpnext_proposals` permanece agnóstico.
- Si un Item Group o Template no está mapeado, cae al fallback genérico (degradación limpia).
- La tabla es un **constante en código** (ni campo ni DocType); se amplía editando el mapeo.

## Alternativas descartadas
- Tabla embebida en `erpnext_proposals` (acoplaría la app genérica a la taxonomía del cliente).
- Campo/DocType de "tipo de propuesta" (prohibido por alcance).
