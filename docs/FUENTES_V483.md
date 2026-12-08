# Fuente de StemMIDI Studio 2.1.467 (V483)

Esta revisión contiene los módulos Python de la candidata V481 utilizada sin cambios funcionales de interfaz en V483 y recursos originales. La distribución de V483 aplica además parches de empaquetado y de dependencias. El manifiesto registra los archivos copiados y sus hashes.

- `entry_v467.py`, `startup_v467.py` y `main.py`: entradas y aplicación.
- `build_sources/`: receta original de Nuitka, código del launcher, de la intro y del instalador de motores, con su inventario.
- `native_midi_dsp.cpp`, `channel_eq_native.cpp`, `sample_delay_native.cpp` y fuentes CoreAudio: código nativo propio.
- `intro/StemMIDI_Intro_Definitiva.mp4`: recurso fuente; los archivos generados de audio y fotogramas y los binarios compilados no se guardan en Git.

La receta original conserva la estructura de rutas de desarrollo; no constituye un proceso de construcción reproducible de una sola orden. Para restaurar la distribución hacen falta las dependencias macOS Intel, bibliotecas nativas compiladas y paquetes de ejecución separados. Las fuentes correspondientes de terceros se facilitan en la release original.

El lanzamiento binario mantiene su etiqueta y sus descargas. La etiqueta complementaria `v2.1.467-source` identifica esta sincronización de código y recursos; no se reescribe el historial ni se cambian los instaladores publicados.
