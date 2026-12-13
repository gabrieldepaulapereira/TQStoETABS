"""Motor local (sidecar) do Tqs2Etabs Desktop.

Expoe o pacote de engenharia `tqs2etabs` (intacto) por uma API FastAPI local, consumida pelo app Tauri/React.
Nada de regra de engenharia vive aqui: estas rotas apenas validam a entrada, despacham para threads/processos
e serializam o resultado. Espelha o padrao `engine/` do Walls Design (TS Design).
"""

from .version import APP_VERSION, CORE_VERSION

__all__ = ["APP_VERSION", "CORE_VERSION"]
