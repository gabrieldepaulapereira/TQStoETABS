"""Leitor independente (Python puro, sem SDK/DLL) do EDIFICIO.DAT do Modelador Estrutural TQS.

Formato (medido no arquivo e confirmado no código de gravação do EAGME.DLL, classe de E/S CObjIoD):
- cabeçalho: str32 "TQS Modelador Estrutural", str32 "Planta de formas" (planta) | "Dados do edificio" (raiz),
  u32 versão (=1);
- registros: u32 tipo (TYPE_* do SDK, m_ilista), u32 identobj, BLOCO do objeto (Serialize virtual, slot 0x178);
- BLOCO (CObjIoD +0x1b0/+0x1b8): u32 fim_absoluto, u32 n_proprios, conteúdo. n_proprios conta só os bytes
  próprios do bloco (sem sub-blocos). Na leitura (CObjIoD +0x1c0/+0x30) cada leitura desconta de
  n_proprios; se esgotar, o campo vem ZERADO sem consumir bytes (compatibilidade de versões) e o fecho
  do bloco salta para fim_absoluto;
- primitivas: int32 LE, double LE, str32 = int32 n + n bytes cp1252 (sem terminador). Seções nomeadas
  (+0x1d8/+0x1e0) não geram bytes no binário. CCoord = 2 doubles sem bloco; CLinha/m_polig =
  int32 npontos + coords, sem bloco; m_range = CLinha + int32 m_indef, sem bloco.

Este módulo lê as classes necessárias para montar grelhas: CVigas (0), CLajes (2), CFuros (4),
CCapiteis (5), CForNer (6), CCtrAux (7), CDadPav (11), CLisMal (14, rede de contornos de lajes),
CCarCon (15), CCarLin (16), CCarAre (17), CCarAdi (19), CFuroVig (25), CCarEmp (34), CFuroPil (43) e,
na raiz, CPilares (1) com as CSecPil (13). Outros tipos são pulados (bloco inteiro) e contados em
"nao_lidos". Unidades do arquivo: cm, tf, graus.

Validação (artifacts/edificio-dat): SDK oficial campo a campo 100 % (exceto Beam.beamInsertion, defeito do
SDK); cargas contra LDF 96 % (restante = transformações do TQS); 34 edifícios/753 DAT sem erro.

Saída de ``ler_dat`` (dicionários simples, chaves = nomes de campo do TQS sem o prefixo ``m_``):
``{'cabecalho': {...}, 'objetos': {tipo: [obj, ...]}, 'nao_lidos': {tipo: n}, 'ids': {tipo: [identobj]},
'erros': [...], 'sobras': [(fim, n)], 'faltas': n}``; cada obj tem também 'tipo' e 'identobj'.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

TIPOS = {0: "viga", 1: "pilar", 2: "laje", 4: "furo", 5: "capitel", 6: "forner", 7: "ctraux", 11: "dadpav",
         12: "dadedi", 13: "secpil", 14: "lismal", 15: "carcon", 16: "carlin", 17: "carare", 19: "caradi",
         22: "catalogo", 25: "furovig", 34: "caremp", 43: "furopil"}


class ErroFormato(ValueError):
    pass


class Fluxo:
    """Cursor com a mesma semântica de leitura do CObjIoD (contagem de bytes próprios por bloco)."""

    def __init__(self, buf: bytes, pos: int = 0):
        self.b = buf
        self.p = pos
        self.pilha: list[list[int]] = []  # [fim, restantes_proprios]
        self.sobras: list[tuple[int, int]] = []  # blocos fechados com bytes próprios não interpretados
        self.faltas = 0  # campos do esquema além do gravado (arquivo de versão mais antiga: lidos como 0)

    # --- primitivas
    def _buf(self, n: int) -> bytes:
        if self.pilha:
            topo = self.pilha[-1]
            topo[1] -= n
            if topo[1] < 0:
                self.faltas += 1
                return b"\0" * n
        if self.p + n > len(self.b):
            raise ErroFormato(f"leitura além do fim em {self.p:#x}")
        r = self.b[self.p:self.p + n]
        self.p += n
        return r

    def i32(self) -> int:
        return struct.unpack("<i", self._buf(4))[0]

    def f64(self) -> float:
        return struct.unpack("<d", self._buf(8))[0]

    def s32(self) -> str:
        n = self.i32()
        if n < 0 or n > 1 << 20:
            raise ErroFormato(f"string com tamanho {n} em {self.p:#x}")
        return self._buf(n).decode("cp1252") if n else ""

    # --- blocos
    def abrir(self) -> None:
        if self.p + 8 > len(self.b):
            raise ErroFormato(f"cabeçalho de bloco além do fim em {self.p:#x}")
        fim, n = struct.unpack_from("<II", self.b, self.p)
        if fim < self.p + 8 or fim > len(self.b) or n > fim - self.p - 8 or (self.pilha and fim > self.pilha[-1][0]):
            raise ErroFormato(f"bloco incoerente em {self.p:#x} (fim {fim:#x}, n {n})")
        self.p += 8
        self.pilha.append([fim, n])

    def fechar(self, estrito: bool = True) -> None:
        fim, resto = self.pilha.pop()
        if estrito and resto > 0:
            # sobraram bytes próprios não interpretados: esquema incompleto (versão mais nova do TQS)
            self.sobras.append((fim, resto))
        self.p = fim

    def pular(self) -> None:
        self.abrir()
        self.fechar(estrito=False)

    # --- estruturas sem bloco
    def coord(self) -> tuple[float, float]:
        return (self.f64(), self.f64())

    def linha(self) -> list[tuple[float, float]]:
        n = self.i32()
        if n < 0 or n > 1 << 20:
            raise ErroFormato(f"polilinha com {n} pontos em {self.p:#x}")
        return [self.coord() for _ in range(n)]

    def range_(self) -> dict:
        return {"pontos": self.linha(), "indef": self.i32()}


# ---------------------------------------------------------------- estruturas comuns (com bloco)
def ler_pos(f: Fluxo) -> dict:
    f.abrir()
    x, y = f.coord()
    r = {"x": x, "y": y, "htex": f.f64(), "ang": f.f64(), "imodif": f.i32()}
    f.fechar()
    return r


def ler_ident(f: Fluxo) -> dict:
    f.abrir()
    r = {"numelem": f.i32(), "titulo": f.s32(), "pos": ler_pos(f), "irenumeravel": f.i32(),
         "prefixo": f.s32(), "sufixo": f.s32(), "ncasas": f.i32()}
    f.fechar()
    return r


def ler_carga(f: Fluxo) -> dict:
    """CCarga (m_cargavig, m_cargalaj, m_carga...): m_tipo, lista de CCarreg, m_indef."""
    f.abrir()
    r = {"tipo": f.i32()}
    n = f.i32()
    lst = []
    for _ in range(n):
        f.abrir()
        lst.append({"icaso": f.i32(), "cperm": f.f64(), "cacid": f.f64(), "pd": f.f64(), "ialfa": f.i32(),
                    "iparede": f.i32(), "nomcar": f.s32(), "prefixo": f.s32()})
        f.fechar()
    r["carregs"] = lst
    r["indef"] = f.i32()
    f.fechar()
    return r


def ler_tempret(f: Fluxo) -> dict:
    f.abrir()
    r = {"itemperatura": f.i32(), "iretracao": f.i32(), "retvartemp": f.f64(), "temvarlon": f.f64(),
         "temvartra": f.f64(), "temvarlon2": f.f64(), "temvartra2": f.f64()}
    f.fechar()
    return r


def ler_nompla(f: Fluxo) -> str:
    f.abrir()
    s = f.s32()
    f.fechar()
    return s


def ler_import(f: Fluxo) -> dict:
    f.abrir()
    r = {"idrevit": f.i32(), "famsym": f.s32()}
    f.fechar()
    return r


def _opc(f: Fluxo, leitor=None):
    """Campo int 'existe' seguido do bloco opcional."""
    if f.i32():
        if leitor:
            return leitor(f)
        f.pular()
        return True  # presente, conteúdo não interpretado
    return None


def _seguro(leitor):
    """Envolve o leitor de um bloco: se o conteúdo não bater com o esquema (versão do arquivo), o bloco é pulado
    pelo cabeçalho [fim] e devolve True (presente), sem invalidar o objeto que o contém."""
    def ler(f: Fluxo):
        ini, prof = f.p, len(f.pilha)
        fim = struct.unpack_from("<I", f.b, ini)[0]
        try:
            return leitor(f)
        except (ErroFormato, struct.error):
            del f.pilha[prof:]
            f.p = fim
            return True
    return ler


def ler_info3d(f: Fluxo) -> dict:
    """CInfo3D (EAGME 0x1802c9fa0): elemento inclinado entre plantas — m_plasup/m_plainf (nome da planta, bloco
    m_nompla), m_ipisoauxsup/inf, m_cotasup/inf (cm, relativas à planta), m_iplasup/inf."""
    f.abrir()
    r = {"plasup": ler_nompla(f), "plainf": ler_nompla(f), "ipisoauxsup": f.i32(), "ipisoauxinf": f.i32(),
         "cotasup": f.f64(), "cotainf": f.f64(), "iplasup": f.i32(), "iplainf": f.i32()}
    f.fechar()
    return r


def ler_escada(f: Fluxo) -> dict:
    """CEscada da laje (EAGME 0x180221860): passo, espelho, ajuste final, nº de degraus fixo, plissada."""
    f.abrir()
    r = {"passo": f.f64(), "espelho": f.f64(), "iajustefin": f.i32(), "ajuste": f.f64(), "ndegrausfixo": f.i32(),
         "iplissada": f.i32()}
    f.fechar()
    return r


# ---------------------------------------------------------------- vigas
def ler_geovig(f: Fluxo) -> dict:
    f.abrir()
    r = {"b": f.f64(), "h": f.f64(), "exc": f.f64(), "dfs": f.f64(), "secaonp": f.s32(), "maternp": f.s32(),
         "angsec": f.f64(), "iregiao": f.i32()}
    _opc(f)  # m_previg (pré-moldado)
    _opc(f)  # m_import
    r["misvig"] = _opc(f, ler_misvig)
    r["dfsinc"] = f.f64()
    r["metvig"] = _opc(f, ler_metvig)  # m_metvig (perfil metálico)
    f.fechar()
    return r


def ler_metvig(f: Fluxo) -> dict:
    """CMetVig (m_metvig do CGeoVig): o SDK não expõe os campos (BeamMetalSection vazio). Nos DAT medidos o bloco
    tem 104 bytes próprios = 13 doubles (11 zeros e 1,0; 1,0 no fim em todas as vigas de concreto do URBAN HAUTE).
    Guardamos os doubles crus em 'valores'. O FGREFOR não lê este bloco: a seção/material não padrão do trecho vem
    do nome em secaonp/maternp e do catálogo TSECOES/TMATERIAIS (objeto tipo 22 da raiz; ver ler_catalogo)."""
    f.abrir()
    n = max(0, f.pilha[-1][1]) // 8
    r = {"valores": [f.f64() for _ in range(n)]}
    f.fechar()
    return r


def ler_misvig(f: Fluxo) -> dict:
    f.abrir()
    r = {"idefin": f.i32()}
    for k in ("hinici", "hfinal", "hinicie", "hfinale", "hinicid", "hfinald", "hinicis", "hfinals"):
        r[k] = f.f64()
    r["isecvr"] = f.i32()
    for k in ("basini", "altini", "dfsini", "basfin", "altfin", "dfsfin"):
        r[k] = f.f64()
    f.fechar()
    return r


def ler_inervig(f: Fluxo) -> dict:
    f.abrir()
    r = {"ibcolab": f.i32(), "itorcao": f.i32(), "divtor": f.f64(), "divflex": f.f64(), "inaoquebrlaj": f.i32(),
         "inaoquebrlajdir": f.i32(), "bcolabmax": f.f64(), "icapplastor": f.i32(), "bcolabfix": f.f64()}
    f.fechar()
    return r


_VINC = ("idesativado", "ivigafaixa", "iengastini", "iengastfin", "npp", "iveriffaces", "iajusteaut",
         "ialavancaini", "ialavancafin", "itransic", "itirante", "intervigas")


def ler_vincvig(f: Fluxo) -> dict:
    f.abrir()
    r = {k: f.i32() for k in _VINC}
    f.fechar()
    return r


def ler_insvig(f: Fluxo) -> dict:
    f.abrir()
    r = {"ialinvig": f.i32(), "revvig": f.f64()}
    f.fechar()
    return r


def ler_artic(f: Fluxo) -> dict:
    f.abrir()
    r = {"iartic": f.i32(), "coef": f.f64(), "iarticrz": f.i32(), "coefrz": f.f64(), "iarticrx": f.i32(),
         "coefrx": f.f64(), "iarticfx": f.i32()}
    for k in ("myneg", "mypos", "mzneg", "mzpos"):
        r["isfmax" + k] = f.i32()
        r["esfmax" + k] = f.f64()
    f.fechar()
    return r


def ler_detvig(f: Fluxo) -> dict:
    f.abrir()
    r = {"cobrimento": f.f64(), "itravapil": f.i32(), "idetvigas": f.i32(), "icortina": f.i32(),
         "iprotendida": f.i32(), "icontsolo": f.i32(), "intervpro": f.i32()}
    f.fechar()
    return r


def conexao_laje(v: int) -> tuple[int, float]:
    """m_iengaste/m_iengastd do nó -> (BEAMCONNECTION, fator), como BASME_NOVIG_IENGAST_LER:
    0->0, -2->1, -1->2, -3->3; positivo = fator de engaste v/10000 (tipo 0)."""
    if v in (0, -1, -2, -3):
        return ({0: 0, -2: 1, -1: 2, -3: 3}[v], 0.0)
    return (0, v / 10000.0 if v > 0 else 0.0)


def ler_novig(f: Fluxo) -> dict:
    f.abrir()
    x, y = f.coord()
    r = {"x": x, "y": y, "ioriginal": f.i32(), "ivinc": f.i32()}
    cruz = []
    for _ in range(f.i32()):
        f.abrir()
        cruz.append({"ilista": f.i32(), "identobj": f.i32(), "indint": f.i32(), "ialavanca": f.i32()})
        f.fechar()
    r["objcruz"] = cruz
    r["geovig"] = _opc(f, ler_geovig)  # trecho que começa neste nó
    r["inervig"] = _opc(f, ler_inervig)
    r["ident"] = _opc(f, ler_pos)
    _opc(f)  # m_posdim
    f.pular()  # m_posver
    r["faces"] = [f.linha() for _ in range(3)]
    itr = []
    for _ in range(2):
        it = {"itrface": f.i32(), "intvig": []}
        for _ in range(2):
            it["intvig"].append({"linha": f.linha(), "indef": f.i32()})
        itr.append(it)
    r["itrfaces"] = itr
    r["artici"] = ler_artic(f)
    r["articf"] = ler_artic(f)
    r["identforca"] = f.i32()
    r["iengaste"] = f.i32()
    r["iengastd"] = f.i32()
    r["laje_esq"] = conexao_laje(r["iengaste"])
    r["laje_dir"] = conexao_laje(r["iengastd"])
    _opc(f)  # m_posgrupover
    _opc(f)  # m_import
    _opc(f)  # m_posdfs
    _opc(f)  # m_chamtex
    _opc(f)  # m_novigarco
    f.fechar()
    return r


def ler_viga(f: Fluxo) -> dict:
    f.abrir()
    r = {"ident": ler_ident(f), "geovig": ler_geovig(f), "inervig": ler_inervig(f), "cargavig": ler_carga(f),
         "vincvig": ler_vincvig(f), "insvig": ler_insvig(f), "xyorig": f.linha()}
    r["nos"] = [ler_novig(f) for _ in range(f.i32())]
    r["range"] = f.range_()
    r["tempret"] = _opc(f, ler_tempret)
    r["detvig"] = _opc(f, ler_detvig)
    r["ipisoaux"] = f.i32()
    r["inclinado"] = _opc(f, _seguro(ler_info3d))  # m_info3d (viga inclinada: planta superior/inferior)
    r["iexportavel"] = f.i32()
    _opc(f)  # m_usratrib
    f.fechar()
    return r


# ---------------------------------------------------------------- lajes
def ler_geolaj(f: Fluxo) -> dict:
    f.abrir()
    r = {"itipo": f.i32(), "npp": f.i32(), "h": f.f64(), "dfs": f.f64(), "capa": f.f64(), "hner": f.f64(),
         "ench": f.f64()}
    r["nerv"] = [{"dnerv": f.f64(), "bnervinf": f.f64(), "bnervsup": f.f64()} for _ in range(2)]
    r.update({"tmp1": f.f64(), "tmp2": f.f64(), "dnersec": f.f64()})
    r["cargapp"] = _opc(f, ler_carga)
    r["itrelica"] = f.i32()
    r.update({"nomfab": f.s32(), "nomenc": f.s32(), "nervtcada": f.i32(), "espsec": f.f64(), "bvigota": f.f64(),
              "hvigota": f.f64(), "minipainel": f.i32(), "capainf": f.f64(), "ailajex": f.f64(),
              "ailajey": f.f64(), "volforner": f.f64(), "iregiao": f.i32(), "secaonp": f.s32(),
              "idconf": f.s32(), "altperf": f.f64(), "basperf": f.f64(), "abaperf": f.f64(),
              "dfssupadi": f.f64(), "dfsinfadi": f.f64()})
    f.fechar()
    return r


def ler_grelaj(f: Fluxo) -> dict:
    f.abrir()
    r = {"idiscret": f.i32(), "iplastif": f.i32(), "ibaseelast": f.i32(), "cmolbaseelast": f.f64(),
         "idiscresc": f.i32(), "gapzp": f.f64(), "gapzn": f.f64(), "cmolbaseelatx": f.f64(),
         "cmolbaseelaty": f.f64()}
    f.fechar()
    return r


def ler_detlaj(f: Fluxo) -> dict:
    f.abrir()
    r = {"idetalhavel": f.i32(), "idiafrg": f.i32(), "iprotendida": f.i32(), "cobrimento": f.f64(),
         "icontsolo": f.i32(), "gaman": f.f64(), "ibalanco": f.i32(), "vaoest": f.f64(), "icobertura": f.i32(),
         "iplana": f.i32(), "idirarma": f.i32()}
    f.fechar()
    return r


def ler_laje(f: Fluxo) -> dict:
    f.abrir()
    r = {"ident": ler_ident(f), "cargalaj": ler_carga(f), "geolaj": ler_geolaj(f), "grelaj": ler_grelaj(f),
         "posangpri": ler_pos(f)}
    f.pular()  # m_posdim
    f.pular()  # m_posver
    f.pular()  # m_posdfs
    r["idmalha"] = f.i32()
    r["tempret"] = _opc(f, ler_tempret)
    r["ipisoaux"] = f.i32()
    r["ilajeinc"] = _opc(f, _seguro(ler_lajeinc))  # m_lajeinc (laje inclinada / rampa: apoios sup/lat/inf)
    r["info3d"] = _opc(f, _seguro(ler_info3d))  # m_iexisteinfo3d + CInfo3D
    r["iescada"] = _opc(f, _seguro(ler_escada))  # m_iescada + m_escada
    r["detlaj"] = _opc(f, ler_detlaj)
    r["ipatamar"] = f.i32()
    r["identesc"] = f.s32()
    _opc(f)  # m_import
    r["iexportavel"] = f.i32()
    r["lajsovol"] = _opc(f)
    _opc(f)  # m_usratrib
    f.fechar()
    return r


# ---------------------------------------------------------------- contornos, furos, capitéis
def ler_ctraux(f: Fluxo) -> dict:
    f.abrir()
    r = {"linha": f.linha()}
    r["range"] = f.range_() if f.i32() else None
    r["ipisoaux"] = f.i32()
    r["inclinado"] = _opc(f, _seguro(ler_info3d))
    _opc(f)  # m_import
    f.fechar()
    return r


def ler_furo(f: Fluxo) -> dict:
    f.abrir()
    r = {"polig": f.linha(), "irecorte": f.i32(), "range": f.range_(), "ipisoaux": f.i32(),
         "isobrecapa": f.i32(), "identobjfur": f.i32() - 1}
    f.fechar()
    return r


def _ler_furo_elem(f: Fluxo, campo_ident: str, com_flags: bool) -> dict:
    f.abrir()
    x, y = f.coord()
    r = {"x": x, "y": y, "b": f.f64(), "h": f.f64(), "dfs": f.f64(), "ipisoaux": f.i32(), campo_ident: f.i32(),
         "itrecho": f.i32(), "btrecho": f.f64(), "angtrecho": f.f64(), "range": f.range_(), "polig": f.linha(),
         "poligenv": f.linha()}
    if com_flags:
        _opc(f)  # m_postex
    else:
        f.pular()
    r["ident"] = f.s32()
    r["ifurocirc"] = f.i32()
    if com_flags:
        _opc(f)  # m_import
        _opc(f)  # m_chamtex
    else:
        f.pular()
        f.pular()
    r["identobjfur"] = f.i32() - 1
    f.fechar()
    return r


def ler_furovig(f: Fluxo) -> dict:
    """CFuroVig: o gravador escreve também m_ireferencia depois de m_ifurocirc."""
    f.abrir()
    x, y = f.coord()
    r = {"x": x, "y": y, "b": f.f64(), "h": f.f64(), "dfs": f.f64(), "ipisoaux": f.i32(), "identobjviga": f.i32(),
         "itrecho": f.i32(), "btrecho": f.f64(), "angtrecho": f.f64(), "range": f.range_(), "polig": f.linha(),
         "poligenv": f.linha()}
    _opc(f)  # m_postex
    r["ident"] = f.s32()
    r["ifurocirc"] = f.i32()
    r["ireferencia"] = f.i32()
    _opc(f)  # m_import
    _opc(f)  # m_chamtex
    r["identobjfur"] = f.i32() - 1
    f.fechar()
    return r


def ler_furopil(f: Fluxo) -> dict:
    return _ler_furo_elem(f, "identobjsecpil", com_flags=False)


def ler_forner(f: Fluxo) -> dict:
    """CForNer (tipo 6): uma fôrma (cubeta) de laje nervurada: ponto, tamanhos X/Y, ângulo, variações."""
    f.abrir()
    r = {"pt": f.coord(), "tamx": f.f64(), "tamy": f.f64(), "ang": f.f64(), "vartx": f.f64(), "varty": f.f64(),
         "range": f.range_(), "ipisoaux": f.i32()}
    _opc(f)
    f.fechar()
    return r


def ler_capitel(f: Fluxo) -> dict:
    f.abrir()
    r = {"polig": f.linha(), "range": f.range_(), "h": f.f64(), "divflx": f.f64()}
    r["imalhas"] = [f.i32() for _ in range(f.i32())]
    f.pular()  # m_postex
    f.pular()  # m_posver
    r["ipisoaux"] = f.i32()
    _opc(f)
    f.fechar()
    return r


# ---------------------------------------------------------------- cargas
def ler_carcon(f: Fluxo) -> dict:
    f.abrir()
    r = {"pt": f.coord(), "poscar": ler_pos(f)}
    for k in ("fx", "fy", "fz", "mx", "my"):
        r[k] = ler_carga(f)
    r["range"] = f.range_()
    r["r"] = f.f64()
    r["ipisoaux"] = f.i32()
    f.fechar()
    return r


def ler_carlin(f: Fluxo) -> dict:
    f.abrir()
    r = {"pt1": f.coord(), "pt2": f.coord(), "carga": ler_carga(f), "range": f.range_(), "ipisoaux": f.i32()}
    if f.i32():
        f.abrir()
        r["paresp"] = {"x": f.f64(), "y": f.f64(), "espessura": f.f64(), "altura": f.f64()}
        f.pular()  # m_import
        f.fechar()
    f.fechar()
    return r


def ler_carare(f: Fluxo) -> dict:
    f.abrir()
    r = {"poscar": ler_pos(f), "polig": f.linha(), "carga": ler_carga(f), "range": f.range_(), "ipisoaux": f.i32()}
    f.fechar()
    return r


def ler_caradi(f: Fluxo) -> dict:
    f.abrir()
    r = {"poscar": ler_pos(f), "pt": f.coord(), "carga": ler_carga(f), "r": f.f64(), "range": f.range_(),
         "ipisoaux": f.i32()}
    f.fechar()
    return r


def ler_caremp(f: Fluxo) -> dict:
    f.abrir()
    r = {"posident": ler_pos(f), "cargatopo": ler_carga(f), "cargabase": ler_carga(f),
         "planttopo": ler_nompla(f), "plantbase": ler_nompla(f), "ptini": f.coord(), "ptfin": f.coord(),
         "range": f.range_()}
    f.fechar()
    return r


# ---------------------------------------------------------------- dados do pavimento
def ler_dadpav(f: Fluxo) -> dict:
    f.abrir()
    r = {"escala": f.f64(), "iprimviga": f.i32(), "iprimlaje": f.i32()}
    f.pular()  # m_contpil (padrão de condição de contorno de pilar)
    f.abrir()  # m_plapil
    r["plapil"] = [ler_nompla(f) for _ in range(f.i32())]
    f.fechar()
    r["geovig"] = ler_geovig(f)
    r["cargavig"] = ler_carga(f)
    r["inervig"] = ler_inervig(f)
    r["vincvig"] = ler_vincvig(f)
    r["insvig"] = ler_insvig(f)
    for _ in range(f.i32()):
        f.pular()  # m_lisref (referências externas)
    r["cargalaj"] = ler_carga(f)
    r["geolaj"] = ler_geolaj(f)
    r["grelaj"] = ler_grelaj(f)
    r["iengast"] = f.i32()
    r["valengast"] = f.f64()
    r["iexiste"] = f.i32()
    for k in ("carconfx", "carconfy", "carconfz", "carconmx", "carconmy", "cargalin", "cargaare"):
        r[k] = ler_carga(f)
    for k in ("caph", "capdivflx"):
        r[k] = f.f64()
    r["ibasenerv"] = f.i32()
    for k in ("tamxnerv", "tamynerv", "espxnerv", "espynerv"):
        r[k] = f.f64()
    for k in ("titcor", "rotuloh", "rotulov", "rotuloi"):
        r[k] = f.s32()
    r["angeixo"] = f.f64()
    r["iangeixo"] = f.i32()
    r["irefcorori"] = f.i32()
    if f.i32():
        r["tempretvig"] = ler_tempret(f)
        r["tempretlaj"] = ler_tempret(f)
    r["detvig"] = _opc(f, ler_detvig)
    r["cobrpil"] = f.f64()
    r["cargaadi"] = _opc(f, ler_carga)
    r["icotardisteixo"] = f.i32()
    r["idirecaoeixo"] = f.i32()
    r["detlaj"] = _opc(f, ler_detlaj)
    r["identesc"] = f.s32()
    _opc(f)  # m_furovig (padrão de furo em viga)
    if f.i32():  # m_icargamovel
        for k in ("carconfx2", "carconfy2", "carconfz2", "carconmx2", "carconmy2"):
            r[k] = ler_carga(f)
    r["dimlfc"] = f.f64()
    r["icontsolo"] = f.i32()
    r["iexportavelv"] = f.i32()
    r["iexportavell"] = f.i32()
    r["icargadinvuc"] = f.i32()
    r["ilivrfx"] = f.i32()
    if f.i32():
        r["identvig"] = ler_ident(f)
        r["identlaj"] = ler_ident(f)
    r["iprimljp"] = f.i32()
    f.fechar()
    return r


# ---------------------------------------------------------------- pilares (raiz)
def ler_contpil(f: Fluxo) -> dict:
    f.abrir()
    r = {"iapogre": f.i32(), "coefmola": [f.f64() for _ in range(5)], "ipuncaoobrig": f.i32(),
         "idiscretmodel": f.i32()}
    r["gaps"] = [f.f64() for _ in range(6)] if f.i32() else None
    r["iconslam"] = f.i32()
    f.fechar()
    return r


def ler_geopil(f: Fluxo) -> dict:
    f.abrir()
    r = {"itpsec": f.i32(), "b1": f.f64(), "h1": f.f64(), "b2": f.f64(), "h2": f.f64(), "ang": f.f64(),
         "maternp": f.s32(), "secaonp": f.s32(), "ipremold": f.i32()}
    _opc(f)  # m_metpil
    f.fechar()
    return r


def ler_inspil(f: Fluxo) -> dict:
    f.abrir()
    r = {"ipilins": f.i32(), "ipilcan": f.i32(), "revpil": f.f64(), "intermed": f.i32()}
    f.fechar()
    return r


def ler_infopla2(f: Fluxo) -> dict:
    f.abrir()
    r = {"contpil": ler_contpil(f)}
    r["iengast"] = [f.i32() for _ in range(f.i32())]
    r["idefcontpil"] = f.i32()
    r["cflamx"] = f.f64()
    r["cflamy"] = f.f64()
    ncons = f.i32()
    for _ in range(ncons):
        f.pular()  # CConsolo
    r["nconsolos"] = ncons
    r["itravadox"] = f.i32()
    r["itravadoy"] = f.i32()
    r["fckpil"] = f.s32()
    if f.i32():  # m_iposdimdef
        for _ in range(4):
            f.pular()
    _opc(f)  # m_chamtex
    _opc(f)  # m_blocotrans
    r["cobrpil"] = f.f64()
    r["icontsolo"] = f.i32()
    r["iarticbt"] = f.i32()
    r["icargadinvuc"] = f.i32()
    f.fechar()
    return r


def ler_secpil(f: Fluxo) -> dict:
    f.abrir()
    f.pular()  # m_posident
    f.pular()  # m_posdim
    f.pular()  # m_posver
    r = {"plamorre": ler_nompla(f), "contpil": ler_contpil(f), "ptins": f.coord(), "geopil": ler_geopil(f),
         "polig": f.linha(), "inspil": ler_inspil(f), "nengast": f.i32()}
    r["range"] = f.range_() if f.i32() else None
    r["inaousado"] = f.i32()
    infopla = {}
    for _ in range(f.i32()):
        nome = f.s32()
        infopla[nome] = ler_infopla2(f)
    r["infopla"] = infopla
    r["cobrpil"] = f.f64()
    r["inaousado2"] = f.i32()
    _opc(f)  # m_posgrupover
    _opc(f)  # m_import
    _opc(f)  # m_chamtex
    _opc(f)  # m_blocotrans
    if f.i32():  # m_ilameditdef
        f.abrir()
        r["lamedit"] = [f.linha() for _ in range(f.i32())]
        r["lameditgr"] = _opc(f, _seguro(ler_lameditgr))  # m_iexistgr + grupos de lâminas
        f.fechar()
    r["coment"] = f.s32()
    f.fechar()
    return r


def ler_lameditgr(f: Fluxo) -> list[list[int]]:
    """m_lameditgr (EAGME 0x180234620 → 0x180233980): grupos de lâminas editadas do pilar-parede — m_numgru e,
    por grupo, um bloco CLamEditUm com m_numelem índices de m_lamedit. Consumido pelo pórtico/núcleo rígido
    (FPORFOR, PNUCRIG); nenhum programa da cadeia da grelha o lê."""
    f.abrir()
    grupos = []
    for _ in range(f.i32()):
        f.abrir()
        grupos.append([f.i32() for _ in range(f.i32())])
        f.fechar()
    f.fechar()
    return grupos


def ler_detpil(f: Fluxo) -> dict:
    f.abrir()
    r = {"hfun": f.f64(), "ihvg": f.i32(), "dfspil": f.f64(), "idetalhavel": f.i32(), "dfstopo": f.f64(),
         "icortina": f.i32(), "inasceforafund": f.i32(), "ificticio": f.i32(), "ipilarpar": f.i32(),
         "ideimpnivelpav": f.i32(), "icargadinvuc": f.i32()}
    f.fechar()
    return r


def ler_pormol(f: Fluxo) -> dict:
    """m_pormol (FUN_180283ed0): vínculo do pilar no pórtico por direção RX RY RZ TX TY TZ —
    m_iapopor (0 livre/def., 1 ART, 2 ELA, 3 REC), m_pormola (coeficientes) e GAPs."""
    f.abrir()
    r = {"iapopor": [f.i32() for _ in range(6)], "pormola": [f.f64() for _ in range(6)]}
    r["gaps"] = [f.f64() for _ in range(6)] if f.i32() else None
    f.fechar()
    return r


_FUNDAC_D = ("sapdimx", "sapdimy", "saptx", "sapty", "sapexcx", "sapexcy", "saphs", "saph0x", "saph0y", "blodimx",
             "blodimy", "bloalt")


def ler_fundac(f: Fluxo) -> dict:
    """m_fundac (EAGME FUN_180243f50): tipo (0 sapata, 1 bloco sobre estacas, 2 tubulão), dimensões de sapata e
    bloco, tubulão, cálice (FUN_180234e00: 3 int + 10 double), m_icgblocestac, m_igenerico, m_ipoligdef,
    m_iestacasdef, m_isecestaca, m_bloestaca, m_poligfund (polilinha sem bloco, FUN_1802d2d70) e m_estacas
    (FUN_180133a90: bloco com m_numestind e um bloco CFundacEst por estaca, FUN_1801336e0: m_ptins, m_bloestaca,
    m_estacaang, m_iusarang) — usados no DCG do bloco (FUN_18023b260). Identificações e divisões de sapata:
    puladas no fecho do bloco."""
    f.abrir()
    r = {"itipofundac": f.i32(), "idimpildef": f.i32(), "dimxpildef": f.f64(), "dimypildef": f.f64()}
    r.update({k: f.f64() for k in _FUNDAC_D})
    r.update({"numest": f.i32(), "iblofor": f.i32(), "blodiam": f.f64(), "bloaltb": f.f64(), "blodistx": f.f64(),
              "blodisty": f.f64(), "distface": f.f64(), "icalceix": f.i32(), "imediday": f.i32(),
              "ivigapofun": f.i32(), "bloaltesc": f.f64(), "tubdia": f.f64(), "tubalt": f.f64(),
              "tubdiarod": f.f64(), "tubaltrod": f.f64()})
    try:
        r.update({"tubaltcon": f.f64(), "itubalarg": f.i32(), "tubbasalarg": f.f64(), "tubangrot": f.f64(),
                  "iblocotub": f.i32(), "itemcalice": f.i32()})
        f.abrir()  # m_calice
        r["calice"] = [f.i32(), f.i32(), f.i32()] + [f.f64() for _ in range(10)]
        f.fechar(estrito=False)
        r.update({"icgblocestac": f.i32(), "igenerico": f.i32(), "ipoligdef": f.i32(), "iestacasdef": f.i32(),
                  "isecestaca": f.i32(), "bloestaca": f.s32(), "poligfund": f.linha()})
        f.abrir()  # m_estacas
        n = f.i32()
        est = []
        for _ in range(max(0, min(n, 10000))):
            f.abrir()
            est.append({"ptins": f.coord(), "bloestaca": f.s32(), "estacaang": f.f64(), "iusarang": f.i32()})
            f.fechar(estrito=False)
        f.fechar(estrito=False)
        r["estacas"] = est
        r["estacaang"] = f.f64()
    except ErroFormato:
        r.setdefault("estacas", [])
    f.fechar(estrito=False)
    return r


def ler_pilar(f: Fluxo) -> dict:
    f.abrir()
    r = {"ident": ler_ident(f), "planasce": ler_nompla(f), "detpil": ler_detpil(f), "icodnasce": f.i32(),
         "iptfixo": f.i32(), "ptfixo": f.coord()}
    secs = []
    for _ in range(f.i32()):
        ident = f.i32()
        s = ler_secpil(f)
        s["identobj"] = ident
        secs.append(s)
    r["secoes"] = secs
    r["cargaestim"] = ler_carga(f)
    for k in ("itirante", "isupvento", "iverifinter", "inclinado", "ifundacao"):
        r[k] = f.i32()
    r["pormol"] = _opc(f, ler_pormol)
    if f.i32():  # m_ilerfund
        r["ideffund"] = f.i32()
        r["fundac"] = ler_fundac(f)
    r["ipilarete"] = f.i32()
    r["ipisoauxpilarete"] = f.i32()
    _opc(f)  # m_pregpil
    _opc(f)  # m_pvendst
    r["iexportavel"] = f.i32()
    r["ipilparnlf"] = f.i32()
    _opc(f)
    f.fechar()
    return r


# ---------------------------------------------------------------- rede de contornos de lajes (tipo 14)
def ler_lismal(f: Fluxo) -> dict:
    """CLisMal / CMalha ("Malha de lajes", gravação FUN_180184910): grafo planar que o Modelador mantém
    com os contornos das lajes. NÃO é a malha da grelha (espaçamento/origem ficam em LAJEPLAN.DAT).

    vertices: [(x, y)]; barras: [{inoi, inof (índices 0-based em vertices), id1, id2, id3, range}];
    malhas: [{idmalha, range, polig, barras: [índices]}], com idmalha = CLajes.m_idmalha;
    imalhapai/malhaipisoaux por malha; infonoipisoaux/infobaripisoaux/infobarid4 por vértice/barra.
    """
    f.abrir()  # CLisMal
    r = _ler_malha(f)
    f.fechar()
    return r


def _ler_malha(f: Fluxo, estrito: bool = True) -> dict:
    """CMalha (EAGME 0x180184910): grafo de vértices, barras e malhas — m_malha do CLisMal e da laje inclinada."""
    f.abrir()  # m_malha
    r = {"idlivre": f.i32()}
    r["vertices"] = [f.coord() for _ in range(f.i32())]
    barras = []
    for _ in range(f.i32()):
        barras.append({"inoi": f.i32(), "inof": f.i32(), "id1": f.i32(), "id2": f.i32(), "id3": f.i32(),
                       "range": f.range_()})
    r["barras"] = barras
    malhas = []
    for _ in range(f.i32()):
        nb = f.i32()
        m = {"idmalha": f.i32(), "range": f.range_(), "polig": f.linha()}
        m["barras"] = [f.i32() for _ in range(nb)]
        malhas.append(m)
    r["malhas"] = malhas
    for m in malhas:
        m["imalhapai"] = f.i32()
    r["infonoipisoaux"] = [f.i32() for _ in r["vertices"]]
    for b in barras:
        b["ipisoaux"] = f.i32()
    for m in malhas:
        m["ipisoaux"] = f.i32()
    for b in barras:
        b["id4"] = f.i32()
    f.fechar(estrito=estrito)
    return r


def ler_lajeinc(f: Fluxo) -> dict:
    """CLajeInc (EAGME 0x180227370): laje inclinada / rampa — ids das lajes de apoio superior (m_idsup), laterais
    (m_idlat) e inferior (m_idinf); m_imalha + malha própria (CMalha); DFS por vértice (m_numdfs doubles); barras
    da malha sobre o apoio superior/inferior (m_lisbarsup/m_lisbarinf); m_dfssup/m_dfsinf."""
    f.abrir()
    r = {"idsup": [f.i32() for _ in range(f.i32())], "idlat": [f.i32() for _ in range(f.i32())],
         "idinf": [f.i32() for _ in range(f.i32())]}
    r["malha"] = _ler_malha(f, estrito=False) if f.i32() else None
    r["dfs"] = [f.f64() for _ in range(f.i32())]
    r["lisbarsup"] = [f.i32() for _ in range(f.i32())]
    r["lisbarinf"] = [f.i32() for _ in range(f.i32())]
    r["dfssup"] = f.f64()
    r["dfsinf"] = f.f64()
    f.fechar()
    return r


def ler_catalogo(f: Fluxo) -> dict:
    """Objeto tipo 22 da raiz: catálogo de materiais e seções não padrão usados no edifício (o mesmo conteúdo das
    tabelas TMATERIAIS/TSECOES do LDF e dos registros do DFR lidos pelo FGREFOR 0x14008be30 → 0x1400bfc60 /
    0x1400c0540). Formato medido (URBAN HAUTE V25, MON-EST TALLS V30):
    int nmat; nmat × (str nome, γ, E, G, ν, α); int nsec; nsec × (str nome, J, Ix, Iy, A) [m, m⁴, m²];
    nsec × (str nome, int tipo, 7 doubles: alma, altura, aba sup., esp. aba sup., aba inf., esp. aba inf. [cm],
    peso [tf/m]); o resto (listas por seção ainda não identificadas) é pulado."""
    f.abrir()
    r = {"materiais": [], "secoes": []}
    try:
        for _ in range(f.i32()):
            nome = f.s32()
            r["materiais"].append({"nome": nome, "gama": f.f64(), "E": f.f64(), "G": f.f64(), "poisson": f.f64(),
                                   "alfa": f.f64()})
        nsec = f.i32()
        for _ in range(nsec):
            nome = f.s32()
            r["secoes"].append({"nome": nome, "J": f.f64(), "Ix": f.f64(), "Iy": f.f64(), "A": f.f64()})
        for k in range(nsec):
            nome = f.s32()
            tipo = f.i32()
            dims = [f.f64() for _ in range(7)]
            if r["secoes"][k]["nome"] == nome:
                r["secoes"][k].update({"tipo": tipo, "dims": dims})
    except (ErroFormato, struct.error):
        pass
    f.fechar(estrito=False)
    return r


CLASSES_SEM_GRELHA = {9: "cotagens", 10: "cortes", 12: "dadedi", 18: "baricentros de pilares",
                      24: "biblioteca de consolos", 30: "cotagem de notas", 38: "elemento 3D",
                      44: "lajes somente volume", 50: "origem de baricentros", 8: "eixos rotulados",
                      21: "origem do sistema de eixos", 23: "identificação do cliente", 27: "tabela de elementos",
                      31: "distribuição de vento", 32: "centro de torção (túnel de vento)",
                      35: "tabela de níveis de pavimentos", 36: "legenda de desníveis", 37: "símbolo de desnível",
                      45: "estaca sob radier (lida em grelha.ler_apoios_pontuais)"}


def ler_bruto(f: Fluxo) -> dict:
    """Objetos sem consumidor na cadeia da grelha (TQSModel TYPE_*; o FXEXTME percorre só os tipos 0, 1, 2, 4–7,
    13, 16, 17, 19, 25, 26, 30, 32, 34, 43, 44, 54 — o 30 só atualiza notas de desenho e o 44 só grava LSOVOL de
    volume/área; o dadedi são padrões do Modelador): conteúdo guardado sem interpretação."""
    ini = f.p
    f.abrir()
    fim = f.pilha[-1][0]
    f.fechar(estrito=False)
    return {"bruto": f.b[ini:fim]}


LEITORES = {0: ler_viga, 1: ler_pilar, 2: ler_laje, 4: ler_furo, 5: ler_capitel, 6: ler_forner, 7: ler_ctraux,
            11: ler_dadpav, 22: ler_catalogo,
            14: ler_lismal, 15: ler_carcon, 16: ler_carlin, 17: ler_carare, 19: ler_caradi, 25: ler_furovig, 34: ler_caremp,
            43: ler_furopil}
LEITORES.update({t: ler_bruto for t in CLASSES_SEM_GRELHA})


def ler_dat(caminho: str | Path | bytes, tipos=None) -> dict:
    """Lê um EDIFICIO.DAT (caminho ou conteúdo). Estrutura de saída no docstring do módulo."""
    b = bytes(caminho) if isinstance(caminho, (bytes, bytearray)) else Path(caminho).read_bytes()
    f = Fluxo(b)
    cab = {"programa": f.s32(), "conteudo": f.s32(), "versao": f.i32()}
    objs: dict[int, list] = {}
    nao: dict[int, int] = {}
    ids: dict[int, list[int]] = {}
    erros = []
    while f.p < len(b):
        tipo, ident = f.i32(), f.i32()
        ini = f.p
        fim = struct.unpack_from("<I", b, ini)[0]
        ids.setdefault(tipo, []).append(ident)
        leitor = LEITORES.get(tipo)
        if leitor is None or (tipos is not None and tipo not in tipos):
            nao[tipo] = nao.get(tipo, 0) + 1
            f.p = fim
            continue
        try:
            o = leitor(f)
            if f.p != fim or f.pilha:
                raise ErroFormato(f"terminou em {f.p:#x}, esperado {fim:#x}")
        except (ErroFormato, struct.error) as exc:
            erros.append({"tipo": tipo, "identobj": ident, "erro": str(exc)})
            f.pilha.clear()
            f.p = fim
            continue
        o["tipo"] = tipo
        o["identobj"] = ident
        objs.setdefault(tipo, []).append(o)
    if any((p.get("detpil") or {}).get("ificticio") for p in objs.get(1, [])):
        from .sombra_pilares import numerar_ficticios
        numerar_ficticios(objs[1])
    out = {"cabecalho": cab, "objetos": objs, "nao_lidos": nao, "ids": ids, "erros": erros,
           "sobras": list(f.sobras), "faltas": f.faltas}
    from .pilar_novo_dat import ENV, _ATIVA, ao_ler  # pilar novo do Raio-X (só age dentro de pilares_novos)
    if _ATIVA.get() is not None or os.environ.get(ENV):
        ao_ler(caminho, tipos, out)
    return out
