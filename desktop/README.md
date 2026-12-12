# Tqs2Etabs — aplicativo desktop

Casca desktop (Tauri + React + TypeScript + Vite + Tailwind) sobre o motor `tqs2etabs`, exposto por um
sidecar Python (`../engine/`, FastAPI). Mesmo stack do Walls Design (TS Design). Arquitetura:
[../docs/DESKTOP_ARCHITECTURE.md](../docs/DESKTOP_ARCHITECTURE.md).

## Pré-requisitos (uma vez)

- Node + pnpm, Rust (MSVC), Python 3.12+.
- Dependências do motor: `pip install -e ".[desktop]"` na raiz do repo (ou `pip install fastapi "uvicorn[standard]" websockets`).
- Dependências do front: `pnpm install` (nesta pasta).
- Ícones do app (para `tauri build`): `pnpm tauri icon caminho/para/logo.png` (gera `src-tauri/icons/`).

## Desenvolvimento

```
pnpm tauri dev
```

A casca Rust sobe o motor automaticamente com `python -m engine.main` (raiz do repo, `PYTHONPATH=src`).
Para usar outro interpretador, defina `TQS2ETABS_PYTHON`.

Para mexer só no front, sem Tauri: `pnpm dev` (Vite em http://localhost:1420) e rode o motor à parte
(`cd .. && set PYTHONPATH=src && python -m engine.main --port 8765 --token ""`); o front usa `VITE_ENGINE_URL`.

## Build (instalador)

```
python ../tools/build_desktop.py
```

Congela o motor (PyInstaller → `src-tauri/motor-dist/Tqs2EtabsEngine.exe`) e gera o instalador NSIS em
`src-tauri/target/release/bundle/nsis/`.

## Estrutura

- `src/api/` — cliente do motor (`engine.ts`: porta+token via Tauri, REST `/api/v1` + WebSocket; `types.ts`).
- `src/store.ts` — estado global (zustand): projeto `.t2e`, varredura, job de conversão.
- `src/App.tsx` — shell (sidebar por etapas, topbar, barra de status).
- `src/pages/` — Dashboard, Importar, Modelo, Exportar, Opções, Ajuda.
- `src/components/ui.tsx` — peças do design system.
- `src-tauri/` — casca Rust (sobe/encerra o sidecar; comandos `engine_info`, `engine_restart`).
