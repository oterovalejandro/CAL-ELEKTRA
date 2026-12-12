# 17 · Importación de ficheros de medida para su postprocesado

Versión 0.13.0. Una vez definidos el **hardware setup** y la **plantilla de ensayo**, las medidas del EUT
pueden venir de ficheros Touchstone en vez del VNA: medidas hechas con el VNA del setup desde otro
programa, desde el propio VNA o antes de tener CAL-ELEKTRA. La importación es un ensayo como los demás:
crea el registro del ensayo y aplica el mismo postprocesado que una medida —incertidumbre, pasa / falla,
ficheros de resultados, tablas Fwd / Rev, condiciones ambientales, paquete .zip y certificado—.

Sirve para el **cable** (`vna_2_puertos`, y también `vna_transmision`; también los atenuadores y la
calibración de un JIG), el **acoplador direccional** (`vna_acoplador`), la **LISN** u otra impedancia
(`vna_1_puerto`) y, desde 0.21.1, la **sonda de corriente** (`vna_sonda_corriente`, docs/22). Código:
`procedures/importing.py` (motor) y `gui/import_measurements.py` (diálogo).

![Importar medidas: la plantilla del acoplador y un fichero por par de puertos, asignados por su nombre](capturas/v13/20c_importar_medidas.png)

## 1. Flujo

```
validación → importación de las medidas → incertidumbre → evaluación pasa / falla → exportación → cierre
```

Los pasos de conexión, configuración, calibración, verificación y medida no existen: la medida ya está
hecha. `ImportRunner` (subclase de `ProcedureRunner`) reutiliza todos los demás pasos sin cambios, por eso
un fichero importado da exactamente los resultados de la medida que lo escribió (los tests lo comprueban
con los ficheros de una medida simulada de cada tipo).

| Algoritmo | Medidas | Fichero |
|---|---|---|
| `vna_2_puertos` (cable) | «DUT» | `.s2p` (o un `.sNp` con los puertos del setup) |
| `vna_transmision` | «DUT» | `.s2p`: solo se toma S21, como en la medida |
| `vna_acoplador` | un par por medida: «In-Out», «In-Coupl. Fwd»… | un `.s2p` por par, todos con las mismas frecuencias |
| `vna_1_puerto` (una carga, una impedancia) | «DUT» | `.s1p`, o la reflexión del puerto del VNA del setup de un fichero de más puertos |
| `vna_lisn` (0.24, LISN, `docs/25`) | una por medida de cada línea: «L1 Z», «L1 Z cc», «L1 compensación», «L1 división», «L1 aislamiento», «Referencia aislamiento» | un `.s2p` por medida (`.s1p` con un setup de un camino), asignados por su nombre (`…_L1_Zcc.s2p`, `…_N_div.s2p`: `measurement_of`) |
| `vna_sonda_corriente` (0.21.1) | «DUT» (la sonda en su JIG) y, opcional, «JIG» (el JIG sin sonda) | dos `.s2p`; el del JIG, con sus frecuencias. Sin él, no se comprueba el JIG |

Con el fichero del JIG sin sonda, la importación hace la comprobación del JIG de una medida
(`ProcedureRunner._check_jig`: su VSWR y su thru frente a sus límites, `resultados.jig`, `<resultado>_jig.s2p`
y el comentario del certificado si no los cumple). La verificación con el thru del JIG (reciprocidad y
repetibilidad) no se puede hacer: como en todas las importaciones, el registro dice que no se hizo.

Se toman las trazas del algoritmo (`TRACES`), como las lee una medida; las demás quedan sin dato.

## 2. Qué dicen los ficheros y qué se declara

| Dato del ensayo | Origen en una importación |
|---|---|
| Frecuencias | las de los ficheros; aviso si no son las del hardware setup o salen de su rango. El modo del barrido (lineal, logarítmico, lista) es el del setup si las frecuencias coinciden; si no, se deduce de los ficheros (pasos iguales al 2 %) |
| IFBW, potencia, promedios | los de la plantilla, **declarados** (`barrido.origen`) |
| Calibración | la del setup (método, kit, planos, through), **declarada** (`calibracion.origen`): CAL-ELEKTRA no la ha hecho y no hay verificación (`verificacion.realizada: false`) |
| VNA | el del setup, con su fichero de incertidumbres; la identificación de los ficheros (su `*IDN?`) se guarda en `instrumento.identificacion` y se compara con el modelo y el nº de serie del VNA del setup (aviso si no coinciden) |
| Hora de la medida | el comentario de fecha de los ficheros (R&S «Created: UTC …», Keysight «Date: …», los de CAL-ELEKTRA «Fecha: …»), su fecha de modificación si no lo tienen, o la que da el operador |

La identificación y la fecha de R&S son las de los ficheros del laboratorio, por ejemplo los de la
calibración del KIT-N-02:

```
! Rohde & Schwarz Vector Network Analyzer
! Rohde-Schwarz,ZNB43-2Port,1334333092101683,4.21
! Created: UTC 09/15/2026, 11:47:42 AM
```

La hora UTC se pasa a la hora local, la de la sonda TPH.

## 3. La hora de la medida

Es el **inicio y el fin del ensayo** (`inicio`, `fin`): el primer y el último fichero, o la hora que da el
operador manteniendo la separación entre los ficheros. Con ella:

* las **calibraciones de los equipos** se comprueban el día de la medida, no el de la importación (una
  medida de impedancia del 15/07/2026 con la E5061B, que venció el 30/07/2026, se postprocesa; una del
  03/08/2026, no);
* las **condiciones ambientales** se buscan en el .xlsx de la sonda TPH alrededor de la medida;
* la **incertidumbre** se calcula con el fichero del VNA válido ese día (`dia_comprobacion`);
* la **fecha de calibración** del certificado y el `{fecha}` de los nombres de los ficheros son los de la
  medida.

`registro.importacion.hora_medida` dice de dónde salió: «indicada por el operador», «de los ficheros
(comentario de fecha)» o «fecha de modificación de los ficheros».

## 4. Comprobaciones

Errores (no se importa):

* falta el fichero de una medida (en un acoplador, el de un par; en una sonda, el de la sonda: el del JIG es
  opcional y su falta es un aviso);
* el fichero del JIG sin sonda no es un `.s2p` o está referido a otra impedancia;
* el fichero no tiene los puertos de la medida (p. ej. un `.s1p` para un cable);
* el fichero está referido a otra impedancia que la del VNA (`impedancia_ref_ohm`, 50 Ω): no se
  renormaliza;
* en un acoplador, un par con otras frecuencias que los demás;
* lo que impide lanzar la plantilla ese día (`prepare_run`): calibraciones vencidas, setup incompleto…

Avisos: frecuencias distintas de las del setup o fuera de su rango; ficheros escritos por otro VNA (modelo o
nº de serie); ficheros con **datos simulados** (los de una medida con el VNA simulado de CAL-ELEKTRA): el
ensayo importado queda **simulado** también.

## 5. El registro

Las copias de los ficheros quedan en `importados/` del ensayo, en `ficheros`, y su descripción en
`importacion`:

```yaml
importacion:
  fecha: '2026-11-23T15:20:07'          # cuándo se importó
  hora_medida: indicada por el operador
  ficheros:
  - medida: DUT
    fichero: importados/LE2333.001_medida.s2p
    original: LE2333.001_medida.s2p
    sha256: 4f6c…
    puertos: 2
    zr_ohm: 50.0
    puntos: 1601
    identificacion: Rohde-Schwarz,ZNB43-2Port,1334333092101683,4.21
    creado: '2026-09-15T13:47:42'
instrumento:
  vna: VNA-01
  identificacion: Rohde-Schwarz,ZNB43-2Port,1334333092101683,4.21
  driver: importación de ficheros de medida
  importado: true
calibracion:
  metodo: UOSM
  kit: KIT-N-01
  origen: declarada por la plantilla y su hardware setup (medida importada: CAL-ELEKTRA no la ha hecho)
```

Los ficheros de resultados llevan el comentario «Medida importada de «…»: calibración y ajustes del barrido
declarados por la plantilla», y `registro.txt` y `resumen_ensayo.txt` del paquete, la lista de ficheros con
su SHA-256.

## 6. En la interfaz

* **Ensayo → Importar medidas…** (Ctrl+I), «Importar medidas» en la cinta de **Ensayos** (en la carpeta
  seleccionada) y de **Plantillas de ensayo** (con la plantilla seleccionada; solo las de cable, acoplador,
  impedancia y sonda de corriente).
* El diálogo es el de «Lanzar ensayo» con la tarjeta **Ficheros de medida**: una fila por medida de la
  plantilla con su fichero, su contenido (puertos, puntos, rango, identificación) y su fecha. «Añadir
  ficheros…» asigna varios a la vez por el nombre de los puertos del acoplador en el nombre del fichero
  (`ports_in_name`: In / entrada, Out / salida, Coupl. Fwd / CPL FWD / CFWD, Coupl. Rev…; los dos últimos
  nombrados, en orden); un fichero sin nombres de puertos va a la fila seleccionada. Doble clic en una fila
  para elegir su fichero. En una sonda, las filas son «Medida del EUT» y «JIG sin sonda (opcional)»: el
  fichero con «jig» en el nombre (el `…_jig.s2p` que exporta CAL-ELEKTRA) va a la segunda (`import_names`,
  `JIG_FILE`). «Hora de la medida»: la de los ficheros, o la que se escriba. La comprobación previa muestra
  los errores y avisos de la plantilla y de los ficheros.
* La ventana del ensayo muestra el flujo de la importación y la etiqueta **MEDIDA IMPORTADA**; en
  «Resultados», los ficheros importados, la hora de la medida y la calibración declarada.
* **Repetir importación** importa otra vez las copias de `importados/` con la versión actual de la
  plantilla (p. ej. tras corregir una especificación): un ensayo nuevo en la misma carpeta. «Repetir» en el
  explorador de ensayos abre el diálogo con esos ficheros.

![Un cable importado: los ficheros, la hora de la medida y la calibración declarada](capturas/v13/20d_ensayo_importado.png)

## 7. API

```python
from calelektra.procedures.importing import ImportRunner, assign_files

files = {"DUT": Path("LE2333.001_medida.s2p")}                       # o {"In-Out": …, "In-Coupl. Fwd": …}
# una sonda: {"DUT": Path("sonda.s2p"), "JIG": Path("sonda_jig.s2p")}  (el del JIG, opcional)
result = ImportRunner(library, library.procedures["cable_sucoflex_526s"], files,
                      measured=datetime(2026, 9, 15, 13, 47), folder=carpeta, name="LE2333.001").run()
result.record          # el ensayo, como el de una medida
```

`read_measurement_file`, `file_identification`, `file_created`, `measurement_times`, `assign_files`,
`import_names` (las filas del diálogo: las medidas y, en una sonda, el JIG), `file_issues` (errores y avisos
para el diálogo), `measurement_data`, `sweep_mode` e `import_sources` (los ficheros guardados de un ensayo
importado, para repetirlo). Tests: `tests/test_importing.py`, `tests/test_gui_import.py` y, de las sondas y el
JIG, `tests/test_current_probe.py`.

## 8. Lo que no hace

* No renormaliza a otra impedancia de referencia ni convierte formatos que no sean Touchstone.
* No sabe cómo se calibró el VNA: la incertidumbre es la del fichero de incertidumbres del VNA del setup
  con la calibración que declara el setup (las acciones sobre la incertidumbre —la contribución del kit,
  `docs/16`— quedan pendientes).
* No comprueba la verificación de la calibración: el registro dice que no se hizo.
