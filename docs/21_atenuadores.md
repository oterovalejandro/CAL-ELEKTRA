# 21 · Atenuadores

Versión 0.19. Un nuevo tipo de equipo, el **atenuador** fijo coaxial de 2 puertos:

1. **Categoría `atenuador`:**
   - se agrupa únicamente por conector;
   - el alta del modelo pide los datos de su hoja: rango, atenuación nominal, tolerancias, planitud, VSWR, potencia, temperatura…
2. **Especificación del fabricante por bandas de frecuencia**, como la de los acopladores (docs/20):
   - va en una tabla con una fila por banda;
   - la atenuación se da con su nominal y sus tolerancias (− y +, pueden ser distintas) o con su mínimo y su máximo;
   - cada equipo puede tener sus tolerancias propias;
   - la plantilla de ensayo solo añade tolerancias sobre los valores extremos.
3. **El hardware setup de un cable:**
   - las mismas plantillas de setup (`camino_rf_2p_s`) y el mismo algoritmo (`vna_2_puertos`);
   - el atenuador puede estar también en los caminos de un setup.
4. **Evaluación:**
   - atenuación Fwd y Rev, planitud por bandas y VSWR de los dos puertos;
   - el **retardo de grupo** no lo especifican los fabricantes: se da como **caracterización**, sin criterio de aceptación.
5. **Certificado:**
   - el de un cable, con los criterios por bandas y los comentarios de los acopladores;
   - plantilla `informes/certificado_atenuador.docx`.
6. **Icono** del atenuador en los diagramas de los setups.

Los ejemplos son dos atenuadores de 20 dB de Mini-Circuits:
- el VAT-20A+, de DC a 6 GHz;
- el BW-S20W2+, de precisión, de DC a 18 GHz.

Sus especificaciones son las de sus hojas de datos.

![El certificado del atenuador: criterios por bandas, comentarios y figuras](capturas/v19/86_certificado_atenuador.png)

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
| Conectores que admite (SMA, N, 3,5 mm…): establecen los hardware setups compatibles | Grupo (solo eso: `criterios_grupo: [conector]`, `campos_grupo: []`) | (del grupo) |
| Rango de frecuencia | Modelo · Identificación | `modelo` |
| Hoja de datos: impedancia, potencia máxima y de pico, temperatura de funcionamiento, variación con la temperatura, coeficiente de temperatura | Modelo · Hoja de datos (informativos) | `modelo` |
| Atenuación nominal y frecuencia a la que la da la hoja | Modelo · Especificación (encima de la tabla) | `modelo` |
| Especificación por bandas: tolerancias − y + (o mínimo y máximo), planitud máxima, VSWR máximo | Modelo: tabla «Especificación del fabricante por bandas de frecuencia» | `ambos` |
| Tolerancias propias de un equipo concreto | Unidad del inventario o EUT: tarjeta «Parámetros RF y tolerancias» | `ambos` |
| Conectores de los extremos A y B | Modelo · Conectores | `modelo` |
| Tolerancias adicionales | Plantilla de ensayo (`criterios_atenuador.tolerancias_adicionales`) | — |

- **Signos:** la atenuación en dB positivos, como el fabricante; el VSWR como relación (1,20 = 1,20:1). En el signo de los parámetros S, S21 = −A.
- **La impedancia** distinta de la del VNA da el aviso `ensayo.impedancia`, como en los cables.
- **Extremos:** se llaman A y B, como los de un cable. A va en PR1: es el puerto 1 del ensayo (Fwd, S11 y S21). B va en PR2: es el puerto 2 (Rev, S22 y S12).

## 2. La especificación por bandas

```yaml
# catalogo/modelos/bw_s20w2.yaml (extracto)
grupo: atenuadores_sma
campos:
  rango_frecuencia: [DC, 18 GHz]
  potencia_max_w: 2
  potencia_pico_w: 125
  temperatura_funcionamiento_c: [-55, 100]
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
- **La atenuación**, de una de dos formas, nunca las dos:
  - **nominal y tolerancias:** nominal − tolerancia (−) ≤ A ≤ nominal + tolerancia (+). Con una sola, es ± ese valor. El VAT-20A+ da «20 ± 0,3 dB» a 10 MHz: su tolerancia vale hasta 10 MHz y luego no hay valor;
  - **mínimo y máximo:** `atenuacion_min_db`, `atenuacion_max_db`.
  - Un modelo que trae las dos da un aviso y se evalúan el mínimo y el máximo.
- **La planitud** («flatness»): la variación de la atenuación en cada banda dividida por 2, como la define el fabricante. Se evalúa banda a banda, Fwd y Rev (§5). La del VAT-20A+ solo es típica: no es un criterio.
- **El VSWR máximo** es el de los dos puertos.
- **La tabla del modelo** (`gui/coupler_spec.py`, perfil `ATTENUATOR`) es la de los acopladores con sus columnas:
  - encima, el selector «Atenuación: Nominal y tolerancias (−, +) / Mínimo y máximo» y el campo del nominal;
  - las columnas: Tol. − / Tol. + (o Atenuación mín. / máx.), Planitud máx. y VSWR máx. (puertos 1 y 2);
  - solo se ven y se guardan las columnas de la forma elegida.
- **Exportar especificaciones…** escribe las del atenuador en el formato `calelektra/especificaciones@0.3`, con su origen. El formato de los ficheros del laboratorio es solo de los acopladores.

![La especificación de un atenuador por bandas de frecuencia](capturas/v19/81_modelo_atenuador.png)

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
    planitud_db: 0          # planitud máxima + t
    vswr_pct: 0             # VSWR máximo × (1 + t/100)
```

- **La tarjeta «Criterios de aceptación del atenuador»** del editor de plantillas:
  - está en la columna izquierda, bajo el EUT;
  - aparece con un grupo de atenuadores, con el algoritmo de 2 puertos;
  - tiene tres campos sin bandas: atenuación (dB), planitud (dB) y VSWR (%);
  - debajo, los criterios que resultan con el EUT elegido.
  - Con ella se ocultan la tarjeta del cable y las especificaciones S del modelo.
- **El registro** guarda la especificación con la que se evaluó en `especificacion_atenuador`:
  - el origen de cada valor;
  - la del fabricante si algún valor no es suyo;
  - las tolerancias adicionales.
- **El certificado** escribe los criterios declarados por el fabricante. Cada tolerancia distinta es un comentario, como en los acopladores:
  - «Para la evaluación del cumplimiento de los criterios de aceptación, en el rango de frecuencia de 10 MHz a 18 GHz, se ha tenido en cuenta una tolerancia de +0.02 dB sobre la atenuación, distinta a la declarada por el fabricante.»
  - Una tolerancia propia de un valor que el fabricante no declara termina en «… no declarada por el fabricante» (0.19, también en los acopladores).

![La tarjeta de los criterios del atenuador en el editor de plantillas](capturas/v19/82_plantilla_atenuador.png)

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
- **La plantilla del VAT-20A+** reduce el ensayo a 10 MHz – 6 GHz (`rango_ensayo`).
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
| `atenuacion_fwd`, `atenuacion_rev` | A = −20·log10\|S21\| (dB, positiva); U_A = U_dB de la transmisión | S21, S12 |
| `retardo` | Retardo de grupo (ns): caracterización, sin límite; U_τ = U_φ/(360°·f) | S21 |

Con t_A y t_F (dB) y t_V (%) las tolerancias adicionales de la plantilla, en cada punto del rango de uso (el rango del atenuador dentro de las frecuencias del ensayo):

```
A_min − t_A ≤ A_fwd, A_rev ≤ A_max + t_A          (con nominal y tolerancias: A_min, A_max = nominal ∓ tolerancias)
VSWR_1, VSWR_2 ≤ VSWR_max · (1 + t_V/100)
F = (máx A − mín A)/2 en cada banda ≤ F_max + t_F      U_F = √(U_A(máx)² + U_A(mín)²)/2
```

- **Entradas del registro (`evaluacion`):** una por criterio declarado:
  - `atenuacion` (parámetros Fwd y Rev);
  - `planitud` (Fwd y Rev, con sus `bandas`);
  - `vswr` (puerto 1 y puerto 2).
  - Cada una con su resultado, sus puntos evaluados, sus fallos y el peor margen. Es la misma evaluación por puntos que los acopladores (`coupler.evaluate_points`).
- **El veredicto** es el de los acopladores (`coupler_verdict`):
  - FALLA si un criterio falla;
  - PASA_CON_LIMITACIONES si lo que pasa deja fuera algo por una limitación.
- **La incertidumbre no se suma al valor** (regla de decisión del laboratorio). Si un punto, o una banda de planitud, pasa con su valor pero no con valor ± U, el certificado lo dice en un comentario (`attenuator_uncertainty_parameters`).
- **El retardo de grupo** no se evalúa nunca.

## 6. Resultados y ficheros

- **`resultados.sentidos`** (`cable_results.py`, `CableResults.compute(…, attenuator=spec)`), por sentido:
  - VSWR máximo y su margen;
  - `atenuacion_db` (mínima y máxima) y `margen_atenuacion_db`;
  - retardo de grupo (media, mínimo y máximo);
  - las U máximas.
- **`resultados.atenuador`:** mínimo y máximo de cada magnitud en el rango de uso y la planitud de cada banda declarada.
- **`<resultado>_fwd_rev.csv`:**
  - VSWR, suavizado y su U y su límite;
  - la atenuación (dB positivos) con su U y sus límites inferior y superior;
  - el retardo de grupo («caracterización») con su U.
- **La ventana del ensayo** dibuja los límites en las gráficas de parámetros S: la ventana de la atenuación en S21 y S12, y el VSWR en S11 y S22. Su pestaña «Tabla» enseña las tablas Fwd y Rev del certificado y la planitud.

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
- tablas Fwd y Rev;
- resultado final.

Los criterios por bandas y la lista de figuras numeradas son los del certificado del acoplador. `tools/plantilla_certificado_atenuador.py` la hace a partir de las dos plantillas del laboratorio:

- toma la del acoplador;
- le pone las tablas Fwd y Rev de la del cable, con la atenuación;
- añade la planitud.

Se genera también con FALLA y sin condiciones ambientales, con avisos.

- **Requisitos** (`magnitudes`): «Calibración de la atenuación y el VSWR en Fwd. y Rev. y la caracterización del desfase de grupo, en el rango de frecuencias de 10 MHz a 18 GHz».
- **Criterios** (`criterios_titulo`, `criterios[]`): los declarados por el fabricante, por bandas: «20 dB −0.5 dB / +0.8 dB en el rango de frecuencias de 10 MHz a 18 GHz», «≤ 1.20:1 (10 MHz – 4 GHz), ≤ 1.25:1 (4 GHz – 8 GHz) y ≤ 1.30:1 (8 GHz – 12.4 GHz)».
- **Comentarios**, en este orden:
  - las tolerancias distintas de las del fabricante;
  - la calibración limitada;
  - la incertidumbre no tenida en cuenta;
  - el desfase de grupo como caracterización: «El fabricante no especifica el desfase de grupo del atenuador (Figura 5): se da como caracterización, sin criterio de aceptación.»;
  - «N/A».
- **Figuras**, en el formato de las gráficas del laboratorio (`figures.coupler_figure`):
  1. VSWR del puerto 1 (Fwd), con su límite;
  2. VSWR del puerto 2 (Rev), con su límite;
  3. atenuación Fwd, con la ventana y la fase;
  4. atenuación Rev, con la ventana y la fase;
  5. desfase de grupo, sin límite; no en un barrido logarítmico.
- **Tablas Fwd y Rev:** una fila por frecuencia del certificado (`informe.frecuencias`, 21 por defecto, en el rango de uso), con los valores del punto medido más cercano. Columnas:
  - frecuencia;
  - VSWR del puerto, suavizado al 1 %, con su U y su límite;
  - atenuación (dB) con su U;
  - límite de la atenuación («19.40 – 20.90»);
  - desfase de grupo, suavizado al 1 % («caracterización»), con su U.
- **Planitud** (`planitud[]`, solo si el fabricante la declara): una línea por banda, con la planitud Fwd y Rev, su U, el límite y el resultado.

| Variable | Contenido |
|---|---|
| `magnitudes`, `rango`, `rango_medido`, `atenuacion_nominal` | Requisitos |
| `criterios_titulo`, `criterios[]`: `nombre`, `lineas[]` | Criterios del fabricante, por bandas |
| `comentarios[]` | Lo anterior |
| `figuras[]`: `clave`, `numero`, `titulo`, `imagen` | Las cinco figuras |
| `fwd[]`, `rev[]`: `frecuencia`, `vswr`, `u_vswr`, `limite_vswr`, `atenuacion`, `u_atenuacion`, `limite_atenuacion`, `retardo`, `u_retardo` | Tablas |
| `planitud[]`: `banda`, `fwd`, `u_fwd`, `rev`, `u_rev`, `limite`, `resultado` | Planitud por bandas |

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
- **«Limitaciones…»** propone las que cubrirían los fallos: la atenuación de un sentido, la banda de planitud que falla y el rango donde todo pasa. Después vuelve a evaluar el ensayo (`apply_limitations`).

## 9. En el programa

- **Catálogo:**
  - el grupo de atenuadores solo pide sus conectores: el criterio es «conector» y no se puede cambiar;
  - el modelo, la tabla por bandas del §2 y los datos de la hoja.
- **Inventario y Servicios:** un atenuador del inventario o un EUT ve la especificación de su modelo y puede tener sus tolerancias propias (`CouplerSpecCard` con el perfil del atenuador). La ficha del inventario enseña los parámetros RF y marca los propios.
- **Plantillas de ensayo:** la tarjeta del §3, en la columna izquierda.
- **Diagrama de los setups:** el icono del atenuador (`gui/equipment_icons.py`, glifo `atenuador`): el cuerpo con la red resistiva en π entre el conector hembra y el macho.

![Los iconos de las familias de equipos, con el del atenuador](capturas/v19/85_iconos_equipos.png)

## 10. Ejemplos de la biblioteca

| EUT | Modelo | Plantilla | Setup |
|---|---|---|---|
| LE9401.001 (ficticio) | `vat_20a` (Mini-Circuits VAT-20A+, DC – 6 GHz, 20 ± 0,3 dB a 10 MHz, VSWR ≤ 1,5 / 1,6) | `atenuador_vat_20a` (10 MHz – 6 GHz) | `atenuador_sma_tosm` |
| LE9402.001 (ficticio) | `bw_s20w2` (Mini-Circuits BW-S20W2+, DC – 18 GHz, 20 dB −0,5 / +0,8, VSWR ≤ 1,20 / 1,25 / 1,30) | `atenuador_bw_s20w2` (+0,1 dB sobre la atenuación) | `atenuador_sma_tosm` |

Los dos son del grupo `atenuadores_sma`.

## 11. Bibliotecas anteriores

```bash
python tools/anadir_atenuadores.py <biblioteca>
```

Hace estos cambios (`catalog/migration.py`: `migrate_attenuators`):

- copia de la biblioteca de ejemplo la categoría `atenuador` y la plantilla `informes/certificado_atenuador.docx`;
- añade `atenuador` a los caminos de `camino_rf_2p_s` y `camino_rf_2p_s21` y al DUT de `camino_rf_2p_s`.

Copia antes lo que cambia en `copia_antes_de_0.19/` y no hace nada dos veces. Los grupos (uno por conector), los modelos y las plantillas de ensayo se crean luego en el programa.

## 12. API

| Qué | Dónde |
|---|---|
| Especificación, magnitudes, planitud, evaluación | `procedures/attenuator.py`: `AttenuatorSpecification` (`from_fields`, `attenuation_window`, `limits`, `flatness_bands`, `criteria_lines`, `to_record`, `from_record`, `declared_specification`, `curves`), `attenuator_traces`, `flatness_rows`, `evaluate_attenuator`, `attenuator_failures`, `attenuator_summary`, `attenuator_tolerances` |
| Criterios del equipo, el modelo y el grupo | `procedures/engine.py`: `attenuator_values`, `specification_values`, `manufacturer_values(…, keys)`; `RunPlan.attenuator_spec`, `RunPlan.is_attenuator` |
| Registro | `procedures/record.py`: `TestRecord.attenuator_specification` (`especificacion_atenuador`), `TestRecord.is_attenuator`; la `categoria` del EUT en `dut` |
| Resultados por sentido | `procedures/cable_results.py`: `CableResults.compute(…, attenuator=)`, `DirectionResults.insertion_loss_high` |
| Comentarios | `procedures/conformity.py`: `tolerance_comments` (también de un atenuador), `attenuator_uncertainty_parameters` |
| Limitaciones | `procedures/limitations.py`: `ATTENUATOR_PARAMETERS`, `limitation_key` |
| Certificado | `procedures/attenuator_report.py`: `attenuator_results`, `attenuator_tables`, `prepare_attenuator_certificate`; `procedures/model.py`: `ATTENUATOR_REPORT_TEMPLATE`, `ProcedureTemplate.attenuator_criteria` |
| GUI | `gui/coupler_spec.py` (`SpecProfile`, `ATTENUATOR`, `profile_of`), `gui/equipment_dialogs.py`, `gui/services_view.py`, `gui/procedures_view.py` (`attenuator_card`, `ATTENUATOR_TOLERANCE_ROWS`), `gui/report_tables.py` (`ATTENUATOR_TABLES`), `gui/group_dialog.py` (`criterios_grupo`, `campos_grupo`), `gui/equipment_icons.py` (`atenuador`) |
| Simulación | `instruments/simulation.py`: `attenuator_model` |
| Herramientas | `tools/anadir_atenuadores.py`, `tools/plantilla_certificado_atenuador.py` |
| Tests | `tests/test_attenuator.py` |
