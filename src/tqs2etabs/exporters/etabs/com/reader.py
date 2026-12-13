"""Leitura do modelo aberto no ETABS -> `EtabsSnapshot` (somente leitura: nenhuma chamada Set*/Add*).

Usa as chamadas em lote da OAPI (GetAllFrames/GetAllAreas/GetAllPoints, GetStories_2) e as tabelas do
banco de dados (DatabaseTables.GetTableForDisplayArray) para rotulos, secoes, piers e propriedades: ler
26 mil areas assim leva ~3 s, contra ~20 s objeto a objeto.
"""

from __future__ import annotations

from typing import Any, Callable

from ..snapshot import EtabsSnapshot, SArea, SFrame, SMaterial, SRestraint, SSection, SStory
from .session import EtabsSession, unpack

_ORIENT = {1: "WALL", 2: "FLOOR", 3: "RAMP", 4: "NULL", 5: "OTHER"}


def _num(v: Any) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return 0.0


def read_table(sap: Any, name: str) -> list[dict[str, Any]]:
    """Tabela do ETABS como lista de dicts; tabela inexistente/vazia -> []."""
    r = sap.DatabaseTables.GetTableForDisplayArray(name, [], "All")
    # [FieldKeyList, TableVersion, FieldsKeysIncluded, NumberRecords, TableData, ret]
    if r[-1] != 0:
        return []
    fields, n, data = r[2], r[3], r[4]
    if not n or not fields:
        return []
    nf = len(fields)
    return [dict(zip(fields, data[i * nf:(i + 1) * nf])) for i in range(n)]


def read_snapshot(session: EtabsSession, source: str, log: Callable[[str], None] | None = None) -> EtabsSnapshot:
    say = log or (lambda m: None)
    sap = session.sap
    snap = EtabsSnapshot(source=source, program_version=session.version)

    # ---------------------------------------------------------------- pavimentos
    say("Lendo pavimentos e grids")
    base, n, names, elevs, heights, master, similar, *_ = unpack(sap.Story.GetStories_2(), "GetStories_2")
    snap.base_elevation = float(base)
    snap.stories = [SStory(names[i], float(elevs[i]), float(heights[i]), bool(master[i]),
                           similar[i] if similar[i] not in (None, "", "None") else None) for i in range(n)]
    snap.stories.sort(key=lambda s: s.elevation)
    for row in read_table(sap, "Grid Definitions - Grid Lines"):
        lt = str(row.get("LineType") or "")
        d = "X" if lt.startswith("X") else "Y" if lt.startswith("Y") else lt
        snap.grids.append((str(row.get("ID")), d, _num(row.get("Ordinate"))))

    # ---------------------------------------------------------------- materiais e secoes
    say("Lendo materiais e secoes")
    kinds = {r.get("Material"): str(r.get("Type") or r.get("MatType") or "") for r in read_table(sap, "Material Properties - General")}
    fcs = {r.get("Material"): _num(r.get("Fc")) for r in read_table(sap, "Material Properties - Concrete Data")}
    for r in read_table(sap, "Material Properties - Basic Mechanical Properties"):
        m = str(r.get("Material"))
        snap.materials[m] = SMaterial(m, kinds.get(m, ""), _num(r.get("E1")), fcs.get(m, 0.0), _num(r.get("UnitWeight")))
    rect = {r.get("Name"): r for r in read_table(sap, "Frame Section Property Definitions - Concrete Rectangular")}
    for r in read_table(sap, "Frame Section Property Definitions - Concrete Circle"):   # D -> t3 = t2
        dkey = next((k for k in r if str(k).lower().startswith("diam") or str(k) in ("D", "t3")), None)
        rect[r.get("Name")] = {**r, "t3": r.get(dkey), "t2": r.get(dkey)}
    for r in read_table(sap, "Frame Section Property Definitions - Summary"):
        nm = str(r.get("Name"))
        rr = rect.get(nm, {})
        mods = tuple(_num(r.get(k)) for k in ("AMod", "A2Mod", "A3Mod", "JMod", "I2Mod", "I3Mod", "MMod", "WMod"))
        snap.sections[nm] = SSection(nm, "FRAME", str(r.get("Material") or ""), str(r.get("Shape") or ""),
                                     _num(rr.get("t3")), _num(rr.get("t2")), 0.0, mods, str(rr.get("DesignType") or ""))
    area_mods = ("f11Mod", "f22Mod", "f12Mod", "m11Mod", "m22Mod", "m12Mod", "v13Mod", "v23Mod", "MMod", "WMod")
    for table, kind in (("Wall Property Definitions - Specified", "WALL"), ("Slab Property Definitions", "SLAB")):
        for r in read_table(sap, table):
            nm = str(r.get("Name"))
            snap.sections[nm] = SSection(nm, kind, str(r.get("Material") or ""), str(r.get("ModelType") or ""),
                                         thickness=_num(r.get("Thickness")),
                                         modifiers=tuple(_num(r.get(k)) for k in area_mods),
                                         design_type=str(r.get("PropType") or ""))

    # ---------------------------------------------------------------- barras
    say("Lendo barras")
    fr = unpack(sap.FrameObj.GetAllFrames(), "GetAllFrames")
    nfr, fnames, props, stories = fr[0], fr[1], fr[2], fr[3]
    x1, y1, z1, x2, y2, z2 = fr[6], fr[7], fr[8], fr[9], fr[10], fr[11]
    flabel = {str(r["UniqueName"]): str(r["Label"]) for r in read_table(sap, "Frame Assignments - Section Properties")}
    fcard = {str(r["UniqueName"]): str(r.get("CardinalPt") or "") for r in read_table(sap, "Frame Assignments - Insertion Point")}
    rel_cols = ("PI", "PJ", "V2I", "V2J", "V3I", "V3J", "TI", "TJ", "M2I", "M2J", "M3I", "M3J")
    released = {str(r["UniqueName"]) for r in read_table(sap, "Frame Assignments - Releases and Partial Fixity")
                if any(str(r.get(k)) == "Yes" for k in rel_cols)}
    for i in range(nfr):
        u = str(fnames[i])
        snap.frames.append(SFrame(u, flabel.get(u, u), str(stories[i]), str(props[i]),
                                  x1[i], y1[i], z1[i], x2[i], y2[i], z2[i], fcard.get(u, ""), u in released))

    # ---------------------------------------------------------------- areas
    say("Lendo areas (paredes, lajes, aberturas)")
    ar = unpack(sap.AreaObj.GetAllAreas(), "GetAllAreas")
    nar, anames, orient, _npts, delim, _pnames, px, py, pz = ar[:9]
    summ = {str(r["UniqueName"]): r for r in read_table(sap, "Area Assignments - Summary")}
    acard = {str(r["UniqueName"]): str(r.get("CardinalPt") or "") for r in read_table(sap, "Area Assignments - Insertion Point")}
    start = 0
    for i in range(nar):
        u = str(anames[i])
        end = delim[i] + 1
        row = summ.get(u, {})
        sec = str(row.get("SectProp") or "None")
        kind = _ORIENT.get(int(orient[i]), "OTHER")
        if sec in ("None", "") and kind == "FLOOR":
            try:
                is_open = bool(unpack(sap.AreaObj.GetOpening(u), "GetOpening")[0])
            except Exception:  # noqa: BLE001
                is_open = False
            if is_open:
                kind = "OPENING"
        pier = row.get("Pier")
        snap.areas.append(SArea(u, str(row.get("Label") or u), str(row.get("Story") or ""), kind, sec,
                                str(pier) if pier not in (None, "", "None") else None,
                                tuple(px[start:end]), tuple(py[start:end]), tuple(pz[start:end]),
                                (str(row["Diaphragm"]) if row.get("Diaphragm") not in (None, "", "None") else None),
                                acard.get(u, "")))
        start = end

    # ---------------------------------------------------------------- restricoes e piers
    say("Lendo restricoes e piers")
    pts = unpack(sap.PointObj.GetAllPoints(), "GetAllPoints")
    npt, pnames, ppx, ppy, ppz = pts[:5]
    for i in range(npt):                   # todos os pontos (~0,3 ms cada): restricao pode estar fora da base
        res = unpack(sap.PointObj.GetRestraint(str(pnames[i])), "GetRestraint")[0]
        if res and any(res):
            snap.restraints.append(SRestraint(str(pnames[i]), ppx[i], ppy[i], ppz[i], tuple(bool(v) for v in res)))
    try:
        snap.piers = list(unpack(sap.PierLabel.GetNameList(), "PierLabel.GetNameList")[1] or ())
    except Exception:  # noqa: BLE001
        snap.piers = sorted({a.pier for a in snap.areas if a.pier})
    say("Lendo cargas")
    for t in ("Load Pattern Definitions", "Area Load Assignments - Uniform", "Frame Load Assignments - Distributed",
              "Frame Load Assignments - Point", "Area Load Assignments - Uniform to Frame"):
        try:
            rows = read_table(sap, t)
        except Exception:  # noqa: BLE001
            rows = []
        if rows:
            snap.loads[t] = [{str(k): (v if isinstance(v, (int, float)) else str(v)) for k, v in r.items()} for r in rows]
    say(f"Lido: {snap.counts()}")
    return snap


def snapshot_of_file(path: str, exe: str | None = None, log: Callable[[str], None] | None = None) -> EtabsSnapshot:
    """Abre uma COPIA do arquivo numa instancia propria e oculta do ETABS e devolve o snapshot."""
    with EtabsSession(exe, log=log) as s:
        ret = s.open_copy(path)
        snap = read_snapshot(s, str(path), log)
        snap.open_return_code = ret
        return snap
