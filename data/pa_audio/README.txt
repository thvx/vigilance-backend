PERIFONEO — audios por categoria
=================================

Coloca aqui un archivo .mp3 por cada categoria, con el nombre EXACTO
(en minusculas, con guion bajo) que se indica abajo. El backend los lee
de esta carpeta y los transmite en vivo al altavoz cuando se dispara
una alerta (automatica) o cuando un operador perifonea manualmente
desde el panel.

  armed_threat.mp3
  robbery.mp3
  assault.mp3
  vandalism.mp3
  intrusion.mp3
  suspicious.mp3
  theft.mp3
  vehicle_theft.mp3

Los primeros 6 son los que la IA puede disparar automaticamente al
detectar una anomalia. "theft" y "vehicle_theft" solo se usan cuando
un operador perifonea manualmente desde el panel (el modelo actual no
las detecta por si solo).

No hace falta subir las 8 el primer dia: las que falten simplemente no
se podran perifonear (el backend devuelve un error claro en vez de
fallar en silencio) hasta que subas el archivo correspondiente.

Requisitos del archivo:
  - Formato MP3 (audio/mpeg). Si tu grabacion esta en otro formato,
    convierte a MP3 antes de subir (ej. con ffmpeg:
    ffmpeg -i entrada.wav -codec:a libmp3lame -qscale:a 4 salida.mp3)
  - Duracion recomendada: 8-15 segundos, para que el mensaje se repita
    con claridad sin saturar el altavoz.
  - El texto exacto de cada categoria (para grabar o generar por TTS)
    esta documentado junto a CRIME_MESSAGES en
    vigilance-backend/services/pa_service.py.

Para reemplazar un audio: simplemente sobrescribe el archivo con el
mismo nombre. No requiere reiniciar el backend.
