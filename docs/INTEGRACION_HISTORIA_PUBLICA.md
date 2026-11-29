# Integración selectiva sobre el historial público

Fecha: 29/11/2026. La base pública es `4470f0d5df621389ce35d35be24239b7eaaaaf3c`; la referencia local es `828a8bccc5f46db85a775f8540e179691ef3ba6b`. Son historias independientes. Se inspeccionaron los 12 commits públicos y los 7 locales. Se crean commits nuevos sobre la base pública; no se hace merge de historias independientes ni cherry-pick del snapshot raíz.

## Matriz funcional

| Módulo | Archivos | Resolución |
| --- | --- | --- |
| Aplicación individual | App_flet.py | Conserva perfiles, mapa/follow, vídeo/estado/AR, controles y callbacks; añade importación .plan, resultados SITL y tres IconButton nativos. |
| Autorización | models/CommandGuard.py | Mantiene autorización física individual explícita; flota solo acepta SITL verificado. Nueva conexión revoca sesión y permisos; valida destino al transmitir. |
| Gestión y GUIDED | models/DroneManager.py, models/TrajectoryController.py | Mantiene ARM/TAKEOFF/LAND/RTL/GUIDED; añade rechazo de TAKEOFF repetido, posición reciente y ACK de velocidad antes de ruta; conserva enlace armado al cerrar la UI. |
| Teclado | models/KeyboardController.py | Conserva teclas y guard; normaliza velocidad diagonal al límite solicitado. |
| Conexión individual | models/DroneConnection.py | Misma interfaz; compatibilidad MutableMapping de DroneKit en Python 3.12. |
| Flota | models/Fleet.py, IsolatedConnection.py, ui/FleetApp.py | Complemento aislado por vehículo, SYSID/COMPID, UUID, peer y generación; selector, rutas y sesiones independientes. |
| Vídeo y mapa existentes | models/MapView.py, VideoStatus.py, ArProjection.py, ConnectionProfiles.py | Bytes Git remotos preservados; la flota añade FleetVideo sin reemplazar proveedores individuales. |
| Misiones y TFG | models/MissionPlan.py, SitlResult.py, SitlTrust.py, SupervisorFleetAdapter.py; shared/ | Importación/validación y recibos con hash; snapshot supervisor solo lectura. No sube .plan ni habilita AUTO. |
| Dependencias y build | build.py, requirements.txt, packaging/desktop/ | Mantiene empaquetado nativo y self-check; añade hidden import de flota, future y procedencia de exportación portable. Lock Windows independiente. |
| CI |  .github/workflows/desktop.yml | Conserva jobs Windows/Linux/macOS y añade disparadores tests/fleet. Android y Release permanecen sin cambios. |
| Android, recursos y legado | android/, assets/, App_tkinter.py, main.py, main_production.py | Contenido remoto preservado. Android mantiene comandos físicos bloqueados; las entradas heredadas no se ejecutan como smoke. |
| Pruebas | tests/desktop/, tests/fleet/, tests/gui/ | Conserva todas las pruebas remotas y añade regresiones de contratos, aislamiento, autorización, reconexión, vídeo y controles Windows. |
| Documentación y evidencia | docs/, provenance/, ARCHIVED-EVIDENCE.md | Incorpora documentación integral y evidencias originales sin editar sus bytes; actualiza instrucciones de main/remoto y alcance histórico. |

## Contratos e incompatibilidades resueltas

- Las dos historias contienen todos los mismos archivos públicos de partida: la comparación inicial conserva 154 blobs públicos, con 17 extensiones compartidas y 201 incorporaciones. El ajuste adicional del disparador CI de flota deja 153 archivos públicos sin modificar en la versión integrada. No se elimina ningún archivo remoto. `android/gradlew.bat` mantiene la normalización CRLF definida por atributos; se comparan blobs canónicos, no una conversión de checkout como si fuese una pérdida.
- La vista individual conserva la autorización física ya existente. La flota solo permite sesiones explícitas con procedencia SITL verificada y destino único; no convierte la checklist de simulación en permiso físico.
- Importar un .plan o un resultado no autoriza vuelo ni acredita por sí solo su finalización. La interfaz conserva separados mapa de misión y trayectoria ejecutable GUIDED.
- Las correcciones de iconos se portan como código, sin exigir que los commits locales sean ancestros del historial público.
- Se conserva la política de Release existente. La nueva etiqueta usará `desktop-integrated-20261129` (si está libre), que no coincide con el disparador `v*`; la etiqueta histórica v0.3.0-desktop-consolidated-20261129 permanece en su commit original y no se mueve ni publica para identificar esta integración.
- La presencia de todas las definiciones Python remotas es una comprobación estructural, no una prueba de equivalencia de comportamiento. Se contrasta con regresiones Windows y pruebas GUI que mantengan su alcance real.

## Procedencia y recuperación

| Referencia local conservada | Commit |
| --- | --- |
| feature/desktop-consolidation y etiqueta histórica | 828a8bccc5f46db85a775f8540e179691ef3ba6b |
| feature/desktop-multidrone y preserve/desktop-multidrone-20261129 | fe42e3559c265689674c099cc4ae3e89a6e2de7c |
| fix/desktop-single-visuals y preserve/desktop-single-visuals-20261129 | 5997aee3687aa96fa8210031cc48e50514b1ef38 |

Las referencias de recuperación son locales; no se publican todas las ramas ni etiquetas. Antes de actualizar la main local se comprobará que siguen intactas. Un fallo tras publicar se corrige con commits revert revisados sobre la historia pública; no usar reset destructivo ni force-push. Los builds históricos permanecen fuera de Git y no se sobrescriben.

## Evidencia y validación

El [inventario por archivo](evaluation/public-integration-20261129/source-comparison.json) registra blobs de origen, SHA-256, historial revisado y ausencia de definiciones eliminadas. Los informes de pruebas nuevos identifican el commit examinado. Los originales de campañas anteriores mantienen su hash y no se presentan como pruebas de este HEAD. La compilación final debe salir de un checkout limpio del commit entregado; su build-report, self-check y hashes quedan con el artefacto externo. La validación gráfica manual del EXE definitivo sigue pendiente hasta realizarse realmente.

No se ejecuta hardware ni se repite SITL para consolidar. La cámara virtual es un incremento posterior separado, condicionado a la publicación correcta.

## Inventario de incorporación

| Cambio | Grupo | Archivo |
| --- | --- | --- |
| M | runtime-tests-contracts | `.gitattributes` |
| M | runtime-tests-contracts | `.gitignore` |
| A | documentation-evidence | `ARCHIVED-EVIDENCE.md` |
| M | runtime-tests-contracts | `App_flet.py` |
| M | documentation-evidence | `README.md` |
| M | runtime-tests-contracts | `build.py` |
| A | documentation-evidence | `docs/CAMARAS_VIRTUALES_Y_AGRICULTURA.md` |
| A | documentation-evidence | `docs/CONSOLIDACION_REPOSITORIO.md` |
| A | documentation-evidence | `docs/ESTADO_FINAL_Y_ROADMAP.md` |
| A | documentation-evidence | `docs/GUIA_COMPLETA_SAFEFLIGHT.md` |
| A | documentation-evidence | `docs/INTEGRACION_AGENTIC_MISSION_CONTROL.md` |
| A | documentation-evidence | `docs/INVENTARIO_TECNICO.md` |
| A | documentation-evidence | `docs/MANUAL_MULTIDRON.md` |
| A | documentation-evidence | `docs/MANUAL_WINDOWS.md` |
| A | documentation-evidence | `docs/architecture/multidrone.md` |
| M | documentation-evidence | `docs/development/desktop.md` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/.gitattributes` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/README.md` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/SHA256SUMS` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/application-preservation.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/existing-builds.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/gui-source-fleet/02-second-selected.png` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/gui-source-fleet/report.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/gui-source-single/02-controls-monitor.png` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/gui-source-single/03-telemetry-open.png` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/gui-source-single/04-video-main.png` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/gui-source-single/report.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/historical-exe-e2e.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/nadir-inspection.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/packaged-runner-followup.json` |
| A | documentation-evidence | `docs/evaluation/consolidation-20261129/validation-summary.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/README.md` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/attempt-prearm-rejected/01-two-connected.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/attempt-prearm-rejected/02-two-assigned-routes.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/attempt-prearm-rejected/console.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/attempt-prearm-rejected/failure.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/attempt-prearm-rejected/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/backend-death/observer.jsonl` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/backend-death/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/base-protections-final.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/base-protections.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/clean-checkout-byte-check.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/clean-checkout-tests.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/drone_01-recipient-capture.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/drone_02-recipient-capture.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/inbound-loss/observer.jsonl` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/inbound-loss/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/parameter-readback.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/public-main-self-check.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/public-main-tests.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/public-main-tests.xml` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/publication-audit.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/source-integrity-audit.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/01-two-connected.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/02-two-assigned-routes.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/03-both-airborne.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/04-concurrent-guided-paths.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/05-both-routes-completed.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/06-close-blocked-links-retained.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/07-individual-disconnect.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/08-final-disarm.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/console.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/drone_01-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/drone_01-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/drone_02-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/drone_02-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/speed-before-transition-fix/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-backend-lifetime.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-before-backend-loss.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-build-report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-build.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-environment.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/01-two-connected.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/02-two-assigned-routes.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/03-both-airborne.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/04-concurrent-guided-paths.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/05-both-routes-completed.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/06-close-blocked-links-retained.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/07-individual-disconnect.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/08-final-disarm.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/console.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/derived-summary.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/drone_01-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/drone_01-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/drone_02-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/drone_02-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/speed-and-altitude.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/speed-and-altitude.svg` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/trajectories.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-final/trajectories.svg` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/01-two-connected.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/02-two-assigned-routes.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/console.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/drone_01-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/drone_01-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/drone_02-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/drone_02-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-fleet/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-self-check.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-single/console.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-single/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-packaged-single/single-monitor.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-stabilization/windows-regressions.xml` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/01-two-connected.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/02-two-assigned-routes.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/03-both-airborne.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/04-concurrent-guided-paths.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/05-both-routes-completed.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/06-close-blocked-links-retained.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/07-individual-disconnect.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/08-final-disarm.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/drone_01-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/drone_01-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/drone_02-events.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/drone_02-metrics.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/trajectories-and-altitude.png` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/20261127T125602Z/trajectories-and-altitude.svg` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/README.md` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/base-protections.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/isolation.json` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/regressions.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone-windows-e2e/source-manifest.json` |
| A | documentation-evidence | `docs/evaluation/multidrone/02-synthetic-authorization.png` |
| A | documentation-evidence | `docs/evaluation/multidrone/03-synthetic-two-paths.png` |
| A | documentation-evidence | `docs/evaluation/multidrone/04-ui-reopened.png` |
| A | documentation-evidence | `docs/evaluation/multidrone/05-windows-native-two-sitl.png` |
| A | documentation-evidence | `docs/evaluation/multidrone/README.md` |
| A | documentation-evidence | `docs/evaluation/multidrone/gui-report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone/isolation.json` |
| A | documentation-evidence | `docs/evaluation/multidrone/linux-test-environment.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone/review-original.md` |
| A | documentation-evidence | `docs/evaluation/multidrone/sitl-console.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone/sitl-logs/drone_01.jsonl` |
| A | documentation-evidence | `docs/evaluation/multidrone/sitl-logs/drone_02.jsonl` |
| A | documentation-evidence | `docs/evaluation/multidrone/sitl-report.json` |
| A | documentation-evidence | `docs/evaluation/multidrone/source-manifest.json` |
| A | documentation-evidence | `docs/evaluation/multidrone/test-summary.txt` |
| A | documentation-evidence | `docs/evaluation/multidrone/windows-smoke.json` |
| M | documentation-evidence | `docs/evaluation/validation-matrix.md` |
| A | documentation-evidence | `docs/integration/qgc-plan-compatibility.md` |
| A | documentation-evidence | `docs/integration/sitl-producer-guide.md` |
| A | documentation-evidence | `docs/integration/supervisor-view.md` |
| A | documentation-evidence | `docs/integration/tfg-readonly-contract.md` |
| A | documentation-evidence | `docs/operations/delivery-comparison.md` |
| A | documentation-evidence | `docs/operations/multidrone-windows.md` |
| A | documentation-evidence | `docs/operations/single-view-visual-validation.md` |
| A | documentation-evidence | `docs/operations/source-publication.md` |
| A | documentation-evidence | `docs/operations/windows-student.md` |
| M | runtime-tests-contracts | `models/CommandGuard.py` |
| M | runtime-tests-contracts | `models/DroneConnection.py` |
| M | runtime-tests-contracts | `models/DroneManager.py` |
| A | runtime-tests-contracts | `models/Fleet.py` |
| A | runtime-tests-contracts | `models/FleetVideo.py` |
| A | runtime-tests-contracts | `models/FlightConditions.py` |
| A | runtime-tests-contracts | `models/IsolatedConnection.py` |
| M | runtime-tests-contracts | `models/KeyboardController.py` |
| A | runtime-tests-contracts | `models/MissionPlan.py` |
| A | runtime-tests-contracts | `models/NativeLifetime.py` |
| A | runtime-tests-contracts | `models/SimulationProvenance.py` |
| A | runtime-tests-contracts | `models/SitlResult.py` |
| A | runtime-tests-contracts | `models/SitlTrust.py` |
| A | runtime-tests-contracts | `models/SupervisorFleetAdapter.py` |
| M | runtime-tests-contracts | `models/TrajectoryController.py` |
| M | runtime-tests-contracts | `packaging/desktop/SafeFlightDesktop.spec` |
| A | documentation-evidence | `packaging/publication-excludes.txt` |
| A | documentation-evidence | `provenance/initial-source-inventory.json` |
| M | runtime-tests-contracts | `pytest.ini` |
| A | runtime-tests-contracts | `requirements-windows-py312.lock.txt` |
| M | runtime-tests-contracts | `requirements.txt` |
| A | runtime-tests-contracts | `scripts/check_mission_compat.py` |
| A | runtime-tests-contracts | `scripts/export_source.py` |
| A | runtime-tests-contracts | `scripts/fleet_failsafe_probe.py` |
| A | runtime-tests-contracts | `scripts/fleet_preflight.py` |
| A | runtime-tests-contracts | `scripts/fleet_sitl.py` |
| A | runtime-tests-contracts | `scripts/fleet_sitl_validate.py` |
| A | runtime-tests-contracts | `scripts/fleet_synthetic.py` |
| A | runtime-tests-contracts | `scripts/fleet_ui.py` |
| A | runtime-tests-contracts | `scripts/fleet_windows_smoke.py` |
| A | runtime-tests-contracts | `scripts/plot_fleet_windows_evidence.py` |
| A | runtime-tests-contracts | `scripts/sitl_observer.py` |
| M | runtime-tests-contracts | `shared/README.md` |
| A | runtime-tests-contracts | `shared/examples/sitl-receipt.test-vector.json` |
| A | runtime-tests-contracts | `shared/protocols/sitl-result-contract.md` |
| A | runtime-tests-contracts | `shared/schemas/sitl-result.schema.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/missions/arducopter_agent_export.plan` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/missions/ardurover_waypoints.plan` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_fail/evidence/executor.log` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_fail/evidence/mission_readback.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_fail/result.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_pass/evidence/executor.log` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_pass/evidence/mission_readback.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_pass/result.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/arducopter_pass/result.receipt.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/ardurover_pass/evidence/executor.log` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/ardurover_pass/evidence/mission_readback.json` |
| A | runtime-tests-contracts | `tests/desktop/fixtures/sitl/ardurover_pass/result.json` |
| M | runtime-tests-contracts | `tests/desktop/test_build_script.py` |
| A | runtime-tests-contracts | `tests/desktop/test_mission_compat.py` |
| A | runtime-tests-contracts | `tests/desktop/test_mission_plan.py` |
| A | runtime-tests-contracts | `tests/desktop/test_sitl_authorization.py` |
| A | runtime-tests-contracts | `tests/desktop/test_sitl_result.py` |
| A | runtime-tests-contracts | `tests/desktop/test_sitl_trust.py` |
| A | runtime-tests-contracts | `tests/fleet/test_adapter.py` |
| A | runtime-tests-contracts | `tests/fleet/test_final_regressions.py` |
| A | runtime-tests-contracts | `tests/fleet/test_fleet.py` |
| A | runtime-tests-contracts | `tests/fleet/test_flight_conditions.py` |
| A | runtime-tests-contracts | `tests/fleet/test_transport_matrix.py` |
| A | runtime-tests-contracts | `tests/fleet/test_video_lifecycle.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_backend_lifetime.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_fleet_validation.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_fleet_windows_e2e.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_fleet_windows_smoke.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_mission_validation.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_single_visuals_windows.py` |
| A | runtime-tests-contracts | `tests/gui/desktop_single_windows_smoke.py` |
| A | runtime-tests-contracts | `ui/FleetApp.py` |

## Comprobación del checkout intermedio

El commit de runtime b369dce produjo 382 tests correctos, 2 fallidos y 1 RTSP omitido. Ambos fallos eran FileNotFoundError de docs/integration/qgc-plan-compatibility.md: la tabla documental se incorpora en el commit siguiente y es una dependencia real de los tests de compatibilidad. Se conserva el JUnit fallido fuera de Git y se repite la batería con el checkout completo; no se cambia el validador ni se relajan los tests para resolverlos.

## Resultado de la validación desde fuente

En Windows se obtuvieron **384 tests correctos, cero fallos y un RTSP omitido** en el checkout completo 2a0c27d. La vista individual pasó cinco comprobaciones gráficas y la flota pasó selección independiente, dos vídeos SIMULADO cambiantes, configuración preservada y sesiones desconectadas/MONITOR. [Informe y límites](evaluation/public-integration-20261129/runtime-validation.json). No hubo conexión MAVLink ni vuelo nuevo. Estas pruebas no se presentan como validación manual del EXE; la compilación entregada identifica su propio commit en el build-report.
