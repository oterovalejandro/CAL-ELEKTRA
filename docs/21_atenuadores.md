# 21 · Atenuadores

Versiones 0.19 y 0.20. Un tipo de equipo, el **atenuador** fijo coaxial de 2 puertos:

1. **Categoría `atenuador`:**
   - se agrupa únicamente por conector; el grupo da también el rango de frecuencia, que cada modelo solo puede reducir (0.20);
   - el alta del modelo pide los datos de su hoja: rango, atenuación nominal y su frecuencia, tolerancias, planitud, VSWR, potencia, temperatura, coeficiente de temperatura…
2. **Especificación del fabricante por bandas de frecuencia**, como la de los acopladores (docs/20):
   - va en una tabla con una fila por banda;
   - la atenuación se da **solo** con su nominal y sus tolerancias (− y +, pueden ser distintas; 0.20);
   - la **planitud** es una tolerancia adicional que se suma a la de la atenuación en su banda (0.20);
   - cada equipo puede tener sus tolerancias propias;
   - la plantilla de ensayo solo añade tolerancias sobre los valores extremos.
3. **El hardware setup de un cable:**
   - las mismas plantillas de setup (`camino_rf_2p_s`) y el mismo algoritmo (`vna_2_puertos`);
   - el atenuador puede estar también en los caminos de un setup.
4. **Evaluación:**
   - atenuación Fwd y Rev y VSWR de los dos puertos;
   - el **coeficiente de temperatura** entra en la incertidumbre de la atenuación con las condiciones ambientales (0.20);
   - el **retardo de grupo** no lo especifican los fabricantes: es una **caracterización opcional** de la plantilla de ensayo, sin criterio de aceptación (0.20).
5. **Certificado:**
   - el de un cable, con los criterios por bandas y los comentarios de los acopladores;
   - plantilla `informes/certificado_atenuador.docx`, con las tablas en vertical (0.20).
6. **Icono** del atenuador en los diagramas de los setups.

Los ejemplos son dos atenuadores de 20 dB de Mini-Circuits:
- el VAT-20A+, de DC a 6 GHz;
- el BW-S20W2+, de precisión, de DC a 18 GHz.

Sus especificaciones son las de sus hojas de datos.

![El certificado del atenuador: criterios por bandas, comentarios y tablas en vertical](capturas/v20/89_certificado_atenuador.png)

**Novedades de 0.20**

- **Informe:**
  - los requisitos de calibración ya no nombran el desfase de grupo: su caracterización es opcional (`criterios_atenuador.caracterizacion_retardo` de la plantilla de ensayo); sin ella no hay tabla, figura ni comentario del retardo;
  - las tablas van en páginas verticales, como el resto del certificado;
  - el número de cada tabla vuelve a ir detrás de «Tabla» («Tabla 4. Resultado de la calibración Fwd.»);
  - las tablas tienen línea inferior; también las de la plantilla del certificado de cables del ejemplo.
- **Catálogo:**
  - el grupo de atenuadores da el rango de frecuencia (`campos_grupo: [rango_frecuencia]`); un modelo puede tener uno más restringido, nunca más amplio (error al guardarlo; aviso `modelo.rango` al cargar);
  - los modelos de atenuador no tienen variante ni estado;
  - sin la «variación con la temperatura»: la recoge el coeficiente de temperatura de la atenuación, con la temperatura de las especificaciones (`temperatura_referencia_c`, 25 °C);
  - la atenuación solo como nominal ± tolerancias; la atenuación nominal y su frecuencia van en la tarjeta de la especificación, encima de la tabla;
  - la planitud, una tolerancia adicional sobre la de la atenuación (§2).
- **Incertidumbre:** el coeficiente de temperatura da una componente de la incertidumbre de la atenuación con las condiciones ambientales del ensayo (§5, docs/10 §5.7).
- **Especificaciones en el formato del laboratorio para todos los equipos:** «Exportar especificaciones…» escribe siempre el formato de los ficheros del laboratorio (bandas `f_mhz` con `min` / `max`), el de los acopladores de 0.18; el modelo de un atenuador también las importa (§2).
- `tools/anadir_atenuadores.py` pasa una biblioteca de 0.19 a 0.20 (§11).

**Novedades de 0.19**

- El editor de plantillas de ensayo pone las tarjetas de **criterios de aceptación** (cable, acoplador, atenuador) en la columna de la izquierda, bajo la del EUT.
- La categoría, el grupo `atenuadores_sma`, los modelos VAT-20A+ y BW-S20W2+, los EUT LE9401.001 y LE9402.001, el setup `atenuador_sma_tosm` y dos plantillas de ensayo.
- **`criterios_grupo` y `campos_grupo` de una categoría:**
  - dicen por qué se agrupan sus modelos y qué campos da el grupo;
  - el atenuador: solo por conector, sin campos.
- **Comentario de una tolerancia propia que el fabricante no declara:** «… no declarada por el fabricante». Vale también para los acopladores.
- `tools/anadir_atenuadores.py` añade los atenuadores a una biblioteca anterior.
- `tools/plantilla_certificado_atenuador.py` crea la plantilla de Word a partir de las del acoplador y el cable.

![Los criterios de aceptación, en la columna izquierda del editor de plantillas](capturas/v19/80_plantilla_criterios_izquierda.png)

## 1. Cada dato en su sitio

| Dato | Dónde | Nivel del campo |
|---|---|---|
| Conectores que admite (SMA, N, 3,5 mm…): establecen los hardware setups compatibles | Grupo (`criterios_grupo: [conector]`) | (del grupo) |
| Rango de frecuencia de la familia | Grupo (`campos_grupo: [rango_frecuencia]`, 0.20) | `modelo` |
| Rango de frecuencia del modelo: el del grupo o uno más restringido | Modelo · Identificación | `modelo` |
| Hoja de datos: impedancia, potencia máxima y de pico, temperatura de funcionamiento | Modelo · Hoja de datos (informativos) | `modelo` |
| Temperatura de las especificaciones (25 °C) y coeficiente de temperatura de la atenuación (dB/dB/°C) | Modelo · Hoja de datos: entran en la incertidumbre (§5) | `modelo` |
| Atenuación nominal y frecuencia a la que la da la hoja | Modelo: tarjeta de la especificación, encima de la tabla | `modelo` |
| Especificación por bandas: tolerancias − y +, planitud (±), VSWR máximo | Modelo: tabla «Especificación del fabricante por bandas de frecuencia» | `ambos` |
| Tolerancias propias de un equipo concreto | Unidad del inventario o EUT: tarjeta «Parámetros RF y tolerancias» | `ambos` |
| Conectores de los extremos A y B | Modelo · Conectores | `modelo` |
| Tolerancias adicionales | Plantilla de ensayo (`criterios_atenuador.tolerancias_adicionales`) | — |

- **Signos:** la atenuación en dB positivos, como el fabricante; el VSWR como relación (1,20 = 1,20:1). En el signo de los parámetros S, S21 = −A.
- **La impedancia** distinta de la del VNA da el aviso `ensayo.impedancia`, como en los cables.
- **Extremos:** se llaman A y B, como los de un cable. A va en PR1: es el puerto 1 del ensayo (Fwd, S11 y S21). B va en PR2: es el puerto 2 (Rev, S22 y S12).
- **Sin variante ni estado** (0.20): un modelo de atenuador es su hoja de datos; el diálogo no los pide.
- **El rango del modelo** (0.20) está dentro del de su grupo: «El rango del modelo (DC – 26.5 GHz) no puede ser más amplio que el de su grupo «Atenuadores SMA» (DC – 18 GHz): solo puede reducirlo». El VAT-20A+ lo reduce a DC – 6 GHz.

## 2. La especificación por bandas

```yaml
# catalogo/modelos/bw_s20w2.yaml (extracto)
grupo: atenuadores_sma
campos:
  rango_frecuencia: [DC, 18 GHz]
  potencia_max_w: 2
  potencia_pico_w: 125
  temperatura_funcionamiento_c: [-55, 100]
  temperatura_referencia_c: 25                 # «Electrical specifications at 25 °C»
  coeficiente_temperatura_db_db_c: 0.0004      # «Temperature coefficient: 0.0004 dB/dB/°C»
  atenuacion_nominal_db: 20
  tolerancia_atenuacion_inferior_db: 0.5      # «Attenuation, Accuracy: −0.5, +0.8 dB» (DC – 18 GHz)
  tolerancia_atenuacion_superior_db: 0.8
  vswr_max:
    - { hasta: 4 GHz, valor: 1.20 }
    - { hasta: 8 GHz, valor: 1.25 }
    - { hasta: 12.4 GHz, valor: 1.30 }
    - { hasta: 18 GHz, valor: null }          # 12,4 – 18 GHz: solo el típico (1,6): no se evalúa
  conector_a: { familia: SMA, genero: hembra }
  conector_b: { familia: SMA, genero: macho }
```

- **Las bandas** son las de los acopladores (docs/20 §2, `core/bands.py`):
  - cada valor vale desde el final de la banda anterior hasta su frecuencia «Hasta», incluida;
  - una banda sin valor (`null`, «—») no se evalúa.
- **La atenuación** es la nominal con sus tolerancias (0.20: ya no hay mínimo y máximo): nominal − tolerancia (−) ≤ A ≤ nominal + tolerancia (+), más la planitud. Con una sola tolerancia, es ± ese valor. El VAT-20A+ da «20 ± 0,3 dB» (nominal a 10 MHz): la tolerancia vale en todo su rango.
  - La frecuencia de la atenuación nominal (`frecuencia_atenuacion_nominal`) es informativa: el certificado la cita («nominal a 10 MHz»).
  - `atenuacion_min_db` y `atenuacion_max_db` de 0.19 son campos obsoletos: se descartan al cargar (la migración del §11 los convierte en tolerancias).
- **La planitud** («flatness», `planitud_max_db`, ± dB por bandas): la variación de la atenuación de la hoja dividida por 2. Desde 0.20 es una **tolerancia adicional** sobre la de la atenuación en su banda, como la tolerancia de la plantilla: la ventana es nominal − tol₋ − F … nominal + tol₊ + F. Ya no se calcula la planitud medida de cada banda ni tiene su evaluación. Una banda sin planitud suma 0.
- **El VSWR máximo** es el de los dos puertos.
- **El coeficiente de temperatura** (0.20) sustituye a la «variación con la temperatura» de 0.19: una hoja que da la variación máxima en el rango de funcionamiento («0,3 dB máx. de −45 a 100 °C») se escribe como coeficiente: variación / (nominal · mayor separación de 25 °C) = 0,3 / (20 · 75) = 0,0002 dB/dB/°C. Entra en la incertidumbre (§5).
- **La tarjeta del modelo** (`gui/coupler_spec.py`, perfil `ATTENUATOR`) es la de los acopladores con sus columnas:
  - encima, la atenuación nominal y su frecuencia (con las unidades de los campos de frecuencia: «10 M» → «10 MHz»); sin selector: solo hay una forma;
  - las columnas: Tol. −, Tol. +, Planitud ± y VSWR máx. (puertos 1 y 2).
- **Exportar especificaciones…** escribe el formato de los ficheros del laboratorio (el de los acopladores, docs/20 §2.3; desde 0.20 el de todos los equipos):

```yaml
# Especificaciones de Mini-Circuits VAT-20A+ exportadas por CAL-ELEKTRA. (cabecera abreviada)
formato: calelektra/especificaciones@0.3
categoria: atenuador
modelo: vat_20a
fabricante: Mini-Circuits
designacion: VAT-20A+
grupo: atenuadores_sma
exportado: '2026-12-08'

dispositivo: "Mini-Circuits VAT-20A+"
rango_mhz: [0, 6000]
tolerancia_db: 0.0
atenuacion_nominal_db: 20.0
frecuencia_nominal_mhz: 10

atenuacion:                                   # la ventana de la nominal con sus tolerancias
  - {f_mhz: [0, 6000], min: 19.7, max: 20.3}

planitud:                                     # ± en cada banda, que se suma a esa ventana
  - {f_mhz: [0, 5000], max: 0.4}
  - {f_mhz: [5000, 6000], max: 0.35}

vswr:
  - {f_mhz: [0, 3000], max: 1.5}
  - {f_mhz: [3000, 5000], max: 1.6}

impedancia_nominal_ohm: 50
temperatura_funcionamiento_c: [-45, 100]
temperatura_referencia_c: 25
coeficiente_temperatura_db_db_c: 0.0002

origen:
  rango_frecuencia: modelo
  …
```

- **Importar especificaciones…** (botón del modelo, también de los atenuadores desde 0.20) lee ese fichero: las tolerancias salen de la ventana alrededor de la nominal (tol₋ = nominal − min, tol₊ = max − nominal) y los datos de la hoja van a su campo (`attenuator_values_from_rf`).
- **Las demás categorías** escriben igual sus datos: el rango en `rango_mhz`, cada campo por bandas como una lista `{f_mhz, max}` (un máximo o un VSWR), `{f_mhz, min}` (un mínimo) o `{f_mhz, valor}`, y los demás datos tal cual (`generic_rf`). Un cable, p. ej., su fórmula (K1, K2, su unidad y su longitud) y el VSWR de sus conectores por bandas.

![La especificación de un atenuador: nominal y su frecuencia, tolerancias, planitud y VSWR por bandas](capturas/v20/87_modelo_atenuador_nominal.png)

## 3. Criterios de aceptación y tolerancias

Cada valor se toma del primero que lo tenga:

1. el equipo (tolerancias propias);
2. su modelo;
3. su grupo.

Encima, la plantilla de ensayo añade sus tolerancias sobre los valores extremos:

```yaml
# procedimientos/atenuador_bw_s20w2.yaml (extracto)
algoritmo: vna_2_puertos
grupo: atenuadores_sma
hardware_setup: atenuador_sma_tosm
eut: LE9402.001
criterios_atenuador:
  tolerancias_adicionales:
    atenuacion_db: 0.1      # A_min − 0,1 dB … A_max + 0,1 dB
    vswr_pct: 0             # VSWR máximo × (1 + t/100)
  caracterizacion_retardo: true   # opcional (0.20): tabla, figura y comentario del desfase de grupo
```

- **La tarjeta «Criterios de aceptación del atenuador»** del editor de plantillas:
  - está en la columna izquierda, bajo el EUT;
  - aparece con un grupo de atenuadores, con el algoritmo de 2 puertos;
  - tiene dos campos sin bandas: atenuación (dB) y VSWR (%) (0.20: la planitud es del fabricante, no de la plantilla; la `planitud_db` de 0.19 se ignora y la migración la quita);
  - la casilla «Caracterización del desfase de grupo (opcional, sin criterio de aceptación)» (0.20);
  - debajo, los criterios que resultan con el EUT elegido.
  - Con ella se ocultan la tarjeta del cable y las especificaciones S del modelo.
- **El registro** guarda la especificación con la que se evaluó en `especificacion_atenuador`:
  - el origen de cada valor;
  - la del fabricante si algún valor no es suyo;
  - las tolerancias adicionales.
- **El certificado** escribe los criterios declarados por el fabricante. Cada tolerancia distinta es un comentario, como en los acopladores:
  - «Para la evaluación del cumplimiento de los criterios de aceptación, en el rango de frecuencia de 10 MHz a 18 GHz, se ha tenido en cuenta una tolerancia de +0.02 dB sobre la atenuación, distinta a la declarada por el fabricante.»
  - Una tolerancia propia de un valor que el fabricante no declara termina en «… no declarada por el fabricante» (0.19, también en los acopladores).

![La tarjeta de los criterios del atenuador: tolerancias adicionales y caracterización opcional del retardo](capturas/v20/88_plantilla_atenuador_retardo.png)

## 4. La medida: el hardware setup de un cable

El atenuador se mide como un cable, con el algoritmo `vna_2_puertos`:

- se calibran los dos planos y se miden S11, S21, S12 y S22;
- se exporta a Touchstone (.s2p) y CSV.

La plantilla de setup `camino_rf_2p_s` admite el atenuador como DUT y en los caminos. `camino_rf_2p_s21` lo admite en los caminos.

```yaml
# hardware_setups/configurados/atenuador_sma_tosm.yaml (extracto)
plantilla: camino_rf_2p_s
rango_requerido: [10 MHz, 18 GHz]
frecuencias: { modo: lineal, definicion: paso, paso: 10 MHz }   # 1800 puntos
caminos:
  P1: [CAB-PT-292-01]        # PR1: 2,92 mm macho → el extremo A del atenuador, hembra
  P2: [CAB-PT-292-02]        # PR2: 2,92 mm hembra → el extremo B, macho
asignaciones: { vna: VNA-01, kit_cal: KIT-292-01 }
```

- **Conectores:** SMA y 2,92 mm son compatibles mecánicamente. Al conectar, el análisis avisa: «conecte con precaución».
- **El setup empieza en 10 MHz**, donde el VAT-20A+ da su atenuación nominal.
- **La plantilla del VAT-20A+** reduce el ensayo a 10 MHz – 6 GHz (`rango_ensayo`) y no caracteriza el retardo; la del BW-S20W2+ sí.
- **Importación de medidas** (docs/17): un atenuador se importa como un cable, con su .s2p.
- **VNA simulado** (`attenuator_model`):
  - la atenuación nominal + 0,03 dB, que sube 0,1 dB hasta 18 GHz;
  - un retardo de 0,15 ns;
  - un VSWR de 1,08 a 1,10.
  - Los dos ejemplos pasan.

## 5. La evaluación

`procedures/attenuator.py`. Las magnitudes de cada punto, con su incertidumbre expandida (las fórmulas de un cable, docs/10 §5.1 y §5.6):

| Clave | Magnitud | De |
|---|---|---|
| `vswr_fwd`, `vswr_rev` | VSWR del puerto 1 y del puerto 2: U_VSWR = 2·U_ρ/(1 − ρ)² | S11, S22 |
| `atenuacion_fwd`, `atenuacion_rev` | A = −20·log10\|S21\| (dB, positiva); U_A = √(U_dB² + U_T²): la de la transmisión y la de la temperatura | S21, S12 |
| `retardo` | Retardo de grupo (ns): caracterización opcional, sin límite; U_τ = U_φ/(360°·f) | S21 |

Con F la planitud de la banda (± dB, 0 sin ella) y t_A (dB) y t_V (%) las tolerancias adicionales de la plantilla, en cada punto del rango de uso (el rango del atenuador dentro de las frecuencias del ensayo):

```
nominal − tol₋ − F − t_A ≤ A_fwd, A_rev ≤ nominal + tol₊ + F + t_A
VSWR_1, VSWR_2 ≤ VSWR_max · (1 + t_V/100)
```

El VAT-20A+ con su hoja: 19,30 – 20,70 dB hasta 5 GHz (0,3 + 0,4) y 19,35 – 20,65 dB de 5 a 6 GHz (0,3 + 0,35).

- **La temperatura** (0.20, docs/10 §5.7): con las condiciones ambientales del ensayo (el .xlsx de la sonda TPH), ΔT = máx |T − T_ref| y U_T = k · c · A_nom · ΔT/√3 (rectangular). Se aplica siempre, no solo fuera del rango de funcionamiento: la especificación vale a 25 °C y el laboratorio está a otra temperatura. Fuera del rango de funcionamiento, además, un aviso. Sin condiciones ambientales la incertidumbre queda pendiente, sin esta componente, y se recalcula al cargarlas. El certificado lo dice en un comentario: «La incertidumbre de la atenuación incluye el efecto de la temperatura ambiente: coeficiente de 0.0004 dB/dB/°C declarado por el fabricante, con una diferencia máxima de 2.0 °C respecto a los 25 °C de sus especificaciones (± 0.018 dB, k = 2).»
- **Entradas del registro (`evaluacion`):** una por criterio declarado:
  - `atenuacion` (parámetros Fwd y Rev), con la planitud en su ventana;
  - `vswr` (puerto 1 y puerto 2).
  - Cada una con su resultado, sus puntos evaluados, sus fallos y el peor margen. Es la misma evaluación por puntos que los acopladores (`coupler.evaluate_points`).
- **El veredicto** es el de los acopladores (`coupler_verdict`):
  - FALLA si un criterio falla;
  - PASA_CON_LIMITACIONES si lo que pasa deja fuera algo por una limitación.
- **La incertidumbre no se suma al valor** (regla de decisión del laboratorio). Si un punto pasa con su valor pero no con valor ± U, el certificado lo dice en un comentario (`attenuator_uncertainty_parameters`).
- **El retardo de grupo** no se evalúa nunca; el certificado solo lo da si la plantilla pide su caracterización.

## 6. Resultados y ficheros

- **`resultados.sentidos`** (`cable_results.py`, `CableResults.compute(…, attenuator=spec)`), por sentido:
  - VSWR máximo y su margen;
  - `atenuacion_db` (mínima y máxima) y `margen_atenuacion_db`;
  - retardo de grupo (media, mínimo y máximo);
  - las U máximas.
- **`resultados.atenuador`:** mínimo y máximo de cada magnitud en el rango de uso y, con las condiciones ambientales, `temperatura` (T_ref, ΔT, coeficiente, U_T y k).
- **`<resultado>_fwd_rev.csv`:**
  - VSWR, suavizado y su U y su límite;
  - la atenuación (dB positivos) con su U y sus límites inferior y superior;
  - el retardo de grupo («caracterización») con su U.
- **La ventana del ensayo** dibuja los límites en las gráficas de parámetros S: la ventana de la atenuación en S21 y S12, y el VSWR en S11 y S22. Su pestaña «Tabla» enseña las tablas Fwd y Rev del certificado, con el retardo solo si se caracteriza.

![El ensayo del BW-S20W2+: gráficas con los límites](capturas/v19/83_atenuador_graficas.png)

![Las tablas Fwd y Rev del certificado del atenuador](capturas/v19/84_atenuador_tablas.png)

## 7. El certificado

«Certificado…» lo genera para un ensayo de un atenuador terminado (`procedures/attenuator_report.py`). La plantilla es `informes/certificado_atenuador.docx` de la biblioteca, salvo que `informe.plantilla` diga otra.

Tiene las páginas del de un cable:

- portada;
- control de cambios;
- equipos;
- requisitos y criterios;
- condiciones;
- comentarios;
- figuras;
- tablas Fwd y Rev y, si se caracteriza, la del desfase de grupo, en páginas verticales (0.20);
- resultado final.

Los criterios por bandas y la lista de figuras numeradas son los del certificado del acoplador. `tools/plantilla_certificado_atenuador.py` la hace a partir de las dos plantillas del laboratorio:

- toma la del acoplador;
- le pone las tablas Fwd y Rev de la del cable, con la atenuación y sin el retardo;
- añade la tabla del desfase de grupo entre `{%p if caracterizacion_retardo %}` y `{%p endif %}`;
- pone la última sección en vertical, con la cabecera de las demás, y una línea inferior en cada tabla;
- cambia el texto de los títulos sin tocar su campo SEQ: el número queda detrás de «Tabla».

Se genera también con FALLA y sin condiciones ambientales, con avisos.

- **Requisitos** (`magnitudes`): «Calibración de la atenuación y el VSWR en Fwd. y Rev., en el rango de frecuencias de 10 MHz a 18 GHz». El desfase de grupo no es un requisito (0.20).
- **Criterios** (`criterios_titulo`, `criterios[]`): los declarados por el fabricante, por bandas: «20 dB −0.5 dB / +0.8 dB en el rango de frecuencias de 10 MHz a 18 GHz», «≤ 1.20:1 (10 MHz – 4 GHz), ≤ 1.25:1 (4 GHz – 8 GHz) y ≤ 1.30:1 (8 GHz – 12.4 GHz)»; con planitud, una línea «Planitud» por banda («± 0.4 dB en el rango 10 MHz a 5 GHz»); el VAT-20A+ añade «(nominal a 10 MHz)».
- **Comentarios**, en este orden:
  - las tolerancias distintas de las del fabricante;
  - la calibración limitada;
  - la incertidumbre no tenida en cuenta;
  - la temperatura en la incertidumbre de la atenuación (0.20, §5);
  - el desfase de grupo como caracterización, si se caracteriza: «El fabricante no especifica el desfase de grupo del atenuador (Figura 5): se da como caracterización, sin criterio de aceptación.»;
  - «N/A».
- **Figuras**, en el formato de las gráficas del laboratorio (`figures.coupler_figure`):
  1. VSWR del puerto 1 (Fwd), con su límite;
  2. VSWR del puerto 2 (Rev), con su límite;
  3. atenuación Fwd, con la ventana y la fase;
  4. atenuación Rev, con la ventana y la fase;
  5. desfase de grupo, sin límite, solo si se caracteriza; no en un barrido logarítmico.
- **Tablas Fwd y Rev (tablas 4 y 5):** una fila por frecuencia del certificado (`informe.frecuencias`, 21 por defecto, en el rango de uso), con los valores del punto medido más cercano. Columnas:
  - frecuencia;
  - VSWR del puerto, suavizado al 1 %, con su U y su límite;
  - atenuación (dB) con su U (la de la temperatura incluida);
  - límite de la atenuación («19.40 – 20.90»).
- **Desfase de grupo (tabla 6)**, solo si se caracteriza: Fwd y Rev, suavizados al 1 %, con su U.

| Variable | Contenido |
|---|---|
| `magnitudes`, `rango`, `rango_medido`, `atenuacion_nominal` | Requisitos |
| `criterios_titulo`, `criterios[]`: `nombre`, `lineas[]` | Criterios del fabricante, por bandas |
| `comentarios[]` | Lo anterior |
| `figuras[]`: `clave`, `numero`, `titulo`, `imagen` | Las cinco figuras |
| `fwd[]`, `rev[]`: `frecuencia`, `vswr`, `u_vswr`, `limite_vswr`, `atenuacion`, `u_atenuacion`, `limite_atenuacion` | Tablas 4 y 5 |
| `caracterizacion_retardo`; `retardo[]`: `frecuencia`, `fwd`, `u_fwd`, `rev`, `u_rev` | Tabla 6, opcional |

Las comunes a todos los certificados (portada, fechas, equipos, condiciones, cambios, limitaciones y resultado final) están en docs/13 §3.4.

## 8. Limitaciones de uso

Las de los acopladores y los cables (docs/20 §7), con los parámetros del atenuador:

- **Parámetros:**
  - `vswr_fwd` (VSWR del puerto 1);
  - `vswr_rev` (VSWR del puerto 2);
  - `atenuacion_fwd`, `atenuacion_rev`;
  - `retardo`.
- **Puertos:** `1` y `2`, los del ensayo, como en un cable.
- **Clave de las tablas de parámetros y puertos:** `atenuador`. Es `limitation_key(record)`: un ensayo de 2 puertos de un atenuador no usa las de un cable.
- **«Limitaciones…»** propone las que cubrirían los fallos: la atenuación de un sentido, el VSWR de un puerto y el rango donde todo pasa. Después vuelve a evaluar el ensayo (`apply_limitations`).

## 9. En el programa

- **Catálogo:**
  - el grupo de atenuadores pide sus conectores y su rango de frecuencia: el criterio es «conector» y no se puede cambiar;
  - el modelo, la tarjeta de la especificación del §2 (nominal y su frecuencia, tabla por bandas) y los datos de la hoja; sin variante ni estado; «Importar especificaciones…» y «Exportar especificaciones…».
- **Inventario y Servicios:** un atenuador del inventario o un EUT ve la especificación de su modelo y puede tener sus tolerancias propias (`CouplerSpecCard` con el perfil del atenuador). La ficha del inventario enseña los parámetros RF y marca los propios.
- **Plantillas de ensayo:** la tarjeta del §3, en la columna izquierda.
- **Diagrama de los setups:** el icono del atenuador (`gui/equipment_icons.py`, glifo `atenuador`): el cuerpo con la red resistiva en π entre el conector hembra y el macho.

![Los iconos de las familias de equipos, con el del atenuador](capturas/v19/85_iconos_equipos.png)

## 10. Ejemplos de la biblioteca

| EUT | Modelo | Plantilla | Setup |
|---|---|---|---|
| LE9401.001 (ficticio) | `vat_20a` (Mini-Circuits VAT-20A+, DC – 6 GHz, 20 ± 0,3 dB (nominal a 10 MHz), planitud ± 0,4 / 0,35 dB, VSWR ≤ 1,5 / 1,6, 0,0002 dB/dB/°C) | `atenuador_vat_20a` (10 MHz – 6 GHz, sin el retardo) | `atenuador_sma_tosm` |
| LE9402.001 (ficticio) | `bw_s20w2` (Mini-Circuits BW-S20W2+, DC – 18 GHz, 20 dB −0,5 / +0,8, VSWR ≤ 1,20 / 1,25 / 1,30, 0,0004 dB/dB/°C) | `atenuador_bw_s20w2` (+0,1 dB sobre la atenuación, con el retardo) | `atenuador_sma_tosm` |

Los dos son del grupo `atenuadores_sma` (SMA, DC – 18 GHz).

## 11. Bibliotecas anteriores

```bash
python tools/anadir_atenuadores.py <biblioteca>
```

Hace estos cambios (`catalog/migration.py`: `migrate_attenuators`):

- copia de la biblioteca de ejemplo la categoría `atenuador` y la plantilla `informes/certificado_atenuador.docx`;
- añade `atenuador` a los caminos de `camino_rf_2p_s` y `camino_rf_2p_s21` y al DUT de `camino_rf_2p_s`.

Copia antes lo que cambia en `copia_antes_de_0.19/` y no hace nada dos veces. Los grupos (uno por conector), los modelos y las plantillas de ensayo se crean luego en el programa.

Una biblioteca de 0.19 pasa a 0.20 con la misma orden (copias en `copia_antes_de_0.20/`):

- la categoría `atenuador` y la plantilla del certificado del ejemplo (la de 0.19 se reconoce por sus tablas en horizontal y su planitud);
- en los modelos y los EUT, la atenuación mínima y máxima pasan a ser las tolerancias de la nominal (tol₋ = nominal − mín, tol₊ = máx − nominal, también por bandas) y se quita la variación con la temperatura; un modelo sin nominal se queda sin ellas y hay que darle la nominal y sus tolerancias;
- las plantillas de ensayo pierden la tolerancia adicional de la planitud.

El rango de frecuencia de los grupos de atenuadores se pone luego en el programa (el grupo lo pide desde 0.20).

## 12. API

| Qué | Dónde |
|---|---|
| Especificación, magnitudes, temperatura, evaluación | `procedures/attenuator.py`: `AttenuatorSpecification` (`from_fields`, `attenuation_window`, `limits`, `temperature_deviation`, `temperature_uncertainty`, `outside_operating`, `criteria_lines`, `to_record`, `from_record`, `declared_specification`, `curves`), `attenuator_traces`, `evaluate_attenuator`, `attenuator_failures`, `attenuator_summary`, `attenuator_tolerances`, `delay_characterized`, `DELAY_KEY` |
| Criterios del equipo, el modelo y el grupo | `procedures/engine.py`: `attenuator_values`, `specification_values`, `manufacturer_values(…, keys)`; `RunPlan.attenuator_spec`, `RunPlan.is_attenuator` |
| Registro | `procedures/record.py`: `TestRecord.attenuator_specification` (`especificacion_atenuador`), `TestRecord.is_attenuator`; la `categoria` del EUT en `dut` |
| Resultados por sentido | `procedures/cable_results.py`: `CableResults.compute(…, attenuator=, temperature_u=)`, `DirectionResults.insertion_loss_high` |
| Incertidumbre con las condiciones ambientales | `procedures/record_uncertainty.py`: `load_ambient_conditions` (recalcula `resultados.atenuador`) |
| Especificaciones en el formato del laboratorio | `catalog/specifications.py`: `attenuator_rf`, `generic_rf`, `coupler_rf`, `rf_text`, `attenuator_values_from_rf`, `coupler_values_from_rf` |
| Migración | `catalog/migration.py`: `migrate_attenuators` (0.19 y 0.20) |
| Comentarios | `procedures/conformity.py`: `tolerance_comments` (también de un atenuador), `attenuator_uncertainty_parameters` |
| Limitaciones | `procedures/limitations.py`: `ATTENUATOR_PARAMETERS`, `limitation_key` |
| Certificado | `procedures/attenuator_report.py`: `attenuator_results`, `attenuator_tables`, `temperature_comment`, `prepare_attenuator_certificate`; `procedures/model.py`: `ATTENUATOR_REPORT_TEMPLATE`, `ProcedureTemplate.attenuator_criteria` |
| GUI | `gui/coupler_spec.py` (`SpecProfile`: `nominal_frequency`, `single_mode`; `ATTENUATOR`, `profile_of`), `gui/equipment_dialogs.py` (rango dentro del del grupo, importar), `gui/services_view.py`, `gui/procedures_view.py` (`attenuator_card`, `attenuator_delay`, `ATTENUATOR_TOLERANCE_ROWS`), `gui/report_tables.py` (`ATTENUATOR_TABLES`), `gui/group_dialog.py` (`criterios_grupo`, `campos_grupo`), `gui/equipment_icons.py` (`atenuador`) |
| Simulación | `instruments/simulation.py`: `attenuator_model` |
| Herramientas | `tools/anadir_atenuadores.py`, `tools/plantilla_certificado_atenuador.py` |
| Tests | `tests/test_attenuator.py` |
