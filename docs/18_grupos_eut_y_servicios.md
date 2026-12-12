# 18 · Grupos del catálogo, EUT y servicios de calibración

Versión 0.14.0. CAL-ELEKTRA separa dos clases de equipos:

- los **equipos del laboratorio**, que forman los hardware setups y están en el **inventario**: VNA, cables de
  medida, adaptadores, kits, la sonda TPH…;
- los **equipos bajo calibración (EUT)**, que no entran en el inventario. Cada uno se identifica por su
  **referencia LE**, que es su carpeta, y por los datos de la portada del informe. Sus calibraciones son
  **servicios**.

El **catálogo** agrupa los modelos en **grupos** con lo que comparten y lo que afecta al hardware setup: la
familia de cable, la norma de una LISN, el rango y el acoplamiento de un acoplador. Las **plantillas de
ensayo** van asociadas a un grupo y definen los criterios de aceptación. Los **hardware setups** no dependen
de los grupos: definen el rango de frecuencias y los conectores de EUT que pueden calibrar, y un EUT puede
tener varios setups compatibles.

![Servicios: los EUT por su referencia LE, sus servicios por mes, los ensayos y el informe del servicio](capturas/v14/40b_servicios.png)

## 1. El modelo

```
Catálogo                         Inventario                    Servicios (servicios/)
  categoría (cable, lisn…)         equipos del laboratorio        EUT  LE2333.001  (eut.yaml)
    └ grupo  (sucoflex_526s)         (VNA-01, CAB-PT-NMD-01…)       └ servicio  LE2333.001_2026_10  (2026_10/servicio.yaml)
        └ modelo (hs_sucoflex…)        └ forman los setups               ├ ensayos/<ensayo>/ensayo.yaml …
                                                                         └ certificado/LE2333.001_2026_10.docx, …_v2.docx

Hardware setup: rango de frecuencias + conectores de los planos PRn (lo que puede calibrar)
Plantilla de ensayo: grupo + criterios de aceptación (+ rango de ensayo reducido) → setups compatibles
Ensayo: plantilla + uno de sus setups compatibles + EUT → registro, en la carpeta de su servicio
```

| Pieza | Lo que define | Lo que no define |
|---|---|---|
| Grupo | lo que comparten sus modelos: conectores que pueden llevar, rango, datos de la hoja, especificaciones por fórmula | los conectores de cada conjunto (los da su modelo o el EUT) |
| Modelo | sus conectores y lo que lo distingue en el grupo | — |
| EUT | su identificación (portada del informe) y sus **valores propios**: conectores, longitud, valores nominales o tolerancias | no está en el inventario: no tiene calibración propia ni estado |
| Hardware setup | frecuencias y conectores de DUT admitidos (los de los planos) | ningún grupo |
| Plantilla de ensayo | grupo, criterios de aceptación, rango de ensayo opcional, setup preferido | el setup del ensayo (se elige al lanzarlo) |
| Servicio | referencia del documento, portada, estado, versiones del informe | el cliente (no se guarda) |

## 2. Grupos del catálogo

Cada grupo es un fichero de `catalogo/grupos/` (`formato: calelektra/grupo@0.3`):

```yaml
# catalogo/grupos/sucoflex_118.yaml (extracto)
formato: calelektra/grupo@0.3
id: sucoflex_118
nombre: SUCOFLEX 118
categoria: cable_coaxial          # «cable» hasta 0.14 (docs/19)
criterio: familia          # rango de frecuencia, conector, familia o norma (0.18; antes «rango y acoplamiento» en los acopladores)
conectores: [N, SMA, 3.5 mm]   # familias de conector de sus modelos: establecen los hardware setups compatibles
campos:
  rango_frecuencia: [DC, 18 GHz]
  k1_atenuacion: 0.15
  k2_atenuacion: 0.0071
  retardo_ns_m: 4.3
  radio_curvatura_estatico_mm: 50
  # …
```

Un modelo dice su grupo (`grupo: sucoflex_118`); los campos que el grupo da no se repiten en el modelo. Los
valores de un equipo o de un EUT se resuelven por capas: **la unidad (o el EUT) → su modelo → su grupo → el
valor por defecto** (`resolve_layers` de `catalog/fields.py`). Los campos de nivel `modelo` admiten el grupo
(la tabla de campos de la categoría dice «grupo o modelo»); un EUT puede dar cualquier campo, porque no
siempre tiene modelo en el catálogo.

Los grupos de la biblioteca de ejemplo:

| Grupo | Categoría | Criterio | Conectores |
|---|---|---|---|
| `cable_coaxial_n` | cable_coaxial | familia | N |
| `cable_coaxial_292` | cable_coaxial | familia | 2,92 mm |
| `sucoflex_118` | cable_coaxial | familia | N, SMA, 3,5 mm |
| `sucoflex_526s` | cable_coaxial | familia | 3,5 mm, SMA, N |
| `lisn_cispr_16_1_2`, `lisn_mil_std_461`, `lisn_ecss_e_st_20_07` (0.24, docs/25; antes `lisn_cispr16_50uh`) | lisn | norma | N, BNC, tomas del EUT (Schuko, CEE, raqueta, bornes), terminales |
| `acopladores_n_2_18ghz`, `acopladores_n_0_9_9ghz` (0.18; antes `acoplador_2_18ghz_20db`) | acoplador | rango de frecuencia | N |
| `atenuadores_sma` (0.19, docs/21) | atenuador | conector (el único criterio de la categoría) | SMA |
| `sainty_8536`, `cable_medida_generico` (0.15) | cable_coaxial | familia | NMD 2,92 mm, 2,92 mm, N |

En **Catálogo**, cada categoría muestra sus grupos y, dentro, sus modelos; **Nuevo grupo** y **Editar grupo**
abren `GroupDialog` (`gui/equipment_dialogs.py`) con los campos de la categoría, y el diálogo del modelo elige
su grupo.

![Catálogo: el grupo SUCOFLEX 118 con sus campos y sus modelos](capturas/v14/40_catalogo_grupo.png)

## 3. EUT

Un EUT es `servicios/<LE>/eut.yaml` (`formato: calelektra/eut@0.3`, clase `Eut` de `catalog/model.py`):

```yaml
formato: calelektra/eut@0.3
referencia: LE2333.001          # la escribe el operador; es el nombre de su carpeta
denominacion: Cable Sucoflex 526s 3.5mm-3.5mm
fabricante: Huber+Suhner
modelo: SF526S/11PC35/11PC35/2500mm
numero_serie: '682138001'
grupo: sucoflex_526s
modelo_catalogo: hs_sucoflex_526s_35mm   # opcional: sin él, el EUT da los campos de sus conectores
campos: {}                     # valores propios: conectores, longitud, valores nominales…
tolerancias_cable: {}          # tolerancias propias: perdidas_insercion_db, vswr_pct (sustituyen a las de la plantilla)
```

- Para el motor, un EUT es un equipo más (`Eut` es subclase de `Equipment`): `library.unit(id)` busca en el
  inventario y en los EUT, y `library.identity_of(eut)` da el fabricante y el modelo tal como se
  identificaron. La simulación usa la referencia como semilla de sus defectos.
- Una referencia LE no puede coincidir con un id del inventario. Si un **equipo propio** del laboratorio tiene
  la LE del EUT en su `referencia`, es su gemelo (`inventory_twin`): el cierre del servicio actualiza su
  calibración (§ 9).
- Las referencias tienen la forma habitual LEXXXX.NNN (`LE_PATTERN`). Si no la tienen, el diálogo avisa y la
  acepta, siempre que sirvan de nombre de carpeta (`valid_reference`).

**Servicios → Nuevo EUT / Editar EUT** (`EutDialog` de `gui/services_view.py`) piden la referencia, la
identificación, el grupo, el modelo del catálogo (los del grupo), las tolerancias propias (cables) y los campos
de la categoría, con su origen (modelo o grupo).

![El EUT LE9101.005: identificación, grupo, modelo y valores propios](capturas/v14/40c_eut.png)

## 4. Servicios

Un servicio es **la calibración de un EUT en un mes**. Su identificador es la **referencia del documento**,
la LE del EUT seguida del año y el mes: `LE2333.001_2026_10` (`document_reference`, `period_of`).

```
servicios/
  LE2333.001/
    eut.yaml
    2026_10/
      servicio.yaml
      ensayos/<ensayo>/…        los ensayos del servicio (medidos o importados)
      certificado/
        LE2333.001_2026_10.docx           versión 1 del informe
        LE2333.001_2026_10_figuras/
        LE2333.001_2026_10_v2.docx        versión 2: una segunda calibración en el mismo mes
```

```yaml
# servicios/LE2333.001/2026_10/servicio.yaml
formato: calelektra/servicio@0.3
referencia: LE2333.001_2026_10
eut: LE2333.001
periodo: '2026_10'
estado: en_revision            # abierto → en_curso (primer ensayo) → en_revision (informe) → cerrado
apertura: '2026-10-19'
portada:                       # datos de la primera página del informe, tal como se emitió
  referencia: LE2333.001
  referencia_documento: LE2333.001_2026_10
  denominacion: Cable Sucoflex 526s 3.5mm-3.5mm
  fabricante: Huber+Suhner
  modelo: SF526S/11PC35/11PC35/2500mm
  numero_serie: '682138001'
informes:
  - {version: 1, fecha: '2026-10-27', fichero: certificado/LE2333.001_2026_10.docx, ensayo: ensayos/<ensayo>}
```

- El servicio **no guarda el cliente**: solo la identificación del equipo y los datos de la portada.
- `library.open_service(eut, día)` da el servicio de ese mes, o lo crea. **Una segunda calibración en el mismo
  mes no es otro servicio**: sus medidas van a la misma carpeta y el informe se emite otra vez como una
  versión nueva. Si el servicio ya estaba cerrado, se abre otra vez.
- `library.services_of(eut)` da el historial del EUT, del más reciente al más antiguo.
- La biblioteca recorre `servicios/` como una raíz más de los ensayos. El explorador de ensayos la muestra
  como «Servicios (por referencia LE)».

## 5. Plantillas de ensayo por grupo

```yaml
# procedimientos/cable_sucoflex_118.yaml (extracto)
grupo: sucoflex_118
rango_ensayo: [30 MHz, 18 GHz]   # opcional: reduce las frecuencias del setup (nunca las amplía)
hardware_setup: cable_N_18G      # el setup preferido entre los compatibles
eut: LE9101.005                  # el EUT por defecto (ensayos sin servicio)
tolerancias_cable: {perdidas_insercion_db: 0.3}
```

- **`grupo`**: la plantilla es la de los EUT de ese grupo. Un EUT de otro grupo da el error `ensayo.grupo`.
- **`rango_ensayo`**: las frecuencias del ensayo son las del setup dentro de ese rango
  (`FrequencyPlan.restricted`), con la nota «Reducidas al rango de ensayo …». Si el setup no tiene ningún
  punto dentro, el error es `ensayo.rango_ensayo`. El rango nominal del EUT se compara con esas frecuencias
  (aviso `ensayo.rango_dut`), no con el rango requerido del setup: desde 0.21.1 el ensayo no repite el aviso
  `rango.dut` del análisis del setup (un setup desde 5 Hz para una sonda desde 200 Hz, con su rango de ensayo).
- **Criterios de aceptación**: la plantilla da las tolerancias de los cables (`tolerancias_cable`) y los
  criterios de los acopladores (`criterios_acoplador`: `tolerancia_acoplamiento_db`, `directividad_min_db`,
  `perdidas_insercion_max_db`, `aislamiento_min_db`, `perdidas_retorno_min_db`).
- **Prioridad**: los valores nominales salen del **EUT → su modelo → su grupo**. Las tolerancias y los
  criterios salen del **EUT** si tiene los suyos y, si no, de la **plantilla** (`cable_tolerances` y
  `coupler_values` de `procedures/engine.py`). Las especificaciones S siguen la misma cadena
  (`specifications_of`).

El editor de plantillas (**Plantillas de ensayo**) tiene el grupo, el rango de ensayo (campos de frecuencia
con `install_frequency_completion`), la tarjeta de criterios del acoplador y la lista de los setups
compatibles. El EUT por defecto se elige entre los del grupo.

## 6. Setups compatibles

`compatible_setups(library, plantilla, eut=None, día=None)` recorre los setups del algoritmo de la plantilla y
devuelve un `SetupMatch` por setup: `compatible`, `reasons` (por qué no encaja), `problems` (qué impide usarlo
hoy: calibraciones caducadas, alarmas de rango…), `usable` y `preferred`. El preferido va primero.

- **Con un EUT**, cada setup se comprueba con `prepare_run(…, setup, eut)`. Los errores `ensayo.setup`
  (algoritmo), `conexion.conectores` (familias o géneros de los conectores del EUT y de los planos) y
  `ensayo.rango_ensayo` lo hacen **incompatible**. Los demás errores son problemas de ese día.
- **Sin EUT**, se comparan las familias de conector del grupo con las de los planos de los setups: la misma
  interfaz, o interfaces que encajan mecánicamente, como 3,5 mm, 2,92 mm y SMA. Después se comparan el rango
  de ensayo (o el del grupo) con las frecuencias del setup.

Ejemplo: la plantilla `cable_sucoflex_526s` admite por su grupo los setups de 3,5 mm, 2,92 mm y N. Con el EUT
LE2333.001 (3,5 mm macho en los dos extremos) solo encaja `cable_35_nmd`: en el de N, «familias
incompatibles», y en los de 2,92 mm, «mismo género (macho): hace falta un adaptador».

## 7. Lanzar un ensayo o importar medidas en un servicio

**Lanzar ensayo** (`LaunchTestDialog`) pide el **Servicio**, la **Plantilla de ensayo** de su grupo y el
**Hardware setup** entre los compatibles. Los setups con problemas aparecen marcados «con errores», y la
comprobación previa explica por qué no sirven los demás («No compatible: …»). El ensayo va a
`ensayos/` del servicio. Sin servicio («— Sin servicio: en la carpeta elegida —»), el ensayo va a la carpeta
elegida con el EUT por defecto de la plantilla, como antes. **Importar medidas** tiene los mismos campos
(docs/17).

`ProcedureRunner(library, plantilla, operador, setup=…, eut=…, service=…)` guarda `servicio` en el registro y
pasa el servicio a `en_curso`. El motor lo comprueba todo sobre el setup elegido. `ImportRunner` acepta los
mismos argumentos.

![Lanzar ensayo en el servicio LE2333.001: la plantilla de su grupo y el único setup compatible con sus conectores](capturas/v14/40d_lanzar_ensayo_servicio.png)

## 8. Repetir un ensayo con la misma configuración

**Repetir ensayo** (en la ventana del ensayo o en **Servicios**) usa lo que el ensayo guardó
(`saved_configuration` de `procedures/repetition.py`):

- la **plantilla de ensayo** tal como se lanzó (`plantilla` del registro) y el **hardware setup** de
  `hardware_setup.yaml`, aunque la biblioteca tenga versiones nuevas;
- el mismo EUT, el mismo servicio y la misma carpeta.

Si la plantilla o el setup han cambiado, la repetición **avisa** en la ventana y en el registro (`repeticion`:
`{ensayo, avisos}`). Por ejemplo: «Hay una versión nueva de la plantilla de ensayo «…» (v2.0): se repite con
la guardada en el ensayo (v1.0)». También avisa si ya no están en la biblioteca. Las calibraciones de los
equipos se comprueban otra vez el día de la repetición.

Una repetición en **otro mes** es otra calibración: va al servicio de ese mes, que se abre si hace falta, y lo
avisa. Un ensayo importado se repite con las copias de sus ficheros y su hora, en su mismo servicio.

## 9. Informe y cierre del servicio

El certificado de un ensayo de un servicio (`generate_certificate`, `CertificateDialog`):

- lleva la **referencia del servicio** y la **portada del servicio** (`portada`: referencia LE, denominación,
  fabricante, modelo y nº de serie);
- se guarda en `certificado/` del servicio. La primera versión es `<referencia>.docx` y las siguientes
  `<referencia>_v2.docx`, `_v3`… La plantilla de Word recibe `version_informe`, y el diálogo muestra la versión
  y avisa si el servicio ya tiene informes;
- añade la versión a `informes` del servicio (versión, fecha, fichero y ensayo) y pasa el servicio a
  `en_revision`. En el registro del ensayo, `certificado.fichero` es relativo a su carpeta
  (`../../certificado/…`) y `certificado.version` es la versión.

**Cerrar servicio** (`library.close_service`) lo pasa a `cerrado` con su fecha. Si el EUT es un equipo propio
(gemelo en el inventario), su calibración pasa a ser la del último informe: certificado, fecha y próxima
calibración según el `informe.intervalo` de la plantilla (mensual, trimestral, semestral, anual, bienal o
trienal). En un servicio cerrado no se lanzan ni importan ensayos. Una segunda calibración en su mes lo abre
otra vez (**Nuevo servicio** con un día de ese mes, o **Repetir ensayo**, que lo avisa), y su informe tendrá
otra versión.

![El certificado de una segunda calibración en el mes: versión 2 del informe del servicio](capturas/v14/40e_certificado_segunda_version.png)

## 10. La biblioteca de ejemplo

Los cables, la LISN y el acoplador que antes eran equipos del inventario son ahora EUT de `servicios/`, y las
plantillas se nombran por su grupo:

| Antes (0.13) | Ahora (0.14) |
|---|---|
| `CAB-DUT-0001` … `CAB-DUT-0005` | `LE9101.001` … `LE9101.005` |
| `CAB-DUT-0006` | `LE2333.001`, con el servicio `LE2333.001_2026_10` del certificado del laboratorio |
| `LISN-0001` | `LE9201.001` |
| `ACP-0001` | `LE9301.001` |
| `cable_CAB-DUT-0001` | `cable_coaxial_n` |
| `cable_CAB-DUT-0002`, `-0003`, `-0004` | `cable_292_mascara`, `cable_292_insertable`, `cable_292_formula` |
| `cable_CAB-DUT-0005` | `cable_sucoflex_118` (rango de ensayo 30 MHz – 18 GHz) |
| `cable_CAB-DUT-0006` | `cable_sucoflex_526s` |
| `lisn_LISN-0001` | `lisn_cispr16` |
| `acoplador_ACP-0001` | `acoplador_2_18ghz_20db` (con `criterios_acoplador`) |
| `transmision_CAB-DUT-0001` | `transmision_coaxial_n` |

Los documentos anteriores conservan los nombres de su versión.

## 11. API

```python
from calelektra.catalog.library import Library
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, compatible_setups
from calelektra.procedures.repetition import saved_configuration
from calelektra.procedures.report import generate_certificate

library = Library.load("biblioteca_ejemplo")
eut = library.euts["LE2333.001"]
service = library.open_service(eut, día)                     # LE2333.001_AAAA_MM
plantilla = library.procedures["cable_sucoflex_526s"]
matches = compatible_setups(library, plantilla, eut.id, día)   # [SetupMatch(cable_35_nmd, compatible=True…), …]
record = ProcedureRunner(library, plantilla, AutoOperator(), setup="cable_35_nmd", eut=eut.id, service=service).run().record
generate_certificate(library, record)                         # certificado/LE2333.001_AAAA_MM.docx, servicio en_revision
configuración = saved_configuration(library, record, día)     # para repetirlo: plantilla y setup guardados, avisos
library.close_service(service)
```

## 12. Lo que no hace

- No guarda el cliente ni sus datos.
- No mueve los ensayos anteriores a 0.14 de `ensayos/` a los servicios: siguen donde estaban. Los nuevos van
  al servicio elegido.
- La versión 2 de un informe es un documento nuevo. CAL-ELEKTRA no compara las versiones ni marca qué cambió.
