from pathlib import Path

import pytest

from monitor_ri.config import DEFAULT_DOC_TYPES, ConfigError, load_config


def env_base(**over):
    env = {
        "TICKERS": "PETR4",
        "ANTHROPIC_API_KEY": "sk-ant-secreta",
        "CALLMEBOT_PHONE": "5511999999999",
        "CALLMEBOT_APIKEY": "123456",
        "STATE_SALT": "sal",
    }
    env.update(over)
    return env


def test_tickers_normalizados():
    cfg = load_config(env_base(TICKERS=" petr4, vale3 ,,ITUB4 "))
    assert cfg.tickers == ["PETR4", "VALE3", "ITUB4"]


def test_tickers_duplicados_removidos():
    assert load_config(env_base(TICKERS="PETR4,petr4")).tickers == ["PETR4"]


def test_doc_types_padrao():
    assert load_config(env_base()).doc_types == DEFAULT_DOC_TYPES


def test_doc_types_customizado():
    assert load_config(env_base(DOC_TYPES="Fato Relevante, Assembleia")).doc_types == ["Fato Relevante", "Assembleia"]


def test_segredo_obrigatorio_ausente():
    env = env_base()
    del env["CALLMEBOT_APIKEY"]
    with pytest.raises(ConfigError, match="CALLMEBOT_APIKEY"):
        load_config(env)


def test_tickers_vazio_e_erro():
    with pytest.raises(ConfigError):
        load_config(env_base(TICKERS=" , "))


def test_state_path_padrao():
    assert load_config(env_base()).state_path == Path("state/state.json")


def test_healthcheck_vazio_e_none():
    assert load_config(env_base(HEALTHCHECK_URL="")).healthcheck_url is None
    assert load_config(env_base(HEALTHCHECK_URL="https://hc/x")).healthcheck_url == "https://hc/x"


def test_erro_de_config_nao_vaza_valores():
    env = env_base(TICKERS="")
    with pytest.raises(ConfigError) as e:
        load_config(env)
    assert env["ANTHROPIC_API_KEY"] not in str(e.value)


@pytest.mark.parametrize("valor,esperado", [(None, 4.0), ("", 4.0), ("3,5", 3.5), ("3.5", 3.5)])
def test_limite_de_queda_no_dia(valor, esperado):
    env = env_base() if valor is None else env_base(DROP_DAY_PCT=valor)
    assert load_config(env).drop_day_pct == esperado


def test_limite_de_queda_em_2_pregoes():
    assert load_config(env_base()).drop_2d_pct == 5.0
    assert load_config(env_base(DROP_2D_PCT="7")).drop_2d_pct == 7.0


@pytest.mark.parametrize("valor", ["abc", "0", "-4", "nan"])
def test_limite_de_queda_invalido(valor):
    with pytest.raises(ConfigError, match="DROP_DAY_PCT"):
        load_config(env_base(DROP_DAY_PCT=valor))


def test_minimos_do_radar():
    padrao = load_config(env_base())
    assert (padrao.radar_min_pct, padrao.radar_min_volume) == (2.0, 5_000_000.0)
    c = load_config(env_base(RADAR_MIN_PCT="2,5", RADAR_MIN_VOLUME="1000000"))
    assert (c.radar_min_pct, c.radar_min_volume) == (2.5, 1_000_000.0)


@pytest.mark.parametrize("nome", ["RADAR_MIN_PCT", "RADAR_MIN_VOLUME"])
@pytest.mark.parametrize("valor", ["abc", "-1", "nan"])
def test_minimo_invalido_do_radar_usa_o_padrao_sem_parar_o_monitor(nome, valor, capsys):
    c = load_config(env_base(**{nome: valor}))
    assert (c.radar_min_pct, c.radar_min_volume) == (2.0, 5_000_000.0)
    out = capsys.readouterr().out
    assert nome in out and valor not in out


def test_minimos_do_radar_no_formato_brasileiro():
    c = load_config(env_base(RADAR_MIN_PCT="2,5%", RADAR_MIN_VOLUME="R$ 5.000.000,00"))
    assert (c.radar_min_pct, c.radar_min_volume) == (2.5, 5_000_000.0)
    assert load_config(env_base(RADAR_MIN_PCT="2.5")).radar_min_pct == 2.5
