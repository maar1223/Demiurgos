# Publicar una versión de Demiurgos

## En una frase

Le pones un **NOMBRE** a la versión y la empujas; un robot (**GitHub Actions**)
hace el resto: arma, firma, sube y acomoda el canal.

## El nombre (formato)

Mientras Demiurgos esté en **Alfa**, el nombre tiene la forma
`v0.<MINOR>.<PATCH>` — por ejemplo `v0.2.0`.

El `0` queda **fijo** durante todo el Alfa. `1.0.0` se reserva para "salió de
Alfa" y **no se usa todavía**.

## Qué número subir

| Si el cambio es… | Sube… | Ejemplo |
|---|---|---|
| Un arreglo o algo chico | el último número (PATCH) | `0.2.0` → `0.2.1` |
| Algo nuevo o que cambia lo que el usuario ve | el del medio (MINOR) | `0.2.0` → `0.3.0` |

**Regla de bolsillo**: "¿esto agrega o cambia algo que el usuario nota?" →
**sí** = sube el del medio; **no** = sube el último.

## Canal (automático según el nombre)

El canal **no se elige a mano**: lo decide el nombre.

- **Sin** `beta` en el nombre → canal **Recomendado** (valor interno `Estable`): para todos.
- **Con** `beta` en el nombre → canal **Anticipado** (valor interno `Beta`): opt-in, para testers.

La palabra `beta` es el interruptor. La pantalla de actualizaciones muestra los
canales con los nombres visibles **Recomendado** y **Anticipado**; el valor que
la app guarda sigue siendo `Estable`/`Beta`, así que el nombre visible nunca se
persiste ni viaja por la API.

## El canal publicado (qué se sirve)

El instalador y el actualizador leen una rama pública, no la descarga de la
release:

```
https://raw.githubusercontent.com/maar1223/demiurgos-releases/main
```

Ese árbol plano contiene:

| Ruta | Para qué |
|---|---|
| `install.sh` / `install.ps1` | el bootstrap de un solo comando |
| `scripts/install-demiurgos.{sh,ps1}` | el core versionado |
| `scripts/lib/verify_checksum.*` | verificación de firma y checksums |
| `scripts/provision-hermes.*` | runtime conversacional (verificado antes de ejecutar) |
| `hermes-runtime-<pin12>.tar.gz` | árbol de Hermes podado + parches de producto, construido desde el pin en el job de publicación (`scripts/build_hermes_runtime.py`); su SHA-256 viaja en el `SHA256SUMS` firmado |
| `uv/uv-<target>-<UV_VERSION>.(tar.gz|zip)` | toolchain pineado por plataforma |
| `uv-shas.env` | SHA-256 de cada uv archive, cubierto por la firma |
| `demiurgos-app-<ver>-<cell>.(tar.gz|zip)` | payload por celda (`linux-x86_64`, `linux-aarch64`, `macos-arm64`, `windows-amd64`) |
| `version.json` | nombres de payload por plataforma (compatibilidad) |
| `SHA256SUMS` + `SHA256SUMS.minisig` | manifiesto firmado de todos los artefactos del árbol |
| `latest` / `latest-beta` | punteros de versión por canal (no van en el manifiesto) |

Reglas del pipeline:

- `SHA256SUMS` se regenera sobre el árbol completo en cada publicación (sin los
  punteros, que se mueven después de firmar), así una instalación anclada a una
  versión vieja sigue verificando y funcionando.
- El árbol se empuja **sin** mover los punteros. El smoke anónimo instala desde
  la rama pública real (sin fixture ni override de checksum) y arranca `/health`
  y `/`; recién entonces un job aparte mueve `latest` (estable) o `latest-beta`
  (prerelease). Un prerelease nunca toca `latest`; el puntero del otro canal
  queda intacto.
- Si el canal todavía no tiene ningún release estable (`latest` ausente), el
  instalador resuelve `latest-beta` y lo avisa en pantalla. Es el único caso en
  que un `DEMIURGOS_VERSION=latest` implícito instala una beta.
- El `UV_VERSION` pineado vive en `.github/workflows/release.yml`; los archivos
  `uv-shas.env` se derivan de esos mismos bytes, no se escriben a mano.

## Betas

Primero `0.3.0-beta.1`, después `0.3.0-beta.2`, y así. Cuando la beta cumple los
criterios de promoción (abajo), publicas `0.3.0` (el mismo número, sin `beta`) y
va al canal **Recomendado**.

## Cuándo una beta pasa a Recomendado

La promoción es una decisión del Owner, no automática. Se promueve cuando se
cumplen **todos** estos criterios:

1. **Máquinas reales.** La beta se instaló y se usó en al menos una máquina real
   por cada sistema operativo que se va a prometer (hoy: Windows 10/11 x64;
   macOS arm64 y Linux cuando correspondan).
2. **Sin bloqueantes.** No quedan regresiones P0/P1 abiertas contra la beta; los
   P2 conocidos están triados o aceptados explícitamente.
3. **Gates verdes.** CI del commit y el smoke anónimo post-publicación (firma
   minisign + checksums + instalación de prueba) pasan.
4. **Instalación limpia.** Una instalación desde el canal publicado, en una
   máquina limpia o recién formateada, arranca y sirve `/health` y `/`.
5. **Soak.** Pasaron al menos 3 días desde la beta con uso real y sin nuevos
   bloqueantes.

Si falta cualquiera, se publica otra `-beta.N` en el canal Anticipado. Nunca se
mueve `latest` con una beta: la promoción es el tag sin `beta`.

## Ritmo de publicación: lotes y hotfixes

No se publica por cada commit ni se acumula sin criterio. La unidad de
publicación es un **lote coherente**: uno o varios cambios relacionados que el
usuario puede entender como un paquete.

- **Hotfix inmediato (PATCH).** Se publica en cuanto está verificado si el
  problema bloquea: instalación o arranque roto, seguridad, pérdida de datos,
  asistente imposible de configurar, o el launcher no puede gestionar sus
  servicios. El hotfix lleva solo el fix y sus tests; nada de cambios ajenos.
- **Lote normal.** Copy, UX, refactors y features chicas se agrupan. Como guía,
  3-5 cambios relacionados o una feature completa con sus fixes. Se publica
  cuando el lote está cerrado y verificado, no cuando "hay algo que subir".
- **Beta para lo riesgoso.** Un lote con cambios de comportamiento o de datos
  va primero a `-beta.N` en el canal Anticipado; el estable se mueve después del
  soak y el checklist.

En Alfa, un tren cada una o dos semanas es un buen equilibrio. Dos releases el
mismo día es la excepción que confirma la regla: significa que la versión
anterior salió con un hueco de verificación (por ejemplo, la gestión del
launcher en `0.2.5`, corregida en `0.2.6`).

## Checklist antes de publicar

Se completa **antes** de crear el tag. Si algo falla, no se publica; se corrige
o se saca del lote.

- [ ] `master` es el código a entregar, el árbol está limpio y, si ya se
      pusheó, `master == origin/master`.
- [ ] Suite completa de backend:
      `.venv/bin/python -m pytest src/tools/demiurgos-suite/wiki/tests/ -q`.
- [ ] Frontend: `cd frontend && npm run typecheck && npm test -- --run`.
- [ ] Instalación limpia desde el canal público (HOME temporal o máquina
      limpia) con la versión candidata: instala, arranca `/health` y `/`.
- [ ] Ciclo del launcher: `start-demiurgos.sh start`, `stop` y `restart`.
      `stop` debe detener la API **y** el gateway de Hermes; `start` debe
      levantarlos. Repetir en Windows si el lote tocó el launcher
      (`start-demiurgos.ps1` / `start-gateway.ps1`).
- [ ] Asistente: perfil dedicado con `config.yaml` y `.env`
      (`API_SERVER_ENABLED=true`, `API_SERVER_KEY`); gateway `/health` 200;
      `GET /api/profile/assistant` responde 200 (no 503) con una sesión válida y
      el guardado desde la UI funciona.
- [ ] Golden set de nivel C contra el install: con el stack arriba, correr
      `python3 scripts/eval_assistant.py --api http://127.0.0.1:8000 --mundo <mundo> --corpus <corpus local>`
      y revisar el reporte: cada caso debe responderse desde el mundo y **citar la
      ficha** (`Fuentes:`). El corpus real es local y gitignored; no se publica con
      casos rojos de hechos o de citación. Además, `python3 scripts/check_assistant_graph.py`
      debe dar `VERDICT: PASS`.
- [ ] Selector de método guiado: solo el método fundacional publicado (hoy 1.3),
      sin "De fábrica"; el método que se envía es la versión publicada.
- [ ] Menú de escritorio con `Terminal=false`.
- [ ] Smoke post-publicación del workflow en verde y punteros del canal
      (`latest`/`latest-beta`) en el valor esperado.
- [ ] Sin secretos en logs, capturas ni artefactos; `git status` sin archivos
      sueltos.

## Cómo se publica

```bash
git tag v0.2.0
git push origin v0.2.0
```

Al empujar el tag, el robot arma, firma y sube la versión, y acomoda el canal.
Si el chequeo automático falla, **no se publica** (y una beta nunca pisa el canal
**Recomendado**). El comportamiento vive en `.github/workflows/release.yml`.

## Notas de la versión

El cuerpo del Release lo arma el workflow con las notas bilingües de los commits
incluidos entre el tag anterior y el nuevo. Cada commit que cambia algo visible
para el usuario (aplicación, instaladores o lanzadores) lleva dos trailers al
final del mensaje:

```text
Release-Note-ES: Resumen breve en español neutro.
Release-Note-EN: Short English summary.
```

Los commits solo de documentación, tests, CI o refactors internos no llevan
trailers. El workflow publica las secciones `## Notas de la versión` y
`## Release notes`; la web pública las lee para `/cambios/` y `/en/changes/`.

Al terminar de mover el puntero del canal, el job `pointer` avisa a la web
pública con un `repository_dispatch` de tipo `release-published` para que
sincronice las notas de inmediato. Usa el secreto opcional
`WEBSITE_DISPATCH_TOKEN` y, si no está definido, cae a `PUBLISH_TOKEN`; si el
aviso falla, el release sigue siendo válido y la web lo recoge en su siguiente
consulta programada (cada 10 minutos).

Un commit que toca superficies visibles (la aplicación en `frontend/src/`,
`frontend/public/`, `frontend/index.html` y `src/`, los instaladores, los
lanzadores y `desktop/`) sin el par hace fallar el chequeo
`release-trailers` de CI y la guardia del job `publish` antes de publicar. Un
refactor interno que toque esas superficies declara
`Release-Note-Bypass: <motivo>` en el mismo bloque final. También cuenta un
merge que resuelve un conflicto reescribiendo código visible. Si un commit trae un
trailer sin su par, CI y el paso de notas fallan y el release no se publica; si
no hay ninguna nota en el rango (por ejemplo, solo docs), se usa una línea
genérica en ambos idiomas. Para probar en local:
`python3 .github/scripts/check_release_trailers.py --base origin/master --head HEAD`.

## Avisos de terceros

Cada artefacto incluye `third-party/hermes/LICENSE` con el aviso MIT de Hermes
(`Copyright (c) 2025 Nous Research`), además del `LICENSE` propio de Demiurgos.
El runtime de Hermes se instala en la máquina del usuario como archivo fuente
podado del fork público fijado, descargado del canal firmado y verificado por
SHA-256 (`scripts/provision-hermes.sh` / `.ps1`); el archivo conserva la
licencia MIT de Hermes y su dependencia de Python se resuelve en la máquina,
pero el aviso viaja igual en el payload.

## Reglas de oro

- **No se edita ningún archivo para "subir la versión"**: el tag **ES** la versión.
- **Nunca** repitas un número ya publicado.
- **Nunca** borres ni muevas un tag.
- Publicar es **público**: requiere **pedido explícito del Owner**.
- Se publica **solo desde el código a entregar** (la rama principal, `master`).
- El robot **rebota** (falla) una beta que intente caer en el canal **Recomendado**.
- Publicar por **lote coherente**, no por commit. Un hotfix solo para un fallo que bloquea.
- Completar el **checklist antes del tag**; en particular, probar `start`/`stop`/`restart` del launcher.

## Quién lo hace

- **Decide** el Owner: qué número y cuándo.
- **Empuja**: el Owner, o el agente **solo con pedido explícito**.
- **Infraestructura y secretos**: `docs/install/PUBLIC_CHANNEL_RUNBOOK.md`.
