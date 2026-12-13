"""Retrato (snapshot) neutro de um modelo ETABS como o PROPRIO ETABS o entende.

E o que a validacao compara: o .e2k gerado e o modelo de referencia do escritorio sao ambos abertos no ETABS
(via COM, `exporters/etabs/com`) e lidos de volta para esta estrutura. Assim as coordenadas 3D, os pavimentos
"similar to", os pontos com DZ etc. sao resolvidos pelo ETABS, nao por uma reinterpretacao nossa do texto.

Unidades: kN, m, C. Objetos sao instancias por pavimento (`name` = nome unico do ETABS, `label` = rotulo
visivel, o nome do .e2k). Serializavel em JSON para cache (ler um modelo grande no ETABS custa ~30 s).
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

SNAPSHOT_FORMAT = 1


@dataclass(frozen=True, slots=True)
class SStory:
    name: str
    elevation: float       # cota do topo do pavimento (m)
    height: float
    master: bool = True
    similar_to: str | None = None


@dataclass(frozen=True, slots=True)
class SMaterial:
    name: str
    kind: str = ""          # Concrete | Rebar | Steel | ...
    e: float = 0.0          # kN/m2
    fc: float = 0.0         # kN/m2 (concreto)
    unit_weight: float = 0.0


@dataclass(frozen=True, slots=True)
class SSection:
    name: str
    kind: str               # FRAME | WALL | SLAB
    material: str = ""
    shape: str = ""         # Concrete Rectangular | ... (frame); Shell-Thin | Membrane | ... (area)
    depth: float = 0.0      # t3 (frame)
    width: float = 0.0      # t2 (frame)
    thickness: float = 0.0  # area
    modifiers: tuple[float, ...] = ()   # frame: A,A2,A3,J,I2,I3,M,W | area: f11,f22,f12,m11,m22,m12,v13,v23,M,W
    design_type: str = ""   # Beam | Column (frame)


@dataclass(frozen=True, slots=True)
class SFrame:
    name: str
    label: str
    story: str
    section: str
    xi: float
    yi: float
    zi: float
    xj: float
    yj: float
    zj: float
    cardinal: str = ""
    released: bool = False

    @property
    def kind(self) -> str:
        """Classificacao geometrica (igual para gerado e referencia)."""
        dz = abs(self.zj - self.zi)
        dxy = math.hypot(self.xj - self.xi, self.yj - self.yi)
        if dz > 1e-3 and dxy < 1e-3:
            return "COLUMN"
        if dz <= 1e-3:
            return "BEAM"
        return "BRACE"

    @property
    def length_xy(self) -> float:
        return math.hypot(self.xj - self.xi, self.yj - self.yi)


@dataclass(frozen=True, slots=True)
class SArea:
    name: str
    label: str
    story: str
    kind: str               # WALL | FLOOR | RAMP | NULL | OTHER | OPENING
    section: str
    pier: str | None
    xs: tuple[float, ...]
    ys: tuple[float, ...]
    zs: tuple[float, ...]
    diaphragm: str | None = None
    cardinal: str = ""

    @property
    def area_xy(self) -> float:
        """Area em planta (shoelace) — para lajes."""
        n = len(self.xs)
        s = sum(self.xs[i] * self.ys[(i + 1) % n] - self.xs[(i + 1) % n] * self.ys[i] for i in range(n))
        return abs(s) / 2.0

    def plan_segment(self) -> tuple[float, float, float, float]:
        """Painel vertical -> segmento em planta (os dois pontos mais distantes)."""
        pts = list(zip(self.xs, self.ys))
        best = (0.0, pts[0], pts[0])
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                d = math.dist(pts[i], pts[j])
                if d > best[0]:
                    best = (d, pts[i], pts[j])
        (x1, y1), (x2, y2) = best[1], best[2]
        return x1, y1, x2, y2

    @property
    def length_xy(self) -> float:
        x1, y1, x2, y2 = self.plan_segment()
        return math.hypot(x2 - x1, y2 - y1)


@dataclass(frozen=True, slots=True)
class SRestraint:
    point: str
    x: float
    y: float
    z: float
    dofs: tuple[bool, ...]   # UX UY UZ RX RY RZ


@dataclass
class EtabsSnapshot:
    source: str                          # caminho do arquivo aberto no ETABS
    program_version: str = ""
    base_elevation: float = 0.0
    stories: list[SStory] = field(default_factory=list)     # de baixo para cima
    grids: list[tuple[str, str, float]] = field(default_factory=list)   # (rotulo, X|Y, coordenada)
    materials: dict[str, SMaterial] = field(default_factory=dict)
    sections: dict[str, SSection] = field(default_factory=dict)
    frames: list[SFrame] = field(default_factory=list)
    areas: list[SArea] = field(default_factory=list)
    restraints: list[SRestraint] = field(default_factory=list)
    piers: list[str] = field(default_factory=list)
    open_return_code: int = 0
    notes: list[str] = field(default_factory=list)
    loads: dict[str, list[dict]] = field(default_factory=dict)   # tabelas de carga cruas (padroes, area, barra)
    format: int = SNAPSHOT_FORMAT

    # ------------------------------------------------------------- consultas
    def story_elevations(self) -> dict[str, float]:
        return {s.name: s.elevation for s in self.stories}

    def frames_on(self, story: str) -> list[SFrame]:
        return [f for f in self.frames if f.story == story]

    def areas_on(self, story: str) -> list[SArea]:
        return [a for a in self.areas if a.story == story]

    def counts(self) -> dict[str, int]:
        return {
            "stories": len(self.stories), "grids": len(self.grids), "materials": len(self.materials),
            "frame_sections": sum(1 for s in self.sections.values() if s.kind == "FRAME"),
            "area_sections": sum(1 for s in self.sections.values() if s.kind != "FRAME"),
            "frames": len(self.frames),
            "beams": sum(1 for f in self.frames if f.kind == "BEAM"),
            "columns": sum(1 for f in self.frames if f.kind == "COLUMN"),
            "braces": sum(1 for f in self.frames if f.kind == "BRACE"),
            "walls": sum(1 for a in self.areas if a.kind == "WALL"),
            "floors": sum(1 for a in self.areas if a.kind == "FLOOR"),
            "openings": sum(1 for a in self.areas if a.kind == "OPENING"),
            "other_areas": sum(1 for a in self.areas if a.kind not in ("WALL", "FLOOR", "OPENING")),
            "restraints": len(self.restraints), "piers": len(self.piers),
        }

    # ------------------------------------------------------------- JSON
    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    def save(self, path: Path | str) -> None:
        Path(path).write_text(self.to_json(), encoding="utf-8")

    @classmethod
    def from_json(cls, text: str) -> "EtabsSnapshot":
        d = json.loads(text)
        if d.get("format") != SNAPSHOT_FORMAT:
            raise ValueError(f"snapshot em formato {d.get('format')} (esperado {SNAPSHOT_FORMAT}); releia o modelo")
        return cls(
            source=d["source"], program_version=d.get("program_version", ""),
            base_elevation=d.get("base_elevation", 0.0),
            stories=[SStory(**s) for s in d["stories"]],
            grids=[tuple(g) for g in d["grids"]],
            materials={k: SMaterial(**v) for k, v in d["materials"].items()},
            sections={k: SSection(**{**v, "modifiers": tuple(v["modifiers"])}) for k, v in d["sections"].items()},
            frames=[SFrame(**f) for f in d["frames"]],
            areas=[SArea(**{**a, "xs": tuple(a["xs"]), "ys": tuple(a["ys"]), "zs": tuple(a["zs"])}) for a in d["areas"]],
            restraints=[SRestraint(**{**r, "dofs": tuple(r["dofs"])}) for r in d["restraints"]],
            piers=list(d["piers"]), open_return_code=d.get("open_return_code", 0),
            notes=list(d.get("notes", [])), loads=dict(d.get("loads", {})),
        )

    @classmethod
    def load(cls, path: Path | str) -> "EtabsSnapshot":
        return cls.from_json(Path(path).read_text(encoding="utf-8"))
