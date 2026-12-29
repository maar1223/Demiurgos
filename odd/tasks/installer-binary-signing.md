# installer-binary-signing

Objetivo: cerrar los huecos gratuitos de la cadena de suministro del canal de
actualizaciones de Demiurgos. Rama: `feat/installer-binary-signing`.
Estrategia: ask-on-risk. Test runner: `pytest src/tools/demiurgos-suite/wiki/tests/`.

## Specs

- **S1** — Firmar los instaladores `.exe` y `.run` con minisign (misma clave del
  Autor que ya firma `SHA256SUMS`) en el job `publish` de `release.yml`, y
  publicar los `.minisig` como assets del release junto a cada binario. Check:
  el paso de firma corre en `publish`, emite `<binario>.minisig`, se auto-verifica
  con `minisign -Vm` (fail-closed) y los `.minisig` entran en `gh release create`.
- **S2** — Publicar la clave pública minisign en un segundo canal independiente
  (README del repo principal `Demiurgos`) con las instrucciones de verificación,
  para que un compromiso del repo `demiurgos-releases` no pueda reemplazar la
  clave en silencio. Check: `README.md` y `README.en.md` muestran la clave
  `RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE` y el comando de
  verificación.
- **S3** — Ser honesto sobre el bootstrap `curl | bash`: documentar que es
  confianza-en-primera-descarga sobre TLS y dar el camino de verificación
  (descargar, verificar firma/checksum, recién ejecutar). Check: `README.md`,
  `README.en.md` y `LEEME.md` ya no presentan el one-liner como "canal firmado"
  sin matiz.

## Tasks

| ID | Spec | Ruta | Estado | Evidencia |
| --- | --- | --- | --- | --- |
| T1 | S1 | inline | hecho | release.yml: paso «Sign the installers» + `.minisig` en assets; `bash -n` OK |
| T2 | S1 | inline | hecho | tests nuevos en `test_official_exe_installer.py` y `test_linux_run_installer.py` |
| T3 | S2 | inline | hecho | pubkey + verificación en `README.md`/`README.en.md` |
| T4 | S3 | inline | hecho | one-liner des-fangeado en `README.md`/`README.en.md`/`LEEME.md` |
| T5 | S1 | inline | hecho | runbook actualizado (rotación de clave + firma de binarios) |

## Log

- **L1** (autorización original): "por cierto hay algo que me preocupa respecto a
  la seguridad. Me da miedo que ciberdelicuente pueda hacer que se ejecute codigo
  no autorizado mediante el canal de actualizaciones. Ese riesgo es real o solo
  es algo que se me ocurrió y no puede pasar?"
- **L2** (alcance): "si, cerremos todo lo que sea gratis"
- **L3** (evidencia): `bash -n` del paso de firma OK. Verificación empírica de
  `minisign -Vm`: renombrar binario + `.minisig` sigue verificando; alterar el
  binario → «Signature verification failed». Suite focal con `.venv/bin/python`:
  `test_official_exe_installer`, `test_linux_run_installer`,
  `test_release_workflow_beta_gate`, `test_check_release_trailers`,
  `test_release_workflow_windows_installer`, `test_release_workflow_website_dispatch`,
  `test_release_payload_layout`, `test_release_channel_verifier` → 72 passed.
  Suites extra (`test_provision_hermes`, `test_mvp_audit_wave0_probes`,
  `test_launcher_desktop_integration`, `test_windows_desktop_shortcut`,
  `test_payload_audit`, `test_installer_contract`) → 322 passed, 14 skipped;
  el único fallo (`test_installer_contract::...foundational_skills`) es ambiental
  (httpx en user-site-packages se pierde cuando el subprocess cambia `HOME` con
  python3 de sistema) y pasa con `.venv/bin/python`. No relacionado con el cambio.
- **L4** (revisión nativa): RDD on, candidato `high` (shell_source en release.yml).
  Consentimiento otorgado. Linaje `review-2b7f7c79753a0413`, 4 lentes
  (risk/resilience/readability/reliability) → **approved** y autoridad quemada
  (envelope `gentle-ai.review-acknowledged/v1`). Todos los hallazgos son
  no-bloqueantes (informational, WARNING/SUGGESTION), ninguno abrió corrección:
  limpieza del keyfile con `trap` en fallo (R1/R4-1/R3-keyfile-no-trap), chequeo
  de consistencia pubkey secret vs README (R4-2), tests centrados en el YAML más
  que en el comportamiento (R3-impl-centric-tests / R3-no-executable-signing-contract),
  duplicación de rutas en el bloque de firma (R2-installer-path-duplication),
  `tail -n1` opaco (R2-opaque-pubkey-tail) y ubicación del test de docs
  (R2-doc-test-placement). Quedan como trabajo posterior, no reabren la review.
- **L5** (follow-up trap): atacado el hallazgo más repetido — commit `1c314dc`,
  `trap 'rm -f "$keyfile"' EXIT` en el paso de firma (elimina el `rm` explícito),
  así el keyfile se limpia también en fallo. Revisión nativa (1 lente, risk) →
  **approved**, 0 hallazgos, autoridad quemada (`gentle-ai.review-acknowledged/v1`,
  linaje `review-8a0408aa79c1e66c`). Quedan pendientes como trabajo posterior:
  chequeo de consistencia pubkey secret vs README (R4-2) y tests de comportamiento
  (R3), ninguno bloqueante.
- **L6** (follow-up R4-2 + R3): commit `5c95696`. Añadido el paso «Verify the
  signing key matches the published trust anchors» al job `publish` (falla si el
  secret `MINISIGN_PUBKEY` no coincide con `install.sh`/`README.md`), un test de
  consistencia de la pubkey entre los 6 anclas y un test de comportamiento
  (sign → verify → tamper fail-closed → alias-copy verifica). Revisión nativa
  (1 lente, risk) → **approved**, 0 hallazgos, autoridad quemada (linaje
  `review-c93e059ca7c9978c`). No quedan follow-ups pendientes de este feature.




