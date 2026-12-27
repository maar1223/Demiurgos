# Matriz de soporte — instalación de Demiurgos

> Fuente de verdad de las plataformas soportadas por el instalador de un solo
> comando. Deriva de la decisión **#3579** (matriz achicada) y del contrato de
> layout congelado en `docs/architecture/INSTALL_LAYOUT.md`.
>
> Estado: **decidida**. **macOS está pausado por ahora** (2026-12-27): no hay
> una máquina de pruebas disponible y su empaquetado de release y jobs de CI
> quedaron desactivados para no publicar artefactos sin verificar ni frenar los
> releases. El código conserva la rama macOS del instalador.

## Lo que soportamos

| Plataforma | Arquitectura | Requisito mínimo |
|---|---|---|
| Windows 10 / 11 | x86_64 | — (rutas largas habilitadas) |
| Linux | x86_64 / aarch64 | **glibc ≥ 2.28** |

En **todos** los sistemas soportados funciona el paquete completo: la
aplicación, el servidor de la interfaz y el **importador de documentos
`.docx` / `.pdf`**. No hay funciones que aparezcan o desaparezcan según el
sistema.

## Instalador por sistema

| Plataforma | Instalador oficial |
|---|---|
| Windows | Un único archivo `.exe` (`Demiurgos-Instalador-<versión>.exe`), sin internet |
| Linux | Un único archivo `.run` por arquitectura (`Demiurgos-Instalador-<versión>-linux-x86_64.run` / `-linux-aarch64.run`), sin internet |

La ruta por canal (`install.sh`) sigue disponible en Linux como alternativa
avanzada; requiere `git` y `minisign`.

## Lo que NO soportamos

| Plataforma | Motivo | Qué hace el instalador |
|---|---|---|
| **macOS** (cualquier versión, incluido Apple Silicon e Intel) | soporte **pausado por ahora**: no hay máquina de pruebas disponible y su empaquetado de release y CI quedaron desactivados | no se publican artefactos para macOS; la vía por canal conserva la rama macOS en el código, sin soporte ni garantía |
| Linux **musl / Alpine** | el conjunto de dependencias obligatorias no resuelve sin compilador | frena con el mensaje explícito de no soportado |
| Linux con **glibc < 2.28** | ídem | frena nombrando el piso de glibc |

## Mensajes de rechazo (textuales)

El instalador no falla a mitad de camino: dice exactamente por qué.

```
error: Intel Macs are not supported: Demiurgos requires macOS on Apple Silicon
       (arm64). Manual install alternative: run Demiurgos from source on this
       machine — see the installation guide
error: macOS 13 or newer is required (found 12.7); upgrade macOS and re-run —
       or use the manual install alternative from the installation guide
error: musl/Alpine is not supported: the wheels-only install cannot satisfy the
       dependency closure on musl. Manual install alternative: use a glibc-based
       Linux distribution, or run Demiurgos from source — see the installation guide
error: glibc 2.28 or newer is required (found 2.27); ...
```

## Por qué es una lista corta

Cada sistema que prometemos tiene que servir **entero**. Cuando el conjunto de
dependencias obligatorias no resuelve sin compilador en una plataforma, esa
plataforma queda afuera en lugar de entregar una instalación a medias. Ampliar
esta matriz es una decisión explícita del Autor, no un efecto secundario.

## Vía manual (sistemas no soportados)

Quien esté en una plataforma no soportada puede ejecutar Demiurgos desde el
código fuente con su propio Python. Esa vía **no** la cubre el instalador de un
comando y **no** recibe soporte oficial; está documentada como salida honesta,
no como alternativa equivalente.
