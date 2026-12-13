"""Cadastro binário BDE 2040 com caudas delimitadas, sem DLL, API ou interface.

O perfil é delimitado por contagens e comprimentos, nunca por busca de um
nome de concreto. Campos e limites de cobertura estão em CADASTRO_BDE.md.
Bytes desconhecidos são preservados por hash, não interpretados como dados.
"""

from copy import deepcopy
from dataclasses import asdict, dataclass
import hashlib
import logging
from math import isfinite
from pathlib import Path
import struct

logger = logging.getLogger(__name__)

# Perfil binário observado: duas cadeias prefixadas seguidas de campos fixos.
BYTES_FIXOS_CAUDA_BDE_2040 = 216
TEXTOS_FINAIS_BDE_2040 = 2
# Nome, bytes fixos finais, trecho antes do descritor, permite descritor vazio.
# São layouts de registros, não tamanhos/nomes de um edifício específico.
# BDE-CAUDA-TEXTOS-INTERMEDIARIOS-001: na V26 o trecho entre as cadeias das plantas e o descritor
# ("TQS01") não tem 271 bytes fixos: são 24 fixos, três cadeias prefixadas e 232 fixos (lidos de trás
# para frente: 232, cadeia, cadeia, cadeia, 24). Vazias, as três somam 15 bytes (271 de antes). GARDEN
# PARK TORRE C R33: a do meio guarda o caminho da planilha XML de forças de vento (66 bytes); getters
# do SDK na cópia: 17 plantas, massa 1/1/0, 12/12 modos — iguais aos lidos com o trecho delimitado.
TRECHO_V26_ANTES_DESCRITOR = (232, 'texto', 'texto', 'texto', 24)
PERFIS_CAUDA_BDE_2040 = (
    ('TQS_BDE_2040_V26_observado', BYTES_FIXOS_CAUDA_BDE_2040, TRECHO_V26_ANTES_DESCRITOR, False),
    ('TQS_BDE_2040_cauda_compacta_observada', 211, 24, True),
    # MANSÃO SEARA 2026-09-30 (gravação anterior à V06 do mesmo edifício): mesmo encadeamento da cauda
    # compacta (descritor 24 bytes após os textos das plantas), sem o bloco/descritor "TQS01" da V26 e com
    # 183 bytes fixos finais; mesmo 2040.
    ('TQS_BDE_2040_cauda_compacta_183_observada', 183, 24, True),
    # IDIBRA GARDEN PRAIA: mesmo encadeamento da V26 (descritor "TQS01", 232/texto/texto/texto/24, textos por planta)
    # com 48 bytes fixos finais em vez de 216. Lido: 42 plantas, massa 1/1/0,15 e 10 modos — iguais ao PORTELSSE.Lst
    # do TQS (caso de massa 1.000NC2+1.000NC3+0.150NC4, 10 modos de vibração). Encaixe único nos 6 edifícios conferidos.
    ('TQS_BDE_2040_V26_cauda_48_observada', 48, TRECHO_V26_ANTES_DESCRITOR, False),
)


class ErroCadastroBDE(ValueError):
    """Arquivo sem estrutura reconhecida ou com cadastro inconsistente."""


@dataclass(frozen=True, slots=True)
class CampoBDE:
    """Posição inicial em bytes, tamanho e significado de um campo lido."""

    offset: int
    tamanho: int
    descricao: str


@dataclass(frozen=True, slots=True)
class PonderadoresMassa:
    """Pesos adimensionais escolhidos no cadastro, não combinações ELS."""

    peso_proprio: float
    permanentes: float
    sobrecargas: float

    @property
    def possui_massa(self) -> bool:
        """Indica se alguma parcela participa; zero não é substituído por um."""
        return any((self.peso_proprio, self.permanentes, self.sobrecargas))


@dataclass(frozen=True, slots=True)
class FaixaConcreto:
    """Classe dos pilares até um piso físico inclusive."""

    concreto: str
    ultimo_piso: int


@dataclass(frozen=True, slots=True)
class PlantaBDE:
    """Uma planta cadastrada, com suas repetições e eventual concreto próprio."""

    nome: str
    projeto: int
    classe: int
    repeticoes: int
    pe_direito_m: float
    primeiro_piso: int
    auxiliares: int
    concreto_vigas_lajes: str
    # Pisos físicos da planta (BDE-PISOS-INTERCALADOS-001); consecutivos salvo intercalação.
    pisos: tuple[int, ...] = ()
    # LAJE-PROTENDIDA-ACLPRO-001: registro da planta +268 (int16) = ACESSOL ACLPRO (lido por ACLPLA). O FGREMIX
    # (main 0x1400013a0 → DAT_1401462d8) só aplica o NLF de laje protendida (0x1400277e0) com ele ≠ 0.
    protensao: int = 0

    @property
    def fundacao(self) -> bool:
        """Classe 1 do cadastro TQS, sem inferir pelo nome da pasta."""
        return self.classe == 1


@dataclass(frozen=True, slots=True)
class CadastroBDE:
    """Cadastro independente com valores, origem binária e assinatura."""

    fonte: dict
    perfil: str
    nome: str
    norma: str
    concreto_vigas_lajes: str
    concreto_fundacoes: str
    concreto_pilares: str
    faixas_pilares: tuple[FaixaConcreto, ...]
    plantas: tuple[PlantaBDE, ...]
    massa: PonderadoresMassa
    modos_grelha: int
    # None: extensão final não reconhecida (BDE-CAUDA-OPCIONAL-001); os modos vêm da interface.
    modos_modelo_vi: int | None
    campos: dict[str, CampoBDE]
    avisos: tuple[str, ...] = ()

    def concreto_pilar(self, piso: int) -> str:
        """Resolve as faixas crescentes; acima delas vale a classe geral."""
        if type(piso) is not int or piso <= 0:
            raise ErroCadastroBDE('Piso físico deve ser um inteiro positivo.')
        return next((f.concreto for f in self.faixas_pilares if piso <= f.ultimo_piso),
                    self.concreto_pilares)

    def documento(self) -> dict:
        """Exporta dados sem requerer o SDK nem serializar objetos de interface."""
        return {**asdict(self), 'usa_api_tqs': False, 'usa_resultados_tqs': False,
                'ponderacao_massa_nao_nula': self.massa.possui_massa}


class _Binario:
    """Leitura limitada aos bytes existentes, com registro de proveniência."""

    def __init__(self, raw: bytes):
        self.raw = raw
        self.campos: dict[str, CampoBDE] = {}

    def bytes(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset+size > len(self.raw):
            raise ErroCadastroBDE(f'BDE truncado: campo em {offset}, tamanho {size} bytes.')
        return self.raw[offset:offset+size]

    def numero(self, offset: int, fmt: str, key: str = '') -> int | float:
        size = struct.calcsize('<'+fmt)
        value = struct.unpack('<'+fmt, self.bytes(offset, size))[0]
        if isinstance(value, float) and not isfinite(value):
            raise ErroCadastroBDE(f'BDE: valor não finito em {key or offset}.')
        if key:
            self.campos[key] = CampoBDE(offset, size, key)
        return value

    def texto(self, offset: int, size: int, key: str, *, vazio: bool = True) -> str:
        payload = self.bytes(offset, size)
        if b'\0' not in payload:
            raise ErroCadastroBDE(f'BDE: texto sem terminador em {key}.')
        try:
            value = payload.split(b'\0', 1)[0].decode('cp1252').strip()
        except UnicodeError as exc:
            raise ErroCadastroBDE(f'BDE: codificação inválida em {key}.') from exc
        if (not vazio and not value) or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ErroCadastroBDE(f'BDE: texto inválido em {key}.')
        self.campos[key] = CampoBDE(offset, size, key)
        return value

    def texto_variavel(self, offset: int, key: str, *, vazio: bool = False) -> tuple[str, int]:
        size = self.numero(offset, 'I')
        if not 1 <= size <= 1024:
            raise ErroCadastroBDE(f'BDE: comprimento de texto inválido em {key}.')
        value = self.texto(offset+4, size, key, vazio=vazio)
        if self.bytes(offset+size+3, 1) != b'\0':
            raise ErroCadastroBDE(f'BDE: comprimento/terminador incompatíveis em {key}.')
        return value, offset+4+size


def _texto_reverso(reader: _Binario, end: int, key: str, *, vazio: bool) -> int:
    """Localiza uma cadeia prefixada com NUL apenas na fronteira declarada.

    A busca reversa requer uma cadeia terminada exatamente na fronteira,
    sem o preenchimento permitido na leitura de campos já delimitados.
    Aceitar NUL interno confundia controles com cadeias vazias longas,
    criando falsas ambiguidades, como no cadastro NEXUS.
    """
    candidates = []
    for size in range(1, 1025):
        pos = end-size-4
        if pos < 0 or reader.numero(pos, 'I') != size:
            continue
        payload = reader.bytes(pos+4, size)
        if payload[-1:] != b'\0' or b'\0' in payload[:-1]:
            continue
        try:
            reader.texto(pos+4, size, '_candidato', vazio=vazio)
        except ErroCadastroBDE:
            continue
        candidates.append((pos, size))
    reader.campos.pop('_candidato', None)
    if len(candidates) != 1:
        raise ErroCadastroBDE('BDE 2040: extensão final não reconhecida; cadastro não utilizado parcialmente.')
    pos, size = candidates[0]
    reader.texto(pos+4, size, key, vazio=vazio)
    return pos


def _delimitar_cauda_com_textos_variaveis(reader: _Binario, *,
                                        bytes_fixos: int = BYTES_FIXOS_CAUDA_BDE_2040,
                                        descritor_vazio: bool = False,
                                        registrar: bool = True) -> int:
    """BDE 2040: delimita dois textos por comprimento, preservando o cadastro.

    O perfil legado foi conferido com o SDK TQSBuild. O compacto admite
    descritor vazio, mas só é aceito com a cadeia modal completa/unívoca
    em _modos_vi. Os blocos fixos permanecem sem interpretação semântica.
    """
    end = len(reader.raw)-bytes_fixos
    try:
        for i in range(TEXTOS_FINAIS_BDE_2040-1, -1, -1):
            end = _texto_reverso(reader, end, f'cauda.textos_finais.{i}', vazio=True)
        start = _texto_reverso(reader, end, 'descritor_cauda', vazio=descritor_vazio)
    except ErroCadastroBDE as exc:
        if registrar:
            logger.warning('BDE-CAUDA-TEXTOS-VARIAVEIS-001 recusada: %s; '
                           'dois textos finais não delimitados com segurança.', exc)
        raise ErroCadastroBDE('BDE 2040: extensão final não reconhecida; '
                              'textos finais inválidos ou ambíguos; cadastro não utilizado parcialmente.') from exc
    if registrar:
        logger.info('BDE-CAUDA-TEXTOS-VARIAVEIS-001 aplicada: campos=%s; bytes_fixos=%s.',
                    {k: (v.offset, v.tamanho) for k, v in reader.campos.items()
                     if k.startswith('cauda.textos_finais.') or k == 'descritor_cauda'}, bytes_fixos)
    return start


def _modos_vi(reader: _Binario, numero_plantas: int, limite_inferior: int) -> int:
    """Delimita a extensão final pelo texto prefixado e pelos campos do perfil.

    Exige encaixe único de um perfil completo: cauda, descritor, contagem
    de textos por planta e fronteira independente de materiais. Não busca
    nomes, literais ou o valor esperado de modos; não aceita leitura parcial.
    """
    candidates = []; errors = []
    for perfil, bytes_fixos, antes_descritor, descritor_vazio in PERFIS_CAUDA_BDE_2040:
        trial = _Binario(reader.raw)
        try:
            pos = _delimitar_cauda_com_textos_variaveis(trial, bytes_fixos=bytes_fixos,
                                                     descritor_vazio=descritor_vazio, registrar=False)
            steps = antes_descritor if isinstance(antes_descritor, tuple) else (antes_descritor,)
            for k, step in enumerate(steps):
                # Cadeias intermediárias: mesma delimitação reversa única das demais cadeias.
                pos = (_texto_reverso(trial, pos, f'cauda.intermediarios.{k}', vazio=True)
                       if step == 'texto' else pos-step)
            for i in range(numero_plantas, -1, -1):
                pos = _texto_reverso(trial, pos, f'cauda.plantas.{i}', vazio=True)
            modes_pos = pos-36
            if modes_pos <= limite_inferior:
                raise ErroCadastroBDE('BDE: extensão modal sobreposta ao cadastro de materiais.')
            modes = trial.numero(modes_pos, 'i', 'modos_modelo_vi')
            if not 0 <= modes <= 1000:
                raise ErroCadastroBDE('BDE: número de modos do Modelo VI inválido.')
            candidates.append((perfil, trial, modes, bytes_fixos, antes_descritor))
        except ErroCadastroBDE as exc:
            errors.append((perfil, str(exc)))
    if len(candidates) != 1:
        logger.warning('BDE-CAUDA-TEXTOS-VARIAVEIS-001 recusada: perfis_compativeis=%s; erros=%s.',
                       [c[0] for c in candidates], errors)
        raise ErroCadastroBDE('BDE 2040: extensão final não reconhecida; '
                              'textos finais ou cadeia modal inválidos/ambíguos; cadastro não utilizado parcialmente.')
    perfil, trial, modes, bytes_fixos, antes_descritor = candidates[0]
    reader.campos.update(trial.campos)
    reader.perfil_cauda = perfil
    logger.info('BDE-CAUDA-TEXTOS-VARIAVEIS-001 aplicada: perfil=%s; bytes_fixos=%s; '
                'antes_descritor=%s; campos=%s.', perfil, bytes_fixos, antes_descritor,
                {k: (v.offset, v.tamanho) for k, v in trial.campos.items()})
    return modes


def interpretar_bde(raw: bytes, *, arquivo: str = 'EDIFICIO.BDE') -> CadastroBDE:
    """Interpreta o perfil 2040 delimitado, sem executar programas do TQS.

    Não é uma especificação de todas as versões BDE. Mudanças de layout,
    contagens ou extensão final são recusadas em vez de buscar números.
    """
    if not isinstance(raw, bytes) or not 2044 <= len(raw) <= 16_000_000:
        raise ErroCadastroBDE('BDE ausente, truncado ou maior que 16 MB.')
    r = _Binario(raw)
    if r.numero(0, 'I', 'versao') != 2040:
        raise ErroCadastroBDE('Versão BDE não reconhecida; esta etapa cobre o perfil 2040 observado na V26.')
    count = r.numero(158, 'H', 'numero_plantas')
    if not 1 <= count <= 1000:
        raise ErroCadastroBDE('BDE: quantidade de plantas fora de 1–1000.')
    modes = r.numero(1858, 'i', 'modos_grelha')
    weights = [r.numero(1870+8*i, 'd', key) for i, key in enumerate(
               ('massa.peso_proprio', 'massa.permanentes', 'massa.sobrecargas'))]
    if not 0 <= modes <= 1000 or any(v < 0 for v in weights):
        raise ErroCadastroBDE('BDE: modos ou ponderadores de massa negativos/inválidos.')
    records = []
    cursor = 2044
    for i in range(count):
        r.bytes(cursor, 1850)
        prefix = f'plantas.{i}.'
        aux = r.numero(cursor+1638, 'i', prefix+'auxiliares')
        if not 0 <= aux <= 1000:
            raise ErroCadastroBDE('BDE: quantidade de pisos auxiliares inválida.')
        # BDE-PE-DIREITO-FLOAT32-001: vale o double (+434), que prevalece sobre o float legado (+398). Só
        # na gravação anterior sem o double (MANSÃO 2026-09-30: +434 zerado em todas as plantas) usa-se o
        # float32, que ali traz os mesmos pés-direitos da V06 do edifício.
        height64 = r.numero(cursor+434, 'd', prefix+'pe_direito_m')
        height32 = 0. if height64 else r.numero(cursor+398, 'f', prefix+'pe_direito_m_float32')
        row = dict(projeto=r.numero(cursor, 'H', prefix+'projeto'),
                   primeiro_piso=r.numero(cursor+394, 'H', prefix+'primeiro_piso'),
                   repeticoes=r.numero(cursor+396, 'H', prefix+'repeticoes'),
                   pe_direito_m=height64 or height32,
                   classe=r.numero(cursor+402, 'H', prefix+'classe'), auxiliares=aux,
                   protensao=r.numero(cursor+268, 'h', prefix+'protensao'),
                   concreto_vigas_lajes=r.texto(cursor+1506, 64, prefix+'concreto_vigas_lajes'))
        if (not 1 <= row['repeticoes'] <= 1000 or not 1 <= row['classe'] <= 32
                or row['pe_direito_m'] < 0 or row['projeto'] <= 0):
            raise ErroCadastroBDE(f'BDE: cadastro inválido na planta {i+1}.')
        records.append(row)
        r.bytes(cursor+1850, 12*aux)
        cursor += 1850+12*aux
    cursor += 512
    names = []
    for i in range(count):
        name, cursor = r.texto_variavel(cursor, f'plantas.{i}.nome')
        names.append(name)
    if len({s.casefold() for s in names}) != count:
        raise ErroCadastroBDE('BDE: nomes de plantas duplicados.')
    name, cursor = r.texto_variavel(cursor, 'nome_edificio')
    for i in range(12):
        _, cursor = r.texto_variavel(cursor, f'cadastro_rotinas.{i}', vazio=True)
    base = cursor+212
    # Bloco anterior de títulos: mantém os limites 2..10 usados pelo perfil.
    legacy_count = r.numero(base+192, 'i', 'faixas_base.quantidade')
    norm_pos = base+876
    norm = r.texto(norm_pos, 260, 'norma', vazio=False)
    active = norm_pos+260
    beam = r.texto(active, 64, 'concreto_vigas_lajes', vazio=False)
    foundation = r.texto(active+64, 64, 'concreto_fundacoes', vazio=False)
    column = r.texto(active+128, 64, 'concreto_pilares', vazio=False)
    n = r.numero(active+192, 'i', 'faixas.quantidade')
    if not 0 <= n <= 10 or not 0 <= legacy_count <= 10:
        raise ErroCadastroBDE('BDE: quantidade de faixas fora do perfil reconhecido (0–10).')
    ranges = []
    for i in range(n):
        title = r.texto(active+196+64*i, 64, f'faixas.{i}.concreto', vazio=False)
        # A carga posterior regrava o primeiro limite; os demais vêm do bloco
        # base. Regra conferida com alterações isoladas e getters do SDK.
        offset = active+836 if i == 0 else base+836+4*i
        until = r.numero(offset, 'i', f'faixas.{i}.ultimo_piso')
        if until <= 0 or (ranges and until <= ranges[-1].ultimo_piso):
            raise ErroCadastroBDE('BDE: limites de fck dos pilares devem ser positivos e crescentes.')
        ranges.append(FaixaConcreto(title, until))
    # O cabeçalho de cargas é uma fronteira adicional, independente dos fcks.
    if r.bytes(active+860, 9) != b'\x05\0\0\0TODAS':
        raise ErroCadastroBDE('BDE: fronteira materiais/carregamentos não reconhecida.')
    # BDE-CAUDA-OPCIONAL-001: da extensão final só sai o número de modos do Modelo VI. Se ela não
    # for reconhecida, os campos já delimitados acima (massa, plantas, concretos, faixas, fronteira
    # TODAS) continuam válidos; os modos ficam ausentes e devem ser escolhidos na interface.
    # Nenhum valor é presumido. Decisão do usuário (06/11/2026).
    avisos = []
    try:
        modes_vi = _modos_vi(r, count, active+869); perfil = r.perfil_cauda
    except ErroCadastroBDE as exc:
        modes_vi = None; perfil = 'TQS_BDE_2040_sem_extensao_final'
        avisos.append(f'Número de modos do Modelo VI não lido ({exc}); escolha os modos no processamento.')
        logger.warning('BDE-CAUDA-OPCIONAL-001 aplicada: %s; massa, plantas e concretos preservados.', exc)
    floors = _pisos_das_plantas(records)
    plants = tuple(PlantaBDE(nome=title, **row, pisos=floors[i]) for i, (title, row) in enumerate(zip(names, records)))
    source = {'arquivo': arquivo, 'sha256': hashlib.sha256(raw).hexdigest(),
              'tamanho_bytes': len(raw), 'codificacao': 'binário little-endian / textos cp1252'}
    return CadastroBDE(source, perfil, name, norm, beam, foundation, column, tuple(ranges), plants,
                       PonderadoresMassa(*weights), modes, modes_vi, r.campos, tuple(avisos))


def _pisos_das_plantas(rows: list[dict]) -> dict[int, tuple[int, ...]]:
    """BDE-PISOS-INTERCALADOS-001: pisos físicos de cada planta, inclusive repetições intercaladas.

    Plantas cujas repetições se sobrepõem formam um grupo intercalado: k plantas com primeiros
    pisos f, f+1, …, f+k−1 e o mesmo número n de repetições ocupam f+j+k·i (i < n). TQS MANSÃO
    SEARA: 11_M2/12_G/13_M3 (1º 11/12/13, 8 repetições) → 11,14,…,32 / 12,…,33 / 13,…,34, como
    nas tabelas "Definição de Pisos" dos LST. Sem sobreposição, a sequência é a consecutiva.
    """
    result = {}
    order = sorted((row['primeiro_piso'], i) for i, row in enumerate(rows) if row['classe'] != 1)
    for i, row in enumerate(rows):
        if row['classe'] == 1:
            result[i] = tuple(range(row['primeiro_piso'], row['primeiro_piso']+row['repeticoes']))
    k = 0
    while k < len(order):
        first, i = order[k]; count = rows[i]['repeticoes']; group = [order[k]]
        while k+len(group) < len(order) and order[k+len(group)][0] < first+count:
            group.append(order[k+len(group)])
        size = len(group)
        if size > 1 and ([f for f, _ in group] != list(range(first, first+size))
                         or any(rows[j]['repeticoes'] != count for _, j in group)):
            raise ErroCadastroBDE('BDE: repetições de plantas sobrepostas sem intercalação regular.')
        for offset, (_, j) in enumerate(group):
            result[j] = tuple(first+offset+size*n for n in range(count))
        k += size
    return result


_INTERPRETADOS: dict = {}


def ler_cadastro_bde(caminho: Path) -> CadastroBDE:
    """Lê apenas o BDE indicado e verifica que não mudou durante a leitura."""
    path = Path(caminho)
    if path.is_symlink():
        raise ErroCadastroBDE('BDE em link simbólico não é aceito.')
    try:
        if path.stat().st_size > 16_000_000:
            raise ErroCadastroBDE('BDE maior que 16 MB.')
        raw = path.read_bytes()
        # Mesmos bytes → mesma interpretação (VITREO: ~9 mil decodificações repetidas por operação).
        key = (hashlib.sha256(raw).hexdigest(), path.name)
        cached = _INTERPRETADOS.get(key)
        if cached is None:
            cached = interpretar_bde(raw, arquivo=path.name)
            if len(_INTERPRETADOS) >= 8:
                _INTERPRETADOS.pop(next(iter(_INTERPRETADOS)), None)
            _INTERPRETADOS[key] = cached
        result = deepcopy(cached)  # objeto pequeno; fonte/campos são dicionários mutáveis
        if hashlib.sha256(path.read_bytes()).hexdigest() != result.fonte['sha256']:
            raise ErroCadastroBDE('BDE alterado durante a leitura; importe novamente.')
    except OSError as exc:
        raise ErroCadastroBDE(f'Não foi possível ler {path.name}: {exc}') from exc
    logger.info('BDE independente: %s; plantas=%s; massa=%s', path.name, len(result.plantas), result.massa)
    return result
