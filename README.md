# CAL-ELEKTRA

Software para un **laboratorio de calibración de equipos de MC (CEM/EMC)**. Toma la arquitectura de R&S ELEKTRA —plantillas, *hardware setups* por rango de frecuencia, motor de secuencia, contenedor de resultados, gráficas e informes— y la adapta a la calibración de los equipos con los que se hacen los ensayos, no a los ensayos.

Ejemplos de lo que cubre:

- Cables y paths con VNA.
- Impedancia de LISN.
- Verificación de cámara semianecoica según CISPR 16-1-4: NSA con el método clásico y S_VSWR con el método de 6 posiciones.
- Calibración de antenas en espacio libre según CISPR 16-1-6 y SAE ARP958 (tres antenas, antena patrón, dos antenas idénticas, ECSM de monopolos, cuadros en celda TEM y a 1 m).

## Estado

**Versión 0.24.0** — funcional con el VNA simulado:

- **Equipos definidos por categorías con campos tipados** (rango, puertos, conectores, potencia, IFBW, métodos de calibración, kit, longitud…). Los modelos dan los valores comunes y cada equipo los suyos; altas y ediciones con formularios generados a partir de esos campos. Los **modelos de EUT** llevan sus **especificaciones S** (ficheros S2P) para el **pasa / falla**; los cables también se pueden especificar **por fórmula** (atenuación K1·√f + K2·f y VSWR de los conectores, también por bandas de frecuencia, con las tolerancias de la plantilla de ensayo) y llevan los **datos de su hoja**: impedancia, retardo nominal, que se compara con el medido, radio de curvatura, que se recuerda al operador, y otros.
- **Hardware setups con una estructura común**: el VNA a la izquierda, una línea que se divide en sus puertos (P1, P2…) y, de cada puerto, un **camino** (cables de medida, adaptadores, paths, preamplificadores…, en orden) que lleva el plano de referencia hasta el puerto del DUT. El conector del final de cada camino dice **qué conectores de DUT se pueden calibrar** con el setup. Se dibujan como en ELEKTRA, con un **icono para cada familia de equipos**, y un acoplador direccional se ve con sus cuatro puertos conectados a los planos y a las cargas del kit (también en cada par al calibrarlo). Ver [`docs/12_iconos_y_conexiones_de_los_hardware_setups.md`](docs/12_iconos_y_conexiones_de_los_hardware_setups.md). Cada setup tiene sus **frecuencias de medida** (lineal por nº de puntos o por paso, logarítmico o lista CSV), alarma de rango, **requisitos sobre los campos**, comprobación de **conectores** de cada unión y **diseño automático de la calibración** del VNA (TOSM si los planos se unen; si no, UOSM; OSM en 1 puerto; normalización de transmisión). Ver [`docs/09_caminos_y_nuevas_plantillas.md`](docs/09_caminos_y_nuevas_plantillas.md).
- **Grupos del catálogo, EUT y servicios** (**Servicios**): el catálogo agrupa los modelos por lo que afecta al hardware setup y a los criterios de aceptación: **cables por familia** (p. ej. SUCOFLEX 118), **LISN por norma** y **acopladores por rango de frecuencia, conector, familia o norma** (un acoplador puede no estar en ningún grupo), **atenuadores solo por conector** (el grupo da también el rango de frecuencia, que cada modelo solo puede reducir), **sondas de corriente por JIG de referencia y conector** y **JIG por norma, conector o rango de frecuencia**. Los **equipos bajo calibración (EUT)** no entran en el inventario: se identifican por su **referencia LE**, que escribe el operador, y por los datos de la portada del informe (denominación, fabricante, modelo y nº de serie), y pueden tener valores nominales y tolerancias propias. Cada calibración es un **servicio**, identificado por la **referencia del documento** (LE…_AAAA_MM), con el historial en `servicios/<LE>/<AAAA_MM>/` (ensayos y certificado). Una segunda calibración en el mismo mes emite una **segunda versión del informe**. Todo ensayo se puede **repetir con la misma configuración**: la plantilla y el setup guardados, con un aviso si hay versiones nuevas. Al cerrar el servicio de un equipo propio se actualiza su calibración en el inventario. Ver [`docs/18_grupos_eut_y_servicios.md`](docs/18_grupos_eut_y_servicios.md).
- **Cable coaxial, una sola categoría** para los cables de medida de los setups y los que se calibran, con cada dato en su sitio: el **grupo** (la familia) en un asistente de cuatro pasos —identificación, hoja de datos (retardo nominal y velocidad de propagación enlazados: se escribe uno y el otro se calcula), **especificación de atenuación por fórmula o por tabla de bandas** en dB por unidad de longitud, con su gráfica, y resumen—; el **modelo** solo pide sus conectores y su VSWR (lo del grupo se muestra heredado); el **cable concreto**, su longitud, con sus valores nominales al momento. Los criterios de la plantilla (y los propios del EUT) dan la tolerancia de la **pérdida de inserción en dB o dB/m** y la del **retardo de grupo en ns o ns/m**, que entra en el veredicto. `tools/migrar_cable_coaxial.py` lleva a ella una biblioteca anterior. Ver [`docs/19_cable_coaxial.md`](docs/19_cable_coaxial.md).
- **Plantillas de ensayo** (las *test templates* de ELEKTRA): van asociadas a un **grupo**, definen los **criterios de aceptación** (tolerancias de los cables, tolerancias adicionales de los acopladores y los atenuadores, en la columna izquierda del editor) y pueden reducir las frecuencias del setup a un **rango de ensayo**. Son compatibles con los hardware setups que encajan en los conectores y el rango del grupo; el setup del ensayo se elige al lanzarlo entre los compatibles con el EUT, y la plantilla solo propone uno preferido, que se ve como diagrama. Llevan también potencia, **IFBW y promedios** (los de todas las trazas), **suavizado de la visualización** (desactivable; por línea de transmisión, con una columna para las reflexiones, RL, y otra para las transmisiones, TL), calibración, verificación y exportación, con comprobación continua. Un doble clic en el diagrama abre el hardware setup.
- **Ensayos**: registros de las plantillas lanzadas en un **servicio** o en una **carpeta** elegida por el usuario (explorador con carpetas externas). Cada ensayo guarda la plantilla tal como se lanzó, el setup y sus frecuencias, el EUT, las copias de las especificaciones, los resultados (.s2p/.s1p y CSV, sin suavizar), el **veredicto** con márgenes por parámetro y la trazabilidad (equipos, certificados, datos S, kit, calibración).
- **Doce plantillas de hardware setup**. Diez tienen ensayo con el VNA:
  - Camino RF de 2 puertos, **reflexión y transmisión** (S → .s2p): cables y atenuadores;
  - Camino RF de 2 puertos, **transmisión** (S21 → .csv, con normalización);
  - **medida de impedancia** en 1 puerto (S11 → .s1p; también la impedancia de cada línea de una LISN, 0.24);
  - **LISN con dos caminos** (0.24): PR1 en el terminal EUT (en las clavijas del adaptador de la toma) y PR2 en el puerto receptor; impedancia, factor de división de tensión y aislamiento de cada línea;
  - **acoplador direccional** de 4 puertos (un .s2p por par de puertos, con los otros dos en las cargas del kit de calibración, con transiciones si hacen falta: línea principal, acoplamiento Fwd y Rev y aislamiento; puertos In, Out, Coupl. Fwd y Coupl. Rev; pasa / falla frente a la especificación del fabricante; gráficas del RL o VSWR de cada puerto, del TL de cada medida y de la directividad con sus límites);
  - **sonda de corriente en su JIG** (planos calibrados sin el JIG, el JIG solo frente a sus límites, thru con el JIG y la sonda alrededor de su conductor; pérdida de inserción y factor V/I → .s2p y CSV);
  - **antenas en espacio libre**, **monopolos por el ECSM**, **cuadros en celda TEM** y **dos cuadros coaxiales** (0.23: un .s2p por medida, factor de antena → .afcal y CSV y su presupuesto de incertidumbre → CSV; 0.23.1: pasa / falla frente a la especificación del fabricante).

  Las otras dos son **SAC — NSA** y **SAC — S_VSWR**: caminos que terminan en las antenas, todavía sin algoritmo de ensayo (la verificación de la cámara; la calibración de las antenas sí lo tiene, 0.23).
- **Calibración de antenas** (0.23), solo en espacio libre, según **CISPR 16-1-6** y **SAE ARP958**:
  - métodos: **tres antenas (TAM)**, **antena patrón (SAM)**, **dos antenas idénticas** (factor de 1 m), **ECSM** de monopolos, **cuadros en celda TEM** y **dos cuadros coaxiales** (ARP958 a 1 m o RS101 / RE101), con todos los tipos de antena: bicónicas, LPDA, híbridas, bocinas, dipolos, espirales, monopolos y cuadros;
  - los planos se calibran como siempre y cada medida es un .s2p; la SIL de cada par da el factor con la constante K de su distancia, con el **campo cercano** y los **centros de fase** de las LPDA y las bocinas corregidos (u opcionalmente llevados a la incertidumbre);
  - **presupuesto de incertidumbre por tipo de antena y método**, con las incertidumbres de los **medidores de distancia, altura y ángulo** (no del inventario: sus componentes en la plantilla de ensayo) llevadas a dB por la geometría y el diagrama de las antenas, y la del VNA de cada medida;
  - **ficheros `.afcal`** del factor de antena (0.23.1): un CSV separado por tabuladores con `Freq(Hz)`, `AF(dB)` y `Unc(dB)`, para la **especificación del fabricante** del modelo (Unc = tolerancia ±), el **certificado** de una antena patrón y el **resultado** de cada calibración (Unc = U, k = 2); los formularios del modelo y de la unidad los editan en una tabla (pegar filas de una hoja de cálculo, importar y exportar, gráfica);
  - **pasa / falla** del factor de la antena frente a su especificación (factor ± su tolerancia ± la tolerancia adicional de la plantilla de ensayo): la del fabricante en el modelo o una **propia de cada EUT**, p. ej. su **calibración inicial** con una tolerancia (0.23.2); sin especificación, la antena queda «CALIBRADA»;
  - antenas **agrupadas por tipo de antena** (el grupo no tiene fabricante: lo tiene cada modelo) y con **un solo puerto** en los formularios (0.23.2); `tools/migrar_antenas.py` pasa una biblioteca de 0.23 o 0.23.1;
  - gráficas del factor ± U con los límites y de la ganancia, tablas del factor (con el declarado y los límites) y del presupuesto, importación, condiciones ambientales y **certificado** (`informes/certificado_antena.docx`: método de calibración, criterios de aceptación y resultado; el presupuesto de incertidumbre queda en el registro del ensayo);
  - ejemplos: LPDA por TAM a 2,5 m, bicónica por SAM con su antena patrón, bocinas por TAM a 3 m y con su gemela a 1 m, monopolo de 1 m por ECSM y cuadro activo en celda TEM y a 1 m. Ver [`docs/24_calibracion_de_antenas.md`](docs/24_calibracion_de_antenas.md).
- **LISN** (0.24), según **CISPR 16-1-2**, **MIL-STD-461G** y **ECSS-E-ST-20-07C**, cada **línea por separado con respecto a tierra**:
  - LISN **agrupadas por norma**, con las **redes** de cada una (V-AMN de 50 µH + 5 Ω, 50 µH, 5 µH + 1 Ω y 150 Ω; las de 50 µH y 5 µH de MIL-STD-461G con su condensador de acoplo; la de ECSS con sus x µH e y Ω) y sus tolerancias; las **tomas del EUT** (Schuko, CEE monofásica y trifásica, raqueta, bornes) son familias de conector, y el adaptador de medida debe encajar en la de la LISN;
  - **gráficas** de la **impedancia** de cada línea en **módulo** y **fase** con su incertidumbre, la nominal y los límites (con el borne de red abierto y en cortocircuito), del **factor de división de tensión** entre el terminal EUT y el puerto receptor, con su **medida de compensación** (la T de CISPR 16-1-2 A.8) o calculado de la impedancia, y del **aislamiento** con su referencia V1 y el requisito FD + A;
  - la **especificación** se puede **importar como CSV con la curva de impedancia** (`Freq(Hz)`, `Z(ohm)`, `Fase(deg)` y, opcionales, las tolerancias), del modelo o **propia de cada EUT** (p. ej. su calibración inicial); sin ella, la red de la norma;
  - plantillas de ensayo de CISPR (Schuko, trifásica CEE, 5 µH con raqueta), MIL-STD-461G y ECSS; tablas, importación, condiciones ambientales, corrección de ELEKTRA del factor de división y **certificado**; `tools/migrar_lisn.py` pasa una biblioteca anterior. Ver [`docs/25_lisn.md`](docs/25_lisn.md).
- **Importación de ficheros de medida** para su postprocesado (**Ensayo → Importar medidas…**): con el hardware setup y la plantilla de ensayo ya definidos, las medidas del **cable**, del **acoplador direccional** (un .s2p por par de puertos, asignados por su nombre), de la **LISN** (un fichero por medida de cada línea, también por su nombre) o de la **sonda de corriente** (la sonda en su JIG y, opcional, el JIG sin sonda) pueden venir de ficheros Touchstone en vez del VNA. El ensayo se registra y se postprocesa como una medida (incertidumbre, pasa / falla, tablas, condiciones ambientales y certificado), con la hora de la medida de los ficheros o la del operador, la calibración y los ajustes del barrido declarados por la plantilla y los ficheros guardados con su SHA-256. Ver [`docs/17_importacion_de_medidas.md`](docs/17_importacion_de_medidas.md).
- **Gráficas de los ensayos** en **VSWR con la magnitud (dB) de las transmisiones** en un segundo eje, en magnitud (dB), en fase o en **retardo de grupo (ns)**, con el VSWR y el retardo suavizados al 1 % como el laboratorio; la medida de impedancia, en **Ω, dBΩ o fase de Z**. Las especificaciones (o los valores nominales del acoplador) se dibujan sobre las trazas, y el ensayo se puede **detener** también mientras espera al operador.
- **VNA simulado** realista (errores sistemáticos, calibración OSM/TOSM/UOSM, CAL/CAI) y **adaptador del R&S ZNB43** sobre los comandos del driver RsZnx, con barrido segmentado para las listas (pendiente de probar con el equipo).
- **Incertidumbre de cada traza** (magnitud en dB y fase en °, k = 2) con el **fichero de incertidumbres de cada unidad de VNA** (ZNB43 nº 101683 y E5061B nº MY49408336) y el algoritmo de cálculo del laboratorio, con resultados idénticos a los del script original. En la medida de impedancia, también la de **|Z| y ∠Z**, derivada de la de S11. Las gráficas la muestran como una **zona sombreada** alrededor de cada traza, y el ensayo la guarda en su registro y en un CSV. Ver [`docs/07_incertidumbres.md`](docs/07_incertidumbres.md) y, con todos los algoritmos y fórmulas, [`docs/10_algoritmos_de_incertidumbre.md`](docs/10_algoritmos_de_incertidumbre.md).
- **Condiciones ambientales de la sonda TPH**: al terminar un ensayo la incertidumbre queda **pendiente** (calculada sin la componente de temperatura) hasta que se carga el **.xlsx exportado de la sonda**; entonces se recalcula con la temperatura del ensayo. **«Guardar ensayo…»** reúne en un .zip el hardware setup y la plantilla tal como se lanzaron, las horas de inicio y fin, las condiciones ambientales, las medidas en Touchstone sin suavizado, los CSV, la incertidumbre y un resumen. Ver [`docs/08_condiciones_ambientales_y_paquete.md`](docs/08_condiciones_ambientales_y_paquete.md).
- **Acopladores direccionales y su certificado en Word**:
  - **Especificación del fabricante** en el modelo, **por bandas de frecuencia**, en una tabla con una fila por banda: cada valor vale hasta la frecuencia máxima de su banda. El acoplamiento se da con su **nominal y su tolerancia** o con sus **valores mínimo y máximo**; el VSWR, el de la **línea principal** y el de las **líneas acopladas**.
  - El modelo de un acoplador no lleva especificaciones S, estado ni variante, y puede no estar en ningún grupo.
  - Cada equipo (unidad del inventario o EUT) puede tener sus **tolerancias propias**: el certificado lo dice en un comentario.
  - La plantilla de ensayo solo añade **tolerancias adicionales** sobre los valores extremos: pérdida de inserción, acoplamiento y directividad en dB, VSWR en %.
  - Se miden los cuatro pares del laboratorio, con los puertos libres en las **cargas del kit** (con transiciones si un puerto no es de su conector).
  - La **directividad**, que no se mide, es el aislamiento menos el acoplamiento Rev, con su gráfica.
  - Las especificaciones de cualquier modelo, equipo o EUT se **exportan a .yaml**; las de un acoplador, en el formato de los ficheros de especificaciones del laboratorio, que el modelo también **importa**.
  El **certificado** sale de la plantilla del laboratorio, también con veredicto FALLA o sin condiciones ambientales. Lleva:
  - los criterios del fabricante como los escribe el laboratorio;
  - las figuras numeradas en su formato: VSWR de cada puerto, pérdida de inserción, acoplamiento Fwd y Rev, aislamiento, directividad y desfase de grupo;
  - las **tablas 4 y 5** (línea principal; líneas secundarias con la directividad) con su incertidumbre, que también se ven en la pestaña «Tabla» del ensayo;
  - los comentarios de las tolerancias distintas de las del fabricante, de la calibración limitada, de la incertidumbre no tenida en cuenta y de la directividad mínima.
  El ejemplo es un Mini-Circuits ZGBDC35-93HP+. `tools/migrar_acopladores.py` lleva a esta versión una biblioteca anterior. Ver [`docs/20_acopladores_y_limitaciones.md`](docs/20_acopladores_y_limitaciones.md).
- **Atenuadores** (0.19, 0.20): una categoría propia, agrupada solo por conector (el grupo da el rango de frecuencia; un modelo solo puede reducirlo), con los datos de la hoja del fabricante en el alta del modelo (rango, potencia, temperatura de funcionamiento y de las especificaciones, coeficiente de temperatura) y sin variante ni estado. Su **especificación** va en una tarjeta como la de los acopladores: la **atenuación nominal y su frecuencia** y, por bandas, sus **tolerancias (−, +)**, la **planitud** (una tolerancia adicional que se suma a la de la atenuación en su banda) y el **VSWR** de los dos puertos. Cada equipo puede tener sus tolerancias propias y la plantilla de ensayo añade tolerancias sobre los valores extremos (atenuación en dB, VSWR en %). Se mide con el **hardware setup de un cable**; el **coeficiente de temperatura** entra en la incertidumbre de la atenuación con las condiciones ambientales del ensayo, y el **retardo de grupo**, que los fabricantes no especifican, es una **caracterización opcional** de la plantilla. Su **certificado** (`informes/certificado_atenuador.docx`) es el de un cable con los criterios por bandas y los comentarios de los acopladores, con las tablas en vertical. Los diagramas de los setups tienen el **icono del atenuador**. Ejemplos: Mini-Circuits VAT-20A+ y BW-S20W2+. Ver [`docs/21_atenuadores.md`](docs/21_atenuadores.md).
- **Especificaciones exportadas en el formato de los ficheros del laboratorio** (0.20, todos los equipos): rango en MHz, cada valor por bandas como `{f_mhz: [inicio, fin], min/max}` y los demás datos tal cual, con el origen de cada uno; los modelos de acoplador y de atenuador las importan.
- **Sondas de corriente y JIG de calibración** (0.21, 0.22): dos tipos de equipo nuevos con sus iconos.
  - La **sonda de corriente** (Pearson, Bergoz FCT…) se agrupa por su **JIG de referencia y su conector**, que son lo que fija el hardware setup.
    - El modelo tiene un formulario como el de los acopladores, sin variante ni estado.
    - Su **relación V/I** es un valor fijo o una **fórmula de la frecuencia escrita en LaTeX** (0.22), con su carga y su tolerancia.
    - Su hoja de datos: corriente de pico máxima, diámetro exterior (aviso si no cabe en el JIG del setup) y temperatura de funcionamiento.
  - El **JIG** es un equipo más:
    - su ficha de alta tiene el VSWR máximo y, opcional, la pérdida de inserción máxima, por bandas, en una tabla como la de los acopladores;
    - su calibración da el VSWR Fwd y Rev y el thru, con el setup de un cable;
    - tiene su **certificado**.
  - **Ensayo**:
    1. los planos se calibran **sin el JIG**;
    2. se coloca el JIG sin sonda: su VSWR se compara con su máximo y su thru se guarda, sin límite;
    3. el thru con el JIG da la **reciprocidad y la repetibilidad**;
    4. se coloca la sonda dentro del JIG y se mide.
  - **Resultados**:
    - la pérdida de inserción y el **factor V/I en lineal y en dB**, con su incertidumbre (asimétrica en lineal) y sus límites (la curva nominal de la hoja ± la tolerancia);
    - el CSV de ELEKTRA;
    - el **certificado** de la sonda: sus criterios con la relación V/I y la pérdida de inserción como **ecuaciones de Word**, y sus tablas en Arial 9, en horizontal.
  - El **diagrama del setup** dibuja el JIG **vertical**, con su conductor y **la sonda dentro**, abrazándolo. La salida de la sonda va hacia la izquierda, a PR2, y la del JIG baja a la carga del kit.
  - Ejemplos: Pearson 110 y 101, Bergoz FCT-055-0.5 y el JIG ATN NN-FF 1 GHz. Ver [`docs/22_sondas_de_corriente_y_jig.md`](docs/22_sondas_de_corriente_y_jig.md).
- **Ecuaciones en LaTeX** (0.22): un compilador propio, sin TeX, para escribir cualquier fórmula del laboratorio como en Word o en un artículo.
  - Con la fórmula compilada, el programa la evalúa (la curva nominal de una sonda en cada frecuencia medida), la escribe en los certificados como una ecuación de Word y la enseña en los formularios.
  - El campo de los formularios tiene una paleta con los comandos más usados y una vista previa de lo que el programa ha entendido. Los errores dicen dónde están.
  - Ver [`docs/23_ecuaciones_latex.md`](docs/23_ecuaciones_latex.md).
- **Limitaciones de uso** en los certificados de cables, atenuadores, acopladores, sondas de corriente y JIG: un **puerto** que no se debe usar, un **parámetro** no garantizado (con toda su traza o en un rango) o un **rango de frecuencias** de uso.
  - El diálogo «Limitaciones…» propone las que cubren los fallos de un ensayo.
  - Lo que dejan fuera no se evalúa, y el veredicto pasa a **PASA CON LIMITACIONES**; el certificado lo dice en el comentario del laboratorio («Debido a una no conformidad… su uso queda restringido a: …»).
  - Al cerrar el servicio pasan al equipo del inventario. Allí los setups recortan su rango útil, dan error si usan un puerto limitado y avisan de un parámetro limitado.
- **Certificado de calibración de cables en Word** con la plantilla del laboratorio: EUT con su **referencia de inventario** (LENNNN.NNN), equipos con su próxima calibración, condiciones ambientales, requisitos y criterios de aceptación, y las tablas **Fwd y Rev** con el VSWR de cada puerto, la pérdida de inserción en los dos sentidos y el **retardo de grupo**, cada uno con su límite y su **incertidumbre**, y sus cinco **gráficas con el formato de las del laboratorio**. Las mismas tablas se ven en la pestaña **«Tabla»** del ensayo. Ver [`docs/13_certificado_de_cables.md`](docs/13_certificado_de_cables.md).
- **Kits de calibración con sus patrones**: cada patrón del modelo del kit con su tipo, género, definición y especificaciones eléctricas (k = 2):
  - importados de un **fichero de kit de Keysight (.ckt)**;
  - definidos a mano con el **modelo de Keysight** (offset Z0, retardo, pérdidas, C0–C3, L0–L3, como el «Agilent model» de METAS VNA Tools);
  - o **por datos** (.sdatb con su incertidumbre, o .sNp más las especificaciones).

  Cada unidad del kit da el nº de serie, el estado y los datos del certificado de cada patrón. Cada patrón se ve en **gráfica y tabla con su incertidumbre** y en la **correlación** de esa incertidumbre (entre frecuencias o en una frecuencia, como la vista «Covariance» de VNA Tools), y se exporta a .sdatb. Al introducir la **calibración del kit** («Calibración del kit…»), los **valores reales** de cada patrón se comparan con su definición: sus **desviaciones** dicen si cumple la especificación del fabricante y dan su especificación propia por bandas, de la que sale su **incertidumbre**. La biblioteca de ejemplo trae la del AA180-VNACKN del laboratorio (01/09/2026). Los setups usan los patrones en uso y avisan de los dañados, de los sustituidos después del certificado, de los que no cumplen su especificación y de la caducidad del kit. La **contribución del kit a la incertidumbre** de una medida calibrada con OSM, TOSM, UOSM o normalización se evalúa como en METAS VNA Tools (propagación lineal por la calibración), patrón a patrón y frente al fichero de incertidumbres del VNA: ver [`docs/16_contribucion_del_kit_a_la_incertidumbre.md`](docs/16_contribucion_del_kit_a_la_incertidumbre.md). Ver [`docs/15_kits_de_calibracion.md`](docs/15_kits_de_calibracion.md).
- **Parámetros S con incertidumbre de METAS VNA Tools**: CAL-ELEKTRA lee y escribe los **.sdatb** (versiones 1 a 5, con el presupuesto de incertidumbre completo; los de VNA Tools se reescriben idénticos byte a byte), los **.sdatcv** (covarianza de cada frecuencia) y Touchstone, con un motor propio que no usa software de METAS. Da la incertidumbre típica de cada parámetro, la covarianza de cada frecuencia, la **correlación entre frecuencias** y la correlación entre ficheros que comparten entradas. **Archivo → Ver parámetros S con incertidumbre…** abre cualquiera de esos ficheros en gráfica, tabla y correlación. Es la base de los patrones con datos de los kits de calibración. Ver [`docs/14_parametros_s_con_incertidumbre_metas.md`](docs/14_parametros_s_con_incertidumbre_metas.md).
- **Campos de frecuencia rápidos**: en cualquier casilla de frecuencia, k, M, G o T tras un número escriben « kHz», « MHz», « GHz» o « THz» (H, « Hz») y pasan a la casilla siguiente; en una lista de frecuencias, al elemento siguiente.
- **Depuración del control del VNA sin interfaz gráfica**: funciones que escriben cada parámetro del ZNB (frecuencias, puntos, paso, escala lineal o logarítmica, lista, trazas S11…S22 y su formato, promedios, IFBW, potencia, suavizado, max hold, reinicio del barrido, formato de exportación…), lo leen de vuelta y revisan la cola de errores; consola con eco de cada comando SCPI, scripts, comprobación completa con informe y un ZNB43 simulado a nivel SCPI. Ver [`docs/06_depuracion_vna.md`](docs/06_depuracion_vna.md).

Todavía falta: cargar en el VNA el kit de la biblioteca y nombrar el patrón exacto en las peticiones, algoritmos de NSA y S_VSWR, mástiles, driver de la E5061B e informes de los demás ensayos. El detalle está en [`docs/04_algoritmo_medida_vna.md`](docs/04_algoritmo_medida_vna.md) y [`docs/05_plantillas_de_ensayo_y_ensayos.md`](docs/05_plantillas_de_ensayo_y_ensayos.md).

![Ensayo de un cable con pasa / falla frente a las especificaciones de su modelo y la incertidumbre de cada traza](docs/capturas/v07/23_ensayo_grafica.png)

![Hardware setup con los iconos de cada familia: VNA, puertos, caminos, planos de referencia y el acoplador direccional con sus puertos y cargas](docs/capturas/v09/14_setup_camino_P1.png)

## Puesta en marcha

Requisitos: Python 3.11 o superior.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"                # añada ",instrumentos" para conectar VNA reales (pyvisa)
python -m calelektra                  # abre la biblioteca de ejemplo
python -m calelektra C:\ruta\biblioteca   # o una biblioteca propia
python -m pytest                      # pruebas (núcleo + GUI)
```

Para un acceso directo, el icono del programa está en `src/calelektra/gui/recursos/`: `cal-elektra.ico` (Windows) y `cal-elektra-256.png`.

Depuración del control del VNA (sin interfaz gráfica):

```bash
python -m calelektra.instruments.znx_debug --simulado                 # ZNB43 simulado
python -m calelektra.instruments.znx_debug --ip 192.168.0.50          # socket SCPI (puerto 5025), sin VISA
python -m calelektra.instruments.znx_debug --visa TCPIP::192.168.0.50::hislip0::INSTR --log sesion.log
python -m calelektra.instruments.znx_debug --ip 192.168.0.50 --comprobar --informe informe_vna.txt
python -m calelektra.instruments.znx_debug --ip 192.168.0.50 --script tools/vna_secuencia_ejemplo.txt
```

Incertidumbre de un punto (misma línea de comandos que el script del laboratorio):

```bash
python -m calelektra.uncertainty --yaml biblioteca_ejemplo/catalogo/incertidumbres/VNA_ZNB43_101683_uncertainties_calculation.yaml \
    --equipment ZNB43 --parameter S21 --frequency-hz 1e9 --value -0.5 --unit dB --if-bandwidth-hz 1000
```

Resumen de un fichero de parámetros S con incertidumbre (.sdatb, .sdatcv o Touchstone) y conversión a otro formato:

```bash
python -m calelektra.sdata tests/datos/metas/Example_Loadf_18831_20150824.sdatb --convertir carga.sdatcv
```

También se puede indicar la biblioteca con la variable de entorno `CALELEKTRA_BIBLIOTECA`.

## Estructura

```
src/calelektra/
  core/          unidades, rangos y cobertura, Touchstone, conectores, cálculo de la calibración
  catalog/       categorías con campos tipados, grupos, modelos, equipos, EUT y biblioteca YAML
  services/      servicios de calibración de los EUT (referencia del documento, portada, versiones del informe)
  setups/        plantillas, setups configurados (con sus caminos y frecuencias), caminos, requisitos, conexiones y su validación
  procedures/    plantillas de ensayo, pasa / falla, motor y registro de ensayos, condiciones ambientales
                 (sonda TPH), incertidumbre pendiente / completa, paquete .zip del ensayo,
                 resultados de cables por sentido y certificado de calibración (Word)
  instruments/   interfaz de alto nivel del VNA, VNA simulado, adaptador R&S ZNx, factoría;
                 znx_debug/: depuración SCPI del ZNx (funciones, consola, comprobación, ZNB simulado)
  uncertainty/   incertidumbre de las medidas con VNA (motor del laboratorio y trazas completas)
  sdata/         parámetros S con incertidumbre: ficheros .sdatb y .sdatcv de METAS VNA Tools, Touchstone
  kits/          patrones de los kits: modelo de Keysight, especificaciones eléctricas, datos, ficheros .ckt
  gui/           interfaz gráfica (PySide6)
biblioteca_ejemplo/   catálogo (grupos y modelos, con especificaciones S), inventario, EUT y servicios (servicios/), ficheros de incertidumbres de los VNA, S2P sintéticos, setups (con listas de frecuencias), plantillas de ensayo y las plantillas de Word de los certificados (informes/)
docs/                 diseño paso a paso (01 ingeniería inversa … 22 sondas de corriente y JIG)
tools/                generador de S2P sintéticos, capturas de pantalla y secuencia de ejemplo para depurar el VNA
tests/                pruebas con pytest (datos/metas/: ficheros .sdatb de VNA Tools del laboratorio; datos/kits/: el .ckt del AA180-VNACKN)
```

## Documentación

1. [Ingeniería inversa de ELEKTRA y mapeo al laboratorio](docs/01_ingenieria_inversa_elektra.md)
2. [Catálogo de equipos y hardware setups (borrador del paso 2)](docs/02_catalogo_equipos_y_hardware_setups.md)
3. [Arquitectura del software y primer incremento](docs/03_arquitectura_y_primer_incremento.md)
4. [Campos de los equipos, algoritmo de medida con VNA y versión 0.3](docs/04_algoritmo_medida_vna.md)
5. [Hardware setups con frecuencias, plantillas de ensayo (setup + EUT) y ensayos como registros — versión 0.5](docs/05_plantillas_de_ensayo_y_ensayos.md)
6. [Depuración del control del VNA sin interfaz gráfica — versión 0.5.1](docs/06_depuracion_vna.md)
7. [Incertidumbre de las medidas con VNA y zona sombreada en las gráficas — versión 0.6](docs/07_incertidumbres.md)
8. [Condiciones ambientales de la sonda TPH, incertidumbre pendiente y paquete del ensayo — versión 0.7](docs/08_condiciones_ambientales_y_paquete.md)
9. [Hardware setups con un camino por puerto del VNA y nuevas plantillas (transmisión, impedancia, acoplador) — versiones 0.8 a 0.8.3](docs/09_caminos_y_nuevas_plantillas.md)
10. [Algoritmos y fórmulas del cálculo de incertidumbres (parámetros S, temperatura, gráficas, impedancia, resultados de cables por sentido, incertidumbre con dependencias de los ficheros de METAS y patrones de los kits) — versiones 0.8.4, 0.10, 0.11 y 0.12](docs/10_algoritmos_de_incertidumbre.md)
11. [Especificación de cables por fórmula (K1, K2, VSWR de los conectores por bandas y tolerancias de la plantilla) y datos de la hoja del cable (retardo nominal, impedancia, radio de curvatura) — versiones 0.9 a 0.10](docs/11_especificacion_de_cables_por_formula.md)
12. [Iconos de los equipos y conexiones en los hardware setups (el acoplador direccional con sus puertos) — versión 0.9.2](docs/12_iconos_y_conexiones_de_los_hardware_setups.md)
13. [Certificado de calibración de cables: resultados Fwd / Rev con su incertidumbre, retardo de grupo, plantilla de Word del laboratorio y referencia de los equipos — versiones 0.10 a 0.10.3](docs/13_certificado_de_cables.md)
14. [Parámetros S con incertidumbre: los ficheros de METAS VNA Tools (.sdatb, .sdatcv), su lectura y escritura, y la comprobación con ficheros del laboratorio — versión 0.11](docs/14_parametros_s_con_incertidumbre_metas.md)
15. [Kits de calibración: alta y definición de sus patrones (.ckt de Keysight, modelo de Keysight, datos .sdatb / .sNp, especificaciones eléctricas), unidades del kit, calibración del kit con las desviaciones de sus patrones, gráfica, tabla y correlación, caducidad — versiones 0.12 a 0.12.3](docs/15_kits_de_calibracion.md)
16. [Contribución del kit de calibración a la incertidumbre de una medida calibrada (OSM, TOSM / UOSM, normalización de transmisión) como en METAS VNA Tools, y su comparación con el fichero de incertidumbres del ZNB43 — versión 0.12.4](docs/16_contribucion_del_kit_a_la_incertidumbre.md)
17. [Importación de ficheros de medida para su postprocesado (cable, acoplador direccional y LISN): lo que dicen los ficheros, lo que se declara, la hora de la medida y el registro — versión 0.13](docs/17_importacion_de_medidas.md)
18. [Grupos del catálogo, EUT y servicios de calibración: plantillas por grupo con sus criterios y rango de ensayo, setups compatibles, referencia del documento y versiones del informe, repetición con la misma configuración — versión 0.14](docs/18_grupos_eut_y_servicios.md)
19. [Cable coaxial: una categoría para los cables de medida y los que se calibran, cada dato en su sitio (grupo, modelo, cable), especificación de atenuación por fórmula o por tabla de bandas, tolerancias de pérdida de inserción y de retardo de grupo, migración de bibliotecas anteriores — versión 0.15](docs/19_cable_coaxial.md)
20. [Acopladores direccionales y limitaciones de uso: especificación por bandas en una tabla (acoplamiento nominal ± tolerancia o mínimo y máximo), fichero de especificaciones del laboratorio, tolerancias propias de cada equipo y tolerancias adicionales de la plantilla, suavizado por línea, los cuatro pares del laboratorio con los puertos libres en las cargas del kit, la directividad, el certificado con sus figuras, las tablas 4 y 5 y sus comentarios, las limitaciones de uso (puerto, parámetro, rango de frecuencias) en los certificados, el inventario y los setups, y la migración de bibliotecas anteriores — versiones 0.16 a 0.18](docs/20_acopladores_y_limitaciones.md)
21. [Atenuadores: la categoría agrupada por conector con el rango del grupo, la especificación (atenuación nominal y tolerancias, planitud como tolerancia adicional, VSWR por bandas), el coeficiente de temperatura en la incertidumbre, las tolerancias propias y de la plantilla, el hardware setup de un cable, el retardo de grupo como caracterización opcional, el certificado, el icono, las especificaciones en el formato del laboratorio y la migración de bibliotecas anteriores — versiones 0.19 y 0.20](docs/21_atenuadores.md)
22. [Sondas de corriente y JIG de calibración: las categorías (sondas agrupadas por JIG de referencia y conector, el JIG como equipo con su ficha y su certificado), los formularios, la relación V/I como valor o fórmula de f, la curva nominal y el factor V/I en lineal y en dB con su incertidumbre, el hardware setup con la sonda dentro del JIG, el ensayo (planos sin el JIG, el VSWR del JIG, thru con el JIG, la sonda), los certificados con ecuaciones de Word, las limitaciones y la migración de bibliotecas anteriores — versiones 0.21 y 0.22](docs/22_sondas_de_corriente_y_jig.md)
23. [Ecuaciones en LaTeX: el compilador del programa (lo que admite, sus errores), la evaluación con numpy, las ecuaciones de Word de los certificados, la vista previa y el campo de los formularios — versión 0.22](docs/23_ecuaciones_latex.md)
24. [Calibración de antenas en espacio libre según CISPR 16-1-6 y SAE ARP958: métodos (TAM, SAM, dos antenas idénticas, ECSM, celda TEM, dos cuadros), presupuesto de incertidumbre con los medidores de distancia, altura y ángulo, ficheros .afcal, especificación del modelo o propia del EUT, grupos por tipo de antena y certificado — versiones 0.23 a 0.23.2](docs/24_calibracion_de_antenas.md)
25. [LISN de CISPR 16-1-2, MIL-STD-461G y ECSS-E-ST-20-07C, cada línea respecto a tierra: redes de las normas, tomas del EUT, curva de impedancia en CSV, impedancia en módulo y fase, factor de división de tensión con su compensación, aislamiento con su referencia, hardware setups de uno y dos caminos, certificado y migración de bibliotecas anteriores — versión 0.24](docs/25_lisn.md)
