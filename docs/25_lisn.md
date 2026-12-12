# 25 — LISN: calibración línea a línea respecto a tierra (0.24)

CAL-ELEKTRA calibra las LISN (redes artificiales de alimentación, AMN) de **CISPR 16-1-2**, **MIL-STD-461G** y **ECSS-E-ST-20-07C** con el VNA y el algoritmo `vna_lisn`. Cada **línea** (L1, L2, L3, N; nunca el conductor de protección PE) se calibra **por separado con respecto a tierra** (la tierra de referencia o la envolvente): su **impedancia** en el terminal EUT, en módulo y fase; con un puerto receptor, su **factor de división de tensión** entre el terminal EUT y el puerto receptor (con la **medida de compensación** de CISPR 16-1-2 A.8) y, si la norma lo pide, su **aislamiento** entre el borne de red y el puerto receptor (con su referencia V1).

Antes de 0.24 la LISN era un DUT más de la medida genérica de impedancia en un puerto (`vna_1_puerto`, un solo terminal); ese algoritmo sigue para cargas y otros DUT de un puerto (la plantilla `carga_n_impedancia` del ejemplo).

## 1. Las normas y sus redes (`lisn/networks.py`)

Las LISN **se agrupan por norma** (`criterios_grupo: [norma]`): cada norma tiene su casuística (redes, tolerancias, si hay puerto receptor, si se exige aislamiento, cómo se termina la entrada de red).

| Red (`red_nominal`) | Norma | Rango | Tolerancia | Aislamiento |
|---|---|---|---|---|
| `cispr_50uh_5ohm`: 50 Ω ‖ (50 µH + 5 Ω) | CISPR 16-1-2 4.3 | 9 – 150 kHz | ±20 % y ±11,5° | tabla 4 |
| `cispr_50uh`: 50 Ω ‖ 50 µH | CISPR 16-1-2 4.4 | 0,15 – 30 MHz | ±20 % y ±11,5° | 40 dB |
| `cispr_50uh_5ohm_ab`: las dos | CISPR 16-1-2 4.3 y 4.4 | 9 kHz – 30 MHz | ±20 % y ±11,5° | tabla 4 |
| `cispr_5uh_1ohm`: 50 Ω ‖ (5 µH + 1 Ω) | CISPR 16-1-2 4.5 | 0,15 – 108 MHz | ±20 % y ±11,5° | tabla 4 |
| `cispr_150ohm`: V-AMN de 150 Ω | CISPR 16-1-2 4.6 | 0,15 – 30 MHz | (150 ± 20) Ω, \|φ\| ≤ 20° | — |
| `mil_50uh`: 50 µH, 5 Ω + 8 µF, 0,25 µF y 1 kΩ | MIL-STD-461G 4.3.6, figuras 6 y 7 | 10 kHz – 100 MHz | ±20 % (sin fase) | — |
| `mil_5uh`: 5 µH, 1 µF, 0,1 µF y 1 kΩ | MIL-STD-461G A.4.3.6, figuras A-2 y A-3 | 0,1 – 100 MHz | ±20 % (sin fase) | — |
| `ecss`: x µH e y Ω por línea, 470 nF – 10 µF, 50 Ω | ECSS-E-ST-20-07C 5.2.4, figura 5-2 | 10 kHz – 100 MHz | la del plan de ensayo | — |

- **Los valores nominales** de las tablas 1 a 3 de CISPR 16-1-2 son los del circuito 50 Ω ‖ (R + jωL): el programa los calcula (`Circuit.impedance`), no los copia. Una red de MIL-STD-461G añade el condensador del lado de la fuente (8 µF + 5 Ω) y el de acoplo al receptor (0,25 µF) con su resistencia de descarga (1 kΩ); su **factor de división** nominal es la caída en ese condensador (la corrección de CE102, figura A-11).
- **El aislamiento** (CISPR 16-1-2 4.8, ecuación 1): V1 − V2 ≥ FD + A, con FD de la tabla 4 (0 → 40 dB lineal con lg f en la banda más baja, 40 dB en el resto) y A el **atenuador interno** de 10 dB del puerto receptor (`atenuador_interno_db`).
- **ECSS** no da tolerancia: la del plan de ensayo (EMEVP), que va en la plantilla de ensayo (`lisn.tolerancias`); sus x µH e y Ω (2 µH y 0,1 Ω si no se dice otra) y el condensador son campos del modelo (`inductancia_uh`, `resistencia_ohm`, `condensador_uf`). No tiene puerto receptor (`puerto_receptor: false`): las emisiones se miden con sondas de corriente; de la LISN solo se calibra la impedancia, con la entrada de alimentación sin terminar (5.2.4 i).
- **Una LISN de antes de 0.24** con `red_nominal` «50Ω‖(50µH+5Ω)», «50Ω‖50µH» o «50Ω‖5µH+1Ω» se lee con su nuevo identificador (`LEGACY_NETWORKS`).

## 2. El catálogo (`catalogo/categorias/lisn.yaml`)

- **Grupo**: la norma (`norma`, nivel grupo, obligatorio: `requiere_grupo`), sin fabricante (`fabricante_en_grupo: false`); el grupo puede dar una red por defecto. Ejemplo: `lisn_cispr_16_1_2`, `lisn_mil_std_461`, `lisn_ecss_e_st_20_07`.
- **Modelo**: el fabricante, su **red nominal** (de la norma de su grupo), el rango, las **líneas**, la **selección de línea** (manual o remota), el **puerto receptor** y su **atenuador interno**, la **toma del EUT** (`toma_eut`: Schuko, CEE monofásica o trifásica, raqueta, bornes, terminales, los de una LISN de MIL-STD-461) y los conectores de los puertos EUT, RX y RED, y su hoja de datos (corriente y tensión máximas).
- **Tomas** (`core/connectors.py`, `POWER_OUTLETS`): `schuko`, `cee_2p_t`, `cee_3p_n_t`, `raqueta` y `bornes` son familias de conector no coaxiales con género (la clavija del adaptador, macho; la toma de la LISN, hembra). Una clavija solo encaja en su toma: un adaptador Schuko en una LISN CEE da el error «tomas incompatibles» al elegir el setup; `terminales` es genérico (no se comprueba).
- **Curva de impedancia** (`especificacion_impedancia`, nivel ambos): un CSV de la especificación (§3), del modelo (`catalogo/impedancias_lisn/<modelo>.csv`), del grupo o **propia del EUT** (`servicios/<LE>/especificacion_impedancia.csv`, p. ej. su calibración inicial), con su origen (`referencia_especificacion_impedancia`). Manda sobre la red nominal.
- **Tolerancias propias** (`tolerancia_impedancia_pct`, `tolerancia_fase_deg`, nivel ambos).
- **Formularios**: el diálogo del modelo y el del EUT tienen la tarjeta «Curva de impedancia» (`gui/impedance_curve.py`, `ImpedanceCurveEditor`: tabla Frecuencia | |Z| | Fase | Tol. |Z| | Tol. fase, pegar filas, importar y exportar el CSV, «Tolerancia común…», gráfica de |Z| ± su tolerancia); el del EUT, además, «Desde una calibración del EUT…» (la media de sus líneas con la red abierta de una calibración anterior, con una tolerancia común: `lisn_calibrations`, `curve_from_calibration`).

### 2.1 Adaptadores y accesorios

- **Adaptador de medida** (categoría `adaptador`, tipo `lisn`): N macho a la clavija de la toma del EUT, con conexiones cortas a la tierra de referencia (CISPR 16-1-2 4.2, nota). Es el último elemento del camino de P1: **PR1 queda en sus clavijas** y allí se calibra (OSM de un camino; el TOSM/UOSM de dos), con los patrones en la forma de la toma (las clavijas al aire, la de la línea unida a la de tierra y 50 Ω entre ellas: «la caracterización OSM de los adaptadores» de la nota de 4.2). El texto de las peticiones lo dice (`OUTLET_STANDARDS` de `procedures/engine.py`).
- **T de compensación** (tipo `t`), **adaptador del borne de red** y **carga de 50 Ω**: roles opcionales del hardware setup (`adaptador_t`, `adaptador_red`, `carga_50`); no se conectan en los caminos, quedan registrados en el ensayo y en el certificado y sus identificadores salen en las peticiones.

## 3. La especificación (`procedures/lisn_spec.py`)

La **impedancia nominal** es la curva del CSV (del EUT → del modelo → del grupo) o, sin ella, la red de la norma (`red_nominal`, o la de la norma del grupo). Las **tolerancias** ± de |Z| (%) y de la fase (°), por orden: las de cada punto del CSV; las del equipo (EUT → modelo → grupo); las de la norma de su red; las de la plantilla de ensayo (`lisn.tolerancias`, el plan de ensayo). La plantilla puede **sumar** `lisn.tolerancias_adicionales`.

```
|Z_nom|·(1 − t/100) ≤ |Z| ≤ |Z_nom|·(1 + t/100)       φ_nom − t_φ ≤ φ ≤ φ_nom + t_φ
V-AMN de 150 Ω:  (150 ∓ 20 ∓ 150·t_A/100) Ω,  |φ| ≤ 20° + t_φA
Aislamiento:     20·lg|V1/V2| ≥ FD(f) + A
Factor de división (con lisn.division.tolerancia_db):  FDT_nom ± t,  FDT_nom = el del circuito de la red + A
```

El CSV (`lisn/data.py`) son columnas separadas por tabuladores, «;» o «,» con coma o punto decimal y líneas de comentario con «#»:

```
Freq(Hz)	Z(ohm)	Fase(deg)	TolZ(%)	TolFase(deg)
9000	5.22	26.55	20	11.5
150000	34.29	46.70	20	11.5
```

La cabecera puede dar la frecuencia en kHz, MHz o GHz; la fase y las tolerancias son opcionales (vacías: no se evalúa la fase / las de la norma o la plantilla). Entre los puntos se interpola linealmente con lg f; fuera de ellos no hay valor. Sin ninguna tolerancia la impedancia solo se **caracteriza** (el certificado dice «CALIBRADA»). El factor de división es una calibración (la corrección de las medidas de emisiones conducidas): solo entra en el veredicto con `lisn.division.tolerancia_db`.

## 4. El ensayo (`vna_lisn`: `lisn/settings.py`, `procedures/lisn.py`)

La plantilla de ensayo lleva `lisn` (`LisnSettings`, tarjeta «Calibración de LISN» del editor, `gui/lisn_settings.py`):

| Ajuste | YAML | |
|---|---|---|
| Líneas | `lineas` | vacío: todas las del EUT; las que no tiene, aviso `ensayo.lineas` |
| Borne de red en la impedancia | `red`: `abierta`, `cortocircuito`, `ambas` | CISPR 16-1-2 4.2: «para cualquier impedancia externa, incluso un cortocircuito»; MIL y ECSS: sin terminar |
| Factor de división | `division.activa`, `division.metodo`: `compensacion`, `calculado`; `division.tolerancia_db` | |
| Aislamiento | `aislamiento.medir`: `norma` (CISPR 16-1-2: sí), `si`, `no`; `aislamiento.referencia` | |
| Tolerancias del plan de ensayo | `tolerancias.impedancia_pct`, `tolerancias.fase_deg` | solo donde nada más da una |
| Tolerancias adicionales | `tolerancias_adicionales.impedancia_pct`, `.fase_deg` | se suman |

### 4.1 Las medidas de cada línea

Con un setup de **dos caminos** (`lisn_2p`: PR1 en el terminal EUT, PR2 en el puerto receptor) y una LISN con puerto receptor, por línea:

| Medida | Nombre (fichero) | Conexión |
|---|---|---|
| Referencia V1 del aislamiento (una vez) | `Referencia aislamiento` (`_aisl_ref`) | PR1 con el adaptador del borne de red unido a PR2: la fuente de 50 Ω sobre 50 Ω (CISPR 16-1-2 4.8.2) |
| Impedancia, red abierta | `L1 Z` (`_L1_Z`) | PR1 en el terminal EUT de L1, PR2 en el puerto receptor (el VNA lo carga con 50 Ω), borne de red sin conectar |
| Impedancia, red en cortocircuito | `L1 Z cc` (`_L1_Zcc`) | lo mismo con el borne de red de L1 en cortocircuito con la tierra |
| Compensación | `L1 compensación` (`_L1_comp`) | la T en la entrada del adaptador de medida, lo más cerca posible del terminal y de la tierra; PR2 en su otra rama (lee la tensión del terminal EUT); el puerto receptor en 50 Ω |
| Factor de división | `L1 división` (`_L1_div`) | sin mover la T: la carga pasa a la rama libre de la T y PR2 al puerto receptor |
| Aislamiento | `L1 aislamiento` (`_L1_aisl`) | PR1 en el borne de red de L1 con su adaptador, el terminal EUT en 50 Ω (el adaptador de medida con la carga), PR2 en el puerto receptor |

La LISN selecciona la línea en su puerto receptor (conmutador o control remoto: la petición lo dice) y termina las demás en 50 Ω. Con el método **calculado** no hay compensación ni medida con la T: FDT = 20·lg|(1 + S11)/S21| de la medida de impedancia (con la calibración de 2 puertos en el terminal EUT y en el puerto receptor; es lo mismo que la compensación si la calibración es buena, y la compensación lo es aunque no lo sea). Con **un camino** (`impedancia_1p`, o una LISN sin puerto receptor) cada línea solo tiene su impedancia, con el puerto receptor en una carga de 50 Ω; si la plantilla pide el factor de división o el aislamiento, aviso `ensayo.lisn`.

```
Impedancia:    Z = 50·(1 + S11)/(1 − S11)
FDT:           20·lg|S21_comp| − 20·lg|S21_div|    o    20·lg|1 + S11| − 20·lg|S21|
Aislamiento:   20·lg|S21_ref| − 20·lg|S21_ais|
```

La incertidumbre de cada una: `docs/10` §5.10.

### 4.2 Resultados y ficheros

- Cada medida, un Touchstone (`.s2p` con dos caminos, `.s1p` con uno) con su `_incertidumbre.csv` (las de impedancia, con la U de Z de `docs/10` §4).
- `<ensayo>_impedancia.csv`: por línea (y estado del borne de red) |Z| y su fase con su U, y la nominal y los límites; `_division.csv` y `_aislamiento.csv` si se midieron; `_elektra.csv`: el factor de división de cada línea como corrección de ELEKTRA (`freq[Hz]; VDF L1[dB]; …`).
- El registro guarda `lisn` (ajustes, norma, líneas, medidas, accesorios, toma, especificación con la copia de su CSV en `especificaciones/`) y `resultados.lisn` (por línea, los extremos de |Z|, la desviación máxima de la nominal en % y en fase, el factor de división y el aislamiento con su margen mínimo).
- La evaluación es una entrada por criterio con un parámetro por línea: «Impedancia (módulo)», «Impedancia (fase)», «Factor de división de tensión» (con tolerancia) y «Aislamiento»; el veredicto, el de los acopladores (`coupler_verdict`).
- Al cargar las condiciones ambientales se recalcula todo (`refresh_lisn_results`).
- **Importación** (`procedures/importing.py`): un fichero por medida, asignado por su nombre (`…_L1_Zcc.s2p`, `…_N_div.s2p`: `measurement_of`).

### 4.3 La ventana del ensayo

Gráficas (`gui/plots.py`, `LisnPlots`): **|Z|** y **fase** de cada línea con su U, la nominal y los límites (la red en cortocircuito, con el color más claro de su línea), **factor de división** con el nominal de la red y **aislamiento** con FD + A, y los parámetros S de cada medida. La pestaña «Tabla» (`gui/report_tables.py`) muestra las tablas del certificado.

## 5. Hardware setups del ejemplo

| Setup | Plantilla | Caminos | Rango |
|---|---|---|---|
| `lisn_schuko_2p_VNA-BF` | `lisn_2p` | P1: CAB-PT-BF-01, ADP-LISN-SCH-01 (PR1: Schuko macho); P2: CAB-PT-BF-02, ADP-NN-02 | 9 kHz – 30 MHz |
| `lisn_cee_2p_VNA-BF` | `lisn_2p` | P1: …, ADP-LISN-CEE-01 (CEE 16 A trifásica) | 9 kHz – 30 MHz |
| `lisn_raqueta_2p_VNA-BF` | `lisn_2p` | P1: …, ADP-LISN-RAQ-01 (raqueta) | 150 kHz – 108 MHz |
| `lisn_bornes_2p_VNA-BF` | `lisn_2p` | P1: …, ADP-LISN-BOR-01 (bornes) | 10 kHz – 100 MHz |
| `lisn_bornes_1p_VNA-BF` | `impedancia_1p` | P1: CAB-PT-BF-01, ADP-LISN-BOR-01 | 10 kHz – 100 MHz |
| `lisn_impedancia_VNA-BF`, `lisn_impedancia_VNA-01` | `impedancia_1p` | P1: …, ADP-LISN-01 (terminales) | 9 kHz – 30 MHz |

Los de dos caminos llevan la T de compensación `ADP-T-LISN-01` y la carga `LOAD-N-01`. La plantilla `impedancia_1p` admite `vna_1_puerto` y `vna_lisn`.

## 6. Plantillas de ensayo y EUT del ejemplo

| Plantilla | EUT | Norma y red | Medidas |
|---|---|---|---|
| `lisn_cispr16` | LE9201.001, 2 líneas, Schuko | CISPR 16-1-2, 50 µH + 5 Ω / 50 µH | impedancia con la red abierta y en cortocircuito, factor de división con compensación, aislamiento con referencia (11 medidas) |
| `lisn_cispr16_trifasica` | LE9202.001, 4 líneas, CEE 16 A | CISPR 16-1-2 | red abierta, compensación, aislamiento (17 medidas) |
| `lisn_cispr16_5uh` | LE9203.001, 2 líneas, raqueta | CISPR 16-1-2 4.5, 5 µH + 1 Ω | factor de división calculado (5 medidas) |
| `lisn_mil461` | LE9204.001, una línea, bornes | MIL-STD-461G, 50 µH | impedancia y factor de división ± 1 dB (criterio del laboratorio); sin aislamiento |
| `lisn_ecss` | LE9205.001, 2 líneas, bornes | ECSS, 2 µH y 0,1 Ω | la impedancia de cada línea frente a la curva del fabricante (su CSV) ± 20 % del plan de ensayo, desde 100 kHz (por encima de la resonancia serie de la inductancia con el condensador de desacoplo) |

El simulador (`lisn/bench.py`, `LisnBench`) resuelve por análisis nodal cada medida sobre la red de la norma más lo que una LISN real añade: el filtro del lado de red (que da el aislamiento) y su capacidad parásita hasta el terminal EUT, el desacoplo del lado de la fuente, el atenuador interno y una pequeña dispersión de cada unidad y línea.

## 7. Certificado (`procedures/lisn_report.py`)

`informes/certificado_lisn.docx` (la crea `tools/plantilla_certificado_lisn.py` a partir de la de antenas): requisitos (la LISN de su norma y su red, las líneas, las magnitudes), «Método de calibración» (impedancia, factor de división con su compensación o calculado, aislamiento con su referencia; norma y red, medidas, puerto receptor, accesorios), «Criterios de aceptación» (impedancia nominal, tolerancia, aislamiento, factor de división), comentarios (incertidumbre, limitaciones, la incertidumbre no tenida en cuenta), figuras (|Z|, fase, factor de división, aislamiento: `figura_1_impedancia.png`…) y, por línea, la tabla de la impedancia y la del factor de división y el aislamiento. El número de cada tabla sale del contexto (`{{ t.numero }}`, desde la 4) porque depende de las líneas. Sin tolerancias, «CALIBRADA».

## 8. Bibliotecas anteriores

Al cargar una biblioteca con la categoría `lisn` de antes de 0.24: aviso `categoria.anterior`. `python tools/migrar_lisn.py <biblioteca>` (`catalog/migration.py`, `migrate_lisn`; copias en `copia_antes_de_0.24/`):

- copia la categoría `lisn` del ejemplo y los grupos de las tres normas;
- quita los grupos anteriores de LISN (por red) y pone cada modelo en el de la norma de su red (las de antes de 0.24 son de CISPR 16-1-2), con la red con su nuevo identificador y el rango de su grupo anterior;
- los EUT, en el grupo de su modelo;
- las plantillas de ensayo de LISN de `vna_1_puerto` pasan a `vna_lisn` (la impedancia de cada línea: sin factor de división ni aislamiento, como medían);
- añade `vna_lisn` a `impedancia_1p`, la plantilla de setup `lisn_2p`, el modelo de la T y la plantilla del certificado.

## 9. Capturas

| | |
|---|---|
| ![Setup de LISN con dos caminos](capturas/v24/130_setup_lisn_2_caminos.png) | **130** — Hardware setup `lisn_schuko_2p_VNA-BF`: P1 hasta el terminal EUT (el adaptador Schuko al final: PR1 en sus clavijas), P2 hasta el puerto receptor y, debajo, el kit, la T de compensación, el adaptador del borne de red (sin asignar) y la carga de 50 Ω. |
| ![Plantilla de LISN](capturas/v24/131_plantilla_lisn.png) | **131** — Tarjeta «Calibración de LISN» de la plantilla `lisn_cispr16`: líneas, borne de red abierto y en cortocircuito, factor de división con compensación, aislamiento según la norma con su referencia y, debajo, lo que se evaluará para su EUT. |
| ![Ensayo de una LISN de CISPR](capturas/v24/132_lisn_graficas.png) | **132** — Ensayo de LE9201.001: |Z| y fase de cada línea (red abierta y en cortocircuito) con su U, la nominal y los límites; factor de división (10 dB del atenuador interno) y aislamiento con FD + A; debajo, los parámetros S de las 11 medidas. |
| ![Tablas de la LISN](capturas/v24/133_lisn_tablas.png) | **133** — Pestaña «Tabla»: las tablas del certificado, una por línea y estado del borne de red, y las del factor de división y el aislamiento. |
| ![Petición de la compensación](capturas/v24/134_lisn_peticion_compensacion.png) | **134** — La petición de la compensación del factor de división de L1 (CISPR 16-1-2 A.8, figura A.6 a). |
| ![Modelo de LISN Schuko](capturas/v24/135_modelo_lisn_schuko.png) | **135** — Modelo de una LISN de CISPR 16-1-2 con toma Schuko: lo que da su grupo (la norma) y sus campos (red, líneas, receptor y atenuador, toma). |
| ![Curva de impedancia del modelo ECSS](capturas/v24/136_modelo_lisn_curva.png) | **136** — Modelo de la LISN de ECSS con su curva de impedancia (CSV del fabricante) en la tarjeta «Curva de impedancia». |
| ![Curva propia del EUT](capturas/v24/137_eut_curva_propia.png) | **137** — Curva propia de un EUT desde su calibración («Desde una calibración del EUT…»: la media de sus líneas con ± 10 %). |
| ![Ensayo de una LISN de MIL-STD-461G](capturas/v24/138_lisn_mil_graficas.png) | **138** — Ensayo de una LISN de MIL-STD-461G: |Z| frente a la figura 7 (±20 %, sin fase) y el factor de división (la caída en el condensador de acoplo) ± 1 dB. |

## 10. Sobre «raqueta»

Las normas no definen la toma «de raqueta»: se trata como una toma más del EUT (familia de conector `raqueta`, toma `raqueta` del modelo) con su adaptador de medida. Si en el laboratorio es otra cosa (otra norma de clavija, un panel de bornes), basta con cambiar las etiquetas de la familia y de la opción.
