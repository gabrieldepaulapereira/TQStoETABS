"""Integracao opcional com o ETABS via COM (comtypes). Nunca e dependencia para gerar o .e2k.

Importar este pacote nao importa comtypes; a sessao so o carrega ao iniciar.
"""

from .session import EtabsComError, EtabsSession, com_available, find_etabs_executables, resolve_etabs_exe

__all__ = ["EtabsComError", "EtabsSession", "com_available", "find_etabs_executables", "resolve_etabs_exe"]
