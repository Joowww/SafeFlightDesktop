# Evidencia de consolidación — 29/11/2026

Fuente de aplicación: 5997aee, que contiene fe42e35 y ambos commits visuales. Los modelos, UI y requisitos permanecen iguales; las nuevas modificaciones son documentación y los runners de GUI.

- [Resultados actuales](validation-summary.json): 384 pruebas Windows correctas y una RTSP omitida; no hay vuelo ni conexión MAVLink en las GUI actuales.
- [Individual](gui-source-single/report.json): cinco comprobaciones nativas. [Controles](gui-source-single/02-controls-monitor.png), [telemetría sin fuente](gui-source-single/03-telemetry-open.png), [vídeo sin señal](gui-source-single/04-video-main.png).
- [Flota](gui-source-fleet/report.json): selección independiente, configuración sin cambios, dos vídeos SIMULADO cambiantes, sesiones desconectadas/MONITOR. [Captura real](gui-source-fleet/02-second-selected.png).
- [Builds históricos y hashes verificados](existing-builds.json): el ZIP visual final se contrastó con sus 2249 archivos expandidos.
- [E2E histórico 25/25](historical-exe-e2e.json): resumen derivado del informe original conservado fuera del repositorio, ligado al EXE fe42e35. No se repitió ni se atribuye a un binario nuevo.
- [Preservación de aplicación](application-preservation.json) y [revisión externa nadir-cam](nadir-inspection.json).

El primer runner de flota perdió foco y capturó otra ventana. Ese intento y su imagen se conservan únicamente en el diagnóstico local, no se publican ni cuentan como validación. La corrección restaura/comprueba foco antes de clic/captura, usa Invoke nativo y comprueba salida del proceso. No cambia la aplicación ni sus controles de vuelo.

Los nuevos EXE/ZIP y validaciones posteriores se generan fuera de Git, en candidate/dist y en validation/main-consolidation-20261129 del directorio padre. Su reporte debe identificar su commit exacto; estos archivos no se reescriben para atribuir nuevas compilaciones a una evidencia anterior.

[Seguimiento de foco del EXE nuevo](packaged-runner-followup.json): intentos bloqueados por Windows, conservados separadamente. No son pruebas funcionales aprobadas. La UI de fuente sí tiene evidencia positiva anterior.
