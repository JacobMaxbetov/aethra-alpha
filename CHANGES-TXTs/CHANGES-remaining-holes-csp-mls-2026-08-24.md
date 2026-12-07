# Remaining security holes closure (2026-08-24, follow-up)

## Closed

### CSP harden (was P1)
- Built static Tailwind → `app/static/genix-tailwind.css` (~28 KiB minify)
- Extracted inline `<style>` → `app/static/genix-app.css`
- Removed `cdn.tailwindcss.com` from HTML and CSP `script-src`
- Removed `style-src 'unsafe-inline'`
- Converted remaining HTML `style=` attributes to CSS classes
- Google Fonts still via stylesheet link (style-src + font-src google)

**Rebuild after UI class changes:**
```bash
npx tailwindcss -c tailwind.config.js -i input.css -o app/static/genix-tailwind.css --minify
```

### MLS Remove parity
- Confirmed kick already relays `propose_and_commit_remove` commit
- **leave**: self-Remove commit + relay + `dropGroup` before server ACL leave
- Fallback ACL-only if leaf_index unknown (after F5 without leaf-map restore)

### Outbox backoff
- Already present (Sprint D): timer + exponential 3s→2min + badge — marked closed in AGENTS

### Prior audit patches (unchanged)
- history_keys / key_packages rate limits
- client_msg_id on POST /messages/

## Still open (P2 / product)
- Production media offload (Tailscale + RPi monitoring)
- Broader automated tests
- Tokens in localStorage → optional httpOnly cookie redesign
- Optional: self-host Inter/Space Grotesk fonts

## Files
- `app/main.py` (CSP)
- `app/static/index.html`
- `app/static/genix-tailwind.css` (new)
- `app/static/genix-app.css` (new)
- `app/static/app.js` (leave self-Remove)
- `AGENTS.MD`
- this CHANGES file
