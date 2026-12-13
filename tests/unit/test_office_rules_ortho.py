"""Regra do escritorio (2026-12-12): viga pouco inclinada vira reta movendo o pilar-frame (<= 0,40 m), com log."""

from tqs2etabs.domain.config import Config
from tqs2etabs.geometry_engine import run_engine
from tqs2etabs.importers.tqs.ldf import build_model, parse_ldf_text

COL = "R 20.000/40.000  ANG 0.000 BASE 10.000000,20.000000 FCK 'C40'"


def _model(dy_cm: float, cfg: Config | None = None):
    text = f"""\
GEOMETRIA
         1                0.000000,      0.000000
         2              600.000000,      {dy_cm:.6f}
         3              600.000000,    500.000000
  V1      EIXO     1P1         2P2
  V2      EIXO     2P2         3P3
  P1      1     CON
  P2      2     CON
  P3      3     CON
FIM
DIMENSOES
  V1     S1 20.0/60.0 VOL 1 1
  V2     S1 20.0/60.0 VOL 1 1
  P1     {COL}
  P2     {COL}
  P3     {COL}
FIM
"""
    cfg = cfg or Config()
    return run_engine(build_model(parse_ldf_text(text), None, cfg), cfg).model


def _v1(m):
    s = m.beams["V1"].segments[0]
    return m.node(s.start_node_id).point, m.node(s.end_node_id).point


def test_slightly_inclined_beam_is_straightened_and_logged():
    m = _model(20.0)                                  # 0,20 m em 6 m (1,9 graus)
    a, b = _v1(m)
    assert abs(a.y - b.y) < 1e-6
    log = [c for c in m.changes if c.rule == "office-orthogonalize"]
    assert any(c.attribute == "column" for c in log) and any(c.attribute == "node" for c in log)


def test_large_offset_is_kept_as_in_tqs():
    m = _model(60.0)                                  # 0,60 m > 0,40 m: geometria do TQS mantida
    a, b = _v1(m)
    assert abs(abs(a.y - b.y) - 0.60) < 1e-6
    assert not [c for c in m.changes if c.rule == "office-orthogonalize"]


def test_option_off_keeps_geometry():
    cfg = Config()
    cfg = cfg.__class__(**{**{f: getattr(cfg, f) for f in cfg.__dataclass_fields__},
                           "policy": cfg.policy.__class__(**{**{f: getattr(cfg.policy, f) for f in cfg.policy.__dataclass_fields__},
                                                            "orthogonalize": False})})
    a, b = _v1(_model(20.0, cfg))
    assert abs(abs(a.y - b.y) - 0.20) < 1e-6
