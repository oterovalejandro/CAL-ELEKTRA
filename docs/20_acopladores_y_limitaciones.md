# 20 · Acopladores direccionales y limitaciones de uso

Versiones 0.16 y 0.17. Qué cubre este documento:

1. **Especificación del fabricante por bandas de frecuencia:**
   - va en el modelo y se edita en una sola tabla, una fila por banda;
   - cada valor vale hasta la frecuencia máxima de su banda;
   - cada equipo (unidad del inventario o EUT) puede tener sus tolerancias propias.
2. **Medida como el laboratorio:**
   - cuatro pares de puertos, evaluados por puerto y por sentido;
   - la directividad, que no se mide, sale del aislamiento menos el acoplamiento Rev.
   - Los puertos libres de cada medida van a las cargas del kit de calibración, con transiciones si hacen falta.
3. **Certificado del acoplador:** se genera con la plantilla de Word del laboratorio, aunque el veredicto sea FALLA y falten las condiciones ambientales.
4. **Limitaciones de uso** en todos los certificados (cables y acopladores):
   - un puerto que no se debe usar;
   - un parámetro no garantizado, con toda su traza o en un rango;
   - un rango de frecuencias de uso.
5. **Comentarios del certificado:**
   - tolerancias distintas de las del fabricante;
   - calibración limitada;
   - incertidumbre no tenida en cuenta;
   - directividad mínima;
   - «N/A».

El EUT del ejemplo es un Mini-Circuits ZGBDC35-93HP+ (referencia ficticia LE9302.001). Su especificación es la de su hoja de datos, la misma que trae el certificado LE0487.043 del laboratorio.

![Certificado del acoplador de ejemplo: criterios y comentarios, figuras y tabla 5 con la directividad](capturas/v17/70_certificado_acoplador.png)

**Novedades de 0.17**

- Vuelve el criterio de bandas de 0.15: un valor vale hasta la frecuencia máxima de su banda. Se quitan los valores en frecuencias puntuales (`en`) y la regla del punto medio de 0.16.
- **La directividad:**
  - tiene su figura en el certificado y su gráfica en la ventana del ensayo;
  - sustituye al aislamiento en la tabla 5.
- **El modelo de un acoplador:**
  - especificación por bandas en una tabla;
  - sin especificaciones S, sin estado y sin variante.
- **Exportar especificaciones a .yaml:** de cualquier modelo, equipo o EUT.
- **Setups de acopladores:** sin cargas propias. Los puertos libres van a las cargas del kit, con transiciones si el puerto no es del conector de esas cargas.
- **Certificados:**
  - el diálogo del certificado ya no falla con los acopladores;
  - se genera con FALLA y sin condiciones ambientales, con avisos.
- **Tolerancias propias de cada equipo**, con su comentario en el certificado.
- **Comentarios:**
  - el de la incertidumbre no tenida en cuenta;
  - el de una calibración limitada, que sustituye al bloque «Limitaciones de uso».

## 1. Cada dato en su sitio

| Dato | Dónde | Nivel del campo |
|---|---|---|
| Familia (rango y acoplamiento), conectores que admite | Grupo · Identificación | (del grupo) |
| Acoplamiento nominal (20 dB, 35 dB, 40 dB…) | Grupo · Identificación | `grupo` |
| Rango de frecuencia | Grupo · Identificación; el modelo solo lo reduce | `modelo` |
| Especificación del fabricante, por bandas (ver la lista de valores bajo la tabla) | Modelo: tabla «Especificación del fabricante por bandas de frecuencia». El grupo puede dar una común | `ambos` |
| Tolerancias propias de un equipo concreto (otras que las del fabricante) | Unidad del inventario o EUT: tarjeta «Parámetros RF y tolerancias» | `ambos` |
| Conectores In, Out, Coupl. Fwd y Coupl. Rev | Modelo | `modelo` |
| Tolerancia adicional y valores que sustituyen a los del modelo | Plantilla de ensayo (`criterios_acoplador`) | — |

Los valores de la especificación del fabricante son:

- acoplamiento mínimo y máximo, o la tolerancia sobre el nominal;
- pérdida de inserción máxima;
- directividad mínima;
- aislamiento mínimo;
- VSWR máximo de la línea principal y de los puertos acoplados.

- **Los puertos de la categoría:**
  - In (entrada) y Out (salida);
  - Coupl. Fwd: acoplado de la onda transmitida;
  - Coupl. Rev: acoplado de la onda reflejada; es el aislado de un acoplador simple.
- **Signos:** el fabricante da las atenuaciones en dB positivos y el VSWR como relación (1,50 = 1,50:1). CAL-ELEKTRA guarda y escribe lo mismo; solo al comparar los pasa al signo de los parámetros S.
- **El modelo de un acoplador** no tiene especificaciones S (ficheros S2P), ni estado, ni variante: el diálogo no los enseña.
- **Campo de antes de 0.16:** `perdidas_retorno_min_db` (un RL mínimo para todos los puertos) ya no se pide. Si un modelo lo tiene, da el VSWR máximo de todos los puertos: RL 14 dB → VSWR 1,4985.

## 2. La especificación por bandas de frecuencia

Los campos de la especificación son de tipo `numero_bandas` (`core/bands.py`). Admiten dos formas:

- **un número**, igual en todo el rango;
- **bandas** (`hasta`): cada valor vale desde el final de la banda anterior hasta su frecuencia «Hasta», incluida. La banda se mantiene hasta su frecuencia máxima.

Una banda sin valor (`valor: null`, «—» en la tabla) quiere decir que el fabricante no lo declara en ella: ahí no se evalúa.

```yaml
# catalogo/modelos/zgbdc35_93hp.yaml (extracto)
campos:
  acoplamiento_min_db:                 # «33 dB mínimo en el rango 900 MHz a 1050 MHz…»
    - { hasta: 1.05 GHz, valor: 33 }
    - { hasta: 9 GHz, valor: 31 }
  acoplamiento_max_db:
    - { hasta: 8 GHz, valor: 37.5 }
    - { hasta: 9 GHz, valor: 37 }
  perdidas_insercion_max_db:           # la hoja: 0,20 dB a 900 MHz, 0,25 dB a 6 GHz, 0,30 dB a 9 GHz
    - { hasta: 900 MHz, valor: 0.20 }
    - { hasta: 6 GHz, valor: 0.25 }
    - { hasta: 9 GHz, valor: 0.30 }
  directividad_min_db:
    - { hasta: 900 MHz, valor: 22 }
    - { hasta: 3 GHz, valor: 20 }
    - { hasta: 6 GHz, valor: 14 }
    - { hasta: 8 GHz, valor: 12 }
    - { hasta: 9 GHz, valor: 8 }
  vswr_linea_principal_max: 1.5
  vswr_acoplados_max:                  # «≤ 1.43:1 (900-6000 MHz) y ≤ 1.50:1 (6000-9000 MHz)»
    - { hasta: 6 GHz, valor: 1.43 }
    - { hasta: 9 GHz, valor: 1.50 }
```

- **Un valor que la hoja da en una frecuencia** vale hasta ella, desde la anterior. La directividad del ejemplo es de 22 dB a 900 MHz, 20 dB de 0,9 a 3 GHz, 14 dB de 3 a 6 GHz, 12 dB de 6 a 8 GHz y 8 dB de 8 a 9 GHz.
- **Los valores en frecuencias puntuales de 0.16** (`en`) ya no se leen: un YAML con `en` da un error que pide escribirlo por bandas.
- **La tabla del modelo** («Especificación del fabricante por bandas de frecuencia», `gui/coupler_spec.py`):
  - una fila por banda, con «Desde» (el final de la anterior), «Hasta» y una columna por valor;
  - las bandas son las de todos los valores juntos;
  - al guardar, cada columna es un número si vale lo mismo en todas las bandas; si no, sus bandas, con las consecutivas iguales unidas.
  - El campo «Hasta» completa la unidad como los demás campos de frecuencia.
- **El certificado** escribe cada banda en el rango de uso: «0.25 dB máximo en el rango 900 MHz a 6000 MHz». Una banda que solo llega al inicio del rango se escribe «0.20 dB máximo a 900 MHz».
- **Ventana del acoplamiento:**
  - con mínimo y máximo, son los límites;
  - sin ellos, el nominal ± `tolerancia_acoplamiento_db` (por bandas también): «20 dB ± 1 dB».
- **Aislamiento:** si el fabricante no lo da, es el acoplamiento mínimo + la directividad mínima, como en los certificados del laboratorio.

![La especificación de un modelo de acoplador por bandas de frecuencia](capturas/v17/71_modelo_acoplador_bandas.png)

## 3. Criterios de aceptación y tolerancias propias

Los criterios son la especificación más la tolerancia que añade la plantilla de ensayo. Cada valor se toma del primero que lo tenga:

1. el equipo calibrado (unidad del inventario o EUT), si tiene tolerancias propias;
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

- **«Parámetros RF y tolerancias»** en el diálogo de un acoplador del inventario («Equipos») y en el de un EUT («Servicios»):
  - la tabla de la especificación de su modelo (o de su grupo), para verla;
  - «Tolerancias propias de este equipo (distintas de las del fabricante)»: marcada, aparece una tabla editable que empieza con los valores del modelo.
  - Se guardan solo los valores que cambian; los demás siguen siendo los del modelo.
  - La ficha del inventario enseña los parámetros RF y marca los propios.
- **El registro del ensayo** guarda en `valores_nominales`:
  - de dónde sale cada valor (`origen`: `equipo`, `plantilla`, `modelo` o `grupo`);
  - si alguno no es del fabricante, la especificación del fabricante (`fabricante`).
- **En el certificado:**
  - los criterios de aceptación son los declarados por el fabricante;
  - cada tolerancia distinta es un comentario, una frase por banda:
    «Para la evaluación del cumplimiento de los criterios de aceptación, en el rango de frecuencia de 1.05 GHz a 9 GHz, se ha tenido en cuenta una tolerancia de 30 dB mínimo sobre el acoplamiento, distinta a la declarada por el fabricante.»
  - La tolerancia adicional de la plantilla da otra frase: «… una tolerancia de 0.5 dB sobre el acoplamiento, la pérdida de inserción y el aislamiento, distinta a la declarada por el fabricante.»
  - Las tablas y las figuras llevan los límites con los que se evaluó.
- **La tarjeta «Criterios de aceptación del acoplador»** del editor de plantillas:
  - un campo por valor, por bandas, con el botón «Bandas…»;
  - vacío, vale el del modelo, que se muestra como sugerencia: «— (modelo: 33 hasta 1,05 GHz; 31 hasta 9 GHz)»;
  - la tolerancia adicional;
  - debajo, los criterios que resultan con el EUT elegido.
- **La plantilla del ZGBDC35-93HP+** (`acoplador_0_9_9ghz_35db`) no da valores: usa los del modelo.

![Las tolerancias propias de un acoplador](capturas/v17/72_tolerancias_propias.png)

## 4. Las medidas: cuatro pares

Cada par se mide con un puerto en PR1 y otro en PR2. Los otros dos van a las cargas de 50 Ω del kit de calibración. Las plantillas de ejemplo miden los cuatro pares del laboratorio, en este orden:

| Par (PR1 – PR2) | Da | Trazas |
|---|---|---|
| In – Out | Línea principal | S21 = pérdida de inserción Fwd, S12 = Rev, S11 / S22 = VSWR de In / Out, retardo de grupo de S21 |
| In – Coupl. Fwd | Acoplamiento Fwd | S21; S22 = VSWR de Coupl. Fwd |
| Out – Coupl. Rev | Acoplamiento Rev | S21; S22 = VSWR de Coupl. Rev |
| In – Coupl. Rev | Aislamiento | S21 = acoplamiento + directividad, en Coupl. Rev |

- **Directividad** = aislamiento − acoplamiento Rev. No se mide: se calcula en dB de S21, los dos medidos en Coupl. Rev: D = C_rev − I. Su incertidumbre es U_D = √(U_I² + U_C²).
- **Ensayos de 0.8 a 0.15:** midieron el aislamiento Out → Coupl. Fwd. Para ellos, D = C_fwd − I.
- **VSWR de cada puerto:** sale de una sola medida, con U_VSWR = 2·U_ρ/(1 − ρ)². In y Out salen de la línea principal.
- **Retardo de grupo y su incertidumbre:** como en los cables (docs/10 §5).
- **Fórmulas:** están en `procedures/coupler.py` (`coupler_traces`) y en docs/10 §5.6.
- **Pares a medir:** el editor de plantillas permite marcar los que se quieran. Se miden en el orden de la plantilla.

### 4.1 Los puertos libres: las cargas del kit y sus transiciones

Desde 0.17 el setup no tiene cargas propias. La plantilla de setup declara qué puertos del DUT quedan libres y con qué kit se terminan:

```yaml
# hardware_setups/plantillas/acoplador_4p.yaml (extracto)
terminaciones:
  puertos: [dut.#3, dut.#4]        # los dos que no van a los planos en cada medida
  kit: kit_cal                     # sus cargas los terminan
  transiciones: [adaptador]        # categorías de las transiciones
```

Si un puerto del acoplador no es del conector de las cargas del kit, el setup le pone transiciones. Por ejemplo, unos puertos acoplados SMA con un kit N. Las transiciones se conectan desde el puerto del DUT, la carga va en su otro extremo, y solo se usan cuando ese puerto queda libre:

```yaml
# hardware_setups/configurados/<setup>.yaml (extracto)
transiciones:
  Coupl. Fwd: [ADP-SMA-N-01]
  Coupl. Rev: [ADP-SMA-N-02]
```

- **En el editor de setups:** al pulsar una carga o una transición del diagrama, el panel enseña las transiciones de ese puerto, con un selector para cualquier puerto del acoplador. Los equipos ya usados en el setup no se ofrecen.
- **En el diagrama:** en el estado «medida», cada puerto libre lleva delante sus transiciones y la «Carga 50 Ω del kit», con su kit y el conector que necesita.
- **Se comprueba** en el análisis del setup y en cada par al lanzar el ensayo (`termination_issues`):
  - las conexiones de las transiciones (géneros y familias);
  - **error** si el kit no tiene ninguna carga en uso del género que necesita un puerto libre, o es de otra familia: hay que poner una transición o usar otro kit;
  - **aviso** si los dos puertos libres necesitan la misma carga y el kit solo tiene una;
  - **aviso** sin kit asignado: no se comprueba.
- **La petición al operador** de cada par dice dónde va cada puerto: «Coupl. Fwd (N 50 Ω hembra) en la carga de 50 Ω del kit «KIT-N-01» (N 50 Ω macho)», o «… con la transición «ADP-SMA-N-01» y, en su otro extremo, la carga…».
- **El registro y el certificado** llevan las transiciones entre los equipos usados.
- **Bibliotecas anteriores:** su plantilla `acoplador_4p` con `carga_1` y `carga_2` da un aviso al cargarla, y `tools/migrar_acopladores.py` la actualiza (§9).

![Los puertos libres de un acoplador en las cargas del kit](capturas/v17/73_setup_cargas_del_kit.png)

### 4.2 En la ventana del ensayo

La gráfica del acoplador tiene tres paneles:

- la reflexión de cada puerto (RL o VSWR);
- la transmisión de cada medida (IL, C, C, I);
- la directividad (aislamiento − acoplamiento Rev), con su incertidumbre y la directividad mínima.

Cada panel lleva los límites de los criterios.

![Las tres gráficas del acoplador: VSWR de cada puerto, transmisión de cada medida y directividad](capturas/v17/75_acoplador_directividad.png)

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

- **La incertidumbre no se suma al valor medido** (regla de decisión del laboratorio). Un punto que pasa, pero no pasaría con valor ± U, hace que el certificado diga: «No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de los criterios de aceptación de la pérdida de inserción.» (§6.2).
- **Entradas del registro (`evaluacion`):** una por criterio, con su `clave`:
  - `vswr_linea_principal`, `vswr_acoplados`;
  - `perdida_insercion`, `acoplamiento`;
  - `aislamiento`, `directividad`.
- **Cada entrada** tiene sus `parametros`:
  - In / Out, Fwd / Rev o I / D;
  - por parámetro: resultado, puntos evaluados, fallos, peor margen y su frecuencia.
- **Sin dato del fabricante:** el criterio no se evalúa.
- **Especificación guardada:** el registro guarda en `valores_nominales` la especificación con la que se evaluó, su origen y la del fabricante (`CouplerSpecification.to_record`). Los registros de 0.8.3 a 0.15, con límites escalares, se leen igual.
- **Resultados (`resultados`):**
  - mínimo y máximo de cada magnitud en el rango de uso;
  - la directividad mínima con su incertidumbre y su frecuencia.
- **CSV:** `<ensayo>_acoplador.csv` trae todas las magnitudes con su incertidumbre y sus límites.

## 6. El certificado del acoplador

«Certificado…» en la ventana del ensayo o en «Ensayos» lo genera para un ensayo de `vna_acoplador` terminado, también con veredicto FALLA y sin condiciones ambientales: lo que falta va en los avisos del diálogo y en la tabla de condiciones queda «—». La plantilla es `informes/certificado_acoplador.docx` de la biblioteca, salvo que `informe.plantilla` diga otra. Se hizo a partir del certificado LE0487.043 del laboratorio, con las mismas páginas:

- portada;
- control de cambios;
- equipos;
- requisitos y criterios;
- condiciones;
- comentarios;
- figuras;
- tablas 4 (línea principal) y 5 (líneas secundarias), en horizontal;
- resultado final.

Sin datos del ejemplo ni del cliente. Como en la plantilla de cables (docs/13 §3.2), las fechas DATE pasan a ser la fecha del informe, fija, y la «Ref.» es la referencia del certificado.

### 6.1 Figuras

Una por magnitud, numeradas por orden, cada una con el título encima como en el original:

| Clave | Figura | Cuándo |
|---|---|---|
| `vswr_in`, `vswr_out` | VSWR asociado a RL Fwd / Rev de la línea principal | Siempre |
| `vswr_cpl_fwd`, `vswr_cpl_rev` | VSWR de las líneas secundarias | Si el fabricante declara el VSWR de los puertos acoplados |
| `il_fwd` | Pérdida de inserción de la línea principal Fwd | Siempre |
| `cpl_fwd`, `cpl_rev` | Acoplamiento Fwd y Rev | Siempre |
| `iso` | Línea secundaria + aislamiento por directividad | Si se midió el aislamiento |
| `dir` | Directividad, diferencia entre el aislamiento y el acoplamiento Rev | Si se midió el aislamiento |
| `delay` | Desfase de grupo de la línea principal | No en un barrido logarítmico |

- **Formato:** el de las gráficas del laboratorio (`figures.coupler_figure`; solo el formato, sin sus algoritmos):
  - 16 × 4 in a 300 ppp;
  - traza azul con la banda de incertidumbre (leyenda «u_exp(unidad) ±media»);
  - límite «Limit» en salmón;
  - fase debajo en las transmisiones (la directividad no tiene);
  - eje x en el rango de uso.
- **Ficheros:** quedan como PNG en `<referencia>_figuras/`, junto al .docx.

### 6.2 Comentarios

Los genera el programa (`procedures/conformity.py` y `coupler_report.py`), en este orden:

- **Tolerancias distintas de las del fabricante** (§3): una frase por valor y banda, y otra para la tolerancia adicional.
- **Calibración limitada** (§7): «Debido a una no conformidad detectada en la calibración del equipo su uso queda restringido a: el rango de frecuencias de 2 GHz a 9 GHz; los puertos In, Out y Coupl. Fwd; medidas que no dependan de la directividad.»
- **Incertidumbre no tenida en cuenta** (§5): «No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de los criterios de aceptación del acoplamiento y de la directividad.» Solo los criterios con algún punto que pasa sin la incertidumbre y no con ella; los puntos sin incertidumbre (N/A) no cuentan.
- **Directividad:** «La directividad (Figura 9), obtenida como diferencia entre el aislamiento (Figura 8) y el acoplamiento Rev. (Figura 7), es como mínimo de X dB ± U dB a F, por encima del (o por debajo del) mínimo de D dB declarado por el fabricante.»
  - Los números de figura son los del certificado.
  - Sin incertidumbre, se omite «± U dB».
- **«N/A»:** si alguna fila no tiene incertidumbre, porque su nivel está fuera del rango de niveles del fichero de incertidumbres del VNA.

Los comentarios de la calibración limitada y de la incertidumbre también los lleva el certificado de cables, que tiene la misma lista `comentarios[]` desde 0.17.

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
  - directividad (aislamiento − acoplamiento Rev), con su U, en lugar del aislamiento (0.17);
  - límite de directividad.

La pestaña «Tabla» de la ventana del ensayo enseña las dos tablas, con la pérdida de inserción Rev de más. «Copiar tablas» las copia.

![La pestaña «Tabla» del ensayo del ZGBDC35-93HP+](capturas/v17/74_acoplador_tablas.png)

### 6.4 Variables de la plantilla

Las comunes a todos los certificados (`report.common_context`) están en docs/13 §3.4. Son la portada, las fechas, los equipos, las condiciones, `cambios`, `limitaciones`, `comentario_limitaciones` y `resultado_final`. Las propias del acoplador:

| Variable | Contenido |
|---|---|
| `magnitudes` | «la pérdida de inserción, acoplamiento, en Fwd. y Rev., aislamiento por directividad en Fwd. y VSWR de todos los puertos del equipo» (según lo medido) |
| `rango.inicio`, `rango.fin` | Rango de uso; `rango_medido` es el del barrido |
| `criterios_titulo`, `criterios[]`: `nombre`, `lineas[]` | Criterios declarados por el fabricante, como los escribe el laboratorio («31 dB mínimo en el rango 1050 MHz a 9000 MHz») |
| `comentarios[]` | §6.2 |
| `figuras[]`: `clave`, `numero`, `titulo`, `imagen` | §6.1 |
| `principal[]`: `frecuencia`, `vswr_in`, `u_vswr_in`, `vswr_out`, `u_vswr_out`, `limite_vswr`, `perdida`, `u_perdida`, `perdida_rev`, `u_perdida_rev`, `limite_perdida`, `retardo`, `u_retardo` | Tabla 4 |
| `secundaria[]`: `frecuencia`, `cpl_fwd`, `u_cpl_fwd`, `cpl_rev`, `u_cpl_rev`, `limite_acoplamiento`, `directividad`, `u_directividad`, `limite_directividad`, `aislamiento`, `u_aislamiento`, `limite_aislamiento`, `vswr_cpl_fwd`… | Tabla 5 (la plantilla del laboratorio usa la directividad) |

El editor de plantillas enseña la tarjeta «Certificado de calibración» en las plantillas de cables y de acopladores. El marcador de su campo «Plantilla de Word» es la de cada algoritmo.

## 7. Limitaciones de uso

Un equipo que no cumple en todo puede quedar apto con limitaciones. Hay tres formas, que valen para todos los certificados:

| Tipo | Qué dice | Qué no se evalúa | En el comentario del certificado |
|---|---|---|---|
| `puerto` | Un puerto no se debe usar | Las magnitudes que dependen de él (Coupl. Rev → VSWR de Coupl. Rev, acoplamiento Rev, aislamiento, directividad) | «los puertos In, Out y Coupl. Fwd» (los que se pueden usar) |
| `parametro` | Un parámetro no se garantiza, con toda su traza o en un `rango` | Ese parámetro (en el rango) | «medidas que no dependan del aislamiento entre 1 GHz y 2 GHz» |
| `rango_frecuencia` | Uso limitado a un rango | Todos fuera del rango | «el rango de frecuencias de 2 GHz a 9 GHz» |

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
- **En el certificado** (las dos plantillas), el comentario del laboratorio, el primero de «Comentarios» tras los de las tolerancias: «Debido a una no conformidad detectada en la calibración del equipo su uso queda restringido a: …», con lo que se puede usar separado por «;». Desde 0.17 sustituye al bloque «Limitaciones de uso» de 0.16. El resultado final es «PASA CON LIMITACIONES» (o FALLA si con ellas sigue sin cumplir). Las variables `limitaciones[]` y `limitaciones_titulo` siguen en el contexto para plantillas propias.
- **Al cerrar el servicio** (`close_service`):
  - las limitaciones del ensayo del último informe pasan al equipo del inventario, su gemelo, con `desde` (fecha del informe) y `origen` (el certificado);
  - una calibración sin limitaciones se las quita.
  - La ficha del inventario las enseña en la tarjeta «Calibración del equipo».
- **En los hardware setups:**
  - el rango de uso recorta el rango útil del equipo (`frequency_range_of`; información `equipo.limitacion_rango`);
  - un puerto limitado que el setup usa es un error (`equipo.limitacion_puerto`). En un camino o una transición, un equipo de 2 puertos usa los dos;
  - un parámetro limitado es un aviso (`equipo.limitacion_parametro`): el operador decide si la medida depende de él.

![Limitaciones de uso de un ensayo de acoplador](capturas/v16/62_limitaciones.png)

## 8. Ejemplos de la biblioteca

| EUT | Grupo · modelo | Plantilla | Setup |
|---|---|---|---|
| LE9301.001 | `acoplador_2_18ghz_20db` · `acoplador_n_20db` (sin especificación) | `acoplador_2_18ghz_20db` (criterios en la plantilla) | `acoplador_N_18G`, 2 – 18 GHz, 321 puntos |
| LE9302.001 (ficticio) | `acoplador_0_9_9ghz_35db` · `zgbdc35_93hp` (Mini-Circuits ZGBDC35-93HP+) | `acoplador_0_9_9ghz_35db` (la especificación del modelo, procedimiento ATN-Q-IO-22-181) | `acoplador_N_9G`, 0,9 – 9 GHz, 811 puntos |

- **Puertos libres:** los dos setups los terminan con las cargas del KIT-N-01. Su kit tiene una carga macho y una hembra, y un acoplador con puertos N hembra necesita dos macho: el análisis avisa de que hace falta otra. LOAD-N-01 y LOAD-N-02 siguen en el inventario.
- **VNA simulado:** el acoplador tiene el acoplamiento nominal y una directividad 9 dB por encima de la mejor declarada. Su pérdida de inserción es el 70 % de la máxima declarada, o 0,15 + 0,12·√f(GHz) dB si no la declara. Los dos ejemplos pasan.

## 9. Bibliotecas anteriores: `tools/migrar_acopladores.py`

Al cargar una biblioteca, CAL-ELEKTRA avisa en dos casos:

- su categoría `acoplador` es anterior a 0.16 (especificación escalar) o de 0.16 (sin tolerancias propias de cada equipo): aviso `categoria.anterior`;
- su plantilla de setup `acoplador_4p` tiene cargas propias: aviso `plantilla_setup.anterior`.

```bash
python tools/migrar_acopladores.py <biblioteca>
```

- Copia antes cada fichero que cambia en `<biblioteca>/copia_antes_de_0.17/`.
- La categoría `acoplador` y la plantilla `acoplador_4p` de la biblioteca de ejemplo sustituyen a las suyas.
- Los setups configurados con esa plantilla pierden `carga_1` y `carga_2`.
- Un modelo de acoplador sin grupo pasa a «Acopladores <fabricante>».
- Los valores de los modelos (escalares) siguen valiendo: un número es una banda que cubre todo el rango.

## 10. Lo que se ha tenido en cuenta del procesado del laboratorio

El laboratorio desarrolló aparte un procesado de acopladores y de sus informes. CAL-ELEKTRA no adopta su arquitectura, pero toma de él:

- los cuatro pares;
- la directividad como aislamiento − acoplamiento Rev;
- los criterios del fabricante por bandas;
- el aislamiento por defecto (acoplamiento mínimo + directividad mínima);
- los comentarios;
- el formato de las figuras;
- el rango de uso en el eje x;
- las 21 filas de las tablas.

La regla del punto medio para los valores en frecuencias puntuales, que se tomó de él en 0.16, se quitó en 0.17: cada banda se mantiene hasta su frecuencia máxima. Las sondas de corriente de ese procesado quedan fuera por ahora.

## 11. API

| Qué | Dónde |
|---|---|
| Bandas | `core/bands.py`: `BandValues` (`parse`, `at`, `to_yaml`; bandas sin valor) |
| Magnitudes, especificación, evaluación, fallos por punto | `procedures/coupler.py`: `coupler_traces`, `CouplerSpecification` (`from_fields`, `limits`, `criteria_lines`, `to_record`, `from_record`, `manufacturer_specification`, `declared_specification`), `evaluate_coupler(…, excluded)`, `coupler_failures`, `coupler_verdict` |
| Criterios del equipo, la plantilla, el modelo y el grupo | `procedures/engine.py`: `coupler_values` (con `origen`), `manufacturer_values` |
| Comentarios de conformidad | `procedures/conformity.py`: `tolerance_comments`, `limitation_comment`, `uncertainty_comment`, `coupler_uncertainty_parameters`, `cable_uncertainty_parameters` |
| Certificado | `procedures/coupler_report.py`: `coupler_results`, `figure_list`, `draw_coupler_figures`, `coupler_tables`, `prepare_coupler_certificate`; `procedures/report.py`: `common_context`, `REPORT_TEMPLATES` |
| Figuras | `procedures/figures.py`: `coupler_figure`, `save_figure` |
| Puertos libres en las cargas del kit | `setups/model.py`: `Terminations` (`terminaciones`), `ConfiguredSetup.transitions` (`transiciones`), `transition_place`; `setups/paths.py`: `Termination`, `ExpandedSetup.terminations`, `termination_issues`; `catalog/library.py`: `kit_loads` |
| Limitaciones | `procedures/limitations.py`: `UsageLimitation`, `limitations_of`, `excluded_points`, `with_limitations`, `limitation_proposals`, `apply_limitations` |
| Especificaciones exportadas | `catalog/specifications.py`: `specifications_document`, `export_specifications` (formato `calelektra/especificaciones@0.3`) |
| Migración | `catalog/migration.py`: `migrate_coupler_category`, `coupler_category_outdated`; `tools/migrar_acopladores.py` |
| GUI | `gui/coupler_spec.py` (`CouplerSpecTable`, `CouplerSpecCard`), `gui/equipment_dialogs.py` (modelo y equipo, «Exportar especificaciones…»), `gui/services_view.py` (EUT), `gui/limitations_dialog.py`, `gui/report_tables.py` (`COUPLER_TABLES`), `gui/plots.py` (`CouplerPlots.directivity`), `gui/setup_editor.py` (transiciones), `gui/setup_diagram.py` (cargas del kit), tarjeta de criterios en `gui/procedures_view.py` |
| Tests | `tests/test_coupler_tolerances.py`, `tests/test_coupler_certificate.py`, `tests/test_limitations.py`, `tests/test_engine.py`, `tests/test_migration.py` |
