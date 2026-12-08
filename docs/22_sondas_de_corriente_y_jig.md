# 22 · Sondas de corriente y JIG de calibración

Versiones 0.21 y 0.22. Dos tipos de equipo nuevos y un algoritmo de ensayo:

1. **Sonda de corriente** (`sonda_corriente`): un transformador de corriente de banda ancha (Pearson, Bergoz FCT…).
   - Se agrupa por **JIG de referencia y conector de salida**, porque son lo que establece el hardware setup.
   - El alta del modelo pide su **relación V/I** (un valor fijo o una fórmula de la frecuencia en LaTeX) con su carga y su tolerancia, y los datos de su hoja: corriente de pico máxima, diámetro exterior y temperatura de funcionamiento.
2. **JIG de calibración** (`jig`): el accesorio coaxial de 2 puertos, con su conductor central, en el que se coloca la sonda.
   - Es un equipo más: ficha de alta (modelo con su hoja), unidad del inventario con su calibración y su propio certificado: VSWR Fwd y Rev y, si se declara, pérdida de inserción del thru.
   - Se agrupa, si se quiere, por norma (el nombre del grupo), conector o rango de frecuencia.
3. **Algoritmo `vna_sonda_corriente`**, en cuatro pasos:
   1. los planos se calibran **sin el JIG**;
   2. el JIG solo, sin sonda, entre los planos: se guardan su VSWR, que debe cumplir su VSWR máximo, y su thru, sin límite;
   3. el thru con el JIG (la reciprocidad y la repetibilidad de siempre);
   4. la sonda dentro del JIG.
4. **Resultado**: la pérdida de inserción y el **factor V/I**, en **lineal y en dB**, con su incertidumbre y sus límites; certificado de la sonda y certificado del JIG.
5. **Iconos** de la sonda y del JIG, y un **diagrama del setup con la sonda dentro del JIG**.

**Novedades de 0.22**:

- **Relación V/I**:
  - la de la hoja es un **valor fijo o una fórmula de f** escrita en LaTeX, con el compilador del programa (docs/23);
  - el certificado escribe la relación V/I y la pérdida de inserción que da como **ecuaciones de Word**, como los informes del laboratorio;
  - el factor es **siempre V/I**.
- **El JIG en el ensayo de una sonda**:
  - se comprueba solo con su **VSWR**;
  - su thru se guarda sin límite;
  - su pérdida de inserción máxima, si se declara, solo cuenta en su propio certificado.
- **Formularios** como los de los acopladores:
  - la sonda, con la tarjeta de su relación V/I (`gui/probe_spec.py`);
  - el JIG, con sus límites por bandas en una tabla;
  - ninguno de los dos tiene variante ni estado;
  - el JIG no tiene el campo «norma», aunque se pueda agrupar por norma;
  - el diámetro exterior de la sonda da un aviso si no cabe en el JIG del setup.
- **El JIG, vertical y corto**, en el icono y en el diagrama: la salida de la sonda sale hacia la izquierda.
- **Las tablas del certificado de la sonda**, en Arial 9 y en páginas horizontales.

![El hardware setup de una sonda: el JIG vertical, con la sonda dentro; su salida va hacia la izquierda, a PR2, y la del JIG baja a la carga del kit](capturas/v22/90_setup_sonda_jig.png)

Las fuentes:

- los informes del laboratorio LE1737.000 (Pearson 110), LE0562.000 (Pearson 101), LE1683.000 (Bergoz FCT-055-0.5) y LE2332.000 (el JIG ATN NN-FF 1 GHz): la estructura de los certificados, los criterios y las tolerancias de ± 2 dB y ± 2,5 dB;
- **ATN VNA Tools** (el programa del laboratorio, `--tipo sonda`): la relación entre la pérdida de inserción y el factor (con k), su incertidumbre asimétrica en lineal y el CSV de ELEKTRA;
- las hojas de datos de Pearson (modelos 110 y 101) y de Bergoz (FCT, v6.0), para los campos del alta.

Los informes del laboratorio dan el factor **I/V** (A/V) solo en lineal. El programa da el **V/I** (V/A, el de las hojas de los fabricantes) en lineal y en dB(V/A). En 0.21 la plantilla de ensayo podía elegir el I/V; desde 0.22 el factor es siempre V/I.

## 1. Cada dato en su sitio

| Dato | Dónde | Nivel del campo |
|---|---|---|
| JIG de referencia (un modelo de JIG del catálogo) y conector de salida | Grupo de sondas (`criterios_grupo: [JIG de referencia y conector]`, `campos_grupo: [jig_referencia]`, `conectores`) | `grupo` |
| Rango de frecuencia de la sonda | Modelo · Identificación | `modelo` |
| Relación V/I: un valor fijo (`relacion_v_i_nominal`) o una fórmula de f en LaTeX (`relacion_v_i_formula`), y su carga (alta impedancia: k = 2; 50 Ω: k = 1) | Modelo · tarjeta «Relación V/I» | `modelo` |
| Tolerancia del fabricante (+1/−0 %, informativa) | Modelo · tarjeta «Relación V/I» | `modelo` |
| Tolerancia de aceptación propia de una sonda (±dB) | Unidad del inventario o EUT | `equipo` |
| Hoja de datos: corriente de pico máxima, diámetro exterior, temperatura de funcionamiento | Modelo · Hoja de datos | `modelo` |
| Conector de salida | Modelo · Conectores | `modelo` |
| Rango del JIG | Grupo de JIG (opcional: por norma —su nombre—, conector o rango) o modelo | `grupo` |
| VSWR máximo de los puertos del JIG y, opcional, pérdida de inserción máxima de su thru, por bandas | Modelo del JIG, en su tabla (o cada JIG: límites propios) | `ambos` |
| Conductor central y diámetro máximo de sonda del JIG | Modelo del JIG · Hoja de datos | `modelo` |

- **«JIG de referencia»** es un campo de texto con `modelos_de: jig` (`FieldSpec.model_category`): el formulario lo ofrece como un desplegable con los modelos de JIG de la biblioteca (`model_choices`) y la biblioteca avisa si no lo es (error `campo.modelo`).
- **La hoja de datos** se queda en la corriente de pico máxima, el diámetro exterior y la temperatura de funcionamiento (0.22).
  - Los demás campos de 0.21 (resistencia de salida, corriente eficaz, producto I·t, caída, tiempo de subida, ventana, peso y las frecuencias de corte) son `campos_obsoletos` de la categoría.
  - Las frecuencias de corte de 0.21 se leen como su fórmula (§2).
- **Los modelos de ejemplo**:

  | Modelo | Relación V/I | Carga | Corriente de pico | Salida |
  |---|---|---|---|---|
  | Pearson 110 | la fórmula de LE1737 (§2), +1/−0 % | alta impedancia | 5000 A | BNC |
  | Pearson 101 | 0,01 V/A, valor fijo, como en LE0562 | alta impedancia | 50 000 A | BNC |
  | Bergoz FCT-055-0.5 | 0,5 V/A | 50 Ω | — | SMA |

- **El JIG en el ensayo de la sonda**:
  - se comprueba con su VSWR máximo, el de su modelo o el suyo (0.22: su thru, sin límite);
  - su calibración se comprueba como la de cualquier equipo del setup.
- **El diámetro exterior** de la sonda se compara con el diámetro máximo de sonda del JIG del setup. Si no cabe, `prepare_run` avisa (`ensayo.sonda`).

## 2. La curva nominal de una sonda y su factor

La sonda se mide dentro de su JIG con la salida del JIG cargada con 50 Ω: la corriente del conductor es la de la onda incidente sobre 50 Ω y la transmisión entre la entrada del JIG (puerto 1) y la salida de la sonda (puerto 2) es la transferencia de la sonda sobre 50 Ω. Como ATN VNA Tools:

```
IL (dB) = 20·log10|S21| = 20·log10( (V/I) / (k·50) )
k = 2: el fabricante da la relación V/I sobre alta impedancia (Pearson: su salida de 50 Ω se divide entre 2 sobre 50 Ω)
k = 1: la da sobre 50 Ω (Bergoz FCT)

V/I (V/A) = k·50·10^(IL/20)
factor en dB(V/A) = 20·log10(V/I) = IL + 20·log10(k·50)
```

La **curva nominal** es la de la hoja: la relación V/I, un **valor fijo** (una curva plana) o una **fórmula de la frecuencia** f en Hz escrita en LaTeX (`relacion_v_i_formula`; el compilador y lo que admite, en docs/23):

```
IL_nom(f) = 20·log10( V/I(f) / (k·50) )
```

La del Pearson del informe LE1737 (cortes de primer orden en 1 Hz y 20 MHz):

```latex
0.1 \cdot \frac{f}{\sqrt{f^{2}+1^{2}}} \cdot \frac{1}{\sqrt{1+\left(\frac{f}{20\cdot10^{6}}\right)^{2}}}
```

- **Las frecuencias de corte de 0.21** (`frecuencia_corte_inferior` / `_superior`, cortes de primer orden) son esta fórmula: `legacy_formula(V/I, f_L, f_H)`. Un modelo, un EUT o un registro de 0.21 se leen así, y la migración la escribe (§11).
- **La relación entre IL y V/I**: el informe LE1737 escribe «IL(dB) = −20·10^((V/I)/(2·50))», que no es correcta. La de ATN VNA Tools, y la del certificado del programa, es IL(dB) = 20·log10((V/I)/(2·50)).
- **Una fórmula que no compila**, o que no da un valor positivo en todo el rango del modelo, es un aviso del ensayo (`ensayo.especificacion`); entonces la sonda no se evalúa.

El **criterio de aceptación** es IL_nom(f) ± t. La tolerancia t es:

- la de la plantilla de ensayo (`criterios_sonda.tolerancia_db`: «Tolerancia de ± 2.5 dB con respecto a atenuación nominal declarada por el fabricante», en los informes del laboratorio);
- o la propia de la sonda (`tolerancia_factor_db`), que manda.

Los límites del factor salen de los de la pérdida de inserción con la misma fórmula. El factor pasa o falla con ella, porque es la misma curva.

- **Factor del certificado**: siempre V/I (0.22). El `criterios_sonda.factor` de 0.21 se ignora; la biblioteca avisa de un `I/V` (`plantilla.criterios`) y la migración lo quita.
- **Sentido Rev** (`criterios_sonda.sentido_rev`): también S12 (la Bergoz del laboratorio); sin él, solo Fwd (las Pearson).
- **Código** (`procedures/probe.py`):
  - `ProbeSpecification`: `from_fields`, `v_i`, `response`, `nominal_il`, `limits`, `factor_of_il`, `criteria_lines`, `v_i_latex`, `il_latex`, `to_record`, `from_record`, `curves`;
  - las fórmulas: `compile_formula` y `legacy_formula`;
  - `probe_traces`: pérdida de inserción, factor lineal (`ProbeTrace`, con U+ y U−) y en dB, VSWR de los dos puertos;
  - `evaluate_probe`, `probe_failures`, `probe_summary`, `probe_csv_columns`, `write_elektra_probe_csv`.

## 3. El JIG

```yaml
# catalogo/modelos/atn_jig_nnff_1ghz.yaml (extracto)
categoria: jig
grupo: jigs_n_1ghz
fabricante: ATN
modelo: NN-FF 1GHz
campos:
  rango_frecuencia: [DC, 1 GHz]
  vswr_max:                          # el de su certificado: ≤ 2:1 hasta 100 MHz, ≤ 4:1 hasta 200 MHz, ≤ 6:1 hasta 300 MHz
    - { hasta: 100 MHz, valor: 2 }
    - { hasta: 200 MHz, valor: 4 }
    - { hasta: 300 MHz, valor: 6 }
    - { hasta: 1 GHz, valor: null }
  # sin perdidas_insercion_max_db: su certificado no la declara (opcional: solo cuenta en el certificado del JIG)
  conector_a: { familia: N, genero: hembra }
  conector_b: { familia: N, genero: hembra }
```

- **Su calibración** es un ensayo de 2 puertos (`vna_2_puertos`) con el hardware setup de un cable (`camino_rf_2p_s` admite el JIG como DUT).
  - Se evalúan el VSWR de sus dos puertos y, si el modelo (o el JIG) la declara, la pérdida de inserción de su thru, frente a su especificación por bandas.
  - Se suman las tolerancias adicionales de la plantilla (`criterios_jig.tolerancias_adicionales`: `vswr_pct`, `perdida_insercion_db`).
  - Código: `procedures/jig.py` (`JigSpecification`, `jig_traces`, `evaluate_jig`, `jig_summary`); `RunPlan.is_jig`, `TestRecord.is_jig`, registro `especificacion_jig`.
- **En el ensayo de una sonda** el JIG solo, entre los planos, se compara con su **VSWR máximo** (`jig_check`, `CHECK_CRITERIA`): `resultados.jig` del ensayo de la sonda. Su thru se guarda sin límite (0.22): la pérdida de inserción máxima solo es un requisito del certificado del propio JIG. Sin VSWR máximo declarado, la comprobación no se hace («el JIG no declara VSWR máximo») y el ensayo lo avisa.
- **El formulario de su modelo** es el de los acopladores (0.22): la hoja de datos y, en la tarjeta de la especificación, una tabla con una fila por banda (`gui/coupler_spec.py`, perfil `JIG`) con el VSWR máximo de los puertos A y B y la IL máxima del thru (opcional). Cada JIG (unidad o EUT) puede tener sus límites propios, en la misma tabla. Sin variante ni estado y sin el campo «norma» (`campos_obsoletos`): la norma solo da nombre a un grupo.

![El modelo del JIG: su hoja de datos y sus límites por bandas en una tabla, como los acopladores](capturas/v22/100_modelo_jig.png)

## 4. El hardware setup: la sonda dentro del JIG

```yaml
# hardware_setups/plantillas/sonda_corriente_jig.yaml (extracto)
algoritmos: [vna_sonda_corriente]
roles:
  vna: …
  kit_cal: …                      # sus cargas terminan la salida del JIG
  jig: { categoria: jig, etiqueta: JIG de calibración }
  dut: { categoria: sonda_corriente, etiqueta: Sonda de corriente (DUT), es_dut: true }
terminaciones:
  puertos: [jig.B]                # la salida del JIG, en la carga de 50 Ω del kit
  kit: kit_cal
estados_conexion:
  calibracion: { conexiones: [] }                       # los planos, sin el JIG
  jig: { conexiones: [[P1, jig.A], [jig.B, P2]] }       # el JIG solo
  medida:
    conexiones:
      - [P1, jig.A]
      - [dut.#1, P2]                                    # la salida de la sonda (con sus transiciones)
      - { entre: [dut, jig], tipo: sonda }               # la sonda abraza el conductor del JIG
```

```yaml
# hardware_setups/configurados/sonda_jig_nnff_bnc.yaml (extracto)
plantilla: sonda_corriente_jig
rango_requerido: [5 Hz, 1 GHz]
frecuencias: { modo: logaritmico, puntos: 401 }
caminos:
  P1: [CAB-PT-BF-01, ADP-NN-01]       # planos N macho, donde se conecta el JIG (N hembra)
  P2: [CAB-PT-BF-02, ADP-NN-02]
transiciones:
  Salida: [ADP-NBNC-01]               # la salida BNC de la sonda en PR2
asignaciones: { vna: VNA-BF-01, kit_cal: KIT-N-01, jig: JIG-01 }
```

- **Una conexión `tipo: sonda`** (`Connection.kind`) no tiene conectores que comprobar (`check_connections`).
- **Terminaciones de otro rol** (`Terminations.ports` admite `jig.B`): la salida del JIG va a la carga del kit, como los puertos libres de un acoplador (`setups/paths.py`, `_terminations`).
- **Transiciones hacia un plano** (`_port_transitions`, `ExpandedSetup.port_transitions`): las del setup en un puerto del DUT que va a un plano (la salida de la sonda) se ponen entre ese puerto y el plano; sus roles son `T-Salida-1`… y el análisis comprueba sus conectores. Con la sonda, se orientan desde su conector; en el editor del setup, que no tiene sonda, desde el plano al que van (`_from_plane`: el lado BNC del adaptador N – BNC hacia la sonda), así que el editor también las dibuja.
- **Compatibilidad**:
  - un setup sirve a un grupo de sondas si su JIG es del modelo de referencia del grupo y la salida de la sonda llega a PR2, directamente o por su primera transición (`_probe_setup_reasons`);
  - con el EUT, `prepare_run` da el error `ensayo.jig` si el JIG del setup no es el de la sonda (`COMPATIBILITY_CODES`);
  - y avisa (`ensayo.sonda`, 0.22) si el diámetro exterior de la sonda es mayor que el diámetro máximo de sonda del JIG.

## 5. El ensayo (`vna_sonda_corriente`)

`PROBE_STEPS`: validación → conexión → configuración → **calibración** → **comprobación del JIG** → **verificación** → **medida** → incertidumbre → evaluación → exportación → cierre (`run_steps`).

1. **Calibración**: la de los planos PR1 y PR2, sin el JIG (TOSM o UOSM según los planos; el ejemplo, UOSM con planos N macho).
2. **Comprobación del JIG** (`_step_jig`): «Conecte el JIG «JIG-01», sin sonda: su extremo A (N 50 Ω hembra) en PR1 (extremo B de «ADP-NN-01», N 50 Ω macho) y su extremo B (N 50 Ω hembra) en PR2 (…). Se guardan su VSWR, que debe cumplir el VSWR máximo del JIG, y su thru.» Se miden sus parámetros S, se guardan (`<resultado>_jig.s2p`) y su VSWR se compara con su VSWR máximo; su thru, sin límite (0.22). Fuera de él, el operador decide si sigue (y el ensayo lo registra).
3. **Verificación** (`_verify_with_jig`): «Desconecte el JIG «JIG-01» y vuelva a conectarlo, sin sonda (thru con el JIG): su extremo A … en PR1 … y su extremo B … en PR2 …». Reciprocidad, máx. ||S21| − |S12||, y repetibilidad, máx. ||S21| − |S21| de la comprobación del JIG|, con la tolerancia de la verificación de la plantilla (0,1 dB en los ejemplos; en simulación, 0,0014 dB y 0,0007 dB).
4. **Medida** (`_probe_text`): «Coloque la sonda «LE9601.001» alrededor del conductor del JIG «JIG-01» (su extremo A sigue en PR1); conecte su salida (BNC 50 Ω hembra) con la transición «ADP-NBNC-01» en PR2 (…); la salida del JIG: B (N 50 Ω hembra) en la carga de 50 Ω del kit «KIT-N-01» (N 50 Ω macho).» S21 (y S12) de la sonda.
5. **Evaluación**: la pérdida de inserción frente a la curva nominal ± la tolerancia, punto a punto (`coupler.evaluate_points`, veredicto `coupler_verdict`); el factor es la misma curva.
6. **Exportación**: el .s2p y el .csv de la sonda, su incertidumbre, `<resultado>_sonda.csv` (por sentido: IL, factor lineal con U+ y U−, factor en dB, y los límites), `<resultado>_elektra.csv` (`freq[Hz]; IL[dB]; V/I[V/A]; V/I[dB(V/A)]`, como el CSV de ELEKTRA de ATN VNA Tools) y `<resultado>_jig.s2p`. Resultados: `resultados.sonda` (rangos, factor, unidades, k) y `resultados.jig` (la comprobación del JIG).

La ventana del ensayo enseña en cada petición el dibujo de la conexión (el JIG solo, y después la sonda dentro del JIG: `connection_picture(…, focus=…)`), las curvas límite de la pérdida de inserción en S21 y S12 y, en la pestaña «Tabla», las tablas del certificado (`TABLE_ALGORITHMS` de `gui/test_window.py`).

![La petición del JIG sin sonda, con su dibujo: el JIG entre PR1 y PR2](capturas/v22/94_peticion_jig.png)

![La petición de la sonda: dentro del JIG, su salida en PR2 con el adaptador N – BNC y la salida del JIG en la carga del kit](capturas/v22/95_peticion_sonda.png)

En la gráfica en dB, la zona de incertidumbre de una reflexión se corta donde |Γ| llegaría a 1, como en VSWR: la del JIG a baja frecuencia (−110 dB en simulación) tiene una U de miles de dB (docs/10 §3).

![El ensayo de la sonda Bergoz: sus parámetros S y los del JIG solo, con la pérdida de inserción nominal ± 2,5 dB](capturas/v21/96_sonda_graficas.png)

![El ensayo de la sonda Bergoz: las tablas Fwd y Rev del certificado en la pestaña «Tabla»](capturas/v21/97_sonda_tablas.png)

### Importar las medidas (0.21.1)

Una sonda medida con otro programa se postprocesa importando sus ficheros (**Ensayo → Importar medidas…**, docs/17): el `.s2p` de la sonda en su JIG y, opcional, el del JIG sin sonda (el fichero con «jig» en el nombre, como el `…_jig.s2p` que exporta CAL-ELEKTRA). Con él, la importación hace la comprobación del JIG de una medida (`_check_jig`); sin él, un aviso y no hay comprobación. La verificación con el thru del JIG no se puede importar. La calibración de un JIG se importa como la de un cable.

![Importar las medidas de una sonda: la sonda en su JIG y el JIG sin sonda, asignados por su nombre](capturas/v21/98_importar_sonda.png)

## 6. Incertidumbre

`U_IL` es la de la transmisión (`U_dB` de S21 o S12, la del fichero de incertidumbres del VNA en su nivel; para una Pearson de 0,1 V/A, unos −60 dB). En dB el factor es la pérdida de inserción más una constante: `U = U_IL`. En lineal es asimétrica y exacta (ATN VNA Tools): `U+ = F·(10^(U_IL/20) − 1)`, `U− = F·(1 − 10^(−U_IL/20))` (`factor_uncertainty`). docs/10 §5.8.

## 7. Los certificados

**Sonda** (`procedures/probe_report.py`, `informes/certificado_sonda_corriente.docx`): las páginas de los demás certificados, con

- **Requisitos** (`requisitos`): «Medida de la pérdida de inserción en Fwd. y Rev. y del factor V/I, en lineal y en dB, en el rango de frecuencias de 200 Hz a 1 GHz». Es el rango de la plantilla de ensayo, como en los informes del laboratorio.
- **Criterios**, como los informes del laboratorio (0.22, `declared_ratio`):
  - `criterios_titulo`: «La sonda de corriente Pearson 110 se considerará conforme cuando la curva de transferencia medida se encuentre dentro de los límites establecidos en todo el rango de frecuencias objeto de calibración»;
  - «El fabricante declara una relación V/I sobre alta impedancia (+1/−0 %) de:» y su fórmula, como **ecuación de Word** (`{{r ecuacion_v_i }}`);
  - con un valor fijo, en la frase: «… de 0.5 V/A sobre 50 Ω, que se asocia con una pérdida de inserción de:»;
  - «, que se asocia con una pérdida de inserción de:» y la ecuación IL(dB) = 20·log10((V/I)/(k·50)) (`{{r ecuacion_il }}`);
  - la tolerancia: «Tolerancia de ± 2.5 dB con respecto a la pérdida de inserción nominal declarada por el fabricante.».
  - Las ecuaciones son de Office Math (docs/23 §5). Si una fórmula no compila, van en texto.
- **Comentarios**:
  - limitaciones;
  - incertidumbre no tenida en cuenta;
  - un JIG fuera de su VSWR máximo;
  - «N/A: sin incertidumbre; la frecuencia o el nivel medido está fuera de los rangos del fichero de incertidumbres del analizador» (el de la E5061B empieza en 100 Hz y las Pearson se miden desde 5 Hz).
- **Figuras**: pérdida de inserción, factor lineal (con su banda asimétrica) y factor en dB de cada sentido.
- **Tablas 4 y 5** (Fwd y, si se pide, Rev: `{%p if sentido_rev %}`):
  - columnas: frecuencia; pérdida de inserción, su incertidumbre y sus límites; factor V/I (`{{ factor.nombre }} ({{ factor.unidad }})`), su incertidumbre «+U / −U» y sus límites; factor en dB, su incertidumbre y sus límites;
  - en **Arial 9**, en páginas **horizontales** (la última sección de la plantilla, con la cabecera ancha), con una fila de 290 twips para que las 21 filas de un sentido quepan en una página (0.22).
- **Frecuencias de las tablas**: 21, logarítmicas o lineales según el barrido, como en los cables.
  - Van desde y hasta las del rango de la plantilla (200 Hz, como el laboratorio), con los valores del punto medido más cercano.
  - Un barrido logarítmico recortado al rango del ensayo no empieza justo en él (207,8 Hz): `table_span` toma el extremo de la plantilla cuando el punto medido está a menos de un paso.

![Los criterios del certificado de una sonda: la relación V/I del Pearson 110 y la pérdida de inserción, como ecuaciones de Word](capturas/v22/93_certificado_sonda.png)

![La tabla Fwd del certificado de una sonda, en Arial 9 y en horizontal](capturas/v22/101_certificado_tabla.png)

**JIG** (`procedures/jig_report.py`, `informes/certificado_jig.docx`):

- requisitos: «Medida de VSWR Fwd. y Rev. en el rango de frecuencias de uso de 200 Hz a 300 MHz», como el informe LE2332 del laboratorio;
- criterios: «Respecto al VSWR máximo declarado por el fabricante en el rango de frecuencias de uso», con sus bandas;
- figuras del VSWR;
- tablas Fwd y Rev del VSWR, en Arial 9.

Si el modelo o el JIG declaran la pérdida de inserción máxima de su thru, es un requisito más («… y de la pérdida de inserción del thru …»), con su figura y sus columnas en las tablas (`{%p if perdida_insercion %}`, 0.22).

`tools/plantilla_certificado_sonda.py` crea las dos plantillas a partir de la del atenuador de la biblioteca, que viene de las del laboratorio:

- sin datos de ningún informe concreto;
- con el número delante del título de cada tabla y su línea inferior;
- la de la sonda, con sus criterios con ecuaciones y sus tablas en horizontal;
- la del JIG, en vertical.

| Variable | Contenido |
|---|---|
| `requisitos`, `rango`, `rango_medido`, `magnitudes` | Requisitos |
| `factor`: `nombre`, `unidad`, `unidad_db`, `k` | El factor del certificado (V/I) |
| `criterios_titulo`; `declaracion`, `v_i_formula`, `ecuacion_v_i`, `ecuacion_il` (`{{r … }}`), `tolerancia_criterio` | Criterios de la sonda |
| `criterios[]`: `nombre`, `lineas[]` | Criterios en texto (los del JIG) |
| `fwd[]`, `rev[]`: `frecuencia`, `perdida`, `u_perdida`, `limite_perdida`, `factor`, `u_factor`, `limite_factor`, `factor_db`, `u_factor_db`, `limite_factor_db` | Tablas de la sonda |
| `sentido_rev` | Con la tabla Rev |
| `fwd[]`, `rev[]` del JIG: `vswr`, `u_vswr`, `limite_vswr`, `perdida`, `u_perdida`, `limite_perdida`; `perdida_insercion` | Tablas del JIG |

## 8. Limitaciones de uso

- **Sonda**: parámetros `perdida_fwd` y `perdida_rev` (la pérdida de inserción y su factor) y rangos de frecuencia (la «calibración limitada» del informe LE1683.000: «Se limita el uso del equipo a un rango de frecuencias reducido…»). Clave `vna_sonda_corriente` (`PROBE_PARAMETERS`).
- **JIG**: `vswr_fwd`, `vswr_rev`, `perdida_fwd`, `perdida_rev`, puertos `1` y `2`. Clave `jig` (`JIG_PARAMETERS`, `limitation_key`).

## 9. En el programa

- **Catálogo**:
  - el grupo de sondas pide su JIG de referencia (desplegable con los modelos de JIG) y sus conectores; el criterio es «JIG de referencia y conector» y no se puede cambiar;
  - el JIG se agrupa por norma, conector o rango.
- **El modelo de una sonda** (0.22), con una estructura como la de los acopladores:
  - la identificación, sin variante ni estado;
  - la hoja de datos: corriente de pico máxima, diámetro exterior y temperatura de funcionamiento;
  - los conectores;
  - la tarjeta **«Relación V/I (especificación del fabricante)»** (`gui/probe_spec.py`, `ProbeSpecCard`): «Valor fijo» o «Fórmula de la frecuencia f (LaTeX)», con el campo de LaTeX de docs/23 (paleta, vista previa y los valores de la V/I en el inicio, el centro y el final del rango), la carga (alta impedancia, k = 2; 50 Ω, k = 1) y la tolerancia del fabricante;
  - debajo, la pérdida de inserción nominal que da.
- **El modelo de un JIG** (0.22): la hoja de datos («Diámetro máximo de sonda») y la tabla de sus límites por bandas, como un acoplador (§3).
- **Plantillas de ensayo**: en la columna izquierda,
  - la tarjeta «Criterios de aceptación de la sonda»: tolerancia ±dB y sentido Rev (el factor es siempre V/I);
  - la del JIG: tolerancias adicionales.
- **Diagrama** (`gui/setup_diagram.py`): un JIG conectado por sus puertos A y B se dibuja como un **accesorio vertical** (0.22, `FixtureLayout`).
  - Va en la fila del plano de su puerto A. El cable de PR1 baja a su conector A, arriba; su conector B, abajo, va a la carga del kit, debajo.
  - Con la sonda (`NodeSpec.inside`), su toroide abraza el conductor a la altura de la fila de PR2. Su salida sale **hacia la izquierda**, a sus transiciones y a PR2, así que el JIG queda a la derecha de la cadena de PR2.
  - Sin sonda, el hueco discontinuo «sin sonda».
- **Iconos** (`gui/equipment_icons.py`):
  - `sonda_corriente`: el toroide bobinado con su ventana y su BNC;
  - `jig`: el accesorio **vertical y corto** (0.22), con su conductor, sus conectores arriba y abajo, el hueco de la sonda y la salida hacia la izquierda.

![Los iconos de las familias de equipos, con la sonda de corriente y el JIG vertical](capturas/v22/15_iconos_equipos.png)

![La plantilla de ensayo de una sonda: tolerancia y sentido Rev](capturas/v22/91_plantilla_sonda.png)

![El grupo de sondas: su JIG de referencia entre los modelos de JIG del catálogo](capturas/v21/92_grupo_sondas.png)

## 10. Ejemplos de la biblioteca

| EUT | Modelo | Plantilla | Setup |
|---|---|---|---|
| LE9601.001 (ficticio) | `pearson_110` (Pearson 110, V/I: la fórmula de LE1737, alta impedancia, 1 Hz – 20 MHz) | `sonda_pearson_110` (5 Hz – 20 MHz, ± 2,5 dB, solo Fwd) | `sonda_jig_nnff_bnc` |
| LE9602.001 (ficticio) | `pearson_101` (Pearson 101, 0,01 V/A fijo, alta impedancia, 0,25 Hz – 4 MHz) | `sonda_pearson_101` (5 Hz – 4 MHz, ± 2 dB, solo Fwd) | `sonda_jig_nnff_bnc` |
| LE9603.001 (ficticio) | `bergoz_fct_055_05` (Bergoz FCT-055-0.5, 0,5 V/A sobre 50 Ω, salida SMA) | `sonda_bergoz_fct` (200 Hz – 1 GHz, ± 2,5 dB, Fwd y Rev) | `sonda_jig_nnff_sma` |
| LE9501.001 (ficticio; su gemelo del inventario, JIG-01) | `atn_jig_nnff_1ghz` (ATN NN-FF 1 GHz: VSWR máximo, sin pérdida de inserción declarada) | `jig_nnff_1ghz` (200 Hz – 300 MHz) | `jig_N_VNA-BF` |

Grupos `sondas_jig_nnff_bnc`, `sondas_jig_nnff_sma` (JIG de referencia `atn_jig_nnff_1ghz`) y `jigs_n_1ghz`. El VNA es el E5061B (desde 5 Hz). En simulación el JIG es una línea de 100 Ω y 0,2 m (VSWR 1,06 a 10 MHz, 1,8 a 100 MHz, 2,9 a 200 MHz, como el del laboratorio; `jig_model`) y la sonda sigue su curva nominal con una pequeña desviación (`probe_model`).

## 11. Bibliotecas anteriores

```bash
python tools/anadir_sondas.py <biblioteca>
```

`migrate_current_probes` hace dos cosas. Antes de cambiar un fichero lo copia en `copia_antes_de_0.21/` o en `copia_antes_de_0.22/`, y no hace nada dos veces.

**Una biblioteca anterior a 0.21**: copia de la biblioteca de ejemplo las categorías `jig` y `sonda_corriente`, la plantilla de setup `sonda_corriente_jig` y las plantillas de los certificados, y añade `jig` al DUT de `camino_rf_2p_s`.

**Una biblioteca de 0.21** (0.22):

- **Categorías**: las de 0.22. La de la sonda sin fórmula de la V/I y la del JIG con el campo «norma» son de 0.21.
- **Modelos y EUT de sondas**:
  - una relación V/I con sus frecuencias de corte pasa a su fórmula de f (`legacy_formula`); la del Pearson 110 de ejemplo es la de LE1737;
  - se quitan los campos que salen de la hoja de datos.
- **Plantillas de ensayo**: pierden `criterios_sonda.factor`. Si era `I/V`, el certificado da ahora V/I, y la migración lo dice.
- **Modelos y EUT de JIG**: pierden el campo «norma».
- **Plantillas de los certificados**: las de 0.22, con ecuaciones, tablas en Arial 9 y horizontales, y la pérdida de inserción del JIG solo si se declara.

Al cargar una biblioteca de 0.21, la biblioteca avisa: `categoria.anterior` para la categoría de la sonda y `plantilla.criterios` para una plantilla con el factor I/V. Hasta migrarla, la V/I con cortes se lee como su fórmula.

## 12. API

| Qué | Dónde |
|---|---|
| Sonda: especificación (valor o fórmula), factor, evaluación, CSV | `procedures/probe.py` (`compile_formula`, `legacy_formula`, `v_i_latex`, `il_latex`) |
| Ecuaciones LaTeX | `core/latex.py`, `gui/latex_input.py` (docs/23) |
| JIG: especificación, magnitudes, evaluación, comprobación | `procedures/jig.py` |
| Motor | `procedures/engine.py`: `PROBE_STEPS`, `run_steps`, `JIG_ROLE`, `probe_specification`, `jig_values`, `RunPlan.probe_spec`, `.jig_spec`, `.jig`, `.is_probe`, `.is_jig`, `_step_jig`, `_verify_with_jig`, `_probe_text`, `_evaluate_probe`, `_evaluate_jig`, `_probe_setup_reasons` |
| Registro | `procedures/record.py`: `especificacion_sonda`, `especificacion_jig`, `is_probe`, `is_jig` |
| Certificados | `procedures/probe_report.py` (`probe_tables`, `prepare_probe_certificate`, `nominal_range`, `declared_ratio`), `procedures/jig_report.py` (`jig_tables`, `prepare_jig_certificate`); `procedures/model.py`: `REPORT_TEMPLATES`, `JIG_REPORT_TEMPLATE`, `criterios_sonda`, `criterios_jig` |
| Setups | `setups/model.py` (`Connection.kind` «sonda», `Terminations` de otro rol), `setups/paths.py` (`_port_transitions`, `ExpandedSetup.port_transitions`), `setups/connections.py` |
| Catálogo | `catalog/fields.py` (`model_category`, `model_choices`), `catalog/library.py` (`campo.modelo`, `_check_probe_category`), `catalog/migration.py` (`migrate_current_probes`, `probe_category_outdated`, `PROBE_UPDATE_BACKUP`) |
| Simulación | `instruments/simulation.py`: `line_section`, `jig_model`, `probe_model` |
| GUI | `gui/setup_diagram.py` (`FixtureLayout`, `_draw_jigs`, `FIXTURE_*`), `gui/equipment_icons.py`, `gui/procedures_view.py` (`probe_card`, `jig_card`), `gui/probe_spec.py` (`ProbeSpecCard`), `gui/coupler_spec.py` (perfil `JIG`), `gui/equipment_dialogs.py` (`probe_card`), `gui/field_form.py` (desplegable de modelos), `gui/report_tables.py`, `gui/test_window.py`, `gui/test_common.py` |
| Herramientas | `tools/plantilla_certificado_sonda.py`, `tools/anadir_sondas.py` |
| Importación | `procedures/importing.py`: `JIG_FILE`, `import_names`, `assign_files`; `procedures/engine.py`: `_check_jig` |
| Tablas | `procedures/probe_report.py`: `table_span`, `NOT_AVAILABLE_RANGES_NOTE`; `gui/test_window.py`: `TABLE_ALGORITHMS` |
| Setups sin sonda | `setups/paths.py`: `_from_plane` (las transiciones de la salida, orientadas desde su plano) |
| Tests | `tests/test_current_probe.py`, `tests/test_latex.py` |
