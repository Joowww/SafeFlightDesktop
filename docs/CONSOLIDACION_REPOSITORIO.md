# Consolidación del repositorio y referencias de recuperación

## Consolidación del replay visual — 30/11/2026

Se continúa desde 8cafb2f sin reescribir las referencias históricas. La comparación
geométrica se comprobó en ambos Mac reales y en Windows/Linux mediante el
[workflow de validación](https://github.com/Joowww/SafeFlightDesktop/actions/runs/46387678497).
La única diferencia medida fue 4 ULP en una latitud de esquina, equivalente a
3,16 nm; se conserva la evidencia original y la tolerancia de redondeo no cambia
los límites del renderer ni aporta precisión física. El [nuevo flujo](REPLAY_OBSERVATION_VIEW.md)
reutiliza los adaptadores y el mapa, mantiene separado el estado operativo local
y conserva los snapshots históricos. HEAD local/remoto y CI final se verifican
en el informe de entrega, sin mover etiquetas ni crear una Release nueva.


Fecha: 29/11/2026. La integración pública parte de `origin/main` @ `4470f0d`, con incorporación selectiva autorizada y sin reescribir el historial oficial. Véase la [matriz de resolución](INTEGRACION_HISTORIA_PUBLICA.md). La referencia local congelada `828a8bc` y su etiqueta histórica se conservan intactas; la etiqueta nueva tendrá otro nombre. El resultado de publicación y el HEAD del artefacto se verifican por separado.

## Campaña local previa (histórico)

Las secciones siguientes describen la consolidación local anterior a la integración pública. Sus cifras y evidencias mantienen su alcance original; no acreditan la nueva compilación por sí solas.

## Fuente de referencia y relaciones Git

Directorio padre: `C:\Users\joelm\Development\SafeFlightDesktop`, que no es un repositorio. Fuente principal: `C:\Users\joelm\Development\SafeFlightDesktop\candidate`. Antes del trabajo estaba limpio en `feature/desktop-multidrone`, sin main ni remoto configurados.

| Referencia | Commit preservado | Relación |
|---|---|---|
| feature/desktop-multidrone | fe42e3559c265689674c099cc4ae3e89a6e2de7c | Fuente multidrón |
| fix/desktop-single-visuals | 5997aee3687aa96fa8210031cc48e50514b1ef38 | Descendiente, dos commits adicionales |
| preserve/desktop-multidrone-20261129 | fe42e35 | Referencia recuperable nueva |
| preserve/desktop-single-visuals-20261129 | 5997aee | Referencia recuperable nueva |
| feature/desktop-consolidation | Parte de 5997aee | Documentación/evidencia y corrección del runner; sin cambios de aplicación |
| main | Mismo commit consolidado validado | Se crea al terminar controles; consultar HEAD en Git/reporte del build |

`git rev-list --left-right --count feature/desktop-multidrone...fix/desktop-single-visuals` confirmó `0 2`. Se conservan `7d107f4c70a069ffea085be936707eee58bf32dc` y `5997aee3687aa96fa8210031cc48e50514b1ef38` con su historia. La integración selecciona su árbol descendiente, no copia archivos de builds ni hace cherry-picks duplicados.

Los tres cambios visuales de App_flet son IconButton nativos con los mismos callbacks. En esta consolidación App_flet, models, ui, requisitos y empaquetado permanecen byte a byte iguales a 5997aee. Solo se endurecen los runners GUI: fuente o EXE, foco verificado antes de captura/clic, Invoke nativo y salida 0 comprobada.

No se sobrescribe una main exclusiva: no existía al comenzar y se vuelve a comprobar su relación antes de crear/avanzar la referencia. Si otra operación introduce trabajo exclusivo, la promoción debe detenerse. No se fusiona con el main público ni se presume equivalencia con él.

## Copias encontradas y conservación

| Ubicación respecto al padre | Clasificación | Conservación |
|---|---|---|
| candidate | Repositorio principal de desarrollo | Fuente/main de referencia |
| visual-fixes | Worktree registrado en ruta WSL, rama visual | Se conserva; no prune desde Windows |
| builds/windows-clean/source | Clon de compilación | Histórico; origin local no significa GitHub |
| builds/windows-validated/source | Clon validado multidrón | Histórico, ligado a fe42e35 |
| builds/windows-single-visuals/source | Build visual inicial | Histórico, ligado a 7d107f4 |
| builds/windows-single-visuals-final/source | Build visual final | Histórico, ligado a 5997aee |
| archives/delivery-20261127/source | Entrega anterior | Conservar sin modificar |
| validation/bundle-clone-check | Verificación de bundle | No es fuente principal |
| artifacts | Bundles, ZIP, EXE e informes | Inmutables como evidencia histórica |
| environments | Entornos Windows reutilizables | No son repositorios ni entregables fuente |
| handoff | Informes/parches de entrega | Conservan procedencia anterior |
| Start-SafeFlight.ps1 | Launcher externo | Sigue apuntando al build visual 5997aee; no se cambia silenciosamente |

Después de confirmar hashes, conservación de bundles y main en otro respaldo, podrán archivarse clones de builds y validaciones de trabajo. No se elimina ninguno aquí. Conservar artefactos, informes y referencias antes de archivar un worktree; no ejecutar `git worktree prune` a ciegas.

## Pruebas actuales y límite del fallo de foco

- Windows 11, Python 3.12.1, Flet 0.82.0, PyAV 19.0.2, pymavlink 2.4.49 y PyInstaller 6.22.3 del entorno final existente.
- Batería Python desde la fuente consolidada: **384 correctas, cero fallos, una omitida** porque no estaba activo RTSP de pruebas en 18554. No se conecta hardware ni se vuela SITL.
- GUI individual desde fuente: cinco comprobaciones correctas, iconos nativos, barra de controles, telemetría, intercambio mapa/vídeo en ambos sentidos y cierre 0. Sin CONNECT ni órdenes.
- Primer intento del runner de flota sobre EXE histórico: timeout de selección y pérdida de foco; una imagen de otra ventana no se acepta como captura SafeFlight. Se conserva solo en el diagnóstico local no publicable del intento.
- Runner corregido sobre fuente: perfiles preservados, dos vídeos SIMULADO cambiantes, selección independiente, sesiones desconectadas/MONITOR, configuración sin cambios y cierre 0. No se cambió la UI para resolver un problema del automatizador.
- [Evidencia/capturas actuales y hashes](evaluation/consolidation-20261129/README.md). Resultados adicionales de una compilación nueva se generan en dist/artifacts y en el directorio externo validation de esta campaña; su reporte identifica el commit exacto, no se edita para hacerlo coincidir con HEAD.

La batería de empaquetado repite los tests y self-check automáticamente. Un test omitido no se trata como PASS aunque el builder marque validated=true. Una revisión visual humana estética es complementaria; las comprobaciones nativas que se declaran ejecutadas tienen reportes/capturas reales.

## E2E de vuelo localizado, sin repetirlo

Se localizó `validation/final-20261128/exe-e2e/20261128T084347Z/report.json`: **25/25 checks**, completed=true, simulation_only=true, ambos DISARM finales y EXE SHA-256 `95947a84f5d5b76f2c4412732e908fa3c69c79ee43ef47337e0a2d815bbc4fe4`. Ese binario corresponde al build fe42e35, no al EXE visual 5997aee ni a una compilación posterior.

El resumen nuevo conserva SHA-256 del informe original. Los registros de enlace/UUID y las pruebas de encaminamiento respaldan la ausencia observada de órdenes cruzadas. No se ha repetido el vuelo ni se presenta como validación física. Las campañas anteriores de 22/24 checks están identificadas por separado en sus documentos; sus diferencias no son un total acumulado de pruebas equivalentes.

## Seguimiento del EXE consolidado

La primera compilación limpia del commit `a8cb6a8` completó tests/self-check y se conserva en `artifacts/windows-consolidation-a8cb6a8` del padre. La comprobación visual del EXE detectó que Windows rechazaba SetForegroundWindow: el desplazamiento no alcanzaba la barra, aunque los controles estaban presentes por UIA. Se conservan los intentos, sin contarlos como PASS ni cambiar la aplicación. El runner individual ahora comprueba foco antes del scroll y después de la captura; ambos runners intentan foco nativo Win32 además del foco UIA. Si Windows sigue denegándolo, fallan sin pulsar o capturar otra ventana. Los nuevos resultados gráficos que dependan del escritorio quedan en validation; no se afirma que un paquete pasó una comprobación bloqueada por el entorno.

Microsoft documenta que [SetForegroundWindow puede ser denegado mientras otra ventana recibe entrada](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow). No se cambian políticas de foco del SO ni se envían teclas a otras aplicaciones. Una verificación gráfica que siga bloqueada queda pendiente de escritorio libre/verificación humana, no se diagnostica como regresión funcional sin evidencia.

## Artefactos identificados

Se comprobaron los SHA-256 de los ZIP contra los cuatro build-report existentes. Para el visual final se verificaron además los **2249 archivos** del ZIP contra la distribución expandida.

| Directorio de artefactos | Fuente | Tests de su reporte | ZIP SHA-256 (prefijo) |
|---|---|---|---|
| artifacts/windows | 2838304 | skipped; no acreditarlo como suite completa | fd523f38420f5aa8 |
| artifacts/windows-validated | fe42e35 | 385/385 | 517efdcf5ac1811b |
| artifacts/windows-single-visuals | 7d107f4 | 385/385 | Ver existing-builds.json |
| artifacts/windows-single-visuals-final | 5997aee | 385/385 | 846164d6a47c87ee |

[Inventario completo de hashes](evaluation/consolidation-20261129/existing-builds.json). La ausencia de un test RTSP en esta campaña no borra su resultado histórico, y su resultado histórico no convierte el omitido actual en ejecutado.

Una nueva compilación del commit consolidado va a `candidate/dist/desktop/windows-x64/SafeFlightDesktop` y su ZIP/reporte a `candidate/dist/artifacts`. Consultar `commit`, `dirty_worktree`, `test_summary`, `smoke_test` y `sha256` del reporte. No renombrar un EXE anterior para atribuirlo a la main nueva. [Comandos reproducibles](MANUAL_WINDOWS.md).

## Android, neutralidad y remoto

Se inventarían el código Android y sus pruebas históricas, no se integra otra rama Android ni se compila/instala en MK32. El build-report Android incluido refiere `704a540`, dirty_worktree=true, con 25 tests, y emulador API36; no acredita esta main ni hardware. No se localizó APK generado dentro de candidate: el reporte histórico no sustituye un binario entregable. Ver roadmap y guía MK32, fuera del criterio de estabilidad Windows.

Se revisan nombres/archivos/contenido publicable y nuevos commits con identidad habitual de Joel Moreno, sin trailers añadidos. No se reescriben commits históricos ni diagnósticos archivados. `ARCHIVED-EVIDENCE.md` y `packaging/publication-excludes.txt` describen las excepciones de metadatos de originales no incluidos; se conservan sus hashes. Una revisión del contenido publicable no equivale a revisar o reescribir toda la historia privada de origen.

En la campaña local inicial candidate no tenía remoto. La precomprobación posterior confirmó `Joowww/SafeFlightDesktop` con permisos ADMIN y configuró su origin. Detectó historias independientes y detuvo la publicación. La nueva incorporación selectiva sobre el historial público está expresamente autorizada. Los origin de clones de compilación siguen apuntando a candidate local y nunca son destinos de publicación.

## Comprobar y recuperar

Comandos de solo lectura:

```powershell
git status --short
git branch --show-current
git rev-parse HEAD
git cat-file -t fe42e35
git cat-file -t 5997aee
git merge-base --is-ancestor origin/main main
git worktree list --porcelain
git remote -v
```

Las referencias antiguas deben seguir disponibles como commits; no son ancestros necesarios de la main pública integrada. La comprobación de ascendencia con origin/main debe salir 0 tras la promoción. Para inspeccionar una revisión anterior sin destruir main ni datos:

```powershell
git switch -c recovery/desktop-visual-reference preserve/desktop-single-visuals-20261129
# Volver a la fuente consolidada:
git switch main
```

Si se necesita deshacer documentación/runner, crear commits de revert en orden inverso después de revisar el diff. No usar reset --hard, force-push, prune ni eliminar carpetas como procedimiento de consolidación. Conservar referencias y evidencias. La etiqueta de versión local solo se crea después de los controles y si su nombre está libre.
