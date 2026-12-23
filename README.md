# applogistica

Plataforma de logística y distribuidores de Rizos Felices.

| Carpeta | Qué es |
|---|---|
| [`frontend/`](frontend/) | React 19 + Vite |
| [`backend/`](backend/README.md) | Python + FastAPI sobre MongoDB Atlas, monolito modular |
| [`docs/`](docs/) | Especificación (`requerimientos-*.md`), plan por fases y PRD |

Empezar por [`docs/plan-fases-backend.md`](docs/plan-fases-backend.md).

## Desarrollo local

1. MongoDB con replica set y el backend: ver [`backend/README.md`](backend/README.md).
2. Frontend contra el backend:

```powershell
cd frontend
copy .env.example .env.local
npm install
npm run dev
```

Sin `VITE_API_URL` el frontend arranca en **modo demostración** (datos en el navegador y cuentas de prueba), útil para trabajar pantallas sin servidor.
