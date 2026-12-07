# Голосовые сообщения

- Кнопка микрофона рядом со скрепкой
- MediaRecorder (webm/opus) → AES-GCM → `/api/media/upload` → MLS/history plaintext `{ t: "voice", media: {...} }`
- Пузырь: play/pause + длительность
- Превью в списке: «Голосовое сообщение»
- `Permissions-Policy: microphone=(self)`
- Макс. 2 минуты записи

## Тест
1. Открыть чат → 🎤 → разрешить микрофон → Стоп → сообщение уходит
2. У собеседника play работает
3. F5 → голосовое из history (если history-key ок)
