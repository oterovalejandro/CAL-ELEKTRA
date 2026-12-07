# 20 · Acopladores direccionales y limitaciones de uso

Versión 0.16.0. Tres novedades:

1. **Acopladores direccionales:** la especificación del fabricante ahora es por bandas o en frecuencias puntuales, como en sus hojas de datos.
2. **Medida como el laboratorio:** se miden cuatro pares y se evalúa cada magnitud por puerto y por sentido.
3. **Certificado del acoplador:** se genera con la plantilla de Word del laboratorio.

Además, todos los certificados (cables y acopladores) recogen las **limitaciones de uso** de un equipo:

- un puerto que no se debe usar;
- un parámetro no garantizado, con toda su traza o en un rango;
- un rango de frecuencias de uso.

El EUT del ejemplo nuevo es un Mini-Circuits ZGBDC35-93HP+ (referencia ficticia LE9302.001). La especificación es la de su hoja de datos: es la misma que trae el certificado LE0487.043 del laboratorio.

![Certificado del acoplador de ejemplo: criterios y comentarios, figuras 5 a 8 (pérdida de inserción, acoplamiento Fwd y Rev, aislamiento) y tabla 5](capturas/v16/60_certificado_acoplador.png)

## 1. Cada dato en su sitio

| Dato | Dónde | Nivel del campo |
|---|---|---|
| Familia (rango y acoplamiento), conectores que admite | Grupo · Identificación | (del grupo) |
| Acoplamiento nominal (20 dB, 35 dB, 40 dB…) | Grupo · Identificación | `grupo` |
| Rango de frecuencia | Grupo · Identificación; el modelo solo lo reduce | `modelo` |
| Especificación del fabricante: acoplamiento mínimo y máximo (o tolerancia sobre el nominal), pérdida de inserción máxima, directividad mínima, aislamiento mínimo, VSWR máximo de la línea principal y de los puertos acoplados | Modelo (el grupo puede dar una común) | `modelo` |
| Conectores In, Out, Coupl. Fwd y Coupl. Rev | Modelo | `modelo` |
| Tolerancia adicional y valores que sustituyen a los del modelo | Plantilla de ensayo (`criterios_acoplador`) | — |
| Valores propios de un EUT concreto | EUT (`servicios/<LE>/eut.yaml`) | — |

- **Los puertos de la categoría:**
  - In (entrada) y Out (salida);
  - Coupl. Fwd: acoplado de la onda transmitida;
  - Coupl. Rev: acoplado de la onda reflejada; es el aislado de un acoplador simple.
- **Signos:** el fabricante da las atenuaciones en dB positivos y el VSWR como relación (1,50 = 1,50:1). CAL-ELEKTRA guarda y escribe lo mismo; solo al comparar los pasa al signo de los parámetros S.
- **Sin cambios de formato:** la categoría sigue siendo `acoplador`.
- **Campo de antes de 0.16:** `perdidas_retorno_min_db` (un RL mínimo para todos los puertos) ya no se pide. Si un modelo lo tiene, da el VSWR máximo de todos los puertos: RL 14 dB → VSWR 1,4985.
- **Nuevo grupo:** el asistente pregunta el acoplamiento nominal y el rango (paso «Identificación»). La especificación va en cada modelo.

## 2. La especificación por bandas o en frecuencias puntuales

Los campos de la especificación son de tipo `numero_bandas` (`core/bands.py`). Cada uno admite tres formas:

- **un número**, igual en todo el rango;
- **bandas** (`hasta`);
- **valores puntuales** (`en`).

```yaml
# catalogo/modelos/zgbdc35_93hp.yaml (extracto)
campos:
  acoplamiento_min_db:                 # «33 dB mínimo en el rango 900 MHz a 1050 MHz…»
    - { hasta: 1.05 GHz, valor: 33 }
    - { hasta: 9 GHz, valor: 31 }
  acoplamiento_max_db:
    - { hasta: 8 GHz, valor: 37.5 }
    - { hasta: 9 GHz, valor: 37 }
  perdidas_insercion_max_db:           # «0.20 dB máximo a 900 MHz…»
    - { en: 900 MHz, valor: 0.20 }
    - { en: 6 GHz, valor: 0.25 }
    - { en: 9 GHz, valor: 0.30 }
  directividad_min_db:
    - { en: 900 MHz, valor: 22 }
    - { en: 3 GHz, valor: 20 }
    - { en: 6 GHz, valor: 14 }
    - { en: 8 GHz, valor: 12 }
    - { en: 9 GHz, valor: 8 }
  vswr_linea_principal_max: 1.5
  vswr_acoplados_max:                  # «≤ 1.43:1 (900-6000 MHz) y ≤ 1.50:1 (6000-9000 MHz)»
    - { hasta: 6 GHz, valor: 1.43 }
    - { hasta: 9 GHz, valor: 1.50 }
```

- **En el formulario** se escribe igual que el VSWR de los conectores de un cable:
  - por bandas: «33 hasta 1,05 GHz; 31 hasta 9 GHz»;
  - en frecuencias puntuales: «0,2 a 900 MHz; 0,25 a 6 GHz; 0,3 a 9 GHz».
  El botón «Bandas…» abre la tabla.
- **Regla del punto medio:** es la del laboratorio, certificado LE0487.039. Un valor declarado en una frecuencia vale hasta el punto medio con la frecuencia declarada siguiente; el último vale por encima. Con la directividad del ejemplo:
  - 22 dB hasta 1,95 GHz;
  - 20 dB hasta 4,5 GHz;
  - 14 dB hasta 7 GHz;
  - 12 dB hasta 8,5 GHz;
  - 8 dB por encima.
  Los valores se guardan como se declararon (`points`): el certificado los escribe igual y añade el comentario de la regla.
- **Ventana del acoplamiento:**
  - con mínimo y máximo, son los límites;
  - sin ellos, el nominal ± `tolerancia_acoplamiento_db` (por bandas también): «20 dB ± 1 dB».
- **Aislamiento:** si el fabricante no lo da, es el acoplamiento mínimo + la directividad mínima, como en los certificados del laboratorio.

## 3. Criterios de aceptación

Los criterios son la especificación más la tolerancia que añade la plantilla de ensayo. Cada valor se toma del primero que lo tenga:

1. el EUT, si tiene valores propios;
2. la plantilla de ensayo (`criterios_acoplador`);
3. el modelo del EUT;
4. su grupo.

```yaml
# procedimientos/acoplador_2_18ghz_20db.yaml (extracto): el modelo de ejemplo no da especificación
criterios_acoplador:
  tolerancia_acoplamiento_db: 1          # 20 dB ± 1 dB
  directividad_min_db: 12
  perdidas_insercion_max_db: 1.2
  vswr_linea_principal_max: 1.4985       # RL 14 dB
  vswr_acoplados_max: 1.4985
  tolerancia_adicional_db: 0             # ensancha el acoplamiento, la pérdida de inserción y el aislamiento
```

- **La tarjeta «Criterios de aceptación del acoplador»** del editor de plantillas:
  - un campo por valor, por bandas, con el botón «Bandas…». Vacío, vale el del modelo, que se muestra como sugerencia: «— (modelo: 33 hasta 1,05 GHz; 31 hasta 9 GHz)»;
  - la tolerancia adicional;
  - debajo, los criterios que resultan con el EUT elegido, como los escribirá el certificado.
- **La plantilla del ZGBDC35-93HP+** (`acoplador_0_9_9ghz_35db`) no da valores: usa los del modelo.

![Criterios de aceptación del acoplador en el editor de plantillas](capturas/v16/61_plantilla_criterios_acoplador.png)

## 4. Las medidas: cuatro pares

Cada par se mide con un puerto en PR1, otro en PR2 y los otros dos en las cargas de 50 Ω del setup. Las plantillas de ejemplo miden los cuatro pares del laboratorio, en este orden:

| Par (PR1 – PR2) | Da | Trazas |
|---|---|---|
| In – Out | Línea principal | S21 = pérdida de inserción Fwd, S12 = Rev, S11 / S22 = VSWR de In / Out, retardo de grupo de S21 |
| In – Coupl. Fwd | Acoplamiento Fwd | S21; S22 = VSWR de Coupl. Fwd |
| Out – Coupl. Rev | Acoplamiento Rev | S21; S22 = VSWR de Coupl. Rev |
| In – Coupl. Rev | Aislamiento | S21 = acoplamiento + directividad, en Coupl. Rev |

- **Directividad** = aislamiento − acoplamiento Rev. Se calcula en dB de S21, los dos medidos en Coupl. Rev: D = C_rev − I. Su incertidumbre es U_D = √(U_I² + U_C²).
- **Ensayos de 0.8 a 0.15:** midieron el aislamiento Out → Coupl. Fwd. Para ellos, D = C_fwd − I.
- **VSWR de cada puerto:** sale de una sola medida, con U_VSWR = 2·U_ρ/(1 − ρ)². In y Out salen de la línea principal.
- **Retardo de grupo y su incertidumbre:** como en los cables (docs/10 §5).
- **Fórmulas:** están en `procedures/coupler.py` (`coupler_traces`) y en docs/10 §5.6.
- **Pares a medir:** el editor de plantillas permite marcar los que se quieran. Se miden en el orden de la plantilla.

### 4.1 En la ventana del ensayo

La gráfica del acoplador tiene dos paneles:

- la reflexión de cada puerto (RL o VSWR);
- la transmisión de cada medida (IL, C, C, I).

Cada panel lleva los límites de los criterios.

Las otras pestañas:

- **«Pasa / falla»:** una fila por magnitud y puerto o sentido:
  - VSWR de In, Out, Coupl. Fwd y Coupl. Rev;
  - pérdida de inserción y acoplamiento, Fwd y Rev;
  - aislamiento;
  - directividad.
- **«Tabla»:** las tablas 4 y 5 del certificado (§6.3).

## 5. La evaluación

Cada punto del rango de uso se compara con su límite. El rango de uso es el nominal del acoplador dentro de las frecuencias del ensayo. Los límites, en el signo de los parámetros S, con t la tolerancia adicional:

```
−(C_max + t) ≤ C_fwd, C_rev ≤ −(C_min − t)        IL_fwd, IL_rev ≥ −(IL_max + t)
I ≤ −(I_min − t)                                    D ≥ D_min        VSWR ≤ VSWR_max
```

- **Entradas del registro (`evaluacion`):** una por criterio, con su `clave`:
  - `vswr_linea_principal`, `vswr_acoplados`;
  - `perdida_insercion`, `acoplamiento`;
  - `aislamiento`, `directividad`.
- **Cada entrada** tiene sus `parametros`:
  - In / Out, Fwd / Rev o I / D;
  - por parámetro: resultado, puntos evaluados, fallos, peor margen y su frecuencia.
- **Sin dato del fabricante:** el criterio no se evalúa.
- **Especificación guardada:** el registro guarda en `valores_nominales` la especificación con la que se evaluó (`CouplerSpecification.to_record`). Los registros de 0.8.3 a 0.15, con límites escalares, se leen igual.
- **Resultados (`resultados`):**
  - mínimo y máximo de cada magnitud en el rango de uso;
  - la directividad mínima con su incertidumbre y su frecuencia.
- **CSV:** `<ensayo>_acoplador.csv` trae todas las magnitudes con su incertidumbre y sus límites.

## 6. El certificado del acoplador

«Certificado…» en la ventana del ensayo o en «Ensayos» lo genera para un ensayo de `vna_acoplador` terminado. La plantilla es `informes/certificado_acoplador.docx` de la biblioteca, salvo que `informe.plantilla` diga otra. Se hizo a partir del certificado LE0487.043 del laboratorio, con las mismas páginas:

- portada;
- control de cambios;
- equipos;
- requisitos y criterios;
- condiciones;
- limitaciones y comentarios;
- figuras;
- tablas 4 (línea principal) y 5 (líneas secundarias), en horizontal;
- resultado final.

Sin datos del ejemplo ni del cliente. Como en la plantilla de cables (docs/13 §3.2), las fechas DATE pasan a ser la fecha del informe, fija, y la «Ref.» es la referencia del certificado.

### 6.1 Figuras

Una por magnitud medida, numeradas por orden, cada una con el título encima como en el original:

| Clave | Figura | Cuándo |
|---|---|---|
| `vswr_in`, `vswr_out` | VSWR asociado a RL Fwd / Rev de la línea principal | Siempre |
| `vswr_cpl_fwd`, `vswr_cpl_rev` | VSWR de las líneas secundarias | Si el fabricante declara el VSWR de los puertos acoplados |
| `il_fwd` | Pérdida de inserción de la línea principal Fwd | Siempre |
| `cpl_fwd`, `cpl_rev` | Acoplamiento Fwd y Rev | Siempre |
| `iso` | Línea secundaria + aislamiento por directividad | Si se midió el aislamiento |
| `delay` | Desfase de grupo de la línea principal | No en un barrido logarítmico |

- **Formato:** el de las gráficas del laboratorio (`figures.coupler_figure`; solo el formato, sin sus algoritmos):
  - 16 × 4 in a 300 ppp;
  - traza azul con la banda de incertidumbre (leyenda «u_exp(unidad) ±media»);
  - límite «Limit» en salmón;
  - fase debajo en las transmisiones;
  - eje x en el rango de uso.
- **Ficheros:** quedan como PNG en `<referencia>_figuras/`, junto al .docx.

### 6.2 Comentarios

Los genera el programa:

- **Regla del punto medio:** si algún valor está declarado en frecuencias puntuales.
- **Directividad:** «La directividad, obtenida como diferencia entre el aislamiento (Figura n) y el acoplamiento Rev. (Figura m), es como mínimo de X dB ± U dB a F, por encima del (o por debajo del) mínimo de D dB declarado por el fabricante.»
  - Los números de figura son los del certificado.
  - Sin incertidumbre, se omite «± U dB».
- **«N/A»:** si alguna fila no tiene incertidumbre, porque su nivel está fuera del rango de niveles del fichero de incertidumbres del VNA.

### 6.3 Tablas 4 y 5

Una fila por frecuencia del certificado: `informe.frecuencias`, 21 por defecto, con la misma regla que los cables (docs/13 §3.5). Cada fila toma los valores del punto medido más cercano. El VSWR va suavizado al 1 %.

- **Tabla 4, línea principal:**
  - frecuencia;
  - VSWR de In y de Out, con su U;
  - límite de VSWR;
  - pérdida de inserción Fwd, con su U;
  - límite de pérdida;
  - desfase de grupo, con su U.
- **Tabla 5, líneas secundarias:**
  - frecuencia;
  - acoplamiento Fwd y Rev, con su U;
  - ventana del acoplamiento («-33.0, -37.5 dB»);
  - aislamiento, con su U;
  - límite de aislamiento.

La pestaña «Tabla» de la ventana del ensayo enseña las dos tablas con dos columnas más: la pérdida de inserción Rev y la directividad. «Copiar tablas» las copia.

![La pestaña «Tabla» del ensayo del ZGBDC35-93HP+: la línea principal](capturas/v16/63_acoplador_tablas.png)

### 6.4 Variables de la plantilla

Las comunes a todos los certificados (`report.common_context`) están en docs/13 §3.4: portada, fechas, equipos, condiciones, `cambios`, `limitaciones`, `resultado_final`. Las propias del acoplador:

| Variable | Contenido |
|---|---|
| `magnitudes` | «la pérdida de inserción, acoplamiento, en Fwd. y Rev., aislamiento por directividad en Fwd. y VSWR de todos los puertos del equipo» (según lo medido) |
| `rango.inicio`, `rango.fin` | Rango de uso; `rango_medido` es el del barrido |
| `criterios_titulo`, `criterios[]`: `nombre`, `lineas[]` | Criterios como los escribe el laboratorio («31 dB mínimo en el rango 1050 MHz a 9000 MHz», «0.20 dB máximo a 900 MHz») |
| `comentarios[]` | §6.2 |
| `figuras[]`: `clave`, `numero`, `titulo`, `imagen` | §6.1 |
| `principal[]`: `frecuencia`, `vswr_in`, `u_vswr_in`, `vswr_out`, `u_vswr_out`, `limite_vswr`, `perdida`, `u_perdida`, `perdida_rev`, `u_perdida_rev`, `limite_perdida`, `retardo`, `u_retardo` | Tabla 4 |
| `secundaria[]`: `frecuencia`, `cpl_fwd`, `u_cpl_fwd`, `cpl_rev`, `u_cpl_rev`, `limite_acoplamiento`, `aislamiento`, `u_aislamiento`, `limite_aislamiento`, `directividad`, `u_directividad`, `limite_directividad`, `vswr_cpl_fwd`… | Tabla 5 |

El editor de plantillas enseña la tarjeta «Certificado de calibración» en las plantillas de cables y de acopladores. El marcador de su campo «Plantilla de Word» es la de cada algoritmo.

## 7. Limitaciones de uso

Un equipo que no cumple en todo puede quedar apto con limitaciones. Hay tres formas, que valen para todos los certificados:

| Tipo | Qué dice | Qué no se evalúa | Texto del certificado |
|---|---|---|---|
| `puerto` | Un puerto no se debe usar | Las magnitudes que dependen de él (Coupl. Rev → VSWR de Coupl. Rev, acoplamiento Rev, aislamiento, directividad) | «No utilizar el puerto Coupl. Rev (conector dañado).» |
| `parametro` | Un parámetro no se garantiza, con toda su traza o en un `rango` | Ese parámetro (en el rango) | «Aislamiento entre 1 GHz y 2 GHz: parámetro no garantizado; no utilizar el equipo en medidas que dependan de él.» |
| `rango_frecuencia` | Uso limitado a un rango | Todos fuera del rango | «Uso limitado al rango de frecuencias de 2 GHz a 9 GHz (fuera de él no cumple la especificación).» |

```yaml
# ensayo.yaml (extracto)
veredicto: PASA_CON_LIMITACIONES
limitaciones:
  - { tipo: puerto, puerto: Coupl. Rev, motivo: conector dañado }
  - { tipo: parametro, parametro: iso, nombre_parametro: Aislamiento, rango: [1 GHz, 2 GHz] }
  - { tipo: rango_frecuencia, rango: [2 GHz, 9 GHz], motivo: fuera de él no cumple la especificación }
```

- **Parámetros con nombre:**
  - acoplador: `vswr_in`, `vswr_out`, `vswr_cpl_fwd`, `vswr_cpl_rev`, `il_fwd`, `il_rev`, `cpl_fwd`, `cpl_rev`, `iso`, `dir` y `delay`;
  - cable (`vna_2_puertos`): `vswr_fwd`, `vswr_rev`, `perdida_fwd`, `perdida_rev` y `retardo`.
- **Puertos:** In, Out, Coupl. Fwd y Coupl. Rev en un acoplador; 1 y 2 en un cable.
- **En la evaluación:** lo que una limitación deja fuera no se evalúa.
  - Un parámetro sin ningún punto evaluado queda `LIMITADO`.
  - Los demás cuentan sus puntos limitados (`limitados`).
  - El veredicto pasa a **PASA_CON_LIMITACIONES** («Pasa con limitaciones») si el resto pasa.
  - Si algo de lo evaluado falla, sigue siendo FALLA.
  - Sin limitaciones, el ensayo vuelve a su veredicto.
- **«Limitaciones…»** (ventana del ensayo y cinta de «Ensayos»; `gui/limitations_dialog.py`):
  - lista las del ensayo;
  - propone las que cubrirían sus fallos: cada parámetro que falla y el rango más ancho donde todo pasa;
  - añade nuevas: tipo, puerto o parámetro, rango opcional y motivo.
  - «Aplicar y evaluar de nuevo» las guarda en el registro y vuelve a evaluar el ensayo con lo que ya tiene (`apply_limitations`).
- **En el certificado** (las dos plantillas), antes de «Comentarios»:
  - el bloque «Limitaciones de uso:»;
  - la frase «El equipo es apto para su uso con las siguientes limitaciones:» con un guion por limitación;
  - «Resultado final: PASA CON LIMITACIONES».
  - Si con ellas el equipo sigue sin cumplir, el título lo dice y el resultado es FALLA.
- **Al cerrar el servicio** (`close_service`):
  - las limitaciones del ensayo del último informe pasan al equipo del inventario, su gemelo, con `desde` (fecha del informe) y `origen` (el certificado);
  - una calibración sin limitaciones se las quita.
  - La ficha del inventario las enseña en la tarjeta «Calibración del equipo».
- **En los hardware setups:**
  - el rango de uso recorta el rango útil del equipo (`frequency_range_of`; información `equipo.limitacion_rango`);
  - un puerto limitado que el setup usa es un error (`equipo.limitacion_puerto`). En un camino, un equipo de 2 puertos usa los dos;
  - un parámetro limitado es un aviso (`equipo.limitacion_parametro`): el operador decide si la medida depende de él.

![Limitaciones de uso de un ensayo de acoplador](capturas/v16/62_limitaciones.png)

## 8. Ejemplos de la biblioteca

| EUT | Grupo · modelo | Plantilla | Setup |
|---|---|---|---|
| LE9301.001 | `acoplador_2_18ghz_20db` · `acoplador_n_20db` (sin especificación) | `acoplador_2_18ghz_20db` (criterios en la plantilla) | `acoplador_N_18G`, 2 – 18 GHz, 321 puntos |
| LE9302.001 (ficticio) | `acoplador_0_9_9ghz_35db` · `zgbdc35_93hp` (Mini-Circuits ZGBDC35-93HP+) | `acoplador_0_9_9ghz_35db` (la especificación del modelo, procedimiento ATN-Q-IO-22-181) | `acoplador_N_9G`, 0,9 – 9 GHz, 811 puntos |

Con el VNA simulado, el acoplador tiene el acoplamiento nominal y una directividad 9 dB por encima de la mejor declarada. Su pérdida de inserción es el 70 % de la máxima declarada, o 0,15 + 0,12·√f(GHz) dB si no la declara. Los dos ejemplos pasan.

## 9. Lo que se ha tenido en cuenta del procesado del laboratorio

El laboratorio desarrolló aparte un procesado de acopladores y de sus informes. CAL-ELEKTRA no adopta su arquitectura, pero toma de él:

- los cuatro pares;
- la directividad como aislamiento − acoplamiento Rev;
- los criterios del fabricante por bandas y en frecuencias puntuales, con la regla del punto medio;
- el aislamiento por defecto (acoplamiento mínimo + directividad mínima);
- los comentarios;
- el formato de las figuras;
- el rango de uso en el eje x;
- las 21 filas de las tablas.

Las sondas de corriente de ese procesado quedan fuera por ahora.

## 10. API

| Qué | Dónde |
|---|---|
| Magnitudes, especificación, evaluación, fallos por punto | `procedures/coupler.py`: `coupler_traces`, `CouplerSpecification` (`from_fields`, `limits`, `criteria_lines`, `to_record`, `from_record`), `evaluate_coupler(…, excluded)`, `coupler_failures`, `coupler_verdict` |
| Criterios del EUT, la plantilla, el modelo y el grupo | `procedures/engine.py`: `coupler_values` |
| Certificado | `procedures/coupler_report.py`: `coupler_results`, `figure_list`, `draw_coupler_figures`, `coupler_tables`, `prepare_coupler_certificate`; `procedures/report.py`: `common_context`, `REPORT_TEMPLATES` |
| Figuras | `procedures/figures.py`: `coupler_figure`, `save_figure` |
| Limitaciones | `procedures/limitations.py`: `UsageLimitation`, `limitations_of`, `excluded_points`, `with_limitations`, `limitation_proposals`, `apply_limitations` |
| GUI | `gui/limitations_dialog.py`, `gui/report_tables.py` (`COUPLER_TABLES`), tarjeta de criterios en `gui/procedures_view.py` |
| Tests | `tests/test_coupler_certificate.py`, `tests/test_limitations.py`, `tests/test_engine.py` |
