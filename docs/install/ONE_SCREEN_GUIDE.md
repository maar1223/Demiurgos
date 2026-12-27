# Guía de una pantalla — instalar Demiurgos

## Antes de empezar

- **Windows** usa un único instalador `.exe` que ya incluye todo: no necesitas
  terminal ni preparar herramientas.
- **Linux y macOS** necesitan una terminal abierta y preparar **`git`** y
  **`minisign`** una sola vez (abajo).
- **No** hace falta ser administrador para instalar, ni tener Python, ni Node,
  ni compilador. En Windows puede aparecer **un único aviso de administrador**
  la primera vez, solo para activar las rutas largas del sistema.
- Sistemas soportados: ver [`SUPPORT_MATRIX.md`](SUPPORT_MATRIX.md).

## Prepara `git` y `minisign` (Linux y macOS)

**Linux:**

```bash
sudo apt install git minisign      # Debian / Ubuntu
# Fedora: sudo dnf install git minisign
# Arch:   sudo pacman -S git minisign
```

**macOS:**

```bash
# Si no tienes Homebrew:
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install git minisign
```

## Linux y macOS

```bash
curl -fsSL https://raw.githubusercontent.com/maar1223/demiurgos-releases/main/install.sh | bash
```

## Windows

Descarga el instalador oficial (un único archivo `.exe` de unos 335 MB con
todo incluido; la instalación no necesita internet):

[Descargar Demiurgos para Windows](https://github.com/maar1223/demiurgos-releases/releases/latest/download/Demiurgos-Instalador.exe)

Hacé doble clic en `Demiurgos-Instalador.exe` y seguí el asistente. La barra
muestra el progreso real de la extracción y el tiempo transcurrido.

> **Aviso de administrador (solo la primera vez).** Windows 10/11 viene con las
> rutas largas desactivadas de fábrica. Al empezar, Windows pide permiso de
> administrador (UAC) una sola vez para activarlas; el resto de la instalación
> queda en tu carpeta de usuario. Si cancelás el aviso, la instalación se detiene
> sin escribir nada y te muestra el comando exacto para activarlas a mano.

### Si Windows bloquea el archivo

El instalador todavía no tiene firma Authenticode, así que es normal que el
navegador o SmartScreen avisen. En Edge o Chrome, elegí «Conservar» o
«Mantener»; si aparece «Windows protegió tu PC», elegí «Más información» y
después «Ejecutar de todas formas». El SHA-256 publicado viaja al lado de la
descarga (`Demiurgos-Instalador.exe.sha256`).

## Se instala aquí

| | Linux / macOS | Windows |
|---|---|---|
| Raíz | `~/.demiurgos` | `%LOCALAPPDATA%\Demiurgos` |
| Versión actual | `~/.demiurgos/current` | `%LOCALAPPDATA%\Demiurgos\current` |
| Registros | `~/.demiurgos/logs/` | `%LOCALAPPDATA%\Demiurgos\logs\` |

Puedes cambiar la raíz con la variable `DEMIURGOS_HOME` **antes** de instalar.

## Arrancarlo

En **Linux**, abre **Demiurgos** desde el menú de aplicaciones. En **Windows**,
desde el menú Inicio. El lanzador abre la app en el navegador predeterminado.

También puedes arrancarlo desde una terminal:

```bash
~/.demiurgos/current/scripts/start-demiurgos.sh start
```

En Windows:

```powershell
& "$env:LOCALAPPDATA\Demiurgos\current\scripts\start-demiurgos.ps1" start
```

El icono **en el escritorio** es opcional (el instalador solo agrega la entrada
del menú):

```bash
~/.demiurgos/current/scripts/start-demiurgos.sh install --desktop
```

```powershell
& "$env:LOCALAPPDATA\Demiurgos\current\scripts\start-demiurgos.ps1" install -Desktop
```

La app queda disponible en `http://127.0.0.1:8000`. En Windows, el launcher abre
el navegador y, si Hermes está provisionado, arranca también el asistente. Si el
asistente aparece pendiente, revisa `logs\demiurgos-gateway.err.log` o arranca
el gateway manualmente en otra ventana:

```powershell
& "$env:LOCALAPPDATA\Demiurgos\current\start-gateway.ps1"
```

Volver a ejecutar el comando de arranque **no** duplica nada: si ya está
corriendo, no arranca una segunda instancia.

## Si algo falla

1. Mira los registros en `logs/` (arriba). Son permanentes: no se borran solos.
2. En Linux/macOS, genera un paquete de diagnóstico para pedir ayuda:

   ```bash
   ~/.demiurgos/current/scripts/collect-diagnostics.sh
   ```

   Deja un `.tar.gz` en la carpeta actual. **Revísalo antes de compartirlo**:
   puede contener rutas locales y el contenido de los registros.

   En Windows, adjunta los archivos de `%LOCALAPPDATA%\Demiurgos\logs\` y usa
   **Perfil → Reporte de errores** dentro de la app (muestra la versión y el
   build).
3. Volver a correr el mismo comando de instalación es seguro e idempotente.

## Lo que esta guía NO promete

- **No** hay instalador con doble clic ni firma de código paga. Por eso el
  sistema puede mostrar una advertencia de seguridad la primera vez. Es el
  precio aceptado de no pagar certificados; el comando de consola es el techo
  real de esta etapa.
- **No** hay actualización automática: la búsqueda es manual. Para actualizar,
  entra a **Perfil → Actualizaciones**, elige el canal (Recomendado o
  Anticipado) y pulsa **Buscar actualizaciones** / **Instalar y reiniciar**.
  Para reparar o reinstalar, volver a correr el comando de instalación también
  es seguro e idempotente.
