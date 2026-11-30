# 19 · Cable coaxial: una categoría, cada dato en su sitio

Versión 0.15.0. Los cables de medida de los hardware setups y los cables que se calibran son la misma
categoría, **Cable coaxial** (`cable_coaxial`). Sustituye a «Cable de medida» (`cable_medida`) y a «Cable /
componente coaxial (a calibrar)» (`cable`). Cada dato se pide en un solo formulario:

| Dato | Dónde | Nivel del campo |
|---|---|---|
| Nombre de la familia, fabricante, descripción, conectores que admite | Grupo · Identificación | (del grupo) |
| Rango de frecuencia | Grupo · Identificación; el modelo solo lo reduce | `modelo` |
| Tipo de cable, impedancia nominal, retardo nominal ⇄ velocidad de propagación, radios de curvatura | Grupo · Hoja de datos | `grupo` |
| Diámetro, peso, potencia CW, temperatura, conectores del fabricante, estable en fase, estabilidad de amplitud y de fase | Grupo · Hoja de datos, «Más datos de la hoja» (plegado) | `grupo` |
| Especificación de atenuación: fórmula K1·√f + K2·f o tabla de bandas, en dB por unidad de longitud | Grupo · Especificación | `grupo` |
| Conectores A y B (familias del grupo) y su VSWR, un valor o por bandas | Modelo | `modelo` |
| Longitud | Cable concreto (equipo del inventario o EUT) | `equipo` |
| Datos S calibrados | Cable concreto del inventario, solo para usarlo en un setup | — |
| Tolerancias de pérdida de inserción, VSWR y retardo de grupo | Plantilla de ensayo; las propias del EUT mandan | — |

Se eliminan la tolerancia de la impedancia, la capacidad y la eficacia de apantallamiento. El VSWR máximo y las
pérdidas máximas de los cables de medida pasan a la especificación (§ 8). La «atenuación típica a 1 GHz» ya no
se pide: queda como dato interno de la simulación de los ejemplos (`en_formulario: false`).

![Nuevo grupo de cables coaxiales: paso 3, la especificación por tabla de bandas con su gráfica](capturas/v15/41b_grupo_especificacion_tabla.png)

## 1. La categoría

`catalogo/categorias/cable_coaxial.yaml`:

```yaml
id: cable_coaxial
nombre: Cable coaxial
requiere_datos_s: true          # para usarlo en un hardware setup (no al guardarlo ni como EUT)
requiere_grupo: true            # todo modelo de cable va en un grupo (su familia)
sustituye_a: [cable, cable_medida]
campos_obsoletos: [tolerancia_impedancia_ohm, capacidad_pf_m, apantallamiento_db, vswr_max, perdidas_insercion_max_db]
```

- **`sustituye_a`**: lo guardado con las categorías antiguas (modelos, grupos, roles y caminos de las
  plantillas de setup) se lee como `cable_coaxial`. En una biblioteca anterior, sin esta categoría, todo sigue
  como estaba.
- **`campos_obsoletos`**: se leen sin error y no se vuelven a escribir.
- **`requiere_grupo`**: un modelo sin grupo da el error `modelo.grupo`, y su formulario no ofrece «sin grupo».
- **`requiere_datos_s`**: lo comprueba el análisis del setup en los roles y caminos que no son el DUT
  (`datos_s.faltan`). Un cable del inventario se puede guardar sin datos S.
- **Nivel `grupo`** de los campos (`catalog/fields.py`): lo que comparte una familia. Lo da el grupo y lo puede
  dar un modelo (sin grupo o para sustituirlo); el formulario del modelo de un grupo no lo pregunta.
- **Un campo de la unidad que trae el modelo** (la longitud de antes de 0.15) pasa al cargar la biblioteca a sus
  cables que no lo tienen, con el aviso `campo.unidad`. Se guarda al editarlos.
- **Un EUT** no está en el inventario: en un camino o un rol que no es el DUT da el error `equipo.eut`.

## 2. Nuevo grupo: cuatro pasos

**Catálogo → Cable coaxial → Nuevo grupo** abre el asistente (`GroupDialog`, `gui/group_dialog.py`). Los
botones de los pasos llevan a cualquiera de ellos; «Siguiente» comprueba el paso antes de pasar. Editar un
grupo abre los mismos pasos y se puede guardar desde cualquiera.

1. **Identificación**: identificador, nombre, fabricante (lo toman sus modelos), «Agrupa por», conectores que
   admite (casillas de las familias: dicen qué setups le sirven) y rango de frecuencia.
2. **Hoja de datos**: tipo, impedancia, retardo nominal y velocidad de propagación, radios de curvatura;
   «Más datos de la hoja (opcional)» se despliega con un botón.
3. **Especificación**: «Por fórmula | Por tabla de bandas» y la longitud de referencia («dB por 1 m», 100 m, 1 ft,
   100 ft, 1 in). La fórmula pide K1, K2 y la unidad de f. La tabla tiene una fila por banda, con «Desde»
   (el «Hasta» anterior), «Hasta» y la atenuación máxima en dB por la longitud de referencia. La gráfica
   muestra la atenuación por unidad de longitud hasta el final del rango.
4. **Resumen** de todo, y «Guardar grupo».

Un grupo de otra categoría (una norma de LISN, un rango de acopladores) tiene los pasos Identificación, Datos y
Resumen.

### Retardo nominal ⇄ velocidad de propagación

Se escribe uno y el otro se calcula (`DelayVelocityLink` de `gui/cable_widgets.py`):

    τ [ns/m] = 1 / (v · c) = 3,3356 ns/m · 100 / v [%]

El valor calculado aparece en cursiva gris y no se guarda. Si el grupo trae los dos de la hoja de datos, se
muestran como están hasta que se edita uno.

![Paso 2: el retardo nominal escrito y la velocidad de propagación calculada](capturas/v15/41a_grupo_hoja_de_datos.png)

## 3. Nuevo modelo en un grupo

Con un grupo seleccionado, **Nuevo modelo** abre el formulario corto:

- arriba, la tarjeta **«Del grupo … · no se vuelve a preguntar»**, con lo que da el grupo y el botón
  **«Editar grupo…»**;
- el fabricante, el del grupo (solo lectura si el grupo lo tiene);
- los **conectores A y B**, solo con las familias del grupo, y el **VSWR de cada conector** (un valor o
  «Bandas…»);
- el **rango**, con el del grupo como sugerencia. El modelo solo puede reducirlo: si se sale del rango del
  grupo, da el error `modelo.rango`.

![Nuevo modelo en el grupo SUCOFLEX 118: lo del grupo, heredado; los conectores y su VSWR](capturas/v15/41c_modelo_en_grupo.png)

## 4. El cable concreto

**Equipos → Nuevo equipo** (un cable del inventario) y **Servicios → Nuevo EUT** piden la **longitud**, que es
obligatoria. La tarjeta **«Valores nominales con esta longitud»** (`CableNominalCard`) muestra al momento:

- la atenuación nominal a 1 GHz y al final del rango;
- el retardo nominal τ₀;
- el radio de curvatura que se recuerda al operador.

En el EUT, los datos del grupo quedan plegados, como valores nominales propios opcionales. Debajo van sus
tolerancias propias (§ 5).

![El EUT LE9101.005: su longitud, sus valores nominales y sus tolerancias propias](capturas/v15/41e_eut_longitud_y_tolerancias.png)

## 5. Criterios de aceptación

La tarjeta **«Criterios de aceptación — cable coaxial»** de la plantilla de ensayo (`CableTolerancesEditor`), y
la de tolerancias propias del EUT:

| Criterio | Unidades | Límite |
|---|---|---|
| Pérdida de inserción: + t | `dB` o `dB/ud` | IL_max(f) = A(f)·L + t, o (A(f) + t)·L |
| VSWR: + t | `%`, sobre el cable ensamblado o cada conector | como en 0.10 (`docs/11`) |
| Retardo de grupo: ± t | `ns` o `ns/ud` | \|τ(f) − τ₀\| ≤ t, o ≤ t·L; τ₀ = retardo nominal × L |

«ud» es la longitud de referencia de la especificación del grupo («dB/m», «ns/m» con 1 m; «dB/100 ft»…). En
YAML:

```yaml
tolerancias_cable:
  perdidas_insercion_db: 0.3          # valor
  perdidas_insercion_unidad: dB       # dB (por defecto) | dB/ud
  vswr_pct: 5
  retardo_grupo: 0.5                  # ± valor
  retardo_grupo_unidad: ns            # ns (por defecto) | ns/ud
```

**El retardo de grupo entra en el veredicto** cuando hay tolerancia. Antes era solo informativo. Se compara
punto a punto el retardo de grupo **suavizado al 1 %** de los puntos (`group_delay`, el de las tablas del
certificado), de S21 y de S12. El resultado es la entrada «Retardo de grupo (retardo nominal ± tolerancia)»
(unidad ns, margen = t − |τ − τ₀|). Sin retardo nominal (ni velocidad) o sin longitud, no se evalúa y lo dice.
La plantilla `cable_sucoflex_118` del ejemplo lo usa: 12,9 ns ± 0,5 ns.

![Criterios de aceptación de la plantilla: pérdida de inserción, VSWR y retardo de grupo con sus unidades](capturas/v15/41d_criterios_plantilla.png)

## 6. La especificación en el ensayo

`CableSpecification` (`procedures/cable_specs.py`):

    A(f) = (K1·√(f/u) + K2·(f/u)) · L/L_ref                fórmula
    A(f) = a_banda(f) · L/L_ref                            tabla en escalón (NaN por encima de la última banda)
    IL_max(f) = A(f) + t_IL      t_IL = t o t·L/L_ref
    τ₀ − t_τ ≤ τ_g(f) ≤ τ₀ + t_τ      t_τ = t o t·L/L_ref

- **Registro** (`especificacion_cable`): `tipo_especificacion`, `atenuacion_bandas`, `tolerancia_il_unidad` y,
  con retardo, `retardo_nominal_ns`, `tolerancia_retardo`, `tolerancia_retardo_unidad`, `retardo_min_ns` y
  `retardo_max_ns`.
- **Resultados por sentido** (`procedures/cable_results.py`): llevan los límites del retardo, el margen
  `margen_retardo_grupo_ns` y, en el CSV `_fwd_rev`, las columnas de límite inferior y superior.
- **Certificado**: el contexto añade `tolerancia_retardo`, `cable.tipo`, `cable.tabla` y, por fila,
  `r.limite_retardo` (la plantilla de Word del laboratorio no los usa).
- **Gráfica**: en «Retardo de grupo (ns)» se dibujan τ₀ ± t como líneas discontinuas.

Los algoritmos están también en `docs/10` (§ 5.4).

## 7. API

```python
from calelektra.procedures.cable_specs import cable_delay, cable_specification

delay = cable_delay({"retardo_ns_m": 4.3, "longitud_m": 3.0})            # τ₀ = 12,9 ns
spec = cable_specification(
    {"tipo_especificacion": "tabla", "atenuacion_bandas": "0,16 hasta 1 GHz; 0,41 hasta 6 GHz",
     "longitud_normalizacion_k": "1 m", "longitud_m": 3.0},
    0.1, None, None, insertion_loss_tolerance_unit="dB/ud",
    delay=delay, delay_tolerance=0.1, delay_tolerance_unit="ns/ud",
)
spec.nominal_attenuation(f); spec.max_insertion_loss(f); spec.delay_limits()   # (12,6, 13,2) ns
spec.evaluate(f, s, ("S11", "S21", "S12", "S22"))                               # las entradas del veredicto
```

## 8. Bibliotecas anteriores

Al cargarla, una biblioteca con la categoría `cable_coaxial` lee lo antiguo como suyo (§ 1). Para llevar una
biblioteca de 0.14 a 0.15 de forma permanente:

    python tools/migrar_cable_coaxial.py <biblioteca>

`catalog/migration.py` (`migrate_cable_categories`) copia antes cada fichero que cambia en
`<biblioteca>/copia_antes_de_0.15/`, y después:

1. pone la categoría `cable_coaxial` (la de la biblioteca de ejemplo) y quita `cable` y `cable_medida`;
2. pasa los grupos y los modelos a `cable_coaxial` y quita los campos obsoletos. El VSWR máximo de un cable de
   medida pasa a VSWR de cada conector (|Γ|/2 cada uno: el mismo VSWR ensamblado), y sus pérdidas máximas, a una
   tabla de una banda en dB/m con su longitud;
3. da a cada modelo sin grupo el de su fabricante («Cables <fabricante>»); conviene revisarlos;
4. copia la longitud de cada modelo a sus cables (inventario y EUT) que no la tienen;
5. renombra las categorías de los roles y los caminos de las plantillas de setup.

Si ya está migrada, no hace nada.

En la biblioteca de ejemplo, los cables de medida tienen sus grupos: `sainty_8536` (estabilidad y tabla de
4,44 dB/m) y `cable_medida_generico`. Las longitudes están en los cables (`CAB-PT-*`, los EUT).
