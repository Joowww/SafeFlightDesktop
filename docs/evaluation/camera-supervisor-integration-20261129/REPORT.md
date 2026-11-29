# Cámaras Flet e intercambio de misión con el Supervisor

Fecha: 29/11/2026. Runtime `f65fb42088dca92eafcdae8fdb707d2806162bb8`, continuación de `f07acbd`; panel de cámaras cerrado primero en `4c440a7`. Esta evidencia corresponde a código fuente nativo Windows, sin vuelo nuevo ni hardware. El commit posterior incorpora documentación/evidencias, sin cambiar el runtime.

## Resultado funcional

- Panel Flet: dos fotografías independientes de ortofoto, con SYSID 1/2, muestra SYNTHETIC, AGL sintética 60/80 m, fecha, atribución visible y diálogo de metadatos. La selección operativa permanece en drone_02. Álbum inválido: imágenes retiradas y rechazo visible.
- Productor real del TFG: exportó PLANNED; SafeFlight lo cargó. Después de la representación, el coordinador solicitó COMPLETED y el productor reverificó el registro histórico. SafeFlight mostró ambos documentos y sus eventos.
- Se muestran dos drones y un rover externo, planes/hashes/versión, procedencia SYSID, state_basis, autorización/vencimiento, retención, verificación declarada y timeline. El rover externo no se incorpora al registro local de dos drones.
- Las etiquetas son OFFLINE para planificación y HISTÓRICA para el registro de ejecución. Ninguna fuente del contrato se trata como LIVE. Tiempos y estados originales no se sustituyen por la hora de lectura.
- Documentos inválidos y duplicados rechazados; última misión válida identificada. Ningún permiso, selección, identidad o trayectoria local se sustituye.

## Contrato fijado y pruebas

Base `safeflight.supervisor-view/2`, extensión `tfg.safeflight-mission/1`. Referencia del TFG `ec3e16d908b679bcbc74d629e8e566c4c17dea4c`. [Guía del consumidor](../../SUPERVISOR_MISSION_CONSUMER.md) y [pin de fuentes/fixtures](../../../tests/contract_fixtures/safeflight_mission_v1/SOURCE.json).

| Comprobación | Resultado |
| --- | --- |
| Fixtures del contrato, sin editar etiquetas/bytes | 5 ACCEPT y 5 REJECT por las causas originales; los 10 SHA-256 coinciden |
| Fotografías/panel: modelos y callbacks Windows | 23 correctas, cero fallos |
| Misión/controles Flet Windows | 35 correctas, cero fallos |
| Cámara Linux con motor externo fijado | 96 correctas, incluidas 8 externas con WMS local |
| Flet nativo y productor real entre procesos | PASS: PLANNED → carga → COMPLETED histórico → carga → rechazos |
| TCP de vehículo, dos endpoints efímeros propios | 0 conexiones, 0 bytes durante la prueba nativa |
| Configuración, selección y guardas | Configuración idéntica; drone_02 permanece seleccionado; ambos MONITOR/desconectados |

La batería y el build del commit definitivo se registran además en sus reportes externos, identificados por commit, dirty_worktree, JUnit y hash del artefacto. Estos resultados focalizados no sustituyen ni inventan una validación manual del EXE.

## Archivos reales exportados

| Documento | SHA-256 de la exportación real |
| --- | --- |
| [planned.json](planned.json) | `9d6194605aea21ffb9ca9b21394834b70949a9e4846794f471b2d81745f5d0e9` |
| [completed.json](completed.json) | `1b41acbe9f84fc5c8e14e987cca911b0c838b1dec628de58bfc66556603cef48` |

Los archivos anteriores se guardan con sus bytes originales. El productor usa JSON compacto; los fixtures del contrato usan indentación y salto final. El JSON es semánticamente igual, pero los hashes de archivo son distintos. [Comandos, stdout, instantes observados y ambos hashes](producer-records.json). [Resumen estructurado](validation-summary.json).

## Capturas reales de Flet

![Dos fotografías independientes](01-two-virtual-photos.png)

Las fotos son vistas virtuales de ortofoto; las poses/AGL son sintéticas. Atribución: obra derivada del servicio PNOA máxima actualidad, CC BY 4.0 scne.es; fecha de adquisición desconocida. [Condiciones IGN](https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf).

![Misión planificada, offline](03-supervisor-planned.png)

![Misión completada histórica](04-supervisor-completed.png)

![Evidencia, autorización registrada y timeline desplazable](05-supervisor-timeline.png)

[Metadatos de fotografía](01b-photo-metadata.png) · [álbum inválido](02-invalid-album-cleared.png) · [snapshot inválido](06-supervisor-invalid-rejected.png). Las capturas comprueban foco/ventana antes y después; no se capturan otras aplicaciones.

## Ausencia de autoridad y límites

Los sockets TCP de prueba se asignan dinámicamente y pertenecen solo a esta prueba, sin ocupar los puertos SITL existentes. No hubo conexiones ni bytes recibidos. Los tests de modelo prohíben llamadas a conectar, seleccionar, configurar, asignar rutas, autorizar o pedir comandos; las huellas del estado local permanecen iguales.

En Windows UIA los botones Flutter ARM/TAKEOFF informaron IsEnabled=True ya antes de la importación y después exactamente igual. Se conserva la observación; no se declara falsamente IsEnabled=False. Las propiedades reales de los controles Flet se verificaron separadamente: disabled=True con guard MONITOR incluso al importar APPROVED y COMPLETED. Los logs, la configuración y los contadores de tráfico se contrastan como evidencia adicional.

El COMPLETED pertenece al vuelo REAL_SITL histórico de 28/11/2026 y fue reverificado por el productor al exportarlo; no es un vuelo nuevo. SafeFlight valida el documento y muestra lo acreditado por el productor, sin autenticar al emisor ni tener las trazas originales en el consumidor. El rover sigue dependiendo del registro, sin contrato independiente de finalización.

Las fotos no usan telemetría SITL ni AGL observada. El panel y el proveedor quedan separados hasta disponer de un snapshot de pose sincronizado, identidad/UUID y una fuente AGL verificable; GPS/HOME no se convierten por suposición en AGL. No se alteran failsafes, hardware o políticas operativas.

## Reproducción y trazabilidad

Ver los comandos de [SUPERVISOR_MISSION_CONSUMER.md](../../SUPERVISOR_MISSION_CONSUMER.md). El coordinador `tests/gui/supervisor_file_interop.py` exige el hash revisado del productor y escribe solo en directorios de intercambio/validación explícitos, fuera del TFG. Los timestamps de exportación observada son distintos de los timestamps de evidencia que conserva el snapshot.

Los intentos de preparación fallidos se conservan fuera de Git, sin contarlos como PASS: reloj fijo de prueba anterior a dos fixtures; comparación inicial de serializaciones distintas; selecciones ambiguas de controles nativos y uso inicial inadecuado de IsEnabled. No se relajaron los límites del consumidor ni se modificaron las etiquetas de referencia para resolverlos.

