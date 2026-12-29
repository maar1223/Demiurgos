<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/banner-dark.png">
    <img src="docs/readme/banner-light.png" width="100%" alt="Demiurgos — Todo tu mundo ficticio en un solo lugar.">
  </picture>
</p>

<p align="center">La plataforma local para escribir, organizar y conectar el lore de cualquier universo.<br>Tus archivos, tu criterio, tu canon.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licencia-MIT-D8BE98?style=for-the-badge&amp;labelColor=12110F" alt="Licencia MIT"></a>
  <img src="https://img.shields.io/badge/Estado-Beta-FF7F11?style=for-the-badge&amp;labelColor=12110F" alt="Estado beta">
  <img src="https://img.shields.io/badge/Local--first-524F56?style=for-the-badge&amp;labelColor=12110F" alt="Local-first">
</p>

<p align="center"><a href="README.en.md">English version</a></p>

**Demiurgos** es una aplicación web que se instala en tu computadora y se abre en el navegador. Te ayuda a escribir, ordenar y conectar todo lo que pertenece a un mundo ficticio: personajes, lugares, historia, reglas, referencias y esas ideas que todavía no sabes dónde van.

No hace falta saber programar. Tus mundos viven en una carpeta tuya, como archivos **Markdown** (formato **OKF**), y la aplicación funciona sin conexión.

> **Demiurgos está en beta y en desarrollo activo.** Es gratuito, su código es abierto bajo licencia MIT y se sostiene con la comunidad.

---

## En 30 segundos

- **Qué es:** una aplicación local para escribir y ordenar el lore de cualquier mundo ficticio.
- **Qué incluye:** wiki y editor, grafo de relaciones, importador de documentos, asistente de IA y tres talleres gratuitos.
- **Qué la hace distinta:** la IA propone y tú apruebas cada cambio; nada se guarda como canon sin tu decisión.
- **Quién manda:** tus mundos son archivos tuyos en tu computadora. Puedes cambiarlos, copiarlos y respaldarlos.
- **Cuánto cuesta:** nada. Todo es gratuito; el código es MIT.

---

## Así se ve

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/screenshot-world-dark.png">
    <img src="docs/readme/screenshot-world-light.png" width="860" alt="Vista de un mundo en Demiurgos: Lore, Personajes, Referencias y Relaciones y Canon">
  </picture>
</p>

<p align="center"><sub>Vista de un mundo: Lore, Personajes, Referencias y Relaciones y Canon. La interfaz tiene modo claro y oscuro.</sub></p>

---

## Los tres talleres

Demiurgos se organiza en **talleres**: espacios de trabajo con una intención propia. Hoy hay tres y todos son gratuitos.

| Taller | Para qué sirve | Lo que puedes hacer |
| --- | --- | --- |
| **Taller de Mundo** | El espacio donde vive tu mundo. | Escribir y editar fichas de **Lore**, **Personajes** y **Referencias**; explorar el grafo y **Relaciones y Canon**; importar documentos; crear personajes con la creación guiada; exportar fichas a PDF. |
| **Taller de Ideas** | Un banco global para lo que todavía no tiene mundo. | Guardar personajes, relaciones, ambientaciones, tramas y conceptos con tipo, etiquetas y estado; buscarlos; materializarlos en cualquier mundo con vista previa y relaciones propuestas. |
| **Taller de Herramientas** | Tu biblioteca de metodologías creativas. | Crear tus propias skills conversando con el Co-creador, publicarlas en la biblioteca, activarlas por mundo e importar, exportar o comparar versiones. |

### Taller de Ideas: una idea en cualquier momento

El **Taller de Ideas** es un banco global, sin mundo activo: guarda todo lo que se te ocurra antes de decidir a qué universo pertenece. Y puedes capturarlo desde donde estés con **tu propio bot privado de Demiurgos en Telegram**.

1. **Creas tu bot.** Creas tu propio bot de Demiurgos en Telegram y lo vinculas a tu instalación. No es un bot compartido: es tuyo.
2. **Envías un mensaje.** Escribes la idea sin abrir la aplicación y sin elegir un mundo.
3. **Queda en tu Taller de Ideas.** La idea entra a tu banco con su tipo, etiquetas y estado, lista para buscar, editar o materializar.

La captura por Telegram es opcional y necesita conexión a internet. Cuando una idea madura, la materializas en el mundo que elijas: ves una vista previa y las relaciones propuestas antes de crear la ficha.

---

## Tú decides qué es canon

El **Asistente de Demiurgos** puede buscar entidades, leer fichas, proponer ediciones, sugerir relaciones y trabajar con documentos `.docx`, `.pdf` e imágenes que le adjuntes. Cuando algo implica escribir, te muestra exactamente qué cambiaría (un **diff**) y no se guarda hasta que lo apruebas.

También puede proponer **crear carpetas y mover o renombrar archivos `.md`** dentro de un mundo: revisas una vista previa de la estructura resultante y nada se mueve hasta que la apruebas. El cambio se aplica de forma atómica, actualiza el orden de la sección y el grafo, y puedes deshacerlo desde la misma revisión.

**Un ejemplo concreto.** Pides un cambio en una ficha: el asistente propone el texto, ves el diff y, al aprobar, Demiurgos calcula una huella SHA-256 del contenido exacto. Si el archivo cambia aunque sea una coma antes de guardar, la huella ya no coincide y la escritura se rechaza. La confirmación es de un solo uso; el servidor local es el único que escribe.

**Así viaja un cambio:**

```mermaid
flowchart LR
    A["Pides un cambio"] --> B["La IA propone"]
    B --> C["Ves el diff"]
    C -->|Apruebas| D["Huella SHA-256 + token de un solo uso"]
    C -->|Rechazas| E["No se escribe nada"]
    D --> F["El servidor local escribe"]
    F --> G["El grafo se actualiza"]
```

- **La IA no escribe tus archivos.** Propone; la propia aplicación valida y escribe solo lo que apruebas.
- **La IA no otorga permisos.** No puede activar una escritura ni decidir qué es canon por su cuenta.
- **Es opcional.** Puedes usar la wiki, el editor, el grafo, el importador, los talleres y la bóveda sin configurar ningún asistente. Si lo activas, eliges proveedor y modelo —local (Ollama, LM Studio) o remoto compatible—; cambiarlo no toca tus archivos ni tus reglas.
- **Recuerda tu mundo.** El asistente tiene memoria propia por mundo (hechos, preferencias y relaciones) en una base local.
- **Si algo falla, no escribe.** Si el proveedor falla o devuelve una respuesta inválida, no se realiza ninguna escritura: te muestra el motivo y puedes reintentar.

---

## Tus archivos y tu privacidad

Demiurgos corre en tu equipo y se abre en `http://127.0.0.1:8000`. No hay una cuenta en la nube obligatoria ni un servidor que deba estar encendido para trabajar.

- **Tus mundos son carpetas.** Viven en `Documentos/Demiurgos` (o la carpeta que elijas en el onboarding), como archivos Markdown con un encabezado YAML (**formato OKF**). Puedes cambiarla desde la app, copiarla a otro disco o respaldarla con el servicio de sincronización que uses.
- **Bóveda local.** Una cuenta local protege la instalación. La contraseña es opcional; las palabras clave de recuperación (estilo EFF) se muestran una sola vez. La aplicación, la wiki, el grafo, los talleres y la bóveda funcionan sin conexión.
- **Papelera e historial.** Lo que borras va a una papelera de 30 días por archivo y por mundo; el historial guarda versiones anteriores y permite restaurarlas. Importar y sincronizar guardan respaldos antes de escribir.
- **Respaldo y restauración.** Eliges una carpeta de respaldo local (detecta proveedores sincronizados como Google Drive, OneDrive o iCloud) y ejecutas copias cuando quieres; la restauración se previsualiza antes de aplicar.
- **Actualizaciones sin sorpresas.** La barra superior muestra la versión instalada y consulta el canal elegido al abrir y al recuperar el foco para avisarte si hay una actualización disponible; instalar siempre requiere tu confirmación. También puedes buscar actualizaciones a mano desde **Configuración → Actualizaciones** (canal Recomendado o Anticipado). La versión instalada nunca se bloquea; si necesitas reparar o reinstalar, volver a ejecutar el instalador también repara o actualiza sin duplicar nada.
- **Qué sale de tu equipo.** Solo lo que tú decidas: la consulta de versión del canal de actualizaciones, la instalación que confirmes, los informes de error que envíes, la captura de ideas por Telegram que actives con tu propio bot y el contexto acotado que reciba el proveedor de IA que configures. Demiurgos no tiene un servicio en la nube que reciba tu mundo.
- **Interfaz en español e inglés**, con tema claro y oscuro. El idioma de la interfaz, la conversación y el contenido se configuran por separado.

---

## Hoy sí, hoy no y qué está en evaluación

**Hoy sí.** Wiki y editor con historial y papelera; grafo de entidades y Relaciones y Canon; importador de Word, PDF, Markdown y Notion; Asistente de Demiurgos; creación guiada de personajes; talleres de Mundo, Ideas y Herramientas; captura de ideas por tu bot privado de Telegram; bóveda local; respaldo y restauración; exportación de una ficha o idea a PDF y a DOCX; exportación de un mundo entero a un solo documento Word (.docx) con conexiones internas entre fichas; proveedores de IA locales (Ollama, LM Studio) o remotos compatibles; interfaz en español e inglés; tema claro y oscuro.

**Hoy no.** Colaboración multiusuario; plantillas específicas por sistema de juego; exportación de un mundo entero a PDF; despliegue remoto o en VPS; macOS (por ahora sin soporte) y Linux musl / Alpine.

**En evaluación.** Rendimiento del importador con miles de notas y consumo de recursos: todavía no hay mediciones públicas. Las extensiones se priorizan según las peticiones de la comunidad, sin fechas comprometidas.

---

## ¿Reemplaza a Obsidian o Notion?

No. Si ya tienes un flujo que funciona, Demiurgos no te obliga a migrar: tus archivos siguen siendo Markdown en tu carpeta. Aporta un flujo de canon alrededor de ellos: importación ordenada, grafo de entidades, conflictos estructurales y propuestas de IA que apruebas. Si tu mundo vive en Word o Notion, el importador es la puerta de entrada; si ya trabajas cómodo en Markdown puro, úsalo si necesitas ese control extra.

---

## Instalar Demiurgos

Se instala en tu carpeta de usuario y se abre en el navegador. **No necesitas Python, Node ni compilador.** En Windows y Linux la instalación es un único archivo que ya trae todo lo necesario: `.exe` en Windows y `.run` en Linux. No hay que preparar herramientas ni hace falta internet durante la instalación. El instalador de Demiurgos no pide administrador para instalar; en Windows la primera vez aparece un único aviso de administrador (UAC) solo para activar las rutas largas del sistema, que vienen desactivadas de fábrica.

Hoy **macOS no está soportado**: no hay una máquina de pruebas disponible y su instalación quedó pausada. El código conserva la rama de macOS, pero no se publican artefactos ni se da soporte.

Los instaladores de Windows y Linux y el script del canal son públicos y legibles: verifican firmas y checksums antes de ejecutar nada.

| Sistema | ¿Funciona? |
| --- | --- |
| Windows 10 / 11, 64 bits | Sí |
| Linux 64 bits (x86_64 o ARM64), glibc 2.28 o superior | Sí |
| macOS (por ahora sin soporte), Linux musl / Alpine | No |

### Verificación de firmas (opcional, recomendada)

Los instaladores `.exe` y `.run`, además del SHA-256, se publican **firmados con
[Minisign](https://jedisct1.github.io/minisign/)**. La clave pública del Autor es:

```text
RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE
```

Está publicada aquí, en el repositorio de código, **independiente del canal de
descargas**: si el canal llegara a ser comprometido, no podría cambiar esta clave
sin que la diferencia se note. Para verificar un instalador:

```bash
# Descarga el binario y su firma (.minisig) desde la página de releases, y luego:
minisign -Vm Demiurgos-Instalador-<versión>-linux-x86_64.run \
  -P "RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE"
```

Debe imprimir `Signature and comment signature verified`. Si no verifica, **no
ejecutes el archivo**: pudo haber sido alterado en el camino.

### 1. Prepara `git` y `minisign` (solo ruta por canal)

**Windows y Linux** no necesitan este paso con su instalador: el `.exe` y el `.run` incluyen todo. La ruta por canal (abajo) sí necesita `git` y `minisign`.

**Linux (ruta por canal)**

```bash
# Debian / Ubuntu
sudo apt install git minisign
# Fedora: sudo dnf install git minisign
# Arch:   sudo pacman -S git minisign
```

### 2. Instala Demiurgos

Los instaladores oficiales se descargan desde la página de instalación y llevan la versión en el nombre para que puedas distinguir dos versiones a simple vista:

- Windows: `Demiurgos-Instalador-<versión>.exe`
- Linux x86_64: `Demiurgos-Instalador-<versión>-linux-x86_64.run`
- Linux ARM64: `Demiurgos-Instalador-<versión>-linux-aarch64.run`

También están en la [última versión publicada](https://github.com/maar1223/demiurgos-releases/releases/latest), cada uno con su SHA-256 al lado.

**Windows 10/11** — descarga y ejecuta el instalador oficial:

[Descargar Demiurgos para Windows](https://demiurgos.app/instalar/)

Es un único archivo `.exe` (unos 335 MB) con todo incluido: no hace falta internet durante la instalación. Hacé doble clic, seguí los pasos del asistente y mira el progreso real de la extracción. Al terminar, Windows pide un único aviso de administrador para activar las rutas largas. Todavía no tiene firma Authenticode: es normal que Windows o el navegador avisen; elegí «Conservar» o «Más información → Ejecutar de todas formas». Sí tiene firma **Minisign** del Autor: se publica `Demiurgos-Instalador-<versión>.exe.minisig` junto al SHA-256, y puedes verificarla como se explica arriba.

**Linux 64 bits** — descarga y ejecuta el instalador oficial:

[Descargar Demiurgos para Linux](https://demiurgos.app/instalar/)

Es un único archivo `.run` con todo incluido: no hace falta internet, ni `git`, ni `minisign`, ni Python, ni permisos de administrador. Dale permiso de ejecución y ábrelo desde una terminal:

```bash
chmod +x Demiurgos-Instalador-<versión>-linux-x86_64.run
./Demiurgos-Instalador-<versión>-linux-x86_64.run
```

En ARM64 usá `Demiurgos-Instalador-<versión>-linux-aarch64.run`. Instala en `~/.demiurgos` (o en la carpeta que indiques con `DEMIURGOS_HOME`) y crea el acceso en el menú de aplicaciones y en el escritorio. Igual que el `.exe`, no tiene firma de código de plataforma, pero sí firma **Minisign** del Autor: se publica `Demiurgos-Instalador-<versión>-linux-x86_64.run.minisig` junto al SHA-256, y puedes verificarla como se explica arriba.

**Ruta por canal (Linux/Windows avanzado)**

```bash
curl -fsSL https://raw.githubusercontent.com/maar1223/demiurgos-releases/main/install.sh | bash
```

> El one-liner es comodidad: ejecuta `install.sh` **antes** de verificarlo, con lo
> que confías en HTTPS y en el canal para ese primer archivo. Para verificar antes
> de ejecutar, descarga `install.sh`, comprueba su SHA-256 contra el manifiesto
> firmado (`SHA256SUMS` + `SHA256SUMS.minisig`) y recién entonces ejecútalo.

El instalador por canal verifica las firmas y los checksums de todo lo demás antes de ejecutar nada. Tarda unos minutos según tu conexión; no cierres la ventana. En Linux requiere `git` y `minisign`; el archivo `.run` no necesita ninguno de los dos.

### 3. Abre Demiurgos

| Sistema | Cómo abrirlo |
| --- | --- |
| **Linux** | Menú de aplicaciones → **Demiurgos**. Se abre el navegador. |
| **Windows** | Menú Inicio → **Demiurgos**. Se abre el navegador. |

La aplicación queda en `http://127.0.0.1:8000`; si el navegador no se abre solo, entra a esa dirección a mano.

Al abrirla por primera vez, el **onboarding** te guía para elegir el idioma, la carpeta de tus mundos y crear un mundo nuevo o importar uno existente. Puedes configurar el asistente de IA ahora o más tarde, desde el Perfil. Las instalaciones que ya existen nunca vuelven al onboarding.

**Primeros pasos:** crea un mundo vacío o importa un mundo existente (Markdown, Word `.docx`, PDF o exportaciones de Notion; el flujo es subir → analizar en solo lectura → revisar → aprobar → ejecutar). Después entra a la wiki, abre una ficha y empieza a escribir. Si quieres, prueba el asistente en el panel lateral o guarda una idea en el Taller de Ideas.

<details>
<summary><b>Actualizar, desinstalar, cambiar la carpeta de datos o resolver problemas</b></summary>

**Actualizar.** La barra superior te avisa cuando hay una versión nueva en el canal que elegiste; ábrela y pulsa **Instalar y reiniciar**. También puedes buscar actualizaciones a mano en **Configuración → Actualizaciones** (canal Recomendado o Anticipado). Nada se instala sin tu confirmación. Si prefieres reparar la instalación o reinstalar, volver a ejecutar el mismo comando de instalación también repara o actualiza sin duplicar nada.

**Desinstalar.** Abre **Configuración → Desinstalar** y confirma. El desinstalador detiene la aplicación, desactiva el arranque automático y borra el programa, el estado local, los accesos directos y el menú de inicio. Tus mundos quedan intactos en `Documentos/Demiurgos` por defecto; marca la casilla de borrado de datos (o usa `--delete-data`) solo si quieres borrarlos. También está disponible desde la línea de comandos y, en Windows, en Configuración → Aplicaciones instaladas.

```bash
# Linux
~/.demiurgos/current/scripts/start-demiurgos.sh uninstall
# Sin preguntas: --yes   ·   Borrar también los mundos: --delete-data
```

```powershell
# Windows
& "$env:LOCALAPPDATA\Demiurgos\current\scripts\start-demiurgos.ps1" uninstall
# Sin preguntas: -Yes   ·   Borrar también los mundos: -DeleteData
```

Si reinstalas después, Demiurgos detecta los mundos que quedaron y te pregunta si usar esos datos o empezar de cero en otra carpeta.

**Cambiar la carpeta de datos.** Usa `--data-root RUTA` al instalar, o el ajuste dentro de la aplicación.

**Si algo falla.** Los registros están en `~/.demiurgos/logs/` (Linux) o `%LOCALAPPDATA%\Demiurgos\logs\` (Windows). Revisa la [guía de instalación completa](docs/install/ONE_SCREEN_GUIDE.md) y la [matriz de sistemas soportados](docs/install/SUPPORT_MATRIX.md). Para pedir ayuda, en Linux puedes generar un diagnóstico con `~/.demiurgos/current/scripts/collect-diagnostics.sh`; en Windows, adjunta los registros y usa **Configuración → Reporte de errores** dentro de la aplicación.

</details>

---

## Gratis, abierto y en comunidad

Demiurgos es **gratuito** y su código es abierto bajo **licencia MIT** ([LICENSE](LICENSE)). Puedes usar, estudiar, modificar y compartir el software, incluso en proyectos propios. No hay versiones de pago, licencias por módulo ni funciones bloqueadas.

El proyecto se sostiene con la comunidad, no con el software:

- **Comunidad en Skool.** Contenido inédito, un espacio para creadores de mundos y acompañamiento directo del autor para quienes usan la herramienta.
- **Canal de YouTube.** Información gratuita sobre Demiurgos para que más gente lo use, aporte ideas para su desarrollo y mantenimiento, y reporte errores.
- **Talleres futuros.** Se definen con las peticiones de la comunidad, registradas en GitHub Issues. Si la comunidad no los necesita o no los pide, no se programan; si los pide, se construyen y son gratuitos.

El registro público de errores y peticiones vive en [GitHub Issues](https://github.com/maar1223/Demiurgos/issues); Skool y YouTube son espacios de comunidad y formación, no el único archivo del proyecto.

¿Encontraste un bug o tienes una idea? Puedes enviar un reporte desde **Configuración → Reporte de errores** o abrir un issue en [GitHub](https://github.com/maar1223/Demiurgos/issues). Las ideas y peticiones de la comunidad definen qué se construye después.

<details>
<summary><b>Para desarrolladores y configuración avanzada</b></summary>

Demiurgos se ejecuta como aplicación local en `127.0.0.1`; el despliegue remoto o en VPS está fuera del alcance del MVP.

**Trabajar desde el código**

```bash
git clone https://github.com/maar1223/Demiurgos.git
cd Demiurgos
python3 -m venv .venv
.venv/bin/pip install -r src/tools/demiurgos-suite/requirements.txt
cd frontend && npm install && cd ..
./scripts/start-demiurgos.sh start
```

Pruebas: `pytest src/tools/demiurgos-suite/wiki/tests/` y `cd frontend && npm test`.

**Configuración por variables de entorno**

No hace falta un `.env` para la bóveda. Las variables más útiles:

| Variable | Valor por defecto | Para qué |
| --- | --- | --- |
| `DEMIURGOS_LANGUAGE` | `es` | Idioma de la interfaz. |
| `DEMIURGOS_API_PORT` / `DEMIURGOS_GATEWAY_PORT` | `8000` / `8642` | Cambiar si el puerto está ocupado. |
| `DEMIURGOS_AUTH_MODE` | `local-dev` | `local-dev` (sesión local) o `credentials` (bóveda con contraseña). |
| `DEMIURGOS_TEXT_PROVIDER` / `DEMIURGOS_TEXT_ENDPOINT` / `DEMIURGOS_TEXT_MODEL` | opencode-go | Proveedor del asistente. |
| `DEMIURGOS_DATA_ROOT` | `Documentos/Demiurgos` | Carpeta de datos (no escribe el puntero; usa `--data-root` para que sea permanente). |

El detalle completo está en [`.env.example`](.env.example).

**Documentación técnica**

- [Constitución de la plataforma](docs/architecture/demiurgos-platform.md)
- [Contenido vs. estado](docs/architecture/CONTENT_AND_STATE.md)
- [Guía de instalación detallada](docs/install/ONE_SCREEN_GUIDE.md)
- [Matriz de soporte](docs/install/SUPPORT_MATRIX.md)
- [Publicación y versionado](docs/RELEASING.md)

</details>

---

<p align="center">
  Hecho por <a href="https://github.com/maar1223">@maar1223</a><br>
  <a href="LICENSE">Licencia MIT</a> · <a href="README.en.md">English version</a>
</p>

<p align="center"><em>«No asumir nada. Si tienes dudas, busca el contexto en el proyecto.»</em></p>
