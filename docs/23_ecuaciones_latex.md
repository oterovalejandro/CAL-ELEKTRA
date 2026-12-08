# 23 · Ecuaciones en LaTeX

Versión 0.22. CAL-ELEKTRA tiene su propio **compilador de LaTeX** para las fórmulas del laboratorio (`core/latex.py`): una fórmula se escribe en LaTeX, como en Word o en un artículo, y el programa la entiende. No hace falta instalar TeX.

La primera fórmula que lo usa es la **relación V/I de una sonda de corriente** en función de la frecuencia (docs/22 §2). La del Pearson del informe LE1737:

```latex
0.1 \cdot \frac{f}{\sqrt{f^{2}+1^{2}}} \cdot \frac{1}{\sqrt{1+\left(\frac{f}{20\cdot10^{6}}\right)^{2}}}
```

## 1. Qué hace con una fórmula

`parse_latex(texto)` compila la fórmula en un árbol (`Equation`). Con ese árbol el programa:

| Para | Cómo | Dónde se usa |
|---|---|---|
| Evaluarla | `Equation.evaluate(f=…)`, con números o con vectores de numpy | La curva nominal de la sonda en cada frecuencia medida |
| Escribirla en Word | `Equation.omml()` y `office_math(latex)`: una ecuación de Office Math (OMML) en Cambria Math, como las de los informes del laboratorio | Los certificados (`{{r ecuacion_v_i }}`, `{{r ecuacion_il }}`) |
| Verla | `Equation.latex()`: la misma fórmula, reescrita desde el árbol; `render_png` la dibuja con el *mathtext* de matplotlib | La vista previa de los formularios: se ve lo que el programa ha entendido |
| Escribirla como texto | `Equation.text()`: «0.1·f/√(f²+1²)·1/√(1+(f/(20·10⁶))²)» | Los registros, los resúmenes y los avisos |

La vista previa sale de la fórmula **reescrita desde el árbol**, no del texto escrito. Si el programa ha entendido otra cosa (una potencia aplicada a otro término, un producto implícito…), se ve en la vista previa.

## 2. Lo que se puede escribir

Es el subconjunto de las fórmulas de ingeniería:

- **Números**: con punto o coma decimal (`0.5`, `0,5` y `0{,}5`, la coma de LaTeX en español).
- **Variables**: de una letra (`f`, `x`…), con subíndice si hace falta (`f_{c}`). Dos letras juntas son un producto (`a b` = a·b).
- **Operaciones**:
  - `+`, `-`, `\cdot`, `\times`, `*`, `/`, `\div`;
  - la yuxtaposición, que es un producto (`2\pi f`);
  - potencias `^{…}` y subíndices `_{…}`.
- **Fracciones y raíces**: `\frac{…}{…}` (y `\dfrac`, `\tfrac`, `\cfrac`), `\sqrt{…}` y `\sqrt[n]{…}`.
- **Agrupar**:
  - paréntesis `( )`, corchetes `[ ]`, llaves `\{ \}` y barras `| |` (valor absoluto);
  - `\left … \right` para delimitadores que se ajustan a su contenido;
  - `{…}` solo agrupa.
- **Funciones**:
  - `\log` es **decimal**, como el «20·log(…)» de la electrónica; `\log_{n}` en cualquier base;
  - `\lg`, `\ln` (neperiano), `\exp`;
  - `\sin`, `\cos`, `\tan`, `\arcsin`, `\arccos`, `\arctan`;
  - `\sinh`, `\cosh`, `\tanh`.
- **Constantes**: `\pi` y `\mathrm{e}`.
- **Espacios** (no cambian nada): `\,`, `\;`, `\:`, `\!`, `\quad`, `~`.
- **Nombres y unidades**: `\mathrm{…}`, `\text{…}` y `\operatorname{…}` se escriben en redonda y nunca se evalúan: `\mathrm{dB}`, `\mathrm{V/I}`.
- **Un solo `=`**: lo que va antes es el nombre de la magnitud (`\mathrm{V/I} = …`). Se escribe y no se evalúa.
- **`$…$` alrededor**: se admite y se quita.

Lo que no admite (por ahora):

- sumatorios e integrales (`\sum`, `\int`);
- funciones a trozos (`cases`) y matrices;
- variables de más de una letra sin subíndice.

Un número grande se escribe como en los informes del laboratorio: `20\cdot10^{6}` (20 MHz). `latex_number(20e6)` da ese texto.

## 3. Errores

Una fórmula que no se puede compilar da un `LatexError` con un mensaje en español y la **posición** donde falla (`LatexError.position`, desde 0):

| Fórmula | Error |
|---|---|
| `\frac{1}{` | la fórmula termina antes de tiempo: falta un número, una variable o «(» (carácter 10) |
| `\foo{x}` | comando desconocido «\foo» (carácter 1) |
| `(1+2` | falta «)»: se encuentra el final (carácter 5) |
| `1 = 2 = 3` | solo puede haber un «=» (carácter 7) |

Al evaluar:

- una variable sin valor da su error: «variable «f» desconocida: la fórmula solo puede usar «x»»;
- un texto (`\mathrm{V/I}`) fuera del nombre también: no es un número.

En la sonda, una fórmula que no compila o que no da un valor positivo en el rango del modelo es un aviso del ensayo (`ensayo.especificacion`), y entonces no se evalúa.

## 4. En los formularios

`gui/latex_input.py`, `LatexEdit`:

- el campo de texto, en monoespaciada;
- una **paleta** con lo más usado, que inserta el comando y deja el cursor en su primer argumento: fracción, raíz, potencia, producto, paréntesis ajustables, logaritmo decimal, potencia de 10 y π;
- la **vista previa**, que se compila 250 ms después de dejar de escribir;
- una línea con lo que da la fórmula o con el error y dónde está (también en el *tooltip* del campo; `move_cursor_to_error` lleva el cursor allí).

Quien lo usa le dice qué variables admite (`variables`; las demás son un error) y qué enseñar con la fórmula compilada (`describe`).

En el modelo de una sonda (`gui/probe_spec.py`, `ProbeSpecCard`), la línea enseña la relación V/I en el inicio, el centro logarítmico y el final del rango del modelo; debajo va la pérdida de inserción nominal en esas frecuencias.

![El modelo de una sonda: su relación V/I como fórmula de f, con la vista previa y lo que da en su rango](capturas/v22/99_modelo_sonda.png)

## 5. En los certificados

La plantilla de Word lleva `{{r ecuacion_il }}` en un párrafo centrado. docxtpl inserta tal cual el XML de un objeto `OfficeMath` (`office_math(latex)`), así que la ecuación queda como una ecuación de Word, que se puede editar en Word. Todas las plantillas de Word declaran el espacio de nombres `m:` de Office Math.

Para ver las ecuaciones de un .docx en LibreOffice hace falta su módulo de fórmulas (`libreoffice-math`). Al importarlas, LibreOffice escribe en cursiva los nombres en redonda; Word los respeta (`m:sty p`).

![Los criterios del certificado de una sonda: la relación V/I y la pérdida de inserción, como ecuaciones de Word](capturas/v22/93_certificado_sonda.png)

## 6. API

| Qué | Dónde |
|---|---|
| Compilar | `core/latex.py`: `parse_latex`, `Equation` (`evaluate`, `variables`, `latex`, `text`, `omml`), `LatexError` (`position`), `normalize`, `tokenize` |
| Word | `office_math`, `OfficeMath` (`{{r … }}` de docxtpl) |
| Vista previa | `render_png` (matplotlib, sin TeX) |
| Números | `latex_number` |
| Campo de los formularios | `gui/latex_input.py`: `LatexEdit`, `SNIPPETS` |
| Sonda | `procedures/probe.py`: `compile_formula`, `legacy_formula`, `ProbeSpecification.v_i_latex`, `.il_latex`; `procedures/probe_report.py`: `declared_ratio`; `gui/probe_spec.py`: `ProbeSpecCard` |
| Tests | `tests/test_latex.py` |
