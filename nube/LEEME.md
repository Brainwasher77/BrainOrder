# BrainOrder Móvil

`web/` es la app del celular (sin librerías que instalar; `chacha.js` es noble-ciphers, MIT) y `src/index.js` el buzón cifrado. Los dos se publican juntos en Cloudflare (Workers + D1).

- Probar aquí: `npm i`, `npx wrangler d1 migrations apply brainorder-buzon --local`, `npx wrangler dev`. En BrainOrder, `movil_url` en config.json apunta a esa dirección.
- Publicar: Cloudflare (proyecto `brainorder`) publica solo cada cambio de la rama elegida en Settings → Builds: carpeta `/nube`, comando `npx wrangler d1 migrations apply brainorder-buzon --remote && npx wrangler deploy`. La dirección va en `movil.URL`.
- La llave viaja en el código QR, después del «#»: la nube solo guarda texto cifrado (ChaCha20-Poly1305).
- Si cambias archivos de `web/`, sube el número de `V` en `sw.js`.
