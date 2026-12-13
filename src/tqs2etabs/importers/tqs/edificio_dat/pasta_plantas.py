"""Plantas e níveis da etapa Visão geral a partir do EDIFICIO.DAT + EDIFICIO.BDE (sem LDF/LST do TQS).

Gera uma pasta-sombra com <planta>/<planta>.LDF (vigas, pilares e lajes, sombra_ldf.gerar_planta) e
<planta>/<planta>.LST (Definição de Pisos do BDE, sombra_niveis) e a lê pelo mesmo caminho da leitura TQS
(importar_pasta → preparar_plantas → refinar → reconstruir → expandir_pisos). Assim plantas, revisão e as
dimensões usadas no vento saem do DAT/BDE sem mudar nenhum consumidor. A cópia fica em cache
(%LOCALAPPDATA%\\StrucTalls\\plantas_dat) e só é refeita quando o DAT/BDE ou o gerador mudam.
Nada é gravado na pasta do TQS.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

ENTRADAS = ("EDIFICIO.DAT", "EDIFICIO.BDE", "LAJEPLAN.DAT", "DESFOR.DAT", "CRITGRE.DAT")
# LDF das plantas também entram na assinatura (usados quando atualizados em relação ao DAT).
EXTENSOES = (".ldf",)


class ErroPlantasDat(RuntimeError):
    """Plantas não geradas do EDIFICIO.DAT."""


def _assinatura(raiz: Path, filtrar_lajes: bool = True) -> str:
    try:
        from tombamento.versao import VERSAO
    except ImportError:
        VERSAO = ""
    h = hashlib.sha1(f"plantas-dat|{VERSAO}|filtrar={int(filtrar_lajes)}".encode())
    for f in sorted(Path(__file__).parent.glob("*.py")):
        h.update(f.name.encode()); h.update(f.read_bytes())
    for f in sorted(raiz.rglob("*")):
        if f.is_file() and (f.name.upper() in ENTRADAS or f.suffix.lower() in EXTENSOES):
            st = f.stat()
            h.update(f"{f.relative_to(raiz).as_posix()}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "replace"))
    return h.hexdigest()


def pasta_cache(raiz: Path, filtrar_lajes: bool = True) -> Path:
    pasta = "plantas_dat" if filtrar_lajes else "plantas_dat_todas_lajes"
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "StrucTalls" / pasta
    chave = hashlib.sha1(str(Path(raiz).resolve()).lower().encode("utf-8")).hexdigest()[:10]
    return base / f"{Path(raiz).name[:40].strip()}-{chave}"


def contornos_literais(raiz: Path, raiz_dat: dict, dat: dict, nome: str, ordem: list[str], buracos: list | None = None,
                       nos_pilares: dict | None = None):
    """(contornos, eixos, motivo): contornos de laje ({malha: [(ponto cm, tokens)]}) e eixos de viga do LDF pelo FXEXTME
    portado — rede_ldf.rede_da_planta + percorrer_malha.contornos_ldf + sombra_lajes.contornos_da_rede /
    sombra_vigas.eixos_da_rede, a mesma sequência de grelha.gerar_planta. Falha → (None, None, motivo).
    ``buracos`` (lista, opcional) recebe os BURACO do GravarGeolajes (rede_ldf.buracos_ldf, 0x14003d430) como
    {"nos": bool, "pontos": [(x, y) cm, fechado]} — por índice de nó (nos=True) ou por coordenadas."""
    try:
        from .percorrer_malha import contornos_ldf
        from .rede_ldf import buracos_ldf, pilares_planta_cm, rede_da_planta, tolerancia_desfor
        from .sombra_lajes import contornos_da_rede
        from .sombra_pilares import numero_ldf
        from .sombra_vigas import eixos_da_rede
        if not (dat.get("objetos", {}).get(14) or [None])[0]:
            return None, None, "planta sem malhas de laje"
        nasc, eng = {}, {}
        pcm = pilares_planta_cm(raiz_dat, nome, ordem, nasc, eng)
        rede = rede_da_planta(dat, pcm, nasc, tolerancia_desfor(raiz))
        contornos_ldf(dat, rede, pcm, eng)
        num_p = {s["identobj"]: numero_ldf(p) for p in raiz_dat["objetos"].get(1, []) for s in p.get("secoes", [])}
        num_v = {v["identobj"]: v["ident"]["numelem"] for v in dat["objetos"].get(0, [])}
        contornos, eixos = contornos_da_rede(rede, num_p), eixos_da_rede(rede, num_p, num_v)
        if nos_pilares is not None:
            # GerarNosDeAmarracao 0x14001d9b0 (rede_ldf.nos_dos_pilares_ldf): nó do pilar no LDF, por seção
            from .rede_ldf import nos_dos_pilares_ldf
            nos_pilares.update({pid: tuple(rede.xy(i)) for pid, i in nos_dos_pilares_ldf(rede).items()})
        if buracos is not None:
            for b in buracos_ldf(rede, dat):
                if "nos" in b:
                    buracos.append({"nos": True, "pontos": [tuple(rede.xy(n)) for n in b["nos"]]})
                else:
                    buracos.append({"nos": False, "pontos": list(b["pontos"])})
        return contornos, eixos, ""
    except Exception as exc:  # noqa: BLE001 — fica o contorno aproximado
        return None, None, f"{type(exc).__name__}: {exc}"[:200]


def gerar_ldf_planta(raiz: Path, raiz_dat: dict, dat: dict | None, planta, ordem: list[str], *,
                     filtrar_lajes: bool = True, laminas=None):
    """LDF-UNICO-DAT-001: ÚNICO gerador do <planta>.LDF a partir do EDIFICIO.DAT (Visão geral e rota de processamento
    DAT). FXEXTME portado: contornos de laje e eixos de viga (PercorrerMalha/GravarGeoLajes/GravarNoViga), nó do pilar
    (GerarNosDeAmarracao 0x14001d9b0), BURACO (0x14003d430) e CAPITEL (0x14002f7a0); 31 edifícios × LDF do TQS em
    scripts/edificio_dat/auditar_ldf_completo.py. O filtro de lajes (_lajes_fora_da_estrutura) só vale quando o porte
    falha na planta (contorno aproximado pelos eixos). ``planta``: PlantaBDE. Devolve (texto, pilares, vigas, lajes, info)."""
    from .laminas_fxextme import gerador_laminas
    from .sombra_ldf import gerar_planta
    descartadas: list[str] = []
    buracos: list = []; nos_pil: dict = {}
    contornos, eixos, motivo = (contornos_literais(raiz, raiz_dat, dat, planta.nome, ordem, buracos, nos_pil) if dat
                                else (None, None, "planta sem EDIFICIO.DAT"))
    literal = contornos is not None
    texto, pil, vig, laj = gerar_planta(raiz_dat, dat, planta.nome, ordem,
                                        laminas_dsc=laminas if laminas is not None else gerador_laminas(raiz),
                                        filtrar_lajes=filtrar_lajes and not literal, descartadas=descartadas,
                                        repetida=len(planta.pisos) > 1, contornos=contornos, eixos=eixos,
                                        buracos=buracos if literal else None, nos_pilares=nos_pil if literal else None)
    info = {"contorno_lajes": "literal (FXEXTME)" if literal else f"aproximado pelos eixos ({motivo})",
            "lajes_descartadas": descartadas}
    return texto, pil, vig, laj, info


def gerar_pasta_plantas(raiz: Path, destino: Path | None = None, *, progresso=lambda *a: None,
                        filtrar_lajes: bool = True) -> tuple[Path, dict]:
    """(pasta-sombra com LDF/LST gerados, relatório). Reaproveita a cópia quando nada mudou.

    ``filtrar_lajes=False`` (quantitativos): mantém as lajes com vértice fora da caixa de vigas/pilares,
    como o radier da planta Fundacao, que a Visão geral descarta para casar com o LDF do TQS."""
    from .cadastro_bde import ler_cadastro_bde
    from .laminas_fxextme import gerador_laminas
    from .leitor import ler_dat
    from .sombra_ldf import gerar_planta
    from .sombra_niveis import pisos_bde, texto_lst
    raiz = Path(raiz)
    if not (raiz / "EDIFICIO.DAT").is_file() or not (raiz / "EDIFICIO.BDE").is_file():
        raise ErroPlantasDat("EDIFICIO.DAT ou EDIFICIO.BDE não encontrado na raiz do edifício.")
    base = Path(destino) if destino is not None else pasta_cache(raiz, filtrar_lajes)
    alvo = base / raiz.name
    selo = base / "selo.json"
    sig = _assinatura(raiz, filtrar_lajes)
    if selo.is_file() and alvo.is_dir():
        try:
            doc = json.loads(selo.read_text("utf-8"))
            if doc.get("assinatura") == sig:
                return alvo, {**doc.get("relatorio", {}), "reaproveitada": True}
        except (OSError, ValueError):
            pass
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    alvo.mkdir(parents=True, exist_ok=True)
    shutil.copy2(raiz / "EDIFICIO.BDE", alvo / "EDIFICIO.BDE")
    cad = ler_cadastro_bde(raiz / "EDIFICIO.BDE")
    from .sombra_pilares import ordem_plantas
    ordem = ordem_plantas(cad)  # PILAR-MORRE-PLANTA-REPETIDA-001: leva o nº de pisos de cada planta
    raiz_dat = ler_dat(raiz / "EDIFICIO.DAT")
    pisos = pisos_bde(raiz, cad)
    rel = []
    for k, planta in enumerate(cad.plantas):
        progresso(k, len(cad.plantas), f"Gerando planta do EDIFICIO.DAT: {planta.nome}")
        pasta = alvo / planta.nome
        pasta.mkdir(parents=True, exist_ok=True)
        dat_path = raiz / planta.nome / "EDIFICIO.DAT"
        lst_texto = texto_lst(planta.nome, pisos[planta.nome], projeto=planta.projeto)
        # LDF do TQS na pasta da planta, gravado depois do último salvamento do modelo (EDIFICIO.DAT): é a
        # geometria exata (contornos de laje como o TQS). Desatualizado ou ausente: gerado do DAT.
        # LDF-UNICO-DAT-001: o LDF vem sempre do gerador único (gerar_ldf_planta), o mesmo da rota de processamento
        # DAT; o LDF do TQS só é usado na planta sem EDIFICIO.DAT (nada a gerar).
        ldf_tqs = raiz / planta.nome / f"{planta.nome}.LDF"
        if ldf_tqs.is_file() and not dat_path.is_file():
            shutil.copy2(ldf_tqs, pasta / f"{planta.nome}.LDF")
            (pasta / f"{planta.nome}.LST").write_text(lst_texto, encoding="cp1252", errors="replace")
            rel.append({"planta": planta.nome, "geometria": "LDF do TQS (planta sem EDIFICIO.DAT)",
                        "pisos": len(pisos[planta.nome]), "lajes_descartadas": []})
            continue
        dat = ler_dat(dat_path) if dat_path.is_file() else None
        try:
            texto, pil, vig, laj, info = gerar_ldf_planta(raiz, raiz_dat, dat, planta, ordem,
                                                          filtrar_lajes=filtrar_lajes, laminas=gerador_laminas(raiz))
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(base, ignore_errors=True)
            raise ErroPlantasDat(f"Planta {planta.nome} não gerada do EDIFICIO.DAT: {exc}") from exc
        (pasta / f"{planta.nome}.LDF").write_text(texto, encoding="cp1252", errors="replace")
        (pasta / f"{planta.nome}.LST").write_text(lst_texto, encoding="cp1252", errors="replace")
        rel.append({"planta": planta.nome, "geometria": "gerada do EDIFICIO.DAT", "pilares": len(pil),
                    "vigas": len(vig), "lajes": len(laj), **info, "pisos": len(pisos[planta.nome])})
    relatorio = {"fonte": "edificio_dat", "pasta_origem": str(raiz), "pasta_plantas": str(alvo), "plantas": rel}
    selo.write_text(json.dumps({"assinatura": sig, "relatorio": relatorio}, ensure_ascii=False, indent=1), "utf-8")
    return alvo, {**relatorio, "reaproveitada": False}
