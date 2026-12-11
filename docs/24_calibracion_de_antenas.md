# 24 — Calibración de antenas (0.23)

CAL-ELEKTRA calibra antenas **en espacio libre** según **CISPR 16-1-6** (EN 55016-1-6) y **SAE ARP958**, siempre con el VNA. No hay métodos sobre plano de masa con barrido en altura (el SSM de CISPR 16-1-6 8.4 y el anexo B quedan fuera). El factor de antena sale del método de la plantilla de ensayo y su incertidumbre, de un **presupuesto por tipo de antena y método** en el que las incertidumbres de los **medidores de distancia, altura y ángulo** se llevan a dB con la geometría del montaje y el diagrama de las antenas.

Todas las fórmulas de la incertidumbre, con su derivación y ejemplos numéricos, están también en el artefacto «Incertidumbre de antenas».

## 1. Qué se calibra y cómo

| Método | Norma | Antenas | Medidas |
|---|---|---|---|
| Tres antenas (TAM) | CISPR 16-1-6 7.4.1 (ec. 31); ARP958 ap. C (ec. C1, 1 m) | bicónicas, LPDA, híbridas, bocinas, dipolos, espirales, omnidireccionales | 2→1, 3→1 y 3→2 |
| Antena patrón (SAM) | CISPR 16-1-6 7.4.3 (ec. 51) | las mismas | STA y AUC en el mismo sitio |
| Dos antenas idénticas | ARP958 3.2 y 4.1 (ec. 6 y 7) | las mismas, salvo omnidireccionales | gemela → AUC |
| ECSM | CISPR 16-1-6 5.1 (ec. 2 a 6); ARP958 5.2 | monopolos (varillas) | V_D y V_L |
| Celda TEM | CISPR 16-1-6 5.2 (ec. 11 y 12) | cuadros | salida de la celda y cuadro |
| Dos cuadros coaxiales | ARP958 6 y 7 (ec. 11 a 13) | cuadros | el par |

La antena a calibrar (AUC) es siempre el **EUT** del ensayo. Las demás antenas que el método necesita son **roles del hardware setup**: `antena_tx` (la antena 2 del TAM, la emisora del SAM, el cuadro emisor) y `antena_aux` (la antena 3 del TAM, la antena patrón del SAM, la gemela de dos antenas idénticas).

### 1.1 La medida con el VNA

Los planos PR1 y PR2 se calibran **como en cualquier ensayo de 2 puertos**, en los extremos de los caminos donde se conectan las antenas: TOSM si se unen directamente, UOSM si no (los ejemplos acaban en N macho en los dos lados: UOSM con through desconocido). La unión directa de los cables, la referencia de la pérdida de inserción del emplazamiento, es el through de la calibración. Cada medida es un .s2p con PR1 en el puerto 1 (la antena emisora) y PR2 en el puerto 2.

```
SIL de un par:   A = −20·lg|S21|                                 (dB)
Espacio libre:   A(i, j) = F_a(i) + F_a(j) + K(i, j)
Constante:       K = 20·lg(Z0·c/(η0·f)) − 20·lg e0 = 31,995 − 20·lg f_MHz − 20·lg e0     (dB(m²))
                 e0 = 1/d                                         (campo lejano)
                 e0 = (1/d)·|1 − j/(βd) − 1/(βd)²| = (1/d)·√(1 − 1/(βd)² + 1/(βd)⁴)     (campo cercano, CISPR C.31)
Ganancia:        G = 20·lg f_MHz − 29,774 − F_a                   (dBi, realizada)
```

Las constantes son las físicas (c, µ0 de CODATA 2018, η0 = µ0·c = 376,73 Ω, Z0 = 50 Ω). Las normas las redondean (39,8 en la constante, 29,77, 9,73, 377 Ω, 150/f): diferencias por debajo de 0,01 dB. La distancia efectiva de ARP958 D.2 es r = 1/e0.

### 1.2 Las ecuaciones de cada método (`antennas/factor.py`)

```
TAM:         F_a(i) = ½·[A(i,j) + A(i,k) − A(j,k) − K(i,j) − K(i,k) + K(j,k)]     cada par con su K
ARP958 C1:   AF_1 = 10·lg f_MHz − 24,46 + 0,5·(E_D^max + A_1 + A_2 − A_3),  E_D^max = 16,9 dB  (el TAM con K de 1 m)
SAM:         F_a(AUC) = F_a(STA) + A_AUC − A_STA  [− (K_AUC − K_STA) si se corrigen centros de fase distintos]
Idénticas:   F_a = ½·(A − K)    (= ARP958 ec. 6 y 7 con r = 1/e0)
ECSM:        F_ac = V_D − V_L − L_h,   L_h = 20·lg(h_e + h_b/2),   h_e = (λ/2π)·tan(πh/λ)
             C_a = 55,6·h/(ln(h/a) − 1) · tan(2πh/λ)/(2πh/λ)  pF    (antena ficticia de la varilla)
             con la antena ficticia con divisor (G.2.6): F_ac = V_D − V_L
Celda TEM:   F_H = 20·lg|S21_celda| − 20·lg|S21_cuadro| − 20·lg(η0·b)       dB(S/m)
Cuadros:     F_H = 20·lg(H/I) + 20·lg|1 − S11| − 20·lg|S21| − 20·lg Z0      dB(S/m)
             H/I = (n_t·π·d_t²/4)/(2π) · √(1 + (2πf/c)²·R²)/R³,  R² = L² + (d_t/2)² + (d_r/2)²   (ARP958 ec. 12)
             H/I = n_t·a²/(2·(a² + L²)^{3/2})   (en el eje, RS101 / RE101 a 12 cm o 5 cm, ARP958 6.1)
B:           dB(pT/µV) = dB(S/m) + 1,98 dB
```

- En el TAM la antena 1 es la AUC; salen también los factores de las antenas 2 y 3 (en el CSV y en la gráfica).
- En los cuadros la corriente del emisor sale de S11 en el plano calibrado, I = a1·(1 − S11)/√Z0, en lugar de la sonda de corriente o la resistencia de 1 Ω de ARP958; la tensión del receptor sobre 50 Ω es V = b2·√Z0.
- Opciones de la plantilla: **campo cercano** (corregir con e0 del dipolo, llevarlo sin corregir a la incertidumbre u omitirlo), **centros de fase** (igual), la **corrección residual de la LPDA a 1 m** de ARP958 D.1 (+0,85 − 0,6·f_MHz/800 dB de 200 MHz a 1 GHz, a las LPDA, híbridas y espirales del TAM y de dos idénticas), **polarización circular → lineal** (+10·lg 2 = 3,01 dB) y, en los cuadros, los resultados en dB(pT/µV).
- **ARP958 refiere el factor de 1 m al punto de referencia** (la apertura de una bocina, la punta de una espiral): sus plantillas no corrigen los centros de fase. Con la bocina del ejemplo a 1 GHz, su factor de 1 m queda 1 dB por encima del de espacio libre, como dice la norma de las DRH.

### 1.3 Centros de fase (`antennas/phase_centre.py`)

LPDA e híbridas (CISPR 16-1-6 7.5.2): distancias desde la punta de la antena.

```
d_fase = d + (d_1f − d_1P) + (d_2f − d_2P)                       (ec. 54)
d_f = (l_f − l_min)·(d_max − d_min)/(l_max − l_min) + d_min,  l_f = 0,9·λ/2        (ec. 55)
dos tramos: f_d = 0,9·c/(2·l_d); por encima de f_d el tramo corto, por debajo el largo  (ec. 57)
radomo: d_f = (1/f_max − 1/f)/(1/f_max − 1/f_min)·d_LPDA, desde el elemento de f_max   (ec. 56)
```

d es la distancia entre las marcas del fabricante (sin marca, el punto medio entre los dipolos más corto y más largo); fuera de la banda de los dipolos el centro de fase se queda en el más corto o en el más largo. Bocinas: la distancia se mide entre las aperturas y el centro de fase queda Δ detrás de cada una (por bandas, en el modelo): d_fase = d + Δ1 + Δ2. `drh_phase_centre` ajusta d_x por mínimos cuadrados con medidas a varias distancias (ec. 58).

## 2. Presupuesto de incertidumbre (`antennas/budget.py`)

Cada fila del presupuesto actúa en la **SIL de cada medida** (`sil`), en la **geometría K de cada par** (`k`) o **directamente en el factor** (`fa`). Su incertidumbre típica en dB es un **valor del laboratorio** (`valor`, con su distribución) o se **calcula** con la medida, las antenas y los medidores.

### 2.1 Combinación según el método

```
u_c²(F_a) = Σ_filas SIL w²·Σ_medidas u² + Σ_filas K w²·Σ_pares u² + Σ_filas F_a u²,     U = k·u_c (k = 2)
w = ½  en el TAM (CISPR ec. 34) y en dos antenas idénticas;  w = 1 en el SAM (ec. 52 y 53), el ECSM, la celda TEM y los cuadros
```

En el TAM, con las tres SIL y las tres K iguales, la ec. 34 da c_A = c_K = √3/2 = 0,866 (ec. 35 y 36). En el SAM la antena emisora no se mueve: en la geometría solo cuenta la colocación de la receptora (la STA y luego la AUC), cada una con su incertidumbre, y el campo cercano se cancela (las dos están en el mismo sitio); las diferencias de diseño, acoplamiento y emplazamiento entre la STA y la AUC son filas del factor.

### 2.2 Los medidores de distancia, altura y ángulo (`antennas/instruments.py`)

No están en el inventario: la plantilla de ensayo guarda, para cada medidor, sus componentes en su unidad (m o °), cada una con su tipo: `expandida` U/k, `normal` s, `rectangular` a/√3, `triangular` a/√6, `en_u` a/√2 y `resolucion` r/(2√3). u = √Σu_i². Por defecto (ejemplo): u_d = 3,6 mm, u_h = 2,9 mm, u_θ = 0,58°.

### 2.3 Derivación a dB

```
Distancia:      u = |∂K/∂d|·u_d,   ∂K/∂d = (20/ln 10)·[1/d − β·((βd)⁻³ − 2(βd)⁻⁵)/(1 − (βd)⁻² + (βd)⁻⁴)]
                (8,686/d dB/m en campo lejano: 3,47 dB/m a 2,5 m)
Altura:         δA = c_h·Δh²,  c_h = (10/ln 10)/d² + (180/(π·d))²·Σ p_i(vertical),  u(Δh) = √2·u_h (SAM: u_h)
Diagrama:       el campo cae como cos(45°·θ/θ_3), θ_3 = mitad del ancho de haz a −3 dB:  p = (20/ln 10)·½·(π/(4·θ_3))² dB/°²
Apuntamiento:   δA = Σ p_i·θ_i²  (azimut y elevación: plano H o E según la polarización)
Polarización:   δA = −20·lg cos ψ ≈ 1,32·10⁻³·ψ² dB (ψ en °),  u(ψ) = √2·u_θ;  0 con una antena circular
Segundo orden:  δ = Σ a_i·x_i², x_i ~ N(0, u_i²):  u = √((Σ a_i·u_i²)² + 2·Σ a_i²·u_i⁴)   (√3·a·u² con una variable)
Centro de fase: u = |∂K/∂d|·√Σ(δ_i/√3)²  ⊕  |20·lg(d_fase/d)|/√3 si no se corrige (SAM: la diferencia AUC – STA)
Campo cercano:  ΔK = −20·lg√(1 − (βd)⁻² + (βd)⁻⁴);  u = q·|ΔK|/√3 corregido (q = 20 %), |ΔK|/√3 sin corregir
Desadaptación:  M± = 20·lg[1 ± (Γ_S|S11| + Γ_L|S22| + Γ_S·Γ_L·|S11||S22| + Γ_S·Γ_L·|S21|²)],  u = max|M±|/√2
VNA:            u = U(|S21|)/k del fichero de incertidumbres de la unidad (al nivel de cada medida, con la temperatura)
Antena patrón:  u = U_STA(f)/k_STA de su certificado
ECSM:           C_a: max|20·lg(C_a/(C_a ± ε))|/√3;   h_e: 20·lg(1 + x)/√3
Celda TEM:      |20·lg(b/(b − δb))|/√3
Cuadros:        |∂20·lg(H/I)/∂L|·u_d;  diámetros: derivadas numéricas × ε/√3;  corriente: 20·lg(1 + u(S11)/|1 − S11|)
```

Los efectos cuadráticos (altura, apuntamiento, polarización) son siempre pérdidas: su esperanza no se corrige y su varianza es el término de segundo orden de la GUM (5.1.2); el presupuesto toma la media cuadrática del error, las dos juntas. Γ_S y Γ_L son la adaptación efectiva de fuente y de carga del VNA tras la calibración completa (por defecto, pérdidas de retorno de 35 dB); |S11| y |S22| son las reflexiones medidas de las antenas.

### 2.4 Presupuestos por defecto (`antennas/defaults.py`)

Cada método tiene sus filas por defecto, que el laboratorio ajusta en la plantilla de ensayo (los valores de las filas `valor` son magnitudes típicas, no las de un laboratorio):

- **Radiados** (TAM, SAM, idénticas): VNA, desadaptación, conectores, cables, distancia, altura, apuntamiento en azimut y en elevación, polarización, centro de fase (solo LPDA, híbridas y bocinas), campo cercano (no en el SAM), emplazamiento y soportes, acoplamiento, polarización cruzada y repetibilidad; el SAM añade el factor de la STA y las diferencias STA / AUC; dos idénticas, la diferencia entre las antenas; ARP958, la corrección D.1 de las LPDA.
- **ECSM**: VNA (V_D y V_L), desadaptación, C_a, h_e (4 %), ganancia del amplificador y repetibilidad.
- **Celda TEM**: VNA, desadaptación, septo b, impedancia de la celda, uniformidad del campo, rechazo del campo eléctrico, posición del cuadro y repetibilidad.
- **Cuadros**: VNA, corriente (S11), distancia L, diámetros, coaxialidad (cos θ), modelo del campo y repetibilidad.

Anchos de haz típicos cuando el modelo no los da: bicónicas, dipolos y monopolos 80° en E y omnidireccionales en H; LPDA 65° / 110°; híbridas como una bicónica por debajo de 200 MHz y como una LPDA por encima; DRH 60°·(f/1 GHz)^−0,45 (de 12° a 80°); bocinas de ganancia estándar 25°; espirales 70°; cuadros 90° (cos θ). Semiintervalo del centro de fase: LPDA de 50 mm a 200 MHz a 15 mm a 1 GHz (lineal en 1/f; CISPR 16-1-6 7.5.2.2, nota 1), bocinas 50 mm.

Ejemplo (TAM, tres LPDA a 2,5 m, valores por defecto): U = 0,48 dB a 200 MHz, 0,43 dB a 500 MHz y 0,42 dB a 1 GHz; domina el centro de fase a 200 MHz y, por encima, el emplazamiento y la repetibilidad.

## 3. Catálogo

- **Grupos por tipo de antena** (0.23.2): las antenas se agrupan por su tipo, no por fabricante. La categoría lleva `requiere_grupo: true`, `criterios_grupo: [tipo de antena]`, `campos_grupo: [tipo]` y `fabricante_en_grupo: false` (`Category.group_manufacturer`): el grupo da el tipo (campo `tipo` de nivel `grupo`) y no tiene fabricante (su diálogo no lo pide); el fabricante es de cada modelo. El formulario del modelo no pregunta el tipo: lo muestra en «Del grupo …» y con él decide qué datos enseña. Grupos de ejemplo `antenas_<tipo>` (`group_id_for`, nombres en `GROUP_NAMES` de `antennas/defaults.py`): `antenas_biconica`, `antenas_log_periodica`, `antenas_bocina`, `antenas_monopolo`, `antenas_cuadro` y `antenas_omnidireccional_svswr`; los EUT y las plantillas de ensayo de antenas son del grupo de su modelo.
- **Bibliotecas de 0.23 o 0.23.1**: al cargarlas, aviso `categoria.anterior` (`antenna_category_outdated`). `python tools/migrar_antenas.py <biblioteca>` (`migrate_antenna_groups` de `catalog/migration.py`) copia la categoría del ejemplo, crea un grupo `antenas_<tipo>` por cada tipo de sus modelos, pasa el tipo de cada modelo a su grupo, pone en el grupo de su modelo los EUT y las plantillas de ensayo de antenas y copia la plantilla del certificado de 0.23.2; antes, copia cada fichero que cambia en `copia_antes_de_0.23.2/`. Un modelo sin tipo reconocido o una plantilla cuyo EUT no tiene grupo se dicen en la salida (se eligen en el programa).
![El grupo de las antenas log-periódicas: agrupa por tipo de antena y no pide fabricante](capturas/v23/120_grupo_antenas.png)

- Categoría `antena`: tipos `biconica`, `log_periodica`, `hibrida`, `bocina`, `bocina_estandar`, `dipolo`, `espiral_logaritmica`, `monopolo`, `cuadro`, `omnidireccional_svswr`; `polarizacion_circular`; `punto_referencia`; los dipolos de una LPDA (`lpda_l_min_m`, `lpda_l_max_m`, `lpda_d_min_m`, `lpda_d_max_m`, `lpda_d_referencia_m`, el elemento de demarcación y el radomo); la varilla (`longitud_varilla_m`, `radio_varilla_m`, `altura_carcasa_m`); el cuadro (`diametro_cuadro_m`, `espiras`); y, por bandas (nivel `ambos`), `ancho_haz_e_deg`, `ancho_haz_h_deg`, `centro_fase_m` (bocinas) e `incertidumbre_centro_fase_m`.
- El formulario del modelo lleva la tabla **«Diagrama y centro de fase por bandas»** (`gui/coupler_spec.py`, perfil `ANTENNA`) y solo muestra los datos que usa su tipo (los dipolos de una LPDA, la varilla de un monopolo, el cuadro).
- El modelo lleva la **especificación del factor de antena** del fabricante (`especificacion_factor_antena`, un `.afcal` con su tolerancia en Unc; §6) en la tarjeta «Especificación del factor de antena (fabricante)»; cada **EUT** puede tener la suya, que manda (0.23.2, §6.1).
- Una **antena patrón** tiene en `factor_antena` (nivel equipo) el `.afcal` de su certificado (Unc = U, k = 2; §6), en la tarjeta «Factor de antena calibrado (certificado)» de su unidad. El ensayo guarda una copia (`patron/`), con la que se reevalúa.
- Ejemplos: modelos `antena_biconica`, `antena_log_periodica` (con sus dipolos), `antena_bocina` (DRH con su centro de fase por bandas), `antena_monopolo` (1 m, 3,6 mm), `antena_cuadro` (0,6 m) y `antena_cuadro_emisor` (0,145 m, ARP958 7.3), los cinco primeros con su especificación de ejemplo en `catalogo/factores_antena/<modelo>.afcal` (±1,5 dB; el monopolo y el cuadro ±1 dB); equipos BIC-01, BIC-02 (STA, con su certificado de ejemplo `BIC-02.afcal`, datos sintéticos), LPDA-01/02, HORN-01/02 y LOOP-TX-01; EUT LE9701.001 (LPDA), LE9702.001 (bicónica), LE9703.001 (bocina), LE9704.001 (monopolo) y LE9705.001 (cuadro).

## 4. Hardware setups y plantillas de ensayo

- Plantillas de setup: `antena_espacio_libre` (TAM, SAM, idénticas: roles `antena_tx`, `antena_aux`, recinto y soportes opcionales), `monopolo_ecsm`, `cuadro_celda_tem` y `cuadros_coaxiales` (`antena_tx` = cuadro emisor). Setups de ejemplo: `antena_lpda_far`, `antena_biconica_far`, `antena_bocina_far` (ZNB43) y `monopolo_ecsm_bf`, `cuadro_celda_tem_bf`, `cuadros_1m_bf` (E5061B).
- Algoritmo `vna_antena`; la plantilla de ensayo lleva `antena:` (`antennas/settings.py`, `AntennaSettings`): `norma`, `metodo`, `distancia_m` (vacía: la de la norma —ARP958 1 m; CISPR: bicónicas 10 m, LPDA 2,5 m, bocinas 3 m, SAM 5 m—), `altura_m`, `polarizacion`, `campo_cercano`, `centro_fase` (`corregir`, `incertidumbre`, `omitir`; un `no` sin comillas de YAML se lee como `omitir`), `correccion_lpda`, `circular_a_lineal`, `capacidad_pf`, `divisor`, `altura_carcasa_m`, `septo_m`, `formula_cuadros`, `distancia_cuadros_m`, `unidades_b`, `tolerancia_adicional_db` (0.23.1: se suma a la tolerancia de la especificación del modelo, §6), `medidores` y `presupuesto` (vacío: el del método).
- El editor de plantillas tiene la tarjeta **«Calibración de antena»** (`gui/antenna_settings.py`): norma y método, geometría y opciones, los tres medidores con la tabla de sus componentes y su u, el presupuesto fila a fila («Por defecto del método» lo rellena para el tipo del EUT) y la tolerancia adicional del factor.
- Una antena tiene **un solo puerto** (0.23.2): el editor de plantillas no muestra los puertos del EUT en PR1 y PR2 sino «Puerto de la antena: RF (un solo puerto)», que va en PR2, como receptora, en las medidas en que interviene la AUC (la plantilla no guarda `puertos_eut`); el resumen del ensayo dice en qué medidas. En lugar de «Especificaciones S del modelo», el editor muestra la **especificación del factor de antena** que se aplicará (la propia del EUT o la de su modelo, sus puntos, su rango y su tolerancia, o que no hay y la antena queda «CALIBRADA»).
![El editor de plantillas con una antena: su único puerto y la especificación del factor de antena que se aplicará](capturas/v23/122_plantilla_antena_puerto.png)

- Plantillas de ejemplo: `antena_lpda_tam_cispr`, `antena_biconica_sam_cispr`, `antena_bocina_tam_cispr`, `antena_bocina_identicas_arp958`, `antena_monopolo_ecsm`, `antena_cuadro_celda_tem` y `antena_cuadro_arp958`.

## 5. El ensayo (`procedures/antenna.py`)

1. **Validación** (`prepare_antenna`): el método es de la norma, el tipo del EUT es de los que calibra, el setup tiene las antenas del método, la gemela es del mismo modelo (aviso), la STA tiene su fichero y cubre las frecuencias, el ECSM tiene C_a y la varilla, la celda su septo, los cuadros sus diámetros; ARP958 a otra distancia que 1 m, aviso; la especificación del modelo se lee (error si no se puede) y cubre las frecuencias del ensayo (aviso si no).
2. **Calibración** de los planos (TOSM o UOSM) y **verificación** como en un cable.
3. **Medidas**: una petición por medida con las antenas de cada plano, la distancia, la altura y la polarización (`prompt_text`); el banco simulado da a cada antena su factor (el certificado de una STA, o un modelo de su tipo con una variación propia) y la SIL con el campo cercano y los centros de fase reales (`simulated_network`).
4. **Incertidumbre** del VNA de cada medida (el algoritmo del laboratorio, como siempre).
5. **Evaluación** (`evaluate_antenna`): el factor del método, la ganancia, el VSWR de la AUC y el presupuesto; con la especificación de la AUC (la propia del EUT o la de su modelo), pasa / falla de su factor (§6: `PASA` o `FALLA`, la entrada `factor_antena` de `evaluacion`). Sin especificación el veredicto es `SIN_ESPECIFICACIONES` y el certificado dice «CALIBRADA».
6. **Exportación**: un .s2p por medida (`…_par_2-1.s2p`, `…_sta.s2p`, `…_directa.s2p`…), `…_factor_antena.afcal` (el factor de la AUC con U, k = 2; §6), `…_factor_antena.csv` (el factor de cada antena, U, ganancia y VSWR) y `…_presupuesto.csv` (u_i de cada fila en cada frecuencia, u_c y U). El registro guarda `antena`: los ajustes y el presupuesto usados, las antenas, la copia del certificado de la STA, la de la especificación (`especificaciones/`) y los resultados.

- Al cargar las **condiciones ambientales** se recalcula la incertidumbre del VNA y, con ella, el factor, el presupuesto y el `.afcal` (`refresh_antenna_results`); `antenna_results_from_record` los reconstruye desde los ficheros del ensayo (con la copia de la especificación, no con la del catálogo, que puede haber cambiado).
- **Importación**: un .s2p por medida, asignados por su nombre (`…_2-1`, `…_sta`, `…_auc`, `…_directa`…).
- **Ventana del ensayo**: la gráfica del factor de cada antena con la banda de U de la AUC (y, discontinuos, el factor declarado y los límites), la ganancia y, debajo, los parámetros S de cada medida; la pestaña «Tabla», el factor a las frecuencias del certificado (con el declarado y los límites) y el presupuesto a tres frecuencias.
![El ensayo de una LPDA por el TAM: el factor de las tres antenas con la U de la AUC, el factor declarado y los límites de la especificación, y la ganancia](capturas/v23/115_antena_graficas.png)

![La pestaña «Tabla»: el factor a las frecuencias del certificado con el declarado y los límites, y el presupuesto a tres frecuencias](capturas/v23/116_antena_tablas.png)

- **Certificado** (`procedures/antenna_report.py`, `informes/certificado_antena.docx`, creado con `tools/plantilla_certificado_antena.py` desde el del atenuador): requisitos, «Método de calibración» (texto del método, norma, geometría, antenas del laboratorio, antena ficticia o celda, medidores con su u), «Criterios de aceptación» (§6), condiciones, comentarios, figuras del factor (con los límites), la ganancia y el VSWR, la tabla del factor y el resultado final. **Sin el presupuesto de incertidumbre** (0.23.2): queda en el registro primario (`antena.resultados.presupuesto`, `…_presupuesto.csv`) y en la pestaña «Tabla» del programa; un comentario dice que la U sale del presupuesto del método con los medidores llevados a dB.

## 6. Ficheros `.afcal` y especificación del factor de antena (0.23.1 y 0.23.2)

**Formato** (`antennas/data.py`): un CSV separado por tabuladores con tres columnas y su cabecera:

```
Freq(Hz)	AF(dB)	Unc(dB)
30000000	13.100	1.500
40000000	10.900	1.500
```

- **Freq(Hz)**: la frecuencia en Hz (entera si lo es); **AF(dB)**: el factor de antena en dB(1/m) (un cuadro, en dB(S/m)); **Unc(dB)**: según el fichero, la tolerancia ± que declara el fabricante (especificación de un modelo) o la incertidumbre expandida U con k = 2 (certificado de una antena patrón, resultado de un ensayo).
- Entre puntos, el factor y Unc se interpolan linealmente en frecuencia; fuera del fichero no hay valor (un fichero de un punto, solo en su frecuencia).
- `write_afcal` escribe siempre las tres columnas con punto decimal. `read_antenna_factor` es tolerante (tabuladores, «;» o «,»; coma decimal; cabecera en Hz, kHz, MHz o GHz; una cuarta columna con k; líneas «#» de comentario) y da error con un fichero sin filas, una fila no numérica o una frecuencia repetida. Los CSV de 0.23 (`frecuencia_hz;factor_db_m;U_db;k`) se siguen leyendo.

**Dónde está cada uno**:

| Fichero | Campo | Unc | Formulario |
|---|---|---|---|
| `catalogo/factores_antena/<modelo>.afcal` | `especificacion_factor_antena` del modelo | tolerancia ± del fabricante | «Especificación del factor de antena (fabricante)» del modelo |
| `servicios/<LE>/especificacion_factor_antena.afcal` | `especificacion_factor_antena` del EUT (0.23.2) | tolerancia ± de sus criterios propios | «Especificación del factor de antena (criterios de aceptación)» del EUT |
| `catalogo/factores_antena/<equipo>.afcal` | `factor_antena` de la unidad | U (k = 2) de su certificado | «Factor de antena calibrado (certificado)» de la unidad |
| `<ensayo>/<stem>_factor_antena.afcal` | resultado del ensayo | U (k = 2) = 2·u_c | — |

![La especificación del factor de antena del modelo de una LPDA: la tabla Frecuencia | AF | Tolerancia ±, sus botones y la gráfica AF ± tolerancia](capturas/v23/118_modelo_especificacion_factor.png)

![El factor de antena calibrado de la antena patrón BIC-02 en su unidad: la tabla con U (k = 2) y su gráfica](capturas/v23/119_sta_factor_calibrado.png)

**Formulario** (`gui/antenna_factor.py`, `AntennaFactorEditor`): una tabla Frecuencia | AF | Unc (la frecuencia como «30 MHz» o en Hz, con `FrequencyDelegate`), «Añadir fila», «Quitar filas», «Tolerancia común…» (la misma tolerancia en todas las filas), «Importar .afcal…», «Exportar .afcal…», pegar filas de una hoja de cálculo (Ctrl+V, con o sin cabecera), el «Origen» de la especificación (`referencia_especificacion_factor`: lo escribe el certificado), el estado (puntos, rango, extremos o el error de la fila) y la gráfica AF ± Unc. Al guardar, el diálogo escribe la tabla en `catalogo/factores_antena/<modelo o equipo>.afcal` y pone su ruta en el campo, que no se muestra como texto; sin filas, el campo se quita. El factor de un cuadro se muestra en dB(S/m).

### 6.1 La especificación propia de un EUT (0.23.2)

A veces el criterio de aceptación es la **calibración inicial** de la antena, no la hoja del fabricante. Cada EUT puede tener su propia especificación del factor de antena (`especificacion_factor_antena` es de nivel `ambos`), que **manda sobre la del modelo**:

- El diálogo del EUT (Servicios) tiene la tarjeta **«Especificación del factor de antena (criterios de aceptación)»**: dice qué especificación se usa sin una propia (la del modelo, o ninguna), la tabla y el «Origen», y el botón **«Desde una calibración del EUT…»**: elige uno de sus ensayos de antena con su `.afcal` (`antenna_calibrations`; por defecto el más antiguo, la calibración inicial) y una tolerancia común: el factor medido pasa a ser el de referencia (`spec_from_calibration`) y el origen, «Calibración del dd/mm/aaaa (LE…_AAAA_MM)» (`calibration_reference`). Después se puede cambiar fila a fila.
- Al guardar, la tabla va a `servicios/<LE>/especificacion_factor_antena.afcal` (`eut_spec_reference`) y su ruta y su origen al `eut.yaml`; vaciarla quita el campo y vuelve a usarse la del modelo.
- `resolve_spec` sabe de dónde viene cada una (`origin`: `eut`, `equipo`, `modelo` o `grupo`; `owner`, `reference`): con la propia, el certificado dice «Respecto al factor de antena de referencia del EUT «LE…» y su tolerancia:», «Factor de antena de referencia del EUT «LE…» (Calibración del …) de … a …» y «Tolerancia: ± … dB», la columna de la tabla es «Factor de referencia» y la leyenda de la figura «Reference AF». El registro guarda `origen`, `propietario` y `referencia` con la copia (`spec_from_record`).
- Al recalcular con las condiciones ambientales solo se reescribe el `.afcal` del resultado (`result_afcal_name`: en la carpeta del ensayo), no la copia de la especificación (`especificaciones/especificacion_factor_antena.afcal` también acaba en `_factor_antena.afcal`).

![La especificación propia del EUT LE9701.001: el factor de su calibración inicial con ± 1 dB](capturas/v23/121_eut_especificacion_propia.png)

### 6.2 El criterio

**Criterio** (`procedures/antenna_spec.py`): con la especificación de la AUC (la suya o la de su modelo) y la tolerancia adicional t_A de la plantilla de ensayo, en cada frecuencia del ensayo dentro del fichero

```
AF_esp(f) − T(f) − t_A  ≤  AF(f)  ≤  AF_esp(f) + T(f) + t_A
```

- Fuera de las frecuencias declaradas no se evalúa (`fuera_de_rango`). Una entrada `factor_antena` en `evaluacion` (`evaluate_points` de los acopladores, ventana) y el veredicto de `coupler_verdict`: `PASA` o `FALLA`.
- Como en los demás certificados, el veredicto usa el valor de cada punto, no valor ± U; si algún punto pasa con su valor pero no con valor ± U, el certificado lo comenta («No se tiene en cuenta la incertidumbre…»).
- La especificación de un cuadro está en dB(S/m); con una plantilla en dB(pT/µV) se convierte (+1,98 dB).
- El ensayo guarda la especificación usada (`especificaciones/<modelo>.afcal`; `antena.especificacion`: fichero, modelo, unidad, tolerancia adicional, puntos, rango y tolerancias) y reevalúa con esa copia.

**Certificado**: «Criterios de aceptación» tras «Método de calibración» (de dónde sale —el fabricante y su modelo o el EUT y su origen—, los puntos y el rango, la tolerancia, la adicional y los límites); la tabla del factor añade «Factor declarado» o «Factor de referencia» (`{{ columna_especificacion }}`) y «Límites» (`{%p if especificacion %}`; sin especificación, la tabla de 0.23); la figura del factor, el factor declarado (gris, discontinuo) y los límites («Limit»); un comentario por la tolerancia adicional y el de la incertidumbre; «Resultado final: PASA / FALLA» (sin especificación, «CALIBRADA»).

## 7. Comprobaciones (`tests/test_antennas.py`, `tests/test_antenna_calibration.py`, `tests/test_antenna_factor_files.py`, `tests/test_antenna_groups_eut.py`)

- Constantes: 20·lg 39,8 y 29,77; 9,73 = √(4π·η0/Z0).
- ARP958 D.2: el factor de 1 m sin el campo cercano queda bajo 7,2 dB a 20 MHz y 3,4 dB a 30 MHz.
- ARP958 ec. 6 y 7 frente a ½·(A − K): 0,0005 dB (el redondeo de 9,73); C1 frente al TAM general: 0,012 dB (el de 16,9 y 24,46).
- ARP958 7.3: H = 2,13·10⁻⁴ A/m y AF = 48,5 dB(S/m) a 100 Hz; 6.1: 139,4 dBpT del RS01 a 12 cm; tablas 1 y 2 de los cuadros RE101 y de 4 cm (±0,1 dB del redondeo).
- CISPR 16-1-6: monopolo de 1 m (h_e = 0,5 m, L_h = −6 dB(m), C_a = 12 pF), carcasa de 0,1 m (0,8 dB), G.7 (2,0 dB) y G.10 (0,34 dB); ec. 55 a 57 de la LPDA; ec. 58 (recupera d_x); 0,01 m a 2,5 m y 3 m; 1° en una DRH de θ_3 = 10° (0,05 dB); 2° de polarización por antena (0,02 dB); pesos √3/2 del TAM y 1 del SAM; la media cuadrática frente a Monte Carlo.
- En el banco simulado cada método recupera el factor de sus antenas (TAM y SAM con 0,1 dB, la ondulación del emplazamiento simulado), la importación da lo mismo y el recálculo con las condiciones ambientales actualiza U.
- `.afcal`: escritura y lectura idénticas, lectura tolerante y errores; límites, puntos fuera del fichero, PASA / FALLA con y sin la tolerancia adicional, el comentario de la incertidumbre y la conversión de un cuadro a dB(pT/µV); el ensayo guarda su copia y la usa aunque cambie la del catálogo; el certificado con y sin especificación; los formularios del modelo y de la unidad escriben su `.afcal`.

- 0.23.2: los modelos, los EUT y las plantillas de antenas en el grupo de su tipo; el diálogo del grupo sin fabricante y el del modelo sin el tipo; la especificación propia del EUT desde su calibración inicial (que manda, se puede quitar y no se reescribe al recalcular) y el certificado con ella; el editor de plantillas con un puerto y la especificación del factor; el certificado sin el presupuesto; la migración de una biblioteca de 0.23.1.

## 8. Pendiente

- La plantilla de certificado del laboratorio para antenas: la de `informes/certificado_antena.docx` sale de la del atenuador (con el bloque de criterios y la tabla del factor de 0.23.1).
- Cerrar el servicio de una antena del laboratorio podría escribir su certificado en `factor_antena` del gemelo del inventario.
- Los valores de las filas del presupuesto son de ejemplo: el laboratorio debe poner los suyos (emplazamiento validado, repetibilidad de tipo A, acoplamiento, adaptación efectiva de su VNA, medidores).
