# Preparación de una entrega de código

La rama de desarrollo es `feature/desktop-multidrone-stabilization`. Los commits
locales conservan el nombre y correo Git del propietario. No se añaden firmas,
coautorías ni trailers automáticos.

Los diagnósticos históricos contienen rutas de la máquina y otros metadatos del
entorno. Se conservan sus bytes y hashes; tampoco se reescriben los commits que
respaldan las evidencias. Una rama con ese historial todavía no es una entrega
de historial depurado.

Para preparar un paquete portable revisable, después de guardar los cambios en
un commit local:

```powershell
& .\.venv\Scripts\python.exe scripts\export_source.py --revision HEAD `
  --destination C:\Temp\SafeFlight-source `
  --archive C:\Temp\SafeFlight-evidence-originals
```

Ambos destinos deben ser nuevos y estar separados. El exportador lee únicamente
el commit indicado. Copia los originales excluidos a un archivo local separado,
conserva el resto del código y genera `source-inventory.json` con commit de origen,
SHA-256, tamaño y ubicación lógica de cada archivo. No incluye `.git`, historiales,
configuración Git local, reflogs, cachés ni entornos Python. Las exclusiones están
enumeradas en `packaging/publication-excludes.txt`. Los informes y capturas públicos
de las campañas se conservan; algunos vínculos a diagnósticos archivados requieren
consultar la revisión original. La exportación no representa una nueva prueba.

Antes de publicar se deben revisar contenido, nombres, metadatos y cualquier
artefacto adicional. Una vez comprobado, el paquete puede servir de base a una
entrega con historial nuevo, preservando el inventario y el archivo privado para
trazabilidad. Se prepara un candidato Git independiente, sin remoto, sobre el paquete revisado.
Conserva `source-inventory.json` para enlazar la revisión original y utiliza una
rama técnica neutral. Su commit inicial es una nueva instantánea, no una
reescritura de commits existentes. Publicarlo requiere decidir el destino; este
procedimiento no cambia el historial existente ni actualiza ningún remoto.

Los nombres de tecnologías del sistema —Hermes, LangGraph, LLM y MCP— mantienen
su significado técnico. Las ramas o worktrees de Android y del TFG no se renombran
desde este trabajo de Desktop.

El exportador con archivo de originales se utiliza sobre la revisión de origen
que aún contiene esos diagnósticos. El candidato independiente conserva su
inventario y referencias, pero no contiene los cinco originales excluidos. Para
volver a archivar esos originales hay que acudir a su repositorio o archivo
separado; el exportador falla si no encuentra los archivos requeridos.

En el candidato consolidado, el inventario de origen se conserva en
`provenance/initial-source-inventory.json`. Los paquetes nuevos llevan un
inventario de la revisión actual generado al preparar el ZIP; no se edita el
inventario histórico para hacerlo pasar por una medición nueva.
